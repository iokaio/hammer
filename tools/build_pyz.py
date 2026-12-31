"""Build hammer as one file that runs with ``python hammer.pyz``.

Development tool. The archive holds the package with its bundled skills and
nothing else, so copying that one file to another machine is a complete
installation.

    python tools/build_pyz.py [--output dist/hammer.pyz]
"""

import argparse
import sys
import zipapp
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "src"


def _wanted(path):
    return "__pycache__" not in path.parts and not any(part.endswith(".egg-info") for part in path.parts)


def build(output, source=SOURCE):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    zipapp.create_archive(source, output, main="hammer.entry:run", filter=_wanted)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", default="dist/hammer.pyz", help="Archive to write (default: dist/hammer.pyz).")
    arguments = parser.parse_args(argv)
    print(f"Wrote {build(arguments.output)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
