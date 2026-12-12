#!/bin/sh
set -eu

cd "$(dirname "$0")/.."

project="kiadasor-test-$(openssl rand -hex 6)"
(umask 077; mkdir -p deploy/secrets)
test_dir=$(mktemp -d "$PWD/deploy/secrets/test.XXXXXXXX")
export API_PORT=0
export APP_IMAGE="kiadasor-test:$project"
export DB_PASSWORD_FILE="$test_dir/db-password.txt"

compose() {
    docker compose --env-file /dev/null -f compose.yaml -p "$project" "$@"
}

cleanup() {
    result=$?
    if [ "$result" -ne 0 ]; then
        compose ps -a || true
        compose logs --no-color --tail=80 || true
    fi
    compose down --volumes --remove-orphans || result=1
    if docker image inspect "$APP_IMAGE" >/dev/null 2>&1; then
        docker image rm "$APP_IMAGE" || result=1
    fi
    rm -f -- "$DB_PASSWORD_FILE" || result=1
    rmdir -- "$test_dir" || result=1
    exit "$result"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# The private directory protects the password while the containers can read the mounted file.
(umask 022; openssl rand -hex 32 > "$DB_PASSWORD_FILE")
compose build api
compose up -d --no-build --wait --wait-timeout 60
api_address=$(compose port api 8000)
KIADASOR_TEST_URL="http://$api_address" python3 -m pytest -v -s tests/e2e
