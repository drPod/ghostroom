#!/usr/bin/env bash
# _agent_inner.sh — runs inside the xfce4-terminal that pops up when
# the team clicks "RUN AGENT". Invokes agent_runner.py (our custom
# Ollama-native agent loop) against the team's SKILL.md.
#
# We use agent_runner.py instead of `openclaw agent` because the
# gateway's tool-call wiring with Ollama produces malformed/text-only
# tool calls for qwen2.5:7b, while direct /api/chat with a tools list
# produces clean function calls that we can execute reliably.

set +e
cd /root/puzzle || exit 1
mkdir -p /var/log/openclaw

SKILL=/root/puzzle/SKILL.md
LOG=/var/log/openclaw/agent.log
MODEL="${OPENCLAW_MODEL:-qwen2.5:7b}"

if [ ! -s "$SKILL" ]; then
  cat <<HEADER
=== SKILL.md is empty ===
Edit /root/puzzle/SKILL.md in mousepad, save it, then click RUN AGENT again.
HEADER
  echo ""
  echo "Press Enter to close..."
  read -r _ || true
  exit 1
fi

clear
cat <<HEADER
========================================================
          OpenClaw Escape Room — Agent Session
========================================================
Team:       ${OPENCLAW_TEAM:-unknown}
Model:      $MODEL
Workspace:  /root/puzzle
Skill file: $SKILL
Log:        $LOG
========================================================

--- your SKILL.md ---
HEADER
cat "$SKILL"
echo "--- end SKILL.md ---"
echo ""
echo "Starting agent in 2 seconds... (Ctrl+C to cancel)"
sleep 2
echo ""
echo "========================================================"
echo "                  Agent output"
echo "========================================================"
echo ""

# Verify Ollama is reachable before spending time on the agent.
if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "!!! Ollama is not responding on :11434 !!!"
  echo "Boot may still be warming up. Wait 30s and try again."
  echo ""
  echo "Press Enter to close..."
  read -r _ || true
  exit 1
fi

python3 /container/agent_runner.py \
  --skill "$SKILL" \
  --model "$MODEL" \
  --max-turns 60 2>&1 | tee -a "$LOG"
RC="${PIPESTATUS[0]}"

echo ""
echo "========================================================"
echo "  Agent session ended (rc=$RC)"
echo ""
echo "  Phases unlocked so far:"
if ls /root/puzzle/state/phase*.unlocked >/dev/null 2>&1; then
  ls -1 /root/puzzle/state/phase*.unlocked 2>/dev/null | sed 's|.*/||; s/^/    /'
else
  echo "    (none)"
fi
echo ""
echo "  Edit SKILL.md in mousepad and click RUN AGENT again to try"
echo "  a new prompt. Phase unlocks persist across attempts."
echo "========================================================"
echo ""
echo "Press Enter to close this window..."
read -r _ || true
