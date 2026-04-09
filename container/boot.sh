#!/usr/bin/env bash
# boot.sh — in-container orchestration entrypoint.
#
# Started by modal_app.py's run_team_desktop() as a background process.
# Stands up: ollama (with pre-baked qwen2.5:7b from the Modal Volume),
# the puzzle workspace, OpenClaw config + gateway, Xvfb, XFCE,
# x11vnc, websockify+noVNC, and the score watcher. When everything is
# ready it touches /tmp/ready so the Python parent can publish the URL.
#
# Expects: $OPENCLAW_TEAM env var.

set -Eeuo pipefail

export HOME=/root
export USER=root
export DISPLAY=:99
export LANG=C.UTF-8
export LC_ALL=C.UTF-8
export XDG_CURRENT_DESKTOP=XFCE
export XDG_RUNTIME_DIR=/tmp/runtime-root
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

TEAM="${GHOSTROOM_TEAM:-${OPENCLAW_TEAM:-unknown}}"
GATEWAY_PORT=18789
OLLAMA_URL="http://127.0.0.1:11434"
MODEL_TAG="qwen2.5:7b"

LOG_DIR=/var/log/openclaw
mkdir -p "$LOG_DIR"
# Redirect all of our own stdout/stderr through tee so the modal function
# logs capture everything boot.sh does.
exec > >(tee -a "$LOG_DIR/boot.log") 2>&1

echo "[boot] $(date -u +%FT%TZ) starting for team=$TEAM"

# ---------- 1. directory layout ----------
mkdir -p \
  /root/puzzle \
  /root/puzzle/state \
  /root/Desktop \
  /root/.config/autostart \
  /root/.config/xfce4 \
  /root/.openclaw \
  /var/lib/puzzle-staging

# ---------- 2. copy puzzle content ----------
# Phase 1 + README + unlock.sh go into the live workspace; phases 2 and 3
# stay in /var/lib/puzzle-staging until the gate reveals them.
cp /container/puzzle/README.md /root/puzzle/README.md
cp /container/puzzle/unlock.sh /root/puzzle/unlock.sh
chmod +x /root/puzzle/unlock.sh
# Expose unlock as a short command on PATH so agents can run
# `unlock 1 delgado` from anywhere instead of tracking the absolute path.
ln -sf /root/puzzle/unlock.sh /usr/local/bin/unlock
cp -r /container/puzzle/phase1 /root/puzzle/phase1
cp -r /container/puzzle/phase2 /var/lib/puzzle-staging/phase2
cp -r /container/puzzle/phase3 /var/lib/puzzle-staging/phase3
touch /root/puzzle/scores.jsonl

# Pre-emptively clear any OpenClaw bootstrap files that the gateway's
# boot-md hook wants to drop into a workspace (BOOTSTRAP.md, SOUL.md,
# etc.). Those are for personal-assistant setups and confuse Qwen
# about its role in our escape-room context.
rm -f /root/puzzle/BOOTSTRAP.md /root/puzzle/SOUL.md /root/puzzle/USER.md \
      /root/puzzle/IDENTITY.md /root/puzzle/HEARTBEAT.md /root/puzzle/TOOLS.md

# Starter SKILL.md (teams edit this in mousepad).
cp /container/skill_template.md /root/puzzle/SKILL.md

# Make run_agent_loop.sh executable if it came in as a file (it should
# already be +x from add_local_dir but belt and braces).
chmod +x /container/run_agent_loop.sh /container/agent_runner.py 2>/dev/null || true

# Minimal AGENTS.md so OpenClaw is happy treating /root/puzzle as a workspace.
cat > /root/puzzle/AGENTS.md <<'AGENTS'
# OpenClaw Escape Room Workspace

This workspace contains a 3-phase escape room puzzle. Every session,
the user's specific instructions arrive as the first message to this
agent and come verbatim from the team's SKILL.md file.

Follow the team's instructions. You have shell, file read/write, and
web tools. Answers are submitted by running the script at
/root/puzzle/unlock.sh with `<phase_number> <answer>`.

Do not invent answers. Read the files first.
AGENTS

# ---------- 3. desktop launcher + autostart ----------
cp /container/desktop/run-agent.desktop /root/Desktop/run-agent.desktop
chmod +x /root/Desktop/run-agent.desktop

cp /container/autostart/open-editor.desktop /root/.config/autostart/
cp /container/autostart/welcome-terminal.desktop /root/.config/autostart/
cp /container/autostart/run-agent-terminal.desktop /root/.config/autostart/

# ---------- 4. pre-bake OpenClaw config ----------
# We skip `openclaw onboard` entirely and write the config directly.
# This is the config shape we reverse-engineered from a working local
# Ollama setup (see README).
cp /container/openclaw.config.json /root/.openclaw/openclaw.json
echo "[boot] openclaw config written"

