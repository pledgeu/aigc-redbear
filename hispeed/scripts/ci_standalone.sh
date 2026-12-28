#!/usr/bin/env bash
# Run only on a disposable local Linux Docker runner. No Compose startup or published ports.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/check_release.py --compose
python3 -m unittest discover -s deploy/releases/20261213-inference-p2-p3/infra
python3 -m unittest discover -s deploy/releases/20261213-inference-containers -p test_stack.py
[[ "${1:-}" == --offline ]] && exit 0
[[ "${1:-}" == --containers && $# == 1 ]] || { echo 'Choose --offline or --containers' >&2; exit 2; }
[[ -z "${DOCKER_HOST:-}" && "$(docker context inspect --format '{{.Endpoints.docker.Host}}')" == unix://* ]]
[[ "$(id -u)" != 0 ]] || { echo 'Use an unprivileged build user' >&2; exit 2; }
tmp="$(mktemp -d)"
volume=''
legacy=''
images=()
cleanup() {
    [[ -z "$legacy" ]] || docker volume rm "$legacy" >/dev/null
    [[ -z "$volume" ]] || docker volume rm "$volume" >/dev/null
    if (( ${#images[@]} )); then docker image rm "${images[@]}" >/dev/null; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
# Build from public source only, without repository credentials or an existing .env.
python3 scripts/package.py --output-dir "$tmp"
tar xzf "$tmp/hispeed-source.tar.gz" -C "$tmp"
cd "$tmp/hispeed"
build() {
    local image="hispeed-ci-$(basename "$tmp" | tr '[:upper:]' '[:lower:]'):$2-$1"
    docker build --file "deploy/Dockerfile.$1" --target "$2" --tag "$image" "${@:3}" .
    images+=("$image")
    built="$image"
}
sandbox=(--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp:rw,nosuid,nodev,mode=1777)
build python test
docker run "${sandbox[@]}" "$built"
docker run "${sandbox[@]}" "$built" -o 'pythonpath=sdks/python/src .' sdks/python/tests
build web test
for site in frontend admin; do
    build web "$site"
    docker run "${sandbox[@]}" --add-host backend:127.0.0.1 --add-host admin-api:127.0.0.1 --entrypoint nginx "$built" -t
done
build python runtime --build-arg "HISPEED_CONTAINER_UID=$(id -u)"
volume="$(docker volume create)"
# This file and this volume are private to this job. No real configuration is read.
(umask 077 && echo 'OFFLINE=1' > .env)
for run in write read; do
    docker run "${sandbox[@]}" --mount "type=volume,src=$volume,dst=/app/.runtime" \
        --mount "type=bind,src=$PWD/.env,dst=/app/.env,readonly" \
        --entrypoint /app/.venv/bin/python "$built" -c '
from pathlib import Path
import errno, os, sys
assert os.getuid() != 0 and Path(".env").read_text() == "OFFLINE=1\n"
for item in (".env", "backend.py"):
    try:
        with Path(item).open("ab"):
            raise AssertionError("Unexpected write access")
    except OSError as exc:
        assert exc.errno in (errno.EROFS, errno.EACCES)
path = Path(".runtime/media/check")
if sys.argv[1] == "write":
    path.parent.mkdir(mode=0o700)
    path.write_text("retained")
else:
    assert path.read_text() == "retained"
' "$run"
done
# Simulate a private root-owned file on a *new* disposable volume only.
# Verify access fails closed, then transfer the bytes into a new app-owned
# file. The source remains read-only throughout the copy and final check.
legacy="$(docker volume create)"
old="type=volume,src=$legacy,dst=/legacy,volume-nocopy"
new="type=volume,src=$volume,dst=/app/.runtime"
docker run "${sandbox[@]}" --user 0:0 --mount "$old" --entrypoint /bin/sh "$built" \
    -ec 'umask 077; test ! -e /legacy/blob; printf "synthetic private media" > /legacy/blob'
docker run "${sandbox[@]}" --mount "$old,readonly" --entrypoint /bin/sh "$built" \
    -ec 'test "$(id -u)" != 0 && test ! -r /legacy/blob'
docker run "${sandbox[@]}" --user 0:0 --mount "$old,readonly" --entrypoint /bin/cat "$built" /legacy/blob |
    docker run -i "${sandbox[@]}" --mount "$new" --entrypoint /app/.venv/bin/python "$built" -c '
from pathlib import Path
import os, sys
os.umask(0o077)
with Path(".runtime/media/restored").open("xb") as f:
    f.write(sys.stdin.buffer.read())
'
docker run "${sandbox[@]}" --mount "$new,readonly" --entrypoint /app/.venv/bin/python "$built" -c '
from hashlib import sha256
from pathlib import Path
import os, stat
p = Path(".runtime/media/restored")
assert p.stat().st_uid == os.getuid() != 0 and stat.S_IMODE(p.stat().st_mode) == 0o600
assert sha256(p.read_bytes()).digest() == sha256(b"synthetic private media").digest()
print("Isolated volume restore and read-only remount passed")
'
