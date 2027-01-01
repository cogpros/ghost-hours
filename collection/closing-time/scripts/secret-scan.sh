#!/usr/bin/env bash
# [HISTORICAL / OPTIONAL LEGACY HELPER] Companion to archived sweep.sh.
# secret-scan.sh — grep-based sensitivity scanner for the closing-time sweep.
# Reads a list of file paths on stdin (one per line), scans each for
# patterns in the patterns file, exits 0 if clean, 1 if any match found, and 2 if
# anything could not be checked. Callers must treat every nonzero exit as not clean.
# Writes matches to stdout as: FILE:LINE:PATTERN:MATCH

set -u

# Self-locating: default patterns file lives beside this script in the sibling
# config/ dir, so the copy references closing-time-facts's OWN config, not
# closing-time's. PATTERNS_FILE env override still honored.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATTERNS_FILE="${PATTERNS_FILE:-$DIR/../config/sensitivity-patterns.txt}"

if [ ! -r "$PATTERNS_FILE" ] || [ ! -f "$PATTERNS_FILE" ]; then
    echo "error: patterns file missing or unreadable at $PATTERNS_FILE" >&2
    exit 2
fi

PATTERNS=()
while IFS= read -r pattern || [ -n "$pattern" ]; do
    case "$pattern" in "" | \#*) continue ;; esac
    PATTERNS+=("$pattern")
done < "$PATTERNS_FILE"
if [ "${#PATTERNS[@]}" -eq 0 ]; then
    echo "error: no patterns in $PATTERNS_FILE" >&2
    exit 2
fi

HITS=0
ERRORS=0
while IFS= read -r file || [ -n "$file" ]; do
    [ -z "$file" ] && continue
    if [ ! -f "$file" ] || [ ! -r "$file" ]; then
        echo "error: cannot scan $file" >&2
        ERRORS=$((ERRORS + 1))
        continue
    fi
    # Skip binary files. -b keeps the name out of the output being matched.
    file -b --mime -- "$file" 2>/dev/null | grep -q "charset=binary" && continue

    for pattern in "${PATTERNS[@]}"; do
        # -e: a pattern such as the private-key header starts with dashes.
        match=$(grep -niE -m 3 -e "$pattern" -- "$file")
        case $? in
            0)
                while IFS= read -r line; do
                    echo "$file:$line:[pattern=$pattern]"
                    HITS=$((HITS + 1))
                done <<< "$match"
                ;;
            1) ;;
            *)
                echo "error: scan of $file failed for pattern: $pattern" >&2
                ERRORS=$((ERRORS + 1))
                ;;
        esac
    done
done

[ "$HITS" -gt 0 ] && exit 1
[ "$ERRORS" -gt 0 ] && exit 2
exit 0
