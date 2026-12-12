#!/bin/sh
set -eu

if [ "$#" -gt 1 ]; then
    printf 'Usage: %s [local-image]\n' "$0" >&2
    exit 2
fi

cd "$(dirname "$0")/.."
project="kiadasor-test-$(openssl rand -hex 6)"
local_image="kiadasor-test:$project"
export APP_IMAGE="${1:-$local_image}"
(umask 077; mkdir -p deploy/secrets)
test_dir=$(mktemp -d "$PWD/deploy/secrets/test.XXXXXXXX")
export API_PORT=0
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
    if [ "$APP_IMAGE" = "$local_image" ] && docker image inspect "$APP_IMAGE" >/dev/null 2>&1; then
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
if [ "$#" -eq 0 ]; then
    compose build api
fi
image_id=$(docker image inspect --format '{{.Id}}' "$APP_IMAGE")
# Pull PostgreSQL if needed, but start the application from the inspected local image.
compose pull --policy missing db
compose up -d --no-build --pull never --wait --wait-timeout 60
for service in api worker; do
    container_id=$(compose ps -q "$service")
    running_image=$(docker inspect --format '{{.Image}}' "$container_id")
    if [ "$running_image" != "$image_id" ]; then
        printf '%s started with %s instead of %s\n' "$service" "$running_image" "$image_id" >&2
        exit 1
    fi
done
printf 'API and Worker image: %s (%s)\n' "$APP_IMAGE" "$image_id"
api_address=$(compose port api 8000)
KIADASOR_TEST_URL="http://$api_address" python3 -m pytest -v -s tests/e2e
