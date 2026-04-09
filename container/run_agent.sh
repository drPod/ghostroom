#!/usr/bin/env bash
# run_agent.sh — target of the "RUN AGENT" desktop launcher.
# Opens a visible xfce4-terminal that runs _agent_inner.sh.
exec xfce4-terminal \
  --title="OpenClaw Agent" \
  --geometry=130x32 \
  -e "/container/_agent_inner.sh"
