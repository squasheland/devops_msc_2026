#!/bin/sh
set -eu

cd "$(dirname "$0")"
(umask 077; mkdir -p secrets)
chmod 700 secrets

for environment in local dev prod; do
    file="secrets/$environment-db-password.txt"
    if [ ! -e "$file" ]; then
        password=$(openssl rand -hex 32)
        # Compose mounts the file with its host permissions. The parent stays private.
        (umask 022; set -C; printf '%s\n' "$password" > "$file")
    fi
done
