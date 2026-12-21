#!/usr/bin/env bash
# Checks that the release version is the same everywhere it lives, and optionally that it matches a git tag:
#
#   pyproject.toml               version = "X.Y.Z"
#   src/chforecast/__init__.py   __version__ = "X.Y.Z"
#   docker-compose.yml           image: ghcr.io/ilikehamradio/cheaphunter-forecast:${CHF_IMAGE_TAG:-X.Y.Z}
#   deploy/install.sh            CHF_VERSION="X.Y.Z"
#
#   tools/check_version.sh            versions agree (CI on every push)
#   tools/check_version.sh v1.2.3     ...and equal the tag (image.yml, before publishing; refs/tags/v1.2.3 works too)
#
# tools/release.sh sets all of them. CHF_CHECK_ROOT points it at another checkout (tests).
set -euo pipefail

root=${CHF_CHECK_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
tag=${1:-}
tag=${tag#refs/tags/}

# X.Y.Z or X.Y.Z-prerelease (semver without build metadata: a `+` isn't allowed in a Docker tag)
SEMVER='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'

# value FILE SED_EXPR: the first value the expression prints from FILE ("" if the file or line is missing)
value() { [[ -f $root/$1 ]] && sed -nE "$2" "$root/$1" | head -n1 || true; }

names=(pyproject.toml src/chforecast/__init__.py docker-compose.yml deploy/install.sh)
values=(
    "$(value pyproject.toml 's/^version = "([^"]*)"[[:space:]]*$/\1/p')"
    "$(value src/chforecast/__init__.py 's/^__version__ = "([^"]*)"[[:space:]]*$/\1/p')"
    "$(value docker-compose.yml 's#^[[:space:]]*image: (&[a-z-]+ )?ghcr\.io/ilikehamradio/cheaphunter-forecast:\$\{CHF_IMAGE_TAG:-([^}]*)\}[[:space:]]*(\#.*)?$#\2#p')"
    "$(value deploy/install.sh 's/^CHF_VERSION="([^"]*)"([[:space:]].*)?$/\1/p')"
)

fail=0
want=${values[0]}
for i in "${!names[@]}"; do
    v=${values[$i]}
    if [[ -z $v ]]; then
        printf 'error: no version found in %s\n' "${names[$i]}" >&2; fail=1
    elif [[ $v != "$want" ]]; then
        printf 'error: %s has version %s, but pyproject.toml has %s\n' "${names[$i]}" "$v" "$want" >&2; fail=1
    fi
done
if [[ -n $want && ! $want =~ $SEMVER ]]; then
    printf 'error: version %s in pyproject.toml is not X.Y.Z or X.Y.Z-prerelease\n' "$want" >&2; fail=1
fi
if [[ -n $tag && $tag != "v$want" ]]; then
    printf 'error: tag %s does not match the version in the files (%s, so the tag should be v%s).\n' "$tag" "$want" "$want" >&2
    printf '       Cut releases with tools/release.sh VERSION, which sets every file and tags the commit.\n' >&2
    fail=1
fi
if (( fail )); then
    printf 'Versions found:\n' >&2
    for i in "${!names[@]}"; do printf '  %-28s %s\n' "${names[$i]}" "${values[$i]:-(none)}" >&2; done
    exit 1
fi
echo "version $want${tag:+ matches tag $tag} (pyproject.toml, __init__.py, docker-compose.yml, install.sh)"
