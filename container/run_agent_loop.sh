#!/usr/bin/env bash
# run_agent_loop.sh — the main "press Enter to run the agent" terminal.
#
# Auto-started by XFCE autostart. Displays a banner, waits for the
# team to edit SKILL.md in mousepad, and runs agent_runner.py when
# they press Enter. Loops forever so teams can iterate on their
# prompt without relaunching anything.

cd /root/puzzle || exit 1

SKILL=/root/puzzle/SKILL.md
LOG=/var/log/openclaw/agent.log
MODEL="${OPENCLAW_MODEL:-qwen2.5:7b}"

while true; do
  clear
  cat <<BANNER
╔══════════════════════════════════════════════════════════════════════╗
║                                                                      ║
║         OpenClaw Escape Room — Team: ${OPENCLAW_TEAM:-unknown}$(printf '%.0s ' $(seq 1 $((32 - ${#OPENCLAW_TEAM}))))║
║                                                                      ║
║   1. Edit /root/puzzle/SKILL.md in the mousepad window.              ║
║   2. Save (Ctrl+S in mousepad).                                      ║
║   3. Come back to this window and press Enter to run the agent.      ║
║   4. Watch it work. Edit SKILL.md and re-run to iterate.             ║
║                                                                      ║
║   Phase unlocks persist across runs.                                 ║
║                                                                      ║
╚══════════════════════════════════════════════════════════════════════╝

  Currently unlocked:
BANNER
  if ls /root/puzzle/state/phase*.unlocked >/dev/null 2>&1; then
    for f in /root/puzzle/state/phase*.unlocked; do
      echo "    ✓ $(basename "$f" .unlocked)"
    done
  else
    echo "    (nothing yet)"
  fi
  echo ""
  echo "  SKILL.md preview:"
  head -20 "$SKILL" 2>/dev/null | sed 's/^/    │ /'
  echo ""
  echo -n "  Press Enter to run the agent (Ctrl+C to cancel)... "
  read -r _ || exit 0

  echo ""
  echo "========================================================"
  echo "                Agent session starting"
  echo "========================================================"
  echo ""

  if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "!!! Ollama is not responding on :11434 !!!"
    echo "Boot may still be warming up. Wait 30s and try again."
    echo ""
    echo -n "Press Enter to retry... "
    read -r _
    continue
  fi

  python3 /container/agent_runner.py \
    --skill "$SKILL" \
    --model "$MODEL" \
    --max-turns 60 2>&1 | tee -a "$LOG"
  RC="${PIPESTATUS[0]}"

  echo ""
  echo "========================================================"
  echo "  Agent exited (rc=$RC)"
  echo ""
  echo "  Phases unlocked:"
  if ls /root/puzzle/state/phase*.unlocked >/dev/null 2>&1; then
    for f in /root/puzzle/state/phase*.unlocked; do
      echo "    ✓ $(basename "$f" .unlocked)"
    done
  else
    echo "    (none)"
  fi
  echo ""
  echo "  Edit SKILL.md and press Enter to try again."
  echo "========================================================"
  echo -n "  Press Enter to continue... "
  read -r _ || exit 0
done
