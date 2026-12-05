#!/bin/sh
# Run a command while holding one of N machine-wide full-suite slots.
#
# Usage: full_suite_slot.sh <lock-file> <slots> <command> [args...]
#
# Slot 1 is <lock-file> itself, slot n is <lock-file>.n. The script takes the first free slot
# and runs the command under it; when every slot is busy it checks again every few seconds.
# It exits with the command's status.
set -u

base=$1
slots=$2
shift 2

marker_dir=$(mktemp -d)
trap 'rm -rf "$marker_dir"' EXIT INT TERM
marker="$marker_dir/started"
announced=0

while :; do
    i=1
    while [ "$i" -le "$slots" ]; do
        if [ "$i" -eq 1 ]; then slot_file=$base; else slot_file="$base.$i"; fi
        # lockf exits 75 without running the command when the slot is busy; the marker tells
        # that apart from a command that itself exits 75.
        lockf -k -s -t 0 "$slot_file" sh -c 'touch "$0"; exec "$@"' "$marker" "$@"
        status=$?
        if [ -e "$marker" ]; then
            exit "$status"
        fi
        if [ "$status" -ne 75 ]; then
            echo "could not open the full-suite slot $slot_file (lockf exit $status)" >&2
            exit "$status"
        fi
        i=$((i + 1))
    done
    if [ "$announced" -eq 0 ]; then
        echo "all $slots full-suite slots are busy, waiting ($base)" >&2
        announced=1
    fi
    sleep 10
done
