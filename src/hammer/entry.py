"""Process entry point that checks the interpreter before loading the program.

``python -m hammer`` and the single-file archive both start here. Like
``compat``, this module must stay importable on interpreters older than the
minimum.
"""

import sys

from .compat import python_problem


def run():
    """Run the command line and exit with its status."""
    problem = python_problem()
    if problem:
        print(problem, file=sys.stderr)
        raise SystemExit(1)
    # A console or pipe whose encoding lacks a character must not end the
    # program; Windows consoles often use a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    from .cli import main

    raise SystemExit(main())
