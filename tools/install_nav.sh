#!/usr/bin/env bash
# Writes the "You are here" breadcrumb and the Back / Next links of the step-by-step install pages
# (docs/install/), from the list in docs/install/nav.txt. Run it after adding, removing or reordering a step:
#
#   tools/install_nav.sh          (rewrites the blocks between <!-- nav --> and <!-- /nav -->, and between
#                                  <!-- nav-bottom --> and <!-- /nav-bottom -->, in every listed page)
#   tools/install_nav.sh --check  (changes nothing; fails if a page is out of date)
#
# nav.txt: a line "== FOLDER | NAME | NEXT AFTER THE LAST STEP" starts a path, then one step page per line, in
# order. Every link is relative to the page, and all pages of a path sit in docs/install/FOLDER/.
set -euo pipefail
DIR=$(cd "$(dirname "$0")/../docs/install" && pwd)
CHECK=${1:-}
stale=0

write_page() {     # page top bottom
    local page=$DIR/$1 out
    [[ -f $page ]] || { echo "missing page: docs/install/$1" >&2; exit 1; }
    out=$(TOP=$2 BOT=$3 awk '
        /^<!-- nav -->$/        { print; print ENVIRON["TOP"]; skip = 1; next }
        /^<!-- \/nav -->$/      { skip = 0 }
        /^<!-- nav-bottom -->$/ { print; print ENVIRON["BOT"]; skip = 1; next }
        /^<!-- \/nav-bottom -->$/ { skip = 0 }
        !skip' "$page")
    if [[ $out != "$(cat "$page")" ]]; then
        if [[ $CHECK == --check ]]; then echo "out of date: docs/install/$1" >&2; stale=1
        else printf '%s\n' "$out" > "$page"; fi
    fi
}

flush() {          # writes the path collected so far
    local n=${#steps[@]} i prev next
    for ((i = 0; i < n; i++)); do
        prev=$([[ $i -eq 0 ]] && echo README.md || basename "${steps[i-1]}")
        next=$([[ $i -eq $((n - 1)) ]] && echo "$after" || basename "${steps[i+1]}")
        write_page "${steps[i]}" \
            "[Start](../start.md) › [$name](README.md) › **Step $((i + 1)) of $n**" \
            "---"$'\n\n'"[← Back]($prev) · [Next →]($next)"
    done
    steps=()
}

steps=() name="" after=""
while IFS= read -r line; do
    [[ -z ${line// } || $line == \#* ]] && continue
    if [[ $line == "== "* ]]; then
        (( ${#steps[@]} )) && flush
        IFS='|' read -r _folder name after <<< "${line#== }"
        name=$(echo "$name" | xargs) after=$(echo "$after" | xargs)
    else
        steps+=("$(echo "$line" | xargs)")
    fi
done < "$DIR/nav.txt"
(( ${#steps[@]} )) && flush
exit $stale
