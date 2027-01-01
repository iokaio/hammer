# Working in this repository

hammer must run on a locked-down machine that has only Python and an AI
command-line tool. Every rule below protects that.

## Constraints

- **Standard library only.** Add no third-party runtime or test dependency.
  Tests use `unittest`.
- **Python 3.12 is the floor; 3.14 is current.** Use no syntax or library
  feature newer than 3.12. `compat.py`, `entry.py`, `__main__.py` and
  `__init__.py` run before the interpreter check, so they must also parse on
  much older interpreters.
- **No dependence on Orca or Node.js.** hammer replaces that runtime. Nothing
  under `src/hammer`, bundled skills included, may name Orca, its command
  line, its orchestration skill or a `.mjs` helper.
  `tests/test_independence.py` enforces this.
- **Windows is a first-class target.** Read and write text as UTF-8
  explicitly. Pass an agent a short single-line prompt that points to a brief
  file, never the brief itself. Do not require symbolic links.
- **Probe, do not assume.** Decide what an AI tool supports from its own help
  text and output through `providers.probe`, not from its version number.
  Never substitute a model, effort or tool silently: refuse and say why.
- **Suggest models, never fix them.** hammer offers model names to choose
  from: a tool's own list where it prints one, read through
  `providers.models`, otherwise a short list in `providers.py` that names
  the version it was read from. Any name the operator gives is accepted, and
  no suggestion is used unless the operator chooses it.
- **The data stays beside the program.** hammer's home defaults to `.hammer`
  next to `hammer.pyz` or the source folder, so that copying or removing
  one folder moves or removes everything. Write nothing to the user profile
  or into a workspace.
- **Every action of the page is a command.** Whatever the browser page can
  do, a documented command can do, so a script or an agent can drive hammer.
- **The version is `9000.42.N` for good.** Only the last number rises.
  `hammer --version` and the pages print `HAL 9000.42.N`.

## Layout

- `src/hammer/` is the program. `src/hammer/bundle/` holds the skills it
  carries and `provenance.json`, which records where each came from.
- `tools/` holds development tools that never run on the target machine.
- `docs/plans/` holds plans; `docs/architecture.rst` and
  `docs/compatibility.rst` describe the design and what is verified.

## Checks

Run the whole suite before proposing a change:

```sh
PYTHONPATH=src python -m unittest discover -s tests
```

In PowerShell: `$env:PYTHONPATH = 'src'; python -m unittest discover -s tests`.
Run it on Python 3.12 and on the newest interpreter available. A test that
needs a live AI tool does not belong in the suite; record such a check in
`docs/compatibility.rst` with the tool version it ran on.
`python tools/live_check.py --model TOOL=MODEL` makes such checks on each
tool named, alone and together.

## Bundled skills

A skill marked `copied unchanged` in `provenance.json` is never edited here.
Refresh it with `python tools/sync_skills.py --source <checkout>`; the suite
compares each file with its recorded digest. A skill written or adapted for
hammer names only hammer commands, and its `SKILL.md` stays under 15,000
characters, moving detail into reference files.

## Documents

Keep `README.md`, `docs/how-to-use.md`, `docs/how-it-works.md`,
`docs/mcp.md`, `docs/architecture.rst` and `docs/compatibility.rst` true to the code in the
same change. Claim support only where it was observed, and say
on which version.
