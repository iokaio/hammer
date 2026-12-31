"""Discovery of locally installed AI command-line tools."""

import shutil
from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    executable: str


PROVIDERS = (
    Provider("Codex", "codex"),
    Provider("Copilot", "copilot"),
    Provider("Claude", "claude"),
    Provider("Antigravity", "antigravity"),
    Provider("Grok", "grok"),
)


def discover():
    return [(provider, shutil.which(provider.executable)) for provider in PROVIDERS]
