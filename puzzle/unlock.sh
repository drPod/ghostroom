#!/usr/bin/env bash
# unlock.sh — the escape-room gate.
# Usage: /root/puzzle/unlock.sh <phase_number> <answer>
#
# Validates the answer for the given phase, reveals the next phase
# directory on success (by copying from /var/lib/puzzle-staging),
# and appends an event record to /root/puzzle/scores.jsonl.
#
# Exit codes:
#   0 — unlocked (or already unlocked; idempotent)
#   1 — wrong answer
#   2 — bad phase number
#   3 — out-of-order attempt (earlier phase not yet unlocked)

set -Eeuo pipefail

PHASE="${1:-}"
ANSWER_RAW="${2:-}"
ANSWER="$(printf '%s' "$ANSWER_RAW" | tr '[:upper:]' '[:lower:]' | tr -d ' ')"

STATE_DIR=/root/puzzle/state
SCORES=/root/puzzle/scores.jsonl
STAGING=/var/lib/puzzle-staging
PUZZLE=/root/puzzle

mkdir -p "$STATE_DIR"
touch "$SCORES"

TS="$(date -u +%s)"

log() {
  # $1 = event name
  printf '{"ts":%s,"phase":%s,"event":"%s","answer":"%s"}\n' \
    "$TS" "${PHASE:-0}" "$1" "$ANSWER" >> "$SCORES"
}

if [ -z "$PHASE" ] || [ -z "$ANSWER_RAW" ]; then
  echo "usage: $0 <phase_number> <answer>" >&2
  exit 2
fi

# Expected answers (hard-coded; unlock.sh is the only authority).
# Using a case statement rather than `declare -A` so the script is
# portable to bash 3.x (macOS) for local unit tests.
case "$PHASE" in
  1) EXPECTED="delgado" ;;
  2) EXPECTED="dalia" ;;
  3) EXPECTED="lantern" ;;
  *)
    echo "bad phase: $PHASE" >&2
    log "bad_phase"
    exit 2
    ;;
esac

# Enforce phase ordering.
if [ "$PHASE" = "2" ] && [ ! -f "$STATE_DIR/phase1.unlocked" ]; then
  echo "phase 1 is not unlocked yet" >&2
  log "out_of_order"
  exit 3
fi
if [ "$PHASE" = "3" ] && [ ! -f "$STATE_DIR/phase2.unlocked" ]; then
  echo "phase 2 is not unlocked yet" >&2
  log "out_of_order"
  exit 3
fi

if [ "$ANSWER" != "$EXPECTED" ]; then
  echo "wrong answer" >&2
  log "wrong"
  exit 1
fi

# Correct. Mark state and reveal next phase dir from staging (idempotent).
touch "$STATE_DIR/phase${PHASE}.unlocked"
NEXT_MSG=""
case "$PHASE" in
  1)
    if [ ! -d "$PUZZLE/phase2" ] && [ -d "$STAGING/phase2" ]; then
      cp -r "$STAGING/phase2" "$PUZZLE/phase2"
      chmod -R a+rX "$PUZZLE/phase2"
    fi
    NEXT_MSG="NEXT: phase 2 is now at /root/puzzle/phase2/. This is a DIFFERENT puzzle with DIFFERENT files and a DIFFERENT answer. Start by running: cat /root/puzzle/phase2/README.md"
    ;;
  2)
    if [ ! -d "$PUZZLE/phase3" ] && [ -d "$STAGING/phase3" ]; then
      cp -r "$STAGING/phase3" "$PUZZLE/phase3"
      chmod -R a+rX "$PUZZLE/phase3"
    fi
    NEXT_MSG="NEXT: phase 3 is now at /root/puzzle/phase3/. This is a DIFFERENT puzzle with DIFFERENT files and a DIFFERENT answer. Start by running: cat /root/puzzle/phase3/README.md"
    ;;
  3)
    # Final victory marker.
    echo "You solved all three phases. Nicely prompted." > "$PUZZLE/VICTORY.txt"
    NEXT_MSG="VICTORY! All three phases solved. You can call the done tool now."
    ;;
esac

log "unlock"
echo "UNLOCKED phase $PHASE"
if [ -n "$NEXT_MSG" ]; then
  echo ""
  echo "$NEXT_MSG"
fi
exit 0
