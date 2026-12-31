import re
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "src" / "hammer"

# hammer must run on a machine that has only Python and an AI command-line
# tool. Nothing it ships may call for the Orca application, its command line
# or its orchestration skill, or for the Node.js helpers of the skill package
# some bundled skills were copied from.
FORBIDDEN = {
    "Orca": re.compile(r"\borca\b", re.IGNORECASE),
    "the orchestration skill": re.compile(r"\borchestration\b", re.IGNORECASE),
    "a Node.js helper": re.compile(r"\.mjs\b|\bnode\s+\S*tools/"),
}


class IndependenceTests(unittest.TestCase):
    def test_nothing_that_ships_depends_on_another_runtime(self):
        files = [path for path in PACKAGE.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
        self.assertGreater(len(files), 10, "the package and its bundled skills were not found")
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for name, pattern in FORBIDDEN.items():
                with self.subTest(file=str(path.relative_to(PACKAGE)), dependency=name):
                    match = pattern.search(text)
                    self.assertIsNone(match, f"mentions {name}: {match.group(0)!r}" if match else None)


if __name__ == "__main__":
    unittest.main()
