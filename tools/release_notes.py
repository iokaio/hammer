"""Print the text of a GitHub release: how to start, then the version's changes.

Development tool, run by .github/workflows/build.yml. It refuses a version
that is not the one in the source, or whose changes are not yet dated.

    python tools/release_notes.py 9000.42.2
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/iokaio/hammer"
INTRODUCTION = """\
hammer runs AI command-line tools as a team of agents, turn by turn, on a machine that has only Python and the tools themselves.

**To use it:** download `hammer.pyz` below, put it in a folder of its own (not in your project), and run `python hammer.pyz`. It needs Python 3.12 or later and at least one of Codex, GitHub Copilot CLI, Claude Code, Antigravity or Grok. A page opens in your browser, with a tutorial.

**Before you start:** new campaigns give agents full access by default. They can run commands and change files as you, also outside the project, without asking. Choose **Restricted** when you start a campaign to limit this.

**Tested on** Windows with Python 3.12 and 3.13. It has not been run on macOS, and Linux and Python 3.14 are unverified.

GitHub Actions built this file from the source at this tag, and the whole test suite passed on Windows first.
"""


def notes(version, root=ROOT):
    """Return the release text for a version, or raise ValueError saying why there is none."""
    source = (root / "src" / "hammer" / "__init__.py").read_text(encoding="utf-8")
    if f'\n__version__ = "{version}"\n' not in source:
        raise ValueError(f"{version} is not the version in src/hammer/__init__.py")
    changes = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    section = re.search(rf"^## {re.escape(version)}, ([^\n]+)\n(.*?)(?=^## |\Z)", changes, re.MULTILINE | re.DOTALL)
    if not section:
        raise ValueError(f"CHANGELOG.md has no section for {version}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", section[1]):
        raise ValueError(f"CHANGELOG.md gives {version} no release date: {section[1]}")
    guides = f"""\
- [How to use hammer]({REPOSITORY}/blob/{version}/docs/how-to-use.md)
- [What has been checked, and on which versions]({REPOSITORY}/blob/{version}/docs/compatibility.rst)
- [What hammer protects, and what it does not]({REPOSITORY}/blob/{version}/SECURITY.md)
- [The source of this release]({REPOSITORY}/tree/{version})
"""
    # GitHub shows a line break in a release's text as one, so each wrapped line is joined to the one before.
    changed = re.sub(r"(?<=\S)\n *(?![-#\s])", " ", section[2].strip())
    # A link the changelog makes within the repository leads nowhere from a release page.
    changed = re.sub(r"\]\((?!https?://)", f"]({REPOSITORY}/blob/{version}/", changed)
    return f"{INTRODUCTION}\n{guides}\n## What changed\n\n{changed}\n"


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("usage: python tools/release_notes.py VERSION", file=sys.stderr)
        return 2
    try:
        text = notes(arguments[0])
    except ValueError as exc:
        print(f"release_notes: {exc}", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
