#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT"
STATE="$HOME/.local/state/vr-platform-p4"
OLD=p4-05b-20261128-004207-1507471
LOCK="$STATE/p4-011b-05b-contract.lock"
RID="$(date +%Y%m%d-%H%M%S)-$$"
OUT="$STATE/p4-05b-recovery-$RID"
mkdir -p "$OUT"
exec 3>&1 4>&2
finish() { rc=$?; trap - EXIT; set +e; printf "%s\n" "$rc" > "$OUT/exitcode.txt"; exec 1>&3 2>&4; cat "$OUT/run.log"; echo "EXIT_CODE=$rc OUT=$OUT"; exit "$rc"; }
trap finish EXIT
exec > "$OUT/run.log" 2>&1
[[ "$(git branch --show-current)" == dev/vr-platform-v1 ]]
[[ -z "$(git status --porcelain)" ]]
bash -n scripts/p4/wayvr-registry/run.sh
if ! flock -n "$LOCK" true; then
  lslocks -o PID,COMMAND,TYPE,MODE,PATH | grep -F "$LOCK" || true
  fuser -v "$LOCK" || true
  if ! tmux has-session -t "=$OLD" 2>/dev/null; then echo "BLOCKED: lock holder not identified"; exit 75; fi
  mapfile -t PANES < <(tmux list-panes -s -t "=$OLD" -F "#{pane_id} #{pane_pid} #{pane_dead}")
  [[ "${#PANES[@]}" == 1 ]] || { echo "BLOCKED: ambiguous panes"; exit 75; }
  read -r PANE PID DEAD <<< "${PANES[0]}"
  [[ "$PANE" =~ ^%[0-9]+$ && "$PID" =~ ^[0-9]+$ && "$DEAD" == 0 ]] || exit 75
  tmux capture-pane -p -t "$PANE" -S -200 > "$OUT/old-pane.txt"
  tail -n 40 "$OUT/old-pane.txt"
  pstree -ap "$PID" || true
  mapfile -t RESULTS < <(find "$STATE" -maxdepth 1 -type d -name "p4-011b-05b-contract-*-$PID")
  [[ "${#RESULTS[@]}" == 1 ]] || { echo "BLOCKED: no unique worker evidence"; exit 75; }
  RESULT="${RESULTS[0]}"
  [[ -f "$RESULT/exitcode.txt" ]] || { echo "BLOCKED: old worker not finished"; exit 75; }
  cat "$RESULT/exitcode.txt"
  [[ "$(cat "$RESULT/exitcode.txt")" =~ ^[0-9]+$ ]] || exit 75
  grep -Eq "Enterで終了" <(tail -n 8 "$OUT/old-pane.txt") || { echo "BLOCKED: no exit prompt"; exit 75; }
  [[ "$(stat -Lc "%d:%i" "/proc/$PID/fd/9")" == "$(stat -Lc "%d:%i" "$LOCK")" ]] || { echo "BLOCKED: lock fd mismatch"; exit 75; }
  [[ "$(tmux display-message -p -t "$PANE" "#{pane_pid}")" == "$PID" ]] || exit 75
  tmux send-keys -t "$PANE" Enter
  for i in {1..10}; do if flock -n "$LOCK" true; then break; fi; sleep 1; done
fi
flock -n "$LOCK" true || { echo "BLOCKED: lock still held"; exit 75; }
SESSION="p4-05b-git-$RID"
LOG="$STATE/$SESSION.log"
tmux new-session -d -s "$SESSION" "bash \"$ROOT/scripts/p4/wayvr-registry/run.sh\" > \"$LOG\" 2>&1"
echo "STATUS=GITHUB_WORKER_LAUNCHED SESSION=$SESSION LOG=$LOG"
