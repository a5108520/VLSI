"""Guides shipped with SoC Builder (Markdown), shown by the GUI Help menu and GET /api/help/{name}."""

from __future__ import annotations

from pathlib import Path

_PKG = Path(__file__).resolve().parent.parent
# name -> (title, file relative to the socrtl package)
HELP = {
    "project-yaml": ("project.yaml guide", "guides/PROJECT_YAML.md"),
    "io-studio": ("IO Studio guide", "iostudio/docs/IO_STUDIO_GUIDE.md"),
    "io-rulesets": ("IO Studio: writing rulesets", "iostudio/docs/RULESET_FORMAT.md"),
    "io-rules": ("Renesas IO rules (reference)", "iostudio/docs/RENESAS_IO_RULES.md"),
}


def help_text(name: str) -> str:
    return (_PKG / HELP[name][1]).read_text(encoding="utf-8", errors="replace")
