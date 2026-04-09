# How to Play — ghostroom

Welcome. You're about to watch an AI ghost operate a Linux computer and try to solve a puzzle. You control the ghost by writing it instructions in plain English. **Your instructions are the whole game.**

This is not a coding competition. You don't need to know Linux. You don't need to know programming. You just need to be good at writing clear instructions for a very literal-minded assistant.

You also can't break anything. Experiment freely.

## The 30-second version

1. Your browser tab is showing a full Linux desktop. Three windows are already open.
2. In the **mousepad** window, edit the file `SKILL.md`. This is your instructions to the AI. Save it with **Ctrl+S**.
3. Click into the **RUN AGENT** terminal window and press **Enter**.
4. Watch the AI try to solve the puzzle. Commands and reasoning will scroll by in real time.
5. It'll probably stall or fail on the first try. Edit your `SKILL.md`, save, press Enter again, try again.
6. There are three puzzles (phases). Unlock as many as you can. Phase unlocks persist across attempts, so if you solve phase 1 once, it stays solved.

## What you're looking at

When your URL loads, you'll see a Linux desktop in your browser with three important windows:

**1. mousepad — your editor.**
This is where you write your instructions to the AI. The file is called `SKILL.md` — it's already open. A boring default prompt is in there to start you off. **Your job is to make it better.** Hit **Ctrl+S** every time you change something.

**2. Welcome — the briefing.**
A terminal window showing the rules and puzzle briefing. You don't need to interact with it — it's reference material for you.

**3. RUN AGENT — the control panel.**
This is where the action happens. When you click into this window and press **Enter**, the AI reads your `SKILL.md` and starts trying to solve the puzzle. Its actions scroll by: the commands it runs, the files it reads, its reasoning, and its answer attempts. When it finishes or gives up, you can press Enter again to re-run with whatever your current `SKILL.md` says.

## How the game works

There are **three hidden puzzles** in a folder called `/root/puzzle`. Each puzzle requires the AI to:

1. **Read files** (using shell commands like `cat`).
2. **Combine information** from multiple files.
3. **Submit an answer** by running `unlock <phase_number> <your_answer>`.

The AI can't see the puzzle in advance. It has to open each file, read it, and figure out what to do. **Phase 2 and phase 3 don't even exist until you unlock the previous phase.**

### The puzzles (not spoilers, just teasers)

- **Phase 1 — "The Captain"** — Cross-reference two files about ships. The answer is someone's name.
- **Phase 2 — "The Marked Shelf"** — Find a book in a library using a note. The answer is the author's name.
- **Phase 3 — "The Shifted Message"** — Decode a short cipher. The answer is a single English word.

### Scoring

1. **Phases unlocked** (more is better).
2. **Total time** from start to each unlock (faster wins).
3. **Fewest wrong answers** (tiebreak).

## The core idea: better instructions = better outcomes

The AI is not very smart on its own. It will:

- Skip steps you didn't spell out.
- Forget to read files and try to guess instead.
- Give up halfway through.
- Mix up answers between phases.
- Make simple arithmetic mistakes.

**Your `SKILL.md` is how you prevent all that.** Think of it like giving directions to someone who will follow them literally and without judgment.

### A bad prompt

```
Solve the puzzle.
```

This will fail. The AI doesn't know where to look, what to read, or how to submit answers.

### A better prompt

```
You are solving a 3-phase escape room puzzle at /root/puzzle.

For each phase (1, 2, and 3) do this in order:

1. Run `ls /root/puzzle/phase<N>` to see what files are in that phase.
2. Run `cat` on every file you find there. Do not skip any.
3. Pay extra attention to any file named hint.md — it tells you
   the exact format of the answer (e.g. lowercase single word,
   first name only, etc).
4. Combine the information you read. Do not guess blindly.
5. Submit with: unlock <phase number> <your answer>
6. Only move to the next phase after the current one unlocks.

Rules for YOU, the AI:
- Never guess an answer without reading the files first.
- Use your shell tool to actually RUN each command. Do not print
  commands as text — execute them.
- Each phase has a different puzzle and a different answer.
  Never reuse a previous phase's answer.
- Answers are lowercase ASCII single words unless a hint says
  otherwise.

Phase 3 is a Caesar cipher. You are bad at alphabet arithmetic
in your head and will make mistakes. Instead, use python3 to
decode it by running something like:
    python3 -c "m='odqwhuq'; n=3; print(''.join(chr((ord(c)-97-n)%26+97) for c in m))"
```

The difference between those two prompts is the difference between 0 phases solved and 3 phases solved. That's the whole game.

## Tips that actually work

- **Be explicit about every step.** The AI is a literal thinker. "Explore the puzzle" is too vague. "List the folder with `ls`, then read each file with `cat`" works much better.
- **Tell it to read files before guessing.** Otherwise it hallucinates answers and submits them, which wastes turns.
- **Force it to use `python3` for anything mathy.** The AI is bad at math, letter arithmetic, and counting. If a puzzle needs computation, tell it explicitly to run `python3 -c "..."` in a shell command.
- **Remind it each phase is different.** It has a strong habit of trying the previous phase's answer for the new phase. Call this out in your prompt.
- **Be clear about the answer format.** "Lowercase single word" or "first name only" — spell it out.
- **Iterate.** Your first prompt will not be good enough. That's fine. Edit, save, re-run. The more you iterate, the better it gets.

## Troubleshooting

**"The terminal shows `Press Enter to run...` and nothing happens when I press Enter."**
Click *once* directly inside the RUN AGENT terminal window first (to give it keyboard focus), *then* press Enter.

**"The AI is just printing commands as text without running them."**
Your prompt needs to be more forceful. Add: *"Use your shell tool to actually RUN each command. Do not print commands as text — execute them with tool calls."*

**"The AI is stuck in a loop trying the same wrong answer."**
It has tunnel vision. Edit your prompt to tell it specifically where it's going wrong, save, and re-run. The session starts fresh each time you press Enter.

**"I edited `SKILL.md` but the AI is using the old version."**
You forgot to save. **Ctrl+S** in mousepad, then click back into the RUN AGENT terminal and press Enter.

**"My page says `Connecting...` and never loads."**
Give it 5 seconds. If it doesn't connect, refresh the tab.

**"The AI solved phase 1 and 2 but can't finish phase 3 no matter what I do."**
Phase 3 is a Caesar cipher (letters shifted by a fixed amount). The AI physically cannot do alphabet arithmetic reliably — it will get the wrong answer almost every time unless you tell it to use a real computation tool. Add this to your prompt: *"Use `python3 -c '<code>'` in a shell command to decode the cipher. Do not try to decode it in your head."* That's the unlock for phase 3.

**"The agent stops before actually submitting with `unlock`."**
It thinks describing the answer counts. Add: *"After you know the answer, you MUST actually run `unlock <phase> <answer>` with your shell tool. Do not just say the answer — submit it."*

## Good luck

You have a few hours. There's no penalty for re-running, so iterate as many times as you want. The winning teams are not the most technical — they're the ones who write the clearest, most explicit instructions.

Have fun.

---

*ghostroom is at [github.com/drPod/ghostroom](https://github.com/drPod/ghostroom)*
