"""Read a campaign status snapshot."""

import json
from pathlib import Path


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    if any(not char.isprintable() for char in value):
        raise ValueError(f"{label} must not contain control characters")
    return value


def load_plan(path):
    try:
        with Path(path).open(encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read plan {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("plan must be a JSON object")
    name = _text(data.get("name"), "plan name")
    agents = data.get("agents")
    if not isinstance(agents, list):
        raise ValueError("plan agents must be a list")
    for index, agent in enumerate(agents):
        if not isinstance(agent, dict):
            raise ValueError(f"agent {index + 1} must be an object")
        for field in ("name", "role", "status"):
            _text(agent.get(field), f"agent {index + 1} {field}")
        for field in ("provider", "model"):
            if field in agent:
                _text(agent[field], f"agent {index + 1} {field}")
    return name, agents


def format_plan(name, agents):
    lines = [f"Plan: {name}", ""]
    if not agents:
        lines.append("No agents in this plan.")
    for agent in agents:
        details = " / ".join(
            agent[field] for field in ("provider", "model") if field in agent
        )
        suffix = f" ({details})" if details else ""
        lines.append(f"{agent['name']} | {agent['role']} | {agent['status']}{suffix}")
    return "\n".join(lines)
