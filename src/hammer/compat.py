"""The Python versions hammer runs on.

This module must stay importable on interpreters older than the minimum, so
that an unsupported interpreter gets a clear message instead of a syntax
error. Keep it free of newer syntax and of imports from the rest of the
package.
"""

import sys

MINIMUM_PYTHON = (3, 12)


def python_problem(version_info=None):
    """Return why this interpreter cannot run hammer, or None when it can."""
    version = tuple((sys.version_info if version_info is None else version_info)[:3])
    if version[:2] >= MINIMUM_PYTHON:
        return None
    return "hammer needs Python {}.{} or later; this is Python {}".format(
        MINIMUM_PYTHON[0], MINIMUM_PYTHON[1], ".".join(str(part) for part in version)
    )
