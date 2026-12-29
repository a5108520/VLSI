"""Guides shipped with SoC Builder (Markdown), shown by the GUI Help menu and GET /api/help/{name}."""

from __future__ import annotations

from pathlib import Path

_PKG = Path(__file__).resolve().parent.parent
# name -> (title, file relative to the socrtl package)
HELP = {
    "gui-index": ("What's where in SoC Builder", "guides/GUI_INDEX.md"),
    "gui-start": ("Getting started", "guides/GUI_START.md"),
    "gui-explore": ("Exploring the design", "guides/GUI_EXPLORE.md"),
    "gui-checks": ("Findings, checks and waivers", "guides/GUI_CHECKS.md"),
    "gui-trace": ("Tracing connections", "guides/GUI_TRACE.md"),
    "gui-edit": ("Editing the design", "guides/GUI_EDIT.md"),
    "gui-history": ("Snapshots, history and comparing", "guides/GUI_HISTORY.md"),
    "gui-export": ("Export and filelists", "guides/GUI_EXPORT.md"),
    "gui-recipes": ("Recipes", "guides/GUI_RECIPES.md"),
    "gui-spec": ("Spec Studio", "guides/GUI_SPEC.md"),
    "gui-remote": ("Working on a remote Linux server", "guides/GUI_REMOTE.md"),
    "project-yaml": ("project.yaml guide", "guides/PROJECT_YAML.md"),
    "io-studio": ("IO Studio guide", "iostudio/docs/IO_STUDIO_GUIDE.md"),
    "io-rulesets": ("IO Studio: writing rulesets", "iostudio/docs/RULESET_FORMAT.md"),
    "io-rules": ("Renesas IO rules (reference)", "iostudio/docs/RENESAS_IO_RULES.md"),
}


def help_text(name: str) -> str:
    return (_PKG / HELP[name][1]).read_text(encoding="utf-8", errors="replace")
