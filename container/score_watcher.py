#!/usr/bin/env python3
"""score_watcher.py — tails /root/puzzle/scores.jsonl and pushes events
to the shared Modal Dict "openclaw-scores" under the team's key.

Runs inside the Modal function container, started by boot.sh. Because
the container is already inside a Modal function, the Modal SDK is
authenticated without any extra setup.

Scoring rules:
  * Only the FIRST "unlock" event per phase counts (first-unlock time).
  * "wrong", "bad_phase", and "out_of_order" events increment the wrong
    counter (used as a tiebreaker).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--team", required=True)
    ap.add_argument("--scores", default="/root/puzzle/scores.jsonl")
    ap.add_argument("--dict-name", default="openclaw-scores")
    ap.add_argument("--poll", type=float, default=1.0)
    args = ap.parse_args()

    try:
        import modal  # type: ignore
    except ImportError:
        print("[score_watcher] modal SDK not available; exiting", file=sys.stderr)
        return 1

    d = modal.Dict.from_name(args.dict_name, create_if_missing=True)

    # Ensure the key exists with a baseline so the driver's scoreboard
    # renders the team row even before any event.
    try:
        current = d.get(args.team)
        if current is None:
            d[args.team] = _blank_state()
    except Exception as exc:  # noqa: BLE001
        print(f"[score_watcher] initial dict write failed: {exc}", file=sys.stderr)

    # Wait for scores.jsonl to exist, then tail it.
    while not os.path.exists(args.scores):
        time.sleep(args.poll)

    with open(args.scores, "r", encoding="utf-8") as fh:
        fh.seek(0, os.SEEK_END)
        print(f"[score_watcher] tailing {args.scores} for team={args.team}")
        while True:
            line = fh.readline()
            if not line:
                time.sleep(args.poll)
                continue
            line = line.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                print(f"[score_watcher] skipping malformed line: {line!r}")
                continue
            _apply_event(d, args.team, evt)


def _blank_state() -> dict:
    return {
        "phase1": None,
        "phase2": None,
        "phase3": None,
        "wrong": 0,
        "last_event": None,
    }


def _apply_event(d, team: str, evt: dict) -> None:
    """Read-modify-write the team's state in the Modal Dict."""
    import modal  # noqa: F401  — ensure symbol in scope for typing

    try:
        state = d.get(team) or _blank_state()
    except Exception as exc:  # noqa: BLE001
        print(f"[score_watcher] dict read failed: {exc}")
        state = _blank_state()

    event = evt.get("event")
    phase = evt.get("phase")
    ts = evt.get("ts")

    if event == "unlock" and phase in (1, 2, 3):
        key = f"phase{phase}"
        if state.get(key) is None:
            state[key] = ts
            print(f"[score_watcher] team={team} unlocked {key} at {ts}")
    elif event in ("wrong", "bad_phase", "out_of_order"):
        state["wrong"] = int(state.get("wrong", 0)) + 1

    state["last_event"] = {"event": event, "phase": phase, "ts": ts}

    try:
        d[team] = state
    except Exception as exc:  # noqa: BLE001
        print(f"[score_watcher] dict write failed: {exc}")


if __name__ == "__main__":
    sys.exit(main() or 0)
