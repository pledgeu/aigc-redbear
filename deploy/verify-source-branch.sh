#!/usr/bin/env bash
# Read-only check of the checkout against the published main branch.
set -euo pipefail

if (( $# > 1 )) || [[ ${1-origin} != origin ]]; then
    printf 'Usage: %s [origin]\n' "$0" >&2
    exit 2
fi

remote_url=$(git remote get-url origin)
case "${remote_url%.git}" in
    https://github.com/pledgeu/aigc-redbear|ssh://git@github.com/pledgeu/aigc-redbear|git@github.com:pledgeu/aigc-redbear) ;;
    *)
        printf 'ERROR: origin must point to github.com/pledgeu/aigc-redbear.\n' >&2
        exit 1
        ;;
esac

current_branch=$(git symbolic-ref --short -q HEAD || true)
if [[ "$current_branch" != main ]]; then
    printf 'ERROR: checkout is on %s, expected main.\n' "${current_branch:-detached HEAD}" >&2
    exit 1
fi

local_sha=$(git rev-parse HEAD)
release_sha=$(git ls-remote --exit-code origin refs/heads/main | awk 'NR == 1 { print $1 }')
if [[ "$local_sha" != "$release_sha" ]]; then
    printf 'ERROR: local main %s differs from origin/main %s.\n' "$local_sha" "$release_sha" >&2
    exit 1
fi

printf 'OK: origin/main=%s\n' "$release_sha"
