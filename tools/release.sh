#!/usr/bin/env bash
# Prepares a release: sets the version everywhere it lives, runs the tests, commits "Release vX.Y.Z" and adds an
# annotated tag vX.Y.Z. It pushes nothing; it prints the push command. Pushing the tag starts
# .github/workflows/image.yml, which checks the versions, publishes the image and creates the GitHub release.
#
#   tools/release.sh 0.2.0        (a leading v is fine: v0.2.0)
#
# The version lives in pyproject.toml, src/chforecast/__init__.py, docker-compose.yml (the image tag) and
# deploy/install.sh (CHF_VERSION); tools/check_version.sh checks they agree. The examples in README.md and
# docs/**/*.md pin the current version too (tests/test_doc_versions.py checks it); this moves those pins from the old
# version to the new one, except on screenshot lines (![...]) and "vX or older" notes, which name past versions.
# Refuses on a dirty working tree, a version that isn't X.Y.Z or X.Y.Z-prerelease, or an existing tag.
# CHF_RELEASE_TEST_CMD replaces the test command (default: python -m pytest -q, with .venv's python if present).
set -euo pipefail

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ $# -eq 1 ]] || die "usage: tools/release.sh VERSION   (e.g. 0.2.0)"
version=${1#v}
tag=v$version
SEMVER='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
[[ $version =~ $SEMVER ]] || die "$1 isn't a version like 1.2.3 or 1.2.3-rc.1"

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "$root isn't a git checkout"
[[ -z $(git status --porcelain) ]] || { git status --short >&2; die "the working tree isn't clean; commit or stash first"; }
git rev-parse -q --verify "refs/tags/$tag" >/dev/null && die "tag $tag already exists"
branch=$(git symbolic-ref --short -q HEAD) || die "not on a branch (detached HEAD)"

files=(pyproject.toml src/chforecast/__init__.py docker-compose.yml deploy/install.sh)
# set_line FILE ERE REPLACEMENT: replaces the one line matching ERE (it must match exactly one line)
set_line() {
    local file=$1 re=$2 repl=$3 n tmp
    n=$(grep -cE "$re" "$file" || true)
    [[ $n == 1 ]] || die "expected one line matching /$re/ in $file, found $n"
    tmp=$(mktemp)
    sed -E "s#$re#$repl#" "$file" > "$tmp"
    cat "$tmp" > "$file"     # keeps the file's mode (install.sh is executable)
    rm -f "$tmp"
}
# the docs whose examples pin the version (tracked files only)
mapfile -t docs < <(git ls-files -- README.md 'docs/*.md')
restore() { git checkout -q -- "${files[@]}" "${docs[@]}"; }

old=$(sed -nE 's/^version = "([^"]*)".*/\1/p' pyproject.toml | head -n1)
echo "==> $old -> $version (branch $branch)"
set_line pyproject.toml '^version = "[^"]*"' "version = \"$version\""
set_line src/chforecast/__init__.py '^__version__ = "[^"]*"' "__version__ = \"$version\""
set_line docker-compose.yml '(image: (&[a-z-]+ )?ghcr\.io/ilikehamradio/cheaphunter-forecast:\$\{CHF_IMAGE_TAG:-)[^}]*\}' "\\1$version}"
set_line deploy/install.sh '^CHF_VERSION="[^"]*"' "CHF_VERSION=\"$version\""
if [[ $old != "$version" ]] && (( ${#docs[@]} )); then
    # v?OLD as a whole version: not inside a longer number, and not OLD-rc.1 (a pre-release of it). Run twice, as
    # one match uses up the character after it, which the next one would need ("0.1.0 0.1.0").
    bump="s#(^|[^0-9.])(v?)${old//./\\.}([^0-9.-]|\\.([^0-9]|\$)|\$)#\\1\\2$version\\3#g"
    skip='/^[[:space:]]*!\[|or older/'
    for doc in "${docs[@]}"; do
        tmp=$(mktemp)
        sed -E -e "$skip!$bump" -e "$skip!$bump" "$doc" > "$tmp"
        cat "$tmp" > "$doc"
        rm -f "$tmp"
    done
fi
tools/check_version.sh "$tag" || { restore; die "the files don't agree after the update (see above); nothing was committed"; }
git --no-pager diff --stat

echo "==> Running the tests"
if [[ -n ${CHF_RELEASE_TEST_CMD:-} ]]; then
    test_cmd=(bash -c "$CHF_RELEASE_TEST_CMD")
elif [[ -x .venv/bin/python ]]; then
    test_cmd=(.venv/bin/python -m pytest -q)
else
    test_cmd=(python3 -m pytest -q)
fi
"${test_cmd[@]}" || { restore; die "tests failed; the version change was undone and nothing was committed"; }

echo "==> Committing and tagging $tag"
git add -- "${files[@]}" "${docs[@]}"
# --allow-empty: releasing the version the files already have (e.g. the first release) still gets its commit
git commit -q --allow-empty -m "Release $tag"
git tag -a "$tag" -m "Release $tag"
git --no-pager log --oneline -1
echo
echo "Done. Nothing is pushed yet. Look it over, then publish with:"
echo "    git push --atomic origin $branch $tag"
echo "The tag starts the image workflow: version check, tests, image, then the GitHub release."
echo "To undo before pushing: git tag -d $tag && git reset --hard HEAD~1"
