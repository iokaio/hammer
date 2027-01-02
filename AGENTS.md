# Working in this repository

hammer must run on a locked-down machine that has only Python and an AI
command-line tool. Every rule below protects that.

## Constraints

- **Standard library only.** Add no third-party runtime or test dependency.
  Tests use `unittest`.
- **Python 3.12 is the minimum.** Use no syntax or library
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
- **Keep configuration and records in the hammer home.** By default
  use `.hammer` beside `hammer.pyz` or at the root of the source tree.
  An installation in Python's package directory uses `~/.hammer`.
  Respect `HAMMER_HOME` in either case. Write nothing else to the user
  profile or workspace unless the operator explicitly installs skills there.
- **Provide a command for every campaign action on the page.** Keep
  scripts and agents able to drive hammer from the command line.
- **The version is `9000.42.N` for good.** Only the last number rises.
  `hammer --version` and the pages print `HAL 9000.42.N`.

## Layout

- `src/hammer/` is the program. `src/hammer/bundle/` holds the skills it
  carries and `provenance.json`, which records where each came from.
- `tools/` holds development tools that never run on the target machine.
- `docs/architecture.rst` and `docs/compatibility.rst` describe the design
  and what is verified. `docs/archive/` holds documents that are no longer
  current; each says so at its top. `docs/roadmap/` holds plans that are not
  built.
- `website/` is the page at https://hammer.ioka.io, published by
  `.github/workflows/website.yml` when it changes on `main`.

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
tool named, alone and together. It runs real turns using those accounts.

## Releases

`.github/workflows/build.yml` builds `hammer.pyz` and runs the suite on
Windows for every pull request and change to `main`. To release, give the
version's `CHANGELOG.md` heading its date, merge to `main` and push a tag
that is the version alone, such as `9000.42.2`. The workflow then publishes
the file with the text of `tools/release_notes.py`. Never move a released
tag or replace its file: release the next number.

## Bundled skills

A skill marked `copied unchanged` in `provenance.json` is never edited here.
Refresh it with `python tools/sync_skills.py --source <checkout>`; the suite
compares each file with its recorded digest. A skill written or adapted for
hammer names only hammer commands, and its `SKILL.md` stays under 15,000
characters, moving detail into reference files. When you change a
hammer skill, update the SHA-256 digest of each changed file in
`src/hammer/bundle/provenance.json`. Hash the UTF-8 bytes with LF endings.

## Documents

Keep `README.md`, `docs/how-to-use.md`, `docs/how-it-works.md`,
`docs/mcp.md`, `docs/architecture.rst` and `docs/compatibility.rst` true to the
code in the same change. Check the command help, page help and tutorial
when behavior changes. Claim support only where it was observed, and say
on which version.
