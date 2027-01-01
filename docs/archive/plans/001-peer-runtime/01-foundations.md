# Plan 001, Increment 1: Foundations

> **Archived: this increment is not current.** It was delivered before
> hammer 9000.42.1 and is kept as the record of what it had to show. Its
> "Still to verify" list was not updated afterwards.
> [Compatibility](../../../compatibility.rst) records what was observed
> since, and [How hammer works](../../../how-it-works.md) describes what was
> built.

**Delivered** in pull request 2, with F18 not met and the two items under
[Still to verify](#still-to-verify) open. Depends on nothing. Enables
[Increment 2: Turn engine](02-turn-engine.md).

## Objective

Establish, with evidence, the three things every later increment stands on:
that hammer can be copied to a machine and run there, that it can tell what an
installed AI tool supports, and that the command it builds runs and resumes a
headless session: on GitHub Copilot CLI 1.0.125 first, and on Claude Code,
Codex, Antigravity and Grok.

## Contract

- **Interpreter.** Python 3.12 or later runs hammer. An older interpreter
  prints `hammer needs Python 3.12 or later; this is Python <version>` and
  exits with status 1, before any module with newer syntax loads.
- **Probing.** For each known tool, hammer finds the executable on `PATH`,
  runs it for its version and help text, and reports each named capability as
  documented or not. A tool is ready when the probe completed and every
  capability a turn requires is documented. The baseline version is reported
  and never gates readiness. Copilot is always run with
  `COPILOT_AUTO_UPDATE=false`, so the probed version is the one that runs.
  Where a subcommand documents its own options, as Codex's resume does, its
  help is probed separately and a turn that uses it is judged by that help.
- **Turn command.** For each of the five tools, a request with a prompt,
  working directory and optional model, effort, session, permission and extra
  directories becomes one command. A new turn names its session identity
  where the tool accepts one; a resumed turn names the session to continue. A
  request for something the installed tool does not document is refused with
  the missing capability. A prompt must be one printable line of at most
  2,000 characters that does not start with a hyphen, and must avoid
  `" % ^ & | < > !` when the executable is a `.cmd` or `.bat` shim. hammer
  builds the command and does not run it; running belongs to Increment 2.
- **Turn output.** From a tool's JSON lines, hammer reads the session
  identity, the session's own last non-empty reply, the model when the output
  names the one that answered, the tool version when reported, whether the
  tool reported the turn finished or failed, and its error messages. Lines
  that are not JSON objects are ignored. Output in which the tool reports
  neither has no exit status.
- **Unverified tools.** A tool for which no successful turn has been observed
  is marked unverified wherever hammer reports it ready.
- **Skills.** The bundle is `src/hammer/bundle/skills/<name>/`. A bundled
  skill must have a `SKILL.md` of at most 15,000 characters whose frontmatter
  uses only `name`, `description`, `license`, `metadata` and `allowed-tools`,
  with a name equal to its directory (lower-case words joined by single
  hyphens, at most 64 characters) and a description of at most 1,024
  characters without angle brackets. `provenance.json` records the source
  commit and each file's SHA-256 for skills copied unchanged, and such a skill
  is installed with its source's license file.
- **Installation.** `skills install` copies skills into a provider's personal
  or project skill directory, or into `--dest`. `.hammer-skills.json` there
  records, per skill, the SHA-256 of every file written. An existing
  directory that hammer did not install, or whose files no longer match the
  record, is a conflict: nothing is written for any skill unless `--force` is
  given. A link is always a conflict and is never followed or removed.
  `verify` reports each recorded skill as intact, changed or missing;
  `uninstall` removes recorded skills under the same conflict rule. A manifest
  hammer cannot read stops every action and is left unchanged.
- **Single file.** `tools/build_pyz.py` writes an archive that runs with
  `python hammer.pyz` and carries the skills.
- **Independence.** No file under `src/hammer` names Orca, its orchestration
  skill or a Node.js helper.

## Acceptance and verification criteria

| ID | Criterion | Check |
| --- | --- | --- |
| F1 | Supported and unsupported interpreters are told apart, and the entry modules parse on old interpreters | `tests/test_entry.py`: `InterpreterTests` |
| F2 | Versions are read from each tool's own wording; readiness follows documented capabilities, not version; failed probes are problems | `tests/test_providers.py`: `VersionTests`, `ProbeTests` |
| F3 | The Copilot 1.0.125 option list documents every capability hammer names | `ProbeTests.test_copilot_at_its_baseline_documents_every_capability`, against the recorded option list |
| F4 | New and resumed Copilot commands are exact; unsupported requests and unsafe prompts are refused | `tests/test_launch.py`: `CopilotCommandTests`, `PromptTests` |
| F5 | Recorded 1.0.125 output yields the session, reply, model, version and exit status | `tests/test_launch.py`: `CopilotOutputTests` |
| F14 | New and resumed commands for Claude Code, Codex, Antigravity and Grok are exact; a resumed Codex turn is judged by the resume subcommand's own options | `tests/test_launch.py`: `OtherProviderCommandTests`; `ProbeTests.test_a_subcommands_options_are_read_from_its_own_help` |
| F15 | Recorded output of each of those tools yields the session, the reply and the reported outcome, and a model only where the output names it | `tests/test_launch.py`: `OtherProviderOutputTests` |
| F16 | A tool never seen to complete a turn is marked unverified where it is reported ready | `DoctorTests.test_a_tool_never_seen_to_work_is_marked_unverified` |
| F6 | Bundled skills satisfy every provider's rules and match their recorded digests | `tests/test_skills.py`: `BundleTests`, `SkillRuleTests` |
| F7 | Installation never overwrites or removes what it does not own, including links | `tests/test_skills.py`: `InstallationTests`, `SkillCommandTests` |
| F8 | The single-file build installs skills from inside the archive | `tests/test_entry.py`: `SingleFileTests` |
| F9 | `doctor` exits 0 only when Python is supported and a tool can be launched | `tests/test_entry.py`: `DoctorTests` |
| F10 | Text the console cannot encode does not end the program | `tests/test_entry.py`: `OutputEncodingTests` |
| F11 | Nothing shipped depends on another runtime | `tests/test_independence.py` |
| F12 | A new turn and a resumed turn run on live Copilot 1.0.125 through `launch`, and the resumed turn recalls the first | Live check on Windows 11, recorded in [compatibility](../../../compatibility.rst); not in the suite |
| F13 | Copilot 1.0.125 lists skills hammer installed into a project as enabled | Live check, recorded in compatibility |
| F17 | A new turn and a resumed turn run on live Claude Code, Codex and Antigravity through `launch`, and the resumed turn recalls the first | Live checks, recorded in compatibility with each version; not in the suite |
| F18 | A new turn and a resumed turn run on live Grok | **Not met.** The service refused the turn because the account's usage balance was exhausted |

## What was learned

- The Copilot executable installed here is 1.0.125 and normally hands over to
  a downloaded 1.0.129. Disabling auto-update runs the installed build, which
  made 1.0.125 testable directly. The two builds document the same options.
- Session logs from 1.0.114 through 1.0.129 share one declared format.
- Copilot warned that skills above 15,000 characters were cut from its prompt.
  Several peer skills are longer, so adapting them includes splitting them.
- Antigravity's executable is `agy`, and it updated itself between two checks.
- Codex resumes through a subcommand that documents fewer options than a new
  turn, and neither Codex nor Antigravity names the model in its output.
- Grok ships a guide to its headless output with the tool.
- Windows accounts without the symbolic-link privilege can still create
  junctions; the installer treats both as links.

## Still to verify

- Run the suite on Python 3.14.5.
- Observe a successful Grok turn, or keep Grok marked unverified.
- Run `doctor` and `skills install --provider copilot` from the single file on
  the target machine, and record the result in compatibility.

## Proposed landing subject

`feat: lay foundations for the peer runtime`
