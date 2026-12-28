#!/usr/bin/env bash
# Private restore only. Run on the host containing the verified backup and both pinned images.
set -euo pipefail
umask 077
: "${DB_IMAGE:?provide verified sha256}" "${APP_IMAGE:?provide verified sha256}" "${DUMP:?local custom dump}" "${PILOT_GT:?test GT}" "${DUMP_SHA:?expected sha256}"
[[ "$PILOT_GT" =~ ^GT[A-F0-9]{32}$ && "$DB_IMAGE" =~ ^sha256:[a-f0-9]{64}$ && "$APP_IMAGE" =~ ^sha256:[a-f0-9]{64}$ ]]
[[ -f "$DUMP" && "$DUMP_SHA" =~ ^[a-f0-9]{64}$ ]]
printf '%s  %s\n' "$DUMP_SHA" "$DUMP" | sha256sum -c --status -
REPLAY_GT=${REPLAY_GT:-$PILOT_GT}
: "${AUDIO_MS:?set measured duration of the replayed audio in ms}"
[[ "$REPLAY_GT" =~ ^GT[A-F0-9]{32}$ && "$AUDIO_MS" =~ ^[1-9][0-9]{0,7}$ ]]
base=$(pwd)
mm=database/multimodal
private=$(mktemp -d /dev/shm/hsmm-socket.XXXXXXXX)
socket="$private/pg"
mkdir "$socket"
db=
cleanup() {
    if [[ -n "$db" ]]; then
        docker stop --time 10 "$db" >/dev/null || return 1
    fi
    rmdir "$socket" "$private"
}
trap cleanup EXIT
chown 70:70 "$socket"
chmod 755 "$socket"
db=$(docker run --rm --network none --pull never --memory 768m --cpus 1 --pids-limit 96 \
    --tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=384m -v "$socket:/run/hsmm" \
    -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=rehearsal_owner -e POSTGRES_DB=hsmm_pilot \
    -d "$DB_IMAGE" postgres -c listen_addresses='' -c unix_socket_directories=/var/run/postgresql,/run/hsmm \
    -c shared_buffers=48MB -c max_connections=48)
run_db() { docker exec -i "$db" "$@"; }
psql_clone() {
    run_db psql -XqAt -v ON_ERROR_STOP=1 -U rehearsal_owner -d hsmm_pilot \
        -v target_db=hsmm_pilot -v pilot_gt="$PILOT_GT" "$@"
}
for i in {1..60}; do
    if [[ -S "$socket/.s.PGSQL.5432" ]] && run_db sh -ec 'test "$(cat /proc/1/comm)" = postgres' &&
       run_db pg_isready -q -U rehearsal_owner -d hsmm_pilot; then break; fi
    sleep 0.5
done
[[ "$(psql_clone -c "SELECT current_database()='hsmm_pilot' AND current_setting('listen_addresses')='' AND inet_server_addr() IS NULL")" == t ]]
run_db pg_restore --exit-on-error --no-owner --single-transaction -U rehearsal_owner -d hsmm_pilot < "$DUMP"
docker cp "$mm/roles" "$db:/tmp/roles"
docker cp "$mm/procurement" "$db:/tmp/procurement"
psql_clone -f /tmp/roles/install.sql -f /tmp/roles/verify.sql -f /tmp/roles/rollback.sql
psql_clone -f /tmp/roles/install.sql -f /tmp/roles/verify.sql
psql_clone <<'SQL'
CREATE ROLE trial_pilot LOGIN INHERIT;
CREATE ROLE trial_legacy LOGIN INHERIT;
CREATE ROLE trial_observer LOGIN INHERIT;
CREATE ROLE trial_catalog LOGIN INHERIT;
GRANT USAGE ON SCHEMA hs_mm, hidata_common TO trial_catalog;
GRANT SELECT ON hidata_common.ai_models,hidata_common.ai_providers,hidata_common.open_model_publications,
    hidata_common.open_model_publication_versions,hidata_common.open_media_connections,
    hidata_common.open_image_connections,hidata_common.system_configs TO trial_catalog;
GRANT SELECT ON hs_mm.model_aliases, hs_mm.capabilities TO trial_catalog;
ALTER ROLE trial_catalog SET default_transaction_read_only=on;
GRANT hs_mm_pilot TO trial_pilot WITH SET FALSE;
GRANT hs_legacy_runtime TO trial_legacy WITH SET FALSE;
GRANT hs_mm_observer TO trial_observer WITH SET FALSE;
ALTER ROLE trial_observer SET default_transaction_read_only=on;
SQL
run_db psql -XqAt -v ON_ERROR_STOP=1 -U trial_observer -d hsmm_pilot -v pilot_gt="$PILOT_GT" -f /tmp/procurement/reconcile.sql
psql_clone -f /tmp/procurement/enable_pilot.sql
# Only trial roles can connect from the app, via a private socket. No TCP, host env or OSS mounts.
run_db sh -ec 'printf "%s\n" "local hsmm_pilot trial_legacy,trial_pilot,trial_observer,trial_catalog trust" "local all rehearsal_owner peer map=localowner" "local all all reject" > "$PGDATA/pg_hba.conf"
printf "%s\n" "localowner postgres rehearsal_owner" "localowner root rehearsal_owner" > "$PGDATA/pg_ident.conf"'
psql_clone -c 'SELECT pg_reload_conf()'
sleep 0.3
[[ "$(psql_clone -c "SELECT count(*)=3 AND bool_and(error IS NULL) FROM pg_hba_file_rules")" == t ]]
if docker exec --user 10001:10001 "$db" psql -X -U rehearsal_owner -d hsmm_pilot -c 'SELECT 1' >/dev/null 2>&1; then
    echo 'Owner connection has not been fenced' >&2
    exit 1
fi
mounts=()
while IFS= read -r target; do
    mounts+=(-v "$base/overlay/$target:/app/$target:ro")
done < <(sed -n 's|^+++ b/||p' "$mm/pilot/legacy.patch" "$mm/compatibility/media-only.patch")
docker run --rm --network none --read-only --user 10001:10001 --cap-drop ALL --security-opt=no-new-privileges \
    --memory 512m --cpus 1 --pids-limit 64 --tmpfs /tmp:size=64m --tmpfs /app/.runtime:mode=1777,size=8m \
    --pull never -v "$socket:/run/hsmm:ro" -v "$base/database:/app/database:ro" -v "$base/env:/app/env:ro" \
    "${mounts[@]}" --entrypoint /app/.venv/bin/python "$APP_IMAGE" -B -m database.multimodal.pilot.exercise "$REPLAY_GT" "$AUDIO_MS"
psql_clone -f /tmp/procurement/verify_captures.sql
psql_clone -c "SELECT state,count(*),sum(quoted_points),sum(charged_points) FROM hs_mm.reservations GROUP BY state ORDER BY 1"
