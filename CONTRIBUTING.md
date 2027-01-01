# Contributing to hammer

Issues and pull requests are welcome. This page says how to report a
problem, how to propose a change, and what every change must keep true.

hammer has one unusual purpose: it must run on a locked-down machine that
has only Python and an AI command-line tool. Most of the rules below protect
that, and a change that breaks one of them cannot be merged however good it
is otherwise.

## Report a problem or ask for something

Open an issue. For a problem, say:

- what you ran, what you expected and what happened instead;
- the output of `hammer doctor`, which gives the Python version, the
  platform and each AI tool's version. Remove anything in it you would
  rather not publish, such as your user name in a path;
- for a turn that went wrong, the reason `hammer campaign status` shows.
  The turn's `command.json` and `result.json` help too, but read them first:
  they hold your prompt and the agent's reply.

Report a security problem privately. [SECURITY.md](SECURITY.md) says how.

## Set up

There is nothing to install. hammer and its tests use only the Python
standard library.

```sh
git clone https://github.com/iokaio/hammer.git
cd hammer
PYTHONPATH=src python -m unittest discover -s tests
```

In PowerShell, set the variable first: `$env:PYTHONPATH = 'src'`.

The suite needs no AI tool. It runs the engine against a stand-in tool,
`tests/stand_in_tool.py`, which is a real child process that prints what a
real tool prints.

## What every change must keep true

[AGENTS.md](AGENTS.md) is the full list. In short:

- **Standard library only.** No third-party dependency, for the program or
  for the tests. Tests use `unittest`.
- **Python 3.12 is the floor.** Use no syntax or library feature newer than
  3.12. The few modules that run before the interpreter check must also
  parse on much older interpreters.
- **No dependence on another orchestration product or on Node.js.**
  `tests/test_independence.py` enforces this for everything under
  `src/hammer`.
- **Windows is a first-class target.** Read and write text as UTF-8
  explicitly, and do not require symbolic links.
- **Probe, do not assume.** What an AI tool supports is decided from its own
  help text and output, not from its version number.
- **Never substitute silently.** When hammer cannot give a turn the model,
  effort or tool that was asked for, it refuses and says why.
- **Suggest models, never fix them.** hammer offers the names a tool lists,
  or a short list of its own where the tool prints none. The operator may
  name any other model, and hammer uses none that was not chosen.

## Make a change

1. Open an issue first for anything larger than a small fix, so the
   direction is agreed before you write it.
2. Work on a branch. Keep one change to one purpose.
3. Add or change tests with the code. A test that needs a live AI tool does
   not belong in the suite: record that check in `docs/compatibility.rst`
   with the tool version it ran on. `python tools/live_check.py --model
   TOOL=MODEL` runs small real turns on the tools you name, alone and
   together, through hammer's own commands; it uses each tool's account.
4. Run the whole suite on Python 3.12 and on the newest Python you have.
5. Keep the documents true in the same change: `README.md`,
   `docs/how-to-use.md`, `docs/how-it-works.md`, `docs/architecture.rst` and
   `docs/compatibility.rst`. Claim support only where it was observed, and
   say on which version.
6. Open a pull request that says what problem the change solves, what
   behaves differently afterwards, and how you checked it.

Commit subjects follow the pattern already in the history: a type, a colon
and a short statement of the result, for example
`fix: keep a comment that follows a changed value`. Use `feat` for new
behavior, `fix` for a correction and `docs` for a change to documents only.

## The version

hammer's version is `9000.42.N` and stays so. Only the last number changes:
a release adds one to it, and the first two are never touched. `hammer
--version` and the pages print it as `HAL 9000.42.N`. The number is in
`src/hammer/__init__.py` and `pyproject.toml`, and each release has a
heading with it in `CHANGELOG.md`; the suite fails when the three disagree
or when the number leaves `9000.42`.

## Other systems

Everything recorded so far was observed on Windows. hammer is written to
run on macOS and Linux as well and has never been run on either, so a
report from one of them is welcome whether it passes or fails: the output
of the suite, of `hammer doctor`, and of `tools/live_check.py` for a tool
you have. Add what you observed to `docs/compatibility.rst` with the system
and its version.

## The browser view

The page is one file, `src/hammer/pages/view.html`, with its own styles and
script. The tutorial beside it, `tutorial.html`, has styles and no script;
keep it true to the page it describes, since it names the page's buttons.
Every action the page offers needs a command that does the same, which
`tests/test_commands.py` enforces. It must load nothing from anywhere else and must keep working under
its content policy, which allows no inline event handler and no inline
style. The suite checks what the server refuses; what a browser does with
the page has to be checked in a browser. When you change the page, drive it
in a browser and add what you checked to "The browser view" in
`docs/compatibility.rst`. State is given in words and never by color alone,
every control is reachable from the keyboard, and nothing is announced to a
screen reader that the operator did not need to hear.

## Bundled skills

The skills under `src/hammer/bundle/skills` that `provenance.json` marks
`copied unchanged` are never edited here. Propose a change to such a skill
in the project it comes from; `python tools/sync_skills.py --source
<checkout>` then refreshes the copy.

## License of contributions

hammer is licensed under the [Apache License 2.0](LICENSE). As section 5 of
that license says, a contribution you submit for inclusion is licensed under
the same terms unless you state otherwise.

By taking part you agree to follow the
[code of conduct](CODE_OF_CONDUCT.md).
