#!/usr/bin/env python3
"""agent_runner.py — a small, reliable agent loop built directly on
Ollama's native tool-calling API (/api/chat with `tools`).

Why this exists: OpenClaw's gateway/agent wiring for Ollama producers
tool calls that qwen2.5-coder emits as text in JSON code blocks instead
of real function calls. Rather than debug that, we drive Ollama
directly — qwen2.5-coder:7b emits clean function calls through Ollama's
tool API, and we execute them ourselves.

Tools exposed to the model:
    - exec(command): run a bash command, return stdout/stderr (capped).
    - read(path):    read a text file, return its contents (capped).
    - list(path):    list a directory, return names.
    - done(summary): signal the agent is done.

The loop:
    user_msg = contents of SKILL.md
    turn = 0
    while turn < MAX_TURNS and not done:
        response = ollama.chat(model, messages, tools)
        if tool_calls: execute, append tool results
        else: append assistant message, prompt for next action
        turn += 1
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import textwrap
import time
import urllib.request

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.environ.get("OPENCLAW_MODEL", "qwen2.5:7b")

MAX_TURNS = 40
MAX_OUTPUT_CHARS = 8000
MAX_FILE_CHARS = 20000

SYSTEM_PROMPT = textwrap.dedent(
    """\
    You are an AI agent solving an escape-room puzzle at /root/puzzle.

    You have these tools (use them via function calling, not by printing
    JSON in the response body):

      - exec:  run a bash command. Use it for `cat`, `ls`, `find`, and
               for submitting answers with `unlock <phase> <answer>`.
      - read:  read a file's contents. Use this for plain cats.
      - list:  list a directory's contents.
      - done:  call this once the puzzle is fully solved (or cannot
               proceed) to end the session.

    Rules:
      - Always read files before guessing an answer.
      - Answers are lowercase ASCII single words unless otherwise stated.
      - Submit answers with `exec` calling `unlock <phase> <answer>`.
      - Phase 2 and phase 3 directories do not exist until you unlock the
        previous phase.
      - Do not modify any files under /root/puzzle except by running
        `unlock` via exec.

    The user message is the team's SKILL.md. Follow it exactly.
    """
).strip()


# ---------- tools exposed to the model ----------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "exec",
            "description": (
                "Run a bash command. Use for cat, ls, find, and for "
                "submitting answers with `unlock <phase> <answer>`. "
                "Returns stdout, stderr, and the exit code."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The bash command to run.",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a text file and return its contents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute path to the file.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list",
            "description": "List the contents of a directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute path to the directory.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "done",
            "description": (
                "Call once the puzzle is solved (or you genuinely cannot "
                "proceed). This ends the session."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Short summary of what you solved.",
                    },
                },
                "required": ["summary"],
            },
        },
    },
]


# ---------- tool implementations ----------

def _clip(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[: n - 100] + f"\n[...clipped {len(s) - (n - 100)} chars...]"


def tool_exec(args: dict) -> str:
    cmd = args.get("command") or args.get("cmd") or ""
    if not isinstance(cmd, str) or not cmd:
        return "ERROR: exec requires a 'command' string."
    try:
        res = subprocess.run(
            ["bash", "-lc", cmd],
            capture_output=True,
            text=True,
            timeout=60,
            cwd="/root/puzzle",
        )
    except subprocess.TimeoutExpired:
        return "ERROR: command timed out after 60s"
    out = res.stdout or ""
    err = res.stderr or ""
    combined = f"exit_code: {res.returncode}\n"
    if out:
        combined += f"stdout:\n{_clip(out, MAX_OUTPUT_CHARS)}\n"
    if err:
        combined += f"stderr:\n{_clip(err, 2000)}\n"
    return combined.strip()


def tool_read(args: dict) -> str:
    path = args.get("path") or args.get("file") or ""
    if not path:
        return "ERROR: read requires a 'path' string."
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return _clip(fh.read(), MAX_FILE_CHARS)
    except FileNotFoundError:
        return f"ERROR: file not found: {path}"
    except IsADirectoryError:
        return f"ERROR: '{path}' is a directory. Use the 'list' tool instead."
    except Exception as exc:  # noqa: BLE001
        return f"ERROR: could not read {path}: {exc}"


def tool_list(args: dict) -> str:
    path = args.get("path") or args.get("dir") or ""
    if not path:
        return "ERROR: list requires a 'path' string."
    try:
        names = os.listdir(path)
    except FileNotFoundError:
        return f"ERROR: directory not found: {path}"
    except NotADirectoryError:
        return f"ERROR: '{path}' is not a directory. Use 'read' instead."
    except Exception as exc:  # noqa: BLE001
        return f"ERROR: could not list {path}: {exc}"
    names.sort()
    return "\n".join(names) if names else "(empty)"


def tool_done(args: dict) -> str:
    return args.get("summary") or "done"


TOOL_FNS = {
    "exec": tool_exec,
    "read": tool_read,
    "list": tool_list,
    "done": tool_done,
}


# ---------- Ollama chat driver ----------

def ollama_chat(messages: list[dict], model: str) -> dict:
    body = json.dumps(
        {
            "model": model,
            "messages": messages,
            "tools": TOOLS,
            "stream": False,
            "options": {
                "temperature": 0.2,
                "num_ctx": 16384,
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------- pretty printer for the terminal spectacle ----------

RESET = "\033[0m"
BLUE = "\033[34m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
BOLD = "\033[1m"
DIM = "\033[2m"


def say(tag: str, color: str, msg: str) -> None:
    print(f"{color}{BOLD}[{tag}]{RESET} {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", default="/root/puzzle/SKILL.md")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--max-turns", type=int, default=MAX_TURNS)
    args = ap.parse_args()

    try:
        with open(args.skill, "r", encoding="utf-8") as fh:
            skill = fh.read().strip()
    except FileNotFoundError:
        print(f"SKILL.md not found at {args.skill}", file=sys.stderr)
        return 2

    if not skill:
        print("SKILL.md is empty — edit it in mousepad and click RUN AGENT again.")
        return 2

    say("boot", CYAN, f"model={args.model}")
    say("boot", CYAN, f"skill file={args.skill}")
    say("boot", CYAN, f"max turns={args.max_turns}")
    print()

    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": skill},
    ]

    done = False
    # Soft retry budget that refills whenever the agent actually uses a
    # tool. Qwen2.5:7b tends to alternate between planning text (no
    # tool calls) and real tool calls — we don't want a long planning
    # streak to end the session, but we also want to bail eventually.
    INITIAL_NUDGES = 6
    nudges_remaining = INITIAL_NUDGES
    for turn in range(1, args.max_turns + 1):
        say("turn", BLUE, f"{turn}/{args.max_turns}  calling {args.model}...")
        t0 = time.time()
        try:
            resp = ollama_chat(messages, args.model)
        except Exception as exc:  # noqa: BLE001
            say("error", YELLOW, f"ollama call failed: {exc}")
            return 3
        dt = time.time() - t0

        msg = resp.get("message", {})
        content = msg.get("content") or ""
        tool_calls = msg.get("tool_calls") or []

        say("time", DIM, f"{dt:.1f}s")

        if content:
            for line in content.splitlines():
                print(f"    {line}")

        if not tool_calls:
            # Save the assistant message so nudges have conversation context.
            messages.append({"role": "assistant", "content": content})
            if nudges_remaining > 0:
                nudges_remaining -= 1
                say("nudge", YELLOW, f"no tool calls — nudging agent ({nudges_remaining} left)")
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "You did not call any tool. If you have determined an answer, "
                            "submit it now by calling the `exec` tool with command "
                            "`unlock <phase> <answer>` (e.g. `unlock 1 delgado`). "
                            "If you need more information, call `exec` with another "
                            "shell command. Call `done` only after all three phases "
                            "are actually unlocked. Do not reply in plain text — "
                            "make a tool call."
                        ),
                    }
                )
                continue
            say("info", YELLOW, "nudges exhausted — stopping")
            break

        # Record the assistant message (with tool_calls) in history.
        messages.append(
            {
                "role": "assistant",
                "content": content,
                "tool_calls": tool_calls,
            }
        )

        for call in tool_calls:
            fn = call.get("function", {})
            name = fn.get("name") or "?"
            raw_args = fn.get("arguments") or {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args)
                except Exception:  # noqa: BLE001
                    raw_args = {"_raw": raw_args}

            preview = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in raw_args.items())
            say("tool", GREEN, f"{name}({preview})")

            fn_impl = TOOL_FNS.get(name)
            if fn_impl is None:
                result = f"ERROR: unknown tool '{name}' (available: {', '.join(TOOL_FNS)})"
            else:
                result = fn_impl(raw_args)

            # Print a short preview of the tool result
            preview_out = result[:600].replace("\n", " | ")
            say("out", DIM, f"{preview_out[:600]}")

            messages.append(
                {
                    "role": "tool",
                    "content": result,
                    "tool_call_id": call.get("id", name),
                }
            )

            if name == "done":
                done = True

        # A real tool call happened — refill the nudge budget.
        nudges_remaining = INITIAL_NUDGES

        if done:
            say("info", CYAN, "agent called done() — session over")
            break

    else:
        say("info", YELLOW, f"hit max turns ({args.max_turns}) — stopping")

    # Final status: show the state/ markers and score
    print()
    say("final", BOLD + CYAN, "phase state:")
    try:
        markers = sorted(os.listdir("/root/puzzle/state"))
        for m in markers:
            print(f"    - {m}")
        if not markers:
            print("    (no phases unlocked)")
    except Exception:
        print("    (state dir missing)")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
