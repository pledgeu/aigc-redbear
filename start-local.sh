#!/usr/bin/env bash
# Worktree-local suite: 5273, 5274, 5277 / 8300-8303, detached and safe to repeat.
set -Eeuo pipefail
local_project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$local_project_root/scripts/local_dev.py" "$@"
