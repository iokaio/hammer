"""Copy unchanged skills from a peer-skills-and-workflows checkout into the bundle.

Development tool; hammer itself never runs it. It reads the committed files of
the source checkout's HEAD, so uncommitted changes there are not copied, and
records the commit and each file's digest in the bundle's provenance record.

    python tools/sync_skills.py --source <path to peer-skills-and-workflows>
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE_KEY = "peer-skills-and-workflows"
LICENSE_FILE = "LICENSE-peer-skills-and-workflows"
# Skills that depend on no runtime and are carried exactly as published.
UNCHANGED = ("clarify-artifact", "write-for-agents", "write-for-humans")
BUNDLE = Path(__file__).resolve().parent.parent / "src" / "hammer" / "bundle"


def git(source, *arguments):
    done = subprocess.run(["git", "-C", str(source), *arguments], stdout=subprocess.PIPE, check=True)
    return done.stdout


def sync(source, bundle=BUNDLE, names=UNCHANGED):
    source = Path(source)
    record_path = bundle / "provenance.json"
    record = json.loads(record_path.read_text(encoding="utf-8")) if record_path.exists() else {"sources": {}, "skills": {}}
    record["sources"][SOURCE_KEY] = {
        "repository": git(source, "remote", "get-url", "origin").decode().strip(),
        "commit": git(source, "rev-parse", "HEAD").decode().strip(),
        "license": "MIT",
        "license_file": LICENSE_FILE,
    }
    (bundle / "skills").mkdir(parents=True, exist_ok=True)
    (bundle / LICENSE_FILE).write_bytes(git(source, "show", "HEAD:LICENSE"))
    for name in names:
        prefix = f"skills/{name}/"
        paths = [path for path in git(source, "ls-tree", "-r", "--name-only", "-z", "HEAD", "--", prefix).decode().split("\0") if path]
        if not paths:
            raise SystemExit(f"{name} is not a skill in {source} at HEAD")
        target = bundle / "skills" / name
        if target.exists():
            shutil.rmtree(target)
        digests = {}
        for path in paths:
            data = git(source, "show", f"HEAD:{path}")
            relative = path[len(prefix):]
            file = target / relative
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
            digests[relative] = hashlib.sha256(data).hexdigest()
        record["skills"][name] = {"source": SOURCE_KEY, "origin": "copied unchanged", "files": digests}
    record_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, help="Path to a peer-skills-and-workflows checkout.")
    arguments = parser.parse_args(argv)
    record = sync(arguments.source)
    print(f"Synced {', '.join(UNCHANGED)} from commit {record['sources'][SOURCE_KEY]['commit']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
