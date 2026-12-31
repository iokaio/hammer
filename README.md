# hammer

A Python CLI scaffold for monitoring AI work campaigns. It has no runtime
dependencies and requires Python 3.10 or later.

```sh
python -m pip install .
hammer providers
hammer status examples/plan.json
hammer monitor examples/plan.json --interval 5
```

Press Ctrl-C to stop monitoring. The monitor rereads the JSON file; it does not
start agents or update their statuses. Provider detection checks for known CLI
executables on `PATH`. Model discovery and agent coordination are not yet
implemented; no fixed model list is assumed. See `docs/architecture.rst` for
the plan format and intended extension points.

Run the tests from the repository root with:

```sh
PYTHONPATH=src python -m unittest discover -s tests
```
