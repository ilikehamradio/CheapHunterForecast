# Helpers for the install-guide terminal shots: drive a tmux session inside a throwaway VM over SSH, and render
# what the screen shows. Source this file, then set SSH (the ssh command for the VM, as an array), OUT (where the
# pictures go) and TITLE (the window title, e.g. "hunter@forecast-pc: ~").
#
#   tm_start [COLS] [ROWS]      a fresh tmux session in the VM
#   tm_type "text"              type text and press Enter (what the reader types)
#   tm_keys KEY...              press keys without text, e.g. tm_keys Enter
#   tm_wait "regex" [SECONDS]   wait until the screen shows regex (default 600 s)
#   tm_shot NAME                capture the screen and write $OUT/NAME.png (term.cjs), and NAME.ans next to it
#   tm_clear                    clear the screen (Ctrl-L) between steps
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TM_COLS=100 TM_ROWS=30

tm() { "${SSH[@]}" "tmux $(printf "%q " "$@")"; }
tm_start() {
    TM_COLS=${1:-100} TM_ROWS=${2:-30}
    "${SSH[@]}" "tmux kill-server 2>/dev/null; tmux -u -2 new -d -s s -x $TM_COLS -y $TM_ROWS; tmux set -g default-terminal xterm-256color; tmux set -g status off; tmux set -g history-limit 5000"
    sleep 1; tm_clear
}
tm_type() { "${SSH[@]}" "tmux send-keys -t s -l $(printf '%q' "$1") && tmux send-keys -t s Enter"; }
tm_keys() { tm send-keys -t s "$@"; }
tm_clear() { tm send-keys -t s C-l; "${SSH[@]}" "tmux clear-history -t s"; sleep 1; }
tm_screen() { tm capture-pane -p -t s; }
tm_wait() {
    local re=$1 t=${2:-600} i
    for ((i = 0; i < t; i += 3)); do tm_screen | grep -qE -- "$re" && return 0; sleep 3; done
    echo "tm_wait: timed out waiting for /$re/" >&2; tm_screen >&2; return 1
}
tm_shot() {
    mkdir -p "$OUT"
    tm capture-pane -p -e -t s > "$OUT/$1.ans"
    local T=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}
    NODE_PATH=$T/node_modules PLAYWRIGHT_BROWSERS_PATH=$T/browsers node "$HERE/term.cjs" "$OUT/$1.ans" "$OUT/$1.png" "$TITLE" "$TM_COLS"
}