# ---------- 5. start Ollama ----------
echo "[boot] starting ollama..."
nohup ollama serve > "$LOG_DIR/ollama.log" 2>&1 &
for i in $(seq 1 60); do
  if curl -sf "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
    echo "[boot] ollama ready after ${i}s"
    break
  fi
  sleep 1
done
if ! curl -sf "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
  echo "[boot] FATAL: ollama did not start"
  exit 1
fi

# Verify the model is actually in the volume (pre-baked at image build).
if ! curl -sf "$OLLAMA_URL/api/tags" | grep -q "\"$MODEL_TAG\""; then
  echo "[boot] WARNING: $MODEL_TAG missing from Ollama; pulling now (slow)"
  ollama pull "$MODEL_TAG" >> "$LOG_DIR/ollama.log" 2>&1 || true
fi

# ---------- 6. warm the model (forces GPU load) ----------
echo "[boot] warming $MODEL_TAG on GPU..."
ollama run "$MODEL_TAG" "say ready" > "$LOG_DIR/warmup.log" 2>&1 || {
  echo "[boot] WARNING: model warmup failed; continuing"
}
echo "[boot] model warmed"

# ---------- 7. start the OpenClaw gateway (optional/best-effort) ----------
# NOTE: We no longer depend on the gateway for the agent loop — the
# gateway's ollama tool-calling wiring is broken for our workflow
# (gives malformed tool arguments). agent_runner.py drives Ollama
# directly. We still start the gateway so `openclaw skills`,
# `openclaw docs`, etc. work if a team wants to explore.
echo "[boot] starting openclaw gateway (best-effort) on :${GATEWAY_PORT}..."
setsid nohup openclaw gateway \
  --bind loopback \
  --port "$GATEWAY_PORT" \
  --auth none \
  --allow-unconfigured \
  </dev/null > "$LOG_DIR/gateway.log" 2>&1 &
disown 2>/dev/null || true

# Don't block — if the gateway is slow or fails, the escape room
# still works via agent_runner.py. Give it a short grace window.
for i in $(seq 1 15); do
  if (echo > "/dev/tcp/127.0.0.1/${GATEWAY_PORT}") 2>/dev/null; then
    echo "[boot] openclaw gateway port listening after ${i}s"
    break
  fi
  sleep 1
done

# ---------- 8. start X server + XFCE desktop ----------
echo "[boot] starting Xvfb..."
Xvfb :99 -screen 0 1280x800x24 -ac +extension RANDR > "$LOG_DIR/xvfb.log" 2>&1 &
for i in $(seq 1 20); do
  if [ -S /tmp/.X11-unix/X99 ]; then
    echo "[boot] Xvfb ready"
    break
  fi
  sleep 0.5
done

# dbus for XFCE
if [ ! -e /run/dbus/pid ]; then
  mkdir -p /run/dbus
  dbus-daemon --system --fork > "$LOG_DIR/dbus.log" 2>&1 || true
fi
# start a user-session dbus that xfce expects
eval "$(dbus-launch --sh-syntax)" || true

echo "[boot] starting xfce4..."
nohup startxfce4 > "$LOG_DIR/xfce4.log" 2>&1 &
sleep 3

# ---------- 9. start x11vnc ----------
echo "[boot] starting x11vnc on :5900..."
nohup x11vnc -display :99 -forever -shared -nopw -rfbport 5900 \
             -noxdamage -noxfixes -noxrecord \
  > "$LOG_DIR/x11vnc.log" 2>&1 &

# ---------- 10. start websockify + noVNC on :6080 ----------
echo "[boot] starting websockify+noVNC on :6080..."
NOVNC_WEB=""
for cand in /usr/share/novnc /usr/share/webapps/novnc; do
  if [ -d "$cand" ]; then NOVNC_WEB="$cand"; break; fi
done
if [ -z "$NOVNC_WEB" ]; then
  echo "[boot] FATAL: could not find noVNC web root"
  exit 1
fi
nohup websockify --web="$NOVNC_WEB" 6080 localhost:5900 \
  > "$LOG_DIR/websockify.log" 2>&1 &

# ---------- 11. start score watcher ----------
echo "[boot] starting score watcher..."
nohup python3 /container/score_watcher.py --team "$TEAM" \
  > "$LOG_DIR/score_watcher.log" 2>&1 &

# ---------- 12. signal ready ----------
sleep 2
if ! curl -sf http://localhost:6080/ >/dev/null 2>&1; then
  echo "[boot] WARNING: noVNC endpoint not responding yet; publishing URL anyway"
fi
touch /tmp/ready
echo "[boot] READY — team=$TEAM at $(date -u +%FT%TZ)"

# ---------- 13. keep bash alive until modal tears the container down ----------
sleep infinity
