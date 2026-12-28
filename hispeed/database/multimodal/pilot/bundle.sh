#!/usr/bin/env bash
# From hispeed/. Write a tar stream with only offline examples, migration tests and a patched overlay.
set -euo pipefail
umask 077
mm=database/multimodal
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{overlay,env,database/multimodal}
cp env/{offline.env,backend.env.example} "$work/env/"
cp "$mm/stages.py" "$work/$mm/"
for folder in pilot procurement roles gateway compatibility; do
    mkdir "$work/$mm/$folder"
    find "$mm/$folder" -maxdepth 1 -type f \( -name '*.sql' -o -name '*.py' -o -name '*.sh' -o -name '*.patch' \) -exec cp {} "$work/$mm/$folder/" \;
done
while IFS= read -r path; do
    [[ "$path" =~ ^applications/hidata_backend/hidata_common_backend/src/(mapper|service)/[a-z_]+\.py$ ]]
    mkdir -p "$work/overlay/$(dirname "$path")"
    cp "$path" "$work/overlay/$path"
done < <(sed -n 's|^+++ b/||p' "$mm/pilot/legacy.patch" "$mm/compatibility/media-only.patch")
patch -s -F 0 -d "$work/overlay" -p1 < "$mm/pilot/legacy.patch"
patch -s -F 0 -d "$work/overlay" -p1 < "$mm/compatibility/media-only.patch"
chmod -R a+rX "$work/database" "$work/env" "$work/overlay"
COPYFILE_DISABLE=1 tar --format=ustar -C "$work" -cf - database env overlay
