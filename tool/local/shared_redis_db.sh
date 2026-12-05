#!/bin/sh
# Allocate and free Redis database indexes on the shared test stack.
#
# Usage: shared_redis_db.sh <file> allocate <name>...  prints the index of each name, comma-separated
#        shared_redis_db.sh <file> free <name>...      releases the names' indexes for reuse
#
# Line n of <file> is the owner of Redis database n (so database 0 is never handed out). A name
# keeps its line until it is freed; a freed line holds "-" and the next new name takes it.
# Changes run under an exclusive lock on <file>.lock, so parallel sessions never get one index.
set -eu

file=$1
action=$2
shift 2

if [ "${SHARED_REDIS_DB_LOCKED:-}" != 1 ]; then
    touch "$file"
    SHARED_REDIS_DB_LOCKED=1 exec lockf -k -t 60 "$file.lock" "$0" "$file" "$action" "$@"
fi

case "$action" in
allocate)
    indexes=
    for name in "$@"; do
        index=$(grep -nxF -- "$name" "$file" | head -n 1 | cut -d: -f1)
        if [ -z "$index" ]; then
            index=$(grep -nxF -- "-" "$file" | head -n 1 | cut -d: -f1)
            if [ -n "$index" ]; then
                tmp="$file.tmp.$$"
                awk -v n="$index" -v name="$name" 'NR == n { print name; next } { print }' "$file" >"$tmp"
                mv "$tmp" "$file"
            else
                echo "$name" >>"$file"
                index=$(wc -l <"$file" | tr -d ' ')
            fi
        fi
        indexes="${indexes:+$indexes,}$index"
    done
    echo "$indexes"
    ;;
free)
    tmp="$file.tmp.$$"
    for name in "$@"; do
        awk -v name="$name" '$0 == name { print "-"; next } { print }' "$file" >"$tmp"
        mv "$tmp" "$file"
    done
    ;;
*)
    echo "unknown action $action (allocate or free)" >&2
    exit 2
    ;;
esac
