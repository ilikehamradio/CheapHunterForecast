#!/usr/bin/env bash
# Called after both CI suites. Only release the tested tip of master.
set -euo pipefail
[[ $(git branch --show-current) == master ]]
if [[ $(git rev-parse HEAD) != "${GITHUB_SHA:?}" ]]; then
    echo "Master has advanced. Skipping this run."
    exit 0
fi
if [[ -n $(git tag --points-at HEAD --list 'v*') ]]; then
    echo "Already tagged. The tag workflow handles manual releases."
    exit 0
fi
version=$(sed -n 's/^version = "\([^"]*\)"/\1/p' pyproject.toml)
if [[ $version == *-* ]]; then
    echo "Leaving pre-release versions to the maintainer."
    exit 0
fi
[[ $version =~ ^([0-9]+\.[0-9]+)\.([0-9]+)$ ]]
next="${BASH_REMATCH[1]}.$((BASH_REMATCH[2] + 1))"
# The image workflow runs both full suites again on the tagged files.
CHF_RELEASE_TEST_CMD='node tools/docs/build.mjs --check' tools/release.sh "$next"
git push --atomic origin master "refs/tags/v$next"
# GITHUB_TOKEN pushes do not start push workflows. Dispatch on the exact tag.
gh workflow run image.yml --ref "v$next"
