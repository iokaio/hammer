Compatibility
=============

hammer decides what an AI tool supports by probing the installed executable,
so the authoritative answer for any machine is the output of ``hammer doctor``
on that machine. This page records what has actually been observed, and where.
Anything not listed as verified is unverified.

Python
------

hammer needs Python 3.12 or later and nothing beyond the standard library.

===========  ==================================================================
Version      Status
===========  ==================================================================
3.12.10      Verified: the whole test suite passes on Windows 11.
3.13.12      Verified: the whole test suite passes on Windows 11.
3.14.5       Unverified: not installed where hammer has been developed. Run
             the suite there before relying on it.
below 3.12   Refused with one sentence naming the required version.
===========  ==================================================================

AI tools
--------

``hammer providers --probe`` runs each installed tool for its version and help
text and reports the capabilities that text documents. A tool is ready for
headless turns when it documents every capability a turn requires, whatever
its version. The baseline is the oldest version with recorded evidence.

============  ==========  ======================================================
Tool          Baseline    Observed
============  ==========  ======================================================
Copilot       1.0.125     Verified on 1.0.125, Windows 11: a new headless turn
                          with a chosen session identity, a resumed turn that
                          keeps the session and its context, and reading the
                          session, reply, model and exit status from the JSON
                          output. The option list of 1.0.129 is identical;
                          turns on 1.0.129 are unverified.
Claude Code   none        Detected and probed on 2.1.358. Launching turns is
                          not implemented.
Codex         none        Detected and probed on 0.180.0. Launching turns is
                          not implemented.
Antigravity   none        Detected and probed on 1.6.5 as ``agy``. Launching
                          turns is not implemented.
Grok          none        Detected and probed on 1.0.122. Launching turns is
                          not implemented.
============  ==========  ======================================================

Copilot notes
~~~~~~~~~~~~~

- Copilot can run a newer downloaded build than the installed one. hammer sets
  ``COPILOT_AUTO_UPDATE=false`` for every Copilot invocation, probes included,
  so the version it reports is the version that runs turns. On the development
  machine this is how 1.0.125 was exercised beside a downloaded 1.0.129.
- Session logs written by 1.0.114 through 1.0.129 on the development machine
  all declare the same format (``version`` 1 from ``copilot-agent``).
- Copilot echoes a requested model when a session starts even if that model is
  unavailable. hammer takes the model from an assistant message instead.
- A non-interactive Copilot turn cannot ask for permission; it denies any tool
  request that no allow rule covers. Which permissions hammer grants agent
  turns is an open operator decision in the plan.
- No command that lists available models without an interactive session was
  found in 1.0.125 or 1.0.129. Models come from operator configuration.
- Copilot cuts skills from its prompt once a ``SKILL.md`` exceeds 15,000
  characters, so hammer refuses to bundle a longer one.

Skill directories
-----------------

``hammer skills install --provider <tool>`` copies into the directory that
tool loads skills from. ``--dest`` names any directory directly.

- **Copilot:** personal ``$COPILOT_HOME/skills`` or ``~/.copilot/skills``;
  project ``.github/skills``. Copilot's help text documents these, and it also
  reads ``~/.agents/skills``, ``.agents/skills`` and ``.claude/skills``.
  Verified on 1.0.125: ``copilot skill list`` reports the skills hammer
  installed into a project's ``.github/skills`` as enabled project skills.
- **Claude Code:** personal ``$CLAUDE_CONFIG_DIR/skills`` or
  ``~/.claude/skills``; project ``.claude/skills``.
- **Codex:** personal ``~/.agents/skills``; project ``.agents/skills``.
- **Antigravity:** personal ``~/.agents/skills``; project not established.
- **Grok:** not established; use ``--dest``.

The Claude Code, Codex and Antigravity directories come from the peer skills
project's installer and are not yet verified by loading a hammer-installed
skill in each tool.

Platforms
---------

Everything above was observed on Windows 11. Linux and macOS are unverified.
