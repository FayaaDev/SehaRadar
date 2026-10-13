#!/bin/sh
# Retained local smoke only. Never starts either worker or deletes volumes.
set -eu
case "${SMOKE_VOLUME_PREFIX:-}" in
    newsroom-smoke-*) ;;
    *) printf '%s\n' 'Set a unique SMOKE_VOLUME_PREFIX matching the retained smoke stack' >&2; exit 1 ;;
esac
case "${1:-verify}" in
    run|eligibility|verify|privacy) mode="${1:-verify}" ;;
    *) printf '%s\n' 'Usage: run_ghost_only_smoke.sh run|eligibility|verify [--restart]|privacy' >&2; exit 1 ;;
esac
compose() {
    docker compose -p newsroom-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml "$@"
}
# Refuse another smoke owner's mounts, and verify the normal worker stays held.
test "$(docker inspect newsroom-smoke-database-1 --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}')" = "${SMOKE_VOLUME_PREFIX}_database"
test "$(docker inspect newsroom-smoke-ghost-db-1 --format '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Name}}{{end}}{{end}}')" = "${SMOKE_VOLUME_PREFIX}_ghost_mysql"
test "$(docker inspect newsroom-smoke-ghost-1 --format '{{range .Mounts}}{{if eq .Destination "/var/lib/ghost/content"}}{{.Name}}{{end}}{{end}}')" = "${SMOKE_VOLUME_PREFIX}_ghost_content"
test "$(docker inspect newsroom-worker-1 --format '{{.State.Running}}')" = false
compose stop worker
trap 'compose stop worker' EXIT
if test "${2:-}" = --restart; then
    test "$mode" = verify
    compose restart database ghost-db ghost backend
    compose up -d --wait database ghost-db ghost backend ui
fi
if test "$mode" = privacy; then
    # Keep the public Content key in process memory; never print credentials.
    GHOST_CONTENT_API_KEY="$(docker exec newsroom-smoke-ghost-db-1 sh -c \
        'mysql -N -B -ughost -p"$MYSQL_PASSWORD" ghost -e "SELECT secret FROM api_keys WHERE type=\"content\" AND integration_id=(SELECT id FROM integrations WHERE name=\"EpiNews smoke\" LIMIT 1) LIMIT 1"' 2>/dev/null)"
    test -n "$GHOST_CONTENT_API_KEY"
    export GHOST_CONTENT_API_KEY
    compose run --rm --no-deps -e GHOST_CONTENT_API_KEY -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/ghost_only_smoke.py privacy
else
    compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/ghost_only_smoke.py "$mode"
fi
test "$(docker inspect newsroom-worker-1 --format '{{.State.Running}}')" = false
