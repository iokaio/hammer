# Contributing to hammer

Issues and pull requests are welcome. This page says how to report a
problem, how to propose a change, and what every change must keep true.

Read [the repository rules](AGENTS.md) before making a change. hammer
must run on a locked-down machine with Python and one AI command-line tool.

## Report a problem or ask for something

Include the following in a bug report.

- what you ran, what you expected and what happened instead
- the relevant lines from `hammer doctor` showing Python, the platform
  and the tool's version, if available
- for a failed turn, the reason from `hammer campaign status NAME`.

If you need more detail, see the [campaign files](docs/how-it-works.md#where-a-campaign-lives).
The turn's `input/` holds the original text. The tool gets a command
pointing to `brief.md`. Look in `command.json` for that command and in
`result.json` for the reply. A refused turn may have no command.
Share only the lines needed to reproduce the problem. Remove private paths,
project data and credentials, including the browser address.

Report a security problem privately. [SECURITY.md](SECURITY.md) says how.

## Set up

Use Python 3.12 or later. hammer and its tests use only the standard
library.

```sh
git clone https://github.com/iokaio/hammer.git
cd hammer
PYTHONPATH=src python -m unittest discover -s tests
```

In PowerShell, set the variable first: `$env:PYTHONPATH = 'src'`.

The suite needs no AI tool. It runs the engine against a stand-in tool,
`tests/stand_in_tool.py`, which is a real child process that prints what a
real tool prints.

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
5. Check the [documents and help](AGENTS.md#documents) in the same
   change. Include [the MCP guide](docs/mcp.md) when agent tools change.
6. Open a pull request that says what problem the change solves, what
   behaves differently afterwards, and how you checked it.

Commit subjects follow the pattern already in the history: a type, a colon
and a short statement of the result, for example
`fix: keep a comment that follows a changed value`. Use `feat` for new
behavior, `fix` for a correction and `docs` for a change to documents only.

## The version

hammer's version is `9000.42.N` and stays so. Only the last number changes:
a release adds one to it. `hammer
--version` and the pages print it as `HAL 9000.42.N`. The number is in
`src/hammer/__init__.py` and `pyproject.toml`, and each release has a
heading with it in `CHANGELOG.md`; the suite fails when the three disagree
or when the number leaves `9000.42`.

## Other systems

The recorded runs are on Windows. Reports from macOS and Linux are
welcome even if a check fails. Include the system version, the suite
result and relevant output from `hammer doctor`. If you ran a live
check, record the result and tool version in `docs/compatibility.rst`.

## The browser view

The page is one file, `src/hammer/pages/view.html`, with its own styles and
script. The tutorial beside it, `tutorial.html`, has styles and no script;
keep it true to the page it describes, since it names the page's buttons.
Cover each campaign action with a command and a test in
`tests/test_commands.py`. Load only local resources. Keep the page working
under its content policy, which forbids event handler and style attributes.
The suite checks what the server refuses. When you change the page, drive it
in a browser and add what you checked to "The browser view" in
`docs/compatibility.rst`. Describe state in words as well as color.
Make every control reachable from the keyboard and announce only relevant
changes to screen readers.

## Bundled skills

Follow the [bundle rules](AGENTS.md#bundled-skills). Propose changes
to a skill marked `copied unchanged` in its source project.

## License of contributions

hammer is licensed under the [Apache License 2.0](LICENSE). As section 5 of
that license says, a contribution you submit for inclusion is licensed under
the same terms unless you state otherwise.

By taking part you agree to follow the
[code of conduct](CODE_OF_CONDUCT.md).
