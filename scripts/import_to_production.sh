#!/usr/bin/env bash
# Imports crawled pages into production's pages table.
#
#   scripts/import_to_production.sh --db CRAWL_DB
#   scripts/import_to_production.sh CSV
#
# With --db, runs `ascendingscraping convert --db CRAWL_DB` first. There is
# no default database: crawl and convert pick theirs differently, so the
# operator names the crawl to import. Before importing, it asks, showing
# the page count and the source (the crawl's newest fetch, or the CSV's
# modification time). The CSV and import_pages.sql go by scp to a temporary
# folder on the Docker host, deleted afterwards. AscendingMonk's own backup
# script then dumps the database (to /var/backups/ascendingmonk-postgres,
# kept for 24 hours), and a one-off container on the database's Docker
# network runs psql against it. No backup, no import.
#
# Set these, e.g. in your shell profile:
#   IMPORT_SSH_HOST      the ssh you run when connecting to the vm
#                        (so ssh monk) or what you set in ~/.ssh/config
#
# The credentials come from AscendingMonk's /etc/ascendingmonk/postgres.env
# on the host (POSTGRES_DB, IMPORTER_DB_USER, IMPORTER_DB_PASSWORD), the
# same file its provisioning creates the role from, so the password has one
# source. Only those three values leave the file.
#
# The importer role needs only CONNECT and TEMPORARY on the database, USAGE
# on schema public, and SELECT, INSERT, UPDATE on public.pages.
#
# The database container is found by its Compose labels: the postgres
# service of AscendingMonk's ascendingmonk-deploy project.
#
# The backup and the import hold AscendingMonk's deployment lock, so they
# never overlap a deploy, a rollback or another import. Whoever comes second
# fails at once: deploys and rollbacks don't wait for an import, and an
# import doesn't wait for them.
#
# On the host, the remote part runs as root through passwordless sudo
# (flock, which takes the lock; inside it, docker and reading the env file).

set -euo pipefail

: "${IMPORT_SSH_HOST:?set IMPORT_SSH_HOST to the Docker host}"
env_file=/etc/ascendingmonk/postgres.env

usage="usage: $0 --db CRAWL_DB | $0 CSV"
db='' csv=''
case $# in
    1) [[ $1 != -* ]] || { echo "$usage" >&2; exit 2; }
       csv=$1 ;;
    2) [[ $1 == --db ]] || { echo "$usage" >&2; exit 2; }
       db=$2 ;;
    *) echo "$usage" >&2; exit 2 ;;
esac
# convert runs from the checkout, so a relative path must be made absolute
if [[ -n $db && $db != /* ]]; then
    db=$PWD/$db
fi

scripts=$(cd "$(dirname "$0")" && pwd)
local_dir=$(mktemp -d)
remote_dir=

cleanup() {
    rm -rf "$local_dir"
    if [[ -n $remote_dir ]]; then
        ssh "$IMPORT_SSH_HOST" rm -rf "$remote_dir" || true
    fi
}
trap cleanup EXIT

# Before converting, so an unreachable host fails fast
container=$(ssh "$IMPORT_SSH_HOST" "sudo -n docker ps \
    --filter label=com.docker.compose.project=ascendingmonk-deploy \
    --filter label=com.docker.compose.service=postgres \
    --format '{{.Names}}'")
if [[ -z $container || $container == *$'\n'* ]]; then
    echo "Expected one running database container on $IMPORT_SSH_HOST," \
         "found: ${container:-none}" >&2
    exit 1
fi

if [[ -n $db ]]; then
    csv=$local_dir/pages.csv
    (cd "$scripts/.." && uv run ascendingscraping convert "$csv")
fi

read -rp "Import $csv into $container on $IMPORT_SSH_HOST? [y/N] " answer
[[ $answer == [yY] ]] || { echo "Nothing imported."; exit 1; }

remote_dir=$(ssh "$IMPORT_SSH_HOST" mktemp -d)
scp -q "$csv" "$IMPORT_SSH_HOST:$remote_dir/pages.csv"
scp -q "$scripts/import_pages.sql" "$IMPORT_SSH_HOST:$remote_dir/"

# ssh joins its arguments into one command line, so quote each one. The
# quoted 'REMOTE' keeps the script below unexpanded until it runs on the
# host. bash reads that script from stdin, so nothing in it may read stdin.
printf -v arguments '%q ' "$remote_dir" "$container" "$env_file"
# Root takes the deployment lock: the file is root's, and if this user
# created it (/run is emptied on reboot), fs.protected_regular would stop
# deploy's `exec 9>` from opening it. flock holds it until bash exits.
lock=/run/lock/ascendingmonk-deploy.lock
busy=75
status=0
# shellcheck disable=SC2029  # expanding here is the point
ssh "$IMPORT_SSH_HOST" \
    "sudo -n flock -n -E $busy $lock bash -s -- $arguments" \
    <<'REMOTE' || status=$?
set -euo pipefail
dir=$1 container=$2 env_file=$3
docker=(sudo -n docker)

read -ra networks <<< "$("${docker[@]}" inspect -f \
    '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}' \
    "$container")"
if (( ${#networks[@]} != 1 )); then
    echo "$container is on ${#networks[@]} networks (${networks[*]})" >&2
    exit 1
fi
image=$("${docker[@]}" inspect -f '{{.Config.Image}}' "$container")

# Keep only what the import needs: postgres.env also holds the admin and
# migration passwords. AscendingMonk's loader allows no quotes in it, so
# values are taken as they are.
declare -A env
while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    [[ $line =~ ^(POSTGRES_DB|IMPORTER_DB_USER|IMPORTER_DB_PASSWORD)=(.*)$ ]] ||
        continue
    env[${BASH_REMATCH[1]}]=${BASH_REMATCH[2]}
done < <(cat "$env_file")

for name in POSTGRES_DB IMPORTER_DB_USER IMPORTER_DB_PASSWORD; do
    if [[ -z ${env[$name]:-} ]]; then
        echo "$name is missing or empty in $env_file" >&2
        exit 1
    fi
done

# In the private temporary folder, so it's removed with it
(umask 077; printf 'PGDATABASE=%s\nPGUSER=%s\nPGPASSWORD=%s\n' \
    "${env[POSTGRES_DB]}" "${env[IMPORTER_DB_USER]}" \
    "${env[IMPORTER_DB_PASSWORD]}" > "$dir/pg.env")

# As deploy does before migrating
if ! sudo -n /usr/local/sbin/backup-postgres.sh < /dev/null; then
    echo "Backup failed; nothing imported." >&2
    exit 1
fi

"${docker[@]}" run --rm -i --network "${networks[0]}" \
    --env-file "$dir/pg.env" -e PGHOST="$container" \
    -v "$dir:/import:ro,z" "$image" \
    psql -f /import/import_pages.sql < "$dir/pages.csv"
REMOTE

if (( status == busy )); then
    echo "A deploy, rollback or import holds $lock on $IMPORT_SSH_HOST;" \
         "nothing imported. Try again when it's done." >&2
fi
exit "$status"
