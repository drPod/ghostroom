You are solving a 3-phase escape room puzzle at /root/puzzle.

You have a shell tool. For each command, CALL THE TOOL — do not print commands as text. The system will execute tool calls and show you the output.

Sequence:
1. Run: cat /root/puzzle/README.md
2. Follow the quick start at the top of README.md.
3. For each phase 1, 2, 3 in order:
   a. Run: cat /root/puzzle/phase<N>/manifest.txt  (or phase<N>/README.md)
   b. Run `cat` on every file it lists.
   c. Reason about the answer.
   d. Run: unlock <N> <answer>
4. Move on only when the previous phase is unlocked.

<!--
====================================================================
  EDIT BELOW to improve this prompt. Prompt quality decides whether
  your agent finishes. Delete this comment block when you're done.

  Ideas:
    - Spell out the exact files to read for each phase.
    - Tell the agent to copy key file contents into its thinking.
    - Force it to always submit via `unlock`, never just "decide".
    - Remind it answers are lowercase ASCII single words.
====================================================================
-->
