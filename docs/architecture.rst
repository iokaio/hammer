Architecture
============

This repository is an initial scaffold, not an agent orchestrator. ``hammer``
currently finds known executable names on PATH and displays a JSON plan status
snapshot. The monitor rereads that file at each interval; another process or
person must update it. It does not launch agents, manage work, or write plans.

The plan contains a name and a list of agents. Each agent has a name, role and
status, with optional provider and model fields. Roles can represent builder
writers/reviewers and manager coordinators/reviewers; the scaffold does not
enforce pairing. See ``examples/plan.json`` for the format.

Future provider adapters should discover models from each installed CLI using
that CLI's documented interface, handle missing tools and unsupported discovery,
and report errors without assuming a fixed model list. Provider commands and
capabilities may differ by version; executable presence alone does not imply
that authentication or model discovery is available.
