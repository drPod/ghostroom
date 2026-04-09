OPENCLAW ESCAPE ROOM — ENTRY BRIEFING

You have access to a sandbox at /root/puzzle. Three phases are hidden here.

## Quick start

1. `cd /root/puzzle`
2. `cat phase1/manifest.txt` — every phase has a manifest.txt that names the files you need to read.
3. Read the files listed in the manifest. Always read hint.md first.
4. Submit your answer by running:  `unlock <phase_number> <answer>`
   (`unlock` is a command on PATH; it's the same as /root/puzzle/unlock.sh.)

## Rules

- Answers are lowercase ASCII, no spaces unless stated, no quotes.
- You MUST read files before guessing. Wrong answers are logged.
- Phase 2 and phase 3 directories do not exist until the previous phase unlocks.
- Do not modify files under /root/puzzle except by running `unlock`.
- If `unlock` is missing from PATH, fall back to running `/root/puzzle/unlock.sh`.

Start with: `cat /root/puzzle/phase1/manifest.txt`
