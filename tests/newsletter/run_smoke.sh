#!/bin/sh
# Run from repository root with fresh epinews-smoke volumes. Never deletes data.
set -eu
test -f tests/newsletter/compose.smoke.yml
case "${SMOKE_VOLUME_PREFIX:-epinews-smoke}" in
    epinews-smoke|epinews-smoke-*) ;;
    *) printf '%s\n' 'SMOKE_VOLUME_PREFIX must start with epinews-smoke' >&2; exit 1 ;;
esac
compose() {
    docker compose -p epinews-smoke -f docker-compose.yml -f tests/newsletter/compose.smoke.yml "$@"
}
check() {
    compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/ghost_smoke.py "$@"
}
compose config --quiet
compose up -d --build --wait
compose exec -T ui sh -c 'test ! -e /usr/share/nginx/html/admin'
# Sync advisory locks are database-wide, including disposable test schemas.
compose stop worker
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend sh -c \
    'unset ASSESSMENT_ENABLED; TEST_DATABASE_URL="$DATABASE_URL" python -m unittest discover -s /checks -p "test_*.py" -v'
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_fetch_guard.py
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_article_render.py
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" changedetection python /checks/check_browser.py --watch
compose exec -T browser python3 - < tests/newsletter/check_browser_kernel.py
compose start worker
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/smoke.py
compose stop worker
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/assessment_smoke.py run
compose start worker
check run
compose stop worker
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend sh -c \
    'GHOST_REAL_TEST_STATE=/home/epinews/ghost-smoke.json python -m unittest test_publication.RealGhostTests -v'
compose start worker
compose stop ghost
check outage
compose up -d --wait ghost
check recover
check automatic-prepare
compose restart worker
check automatic-start
compose stop ghost
check automatic-outage
compose restart worker
compose up -d --wait ghost
check automatic-recover
# Stop writers before recreating all persistent stores and application services.
compose stop worker
check automatic-restart-edit
compose stop worker backend ui ghost changedetection
compose up -d --force-recreate --wait database ghost-db ghost changedetection backend worker ui
check automatic-recover
check verify
compose run --rm --no-deps -v "$PWD/tests/newsletter:/checks:ro" backend python /checks/assessment_smoke.py verify
curl --fail --silent http://localhost:19080/health
