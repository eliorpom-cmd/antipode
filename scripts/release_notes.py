#!/usr/bin/env python3
"""Print the plugin version, or the CHANGELOG.md section of a version, for the release workflow.

  release_notes.py version        prints the version in plugins/antipode/.claude-plugin/plugin.json
  release_notes.py notes [VER]    prints the section "## VER (date)" of CHANGELOG.md (default: current)

Exits with an error when the section is missing or empty: a version never ships without notes.
"""
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PLUGIN_JSON = os.path.join(ROOT, "plugins", "antipode", ".claude-plugin", "plugin.json")
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")


def plugin_version():
    with open(PLUGIN_JSON, encoding="utf-8") as f:
        return json.load(f)["version"]


def section(text, version):
    """The body under "## <version> (...)", up to the next "## " heading. None when absent or empty."""
    match = re.search(rf"^## {re.escape(version)}(?: \([^)\n]*\))?[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    body = match.group(1).strip() if match else ""
    return body or None


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("version", "notes"):
        sys.exit(__doc__)
    if sys.argv[1] == "version":
        print(plugin_version())
        return
    version = sys.argv[2] if len(sys.argv) > 2 else plugin_version()
    with open(CHANGELOG, encoding="utf-8") as f:
        body = section(f.read(), version)
    if not body:
        sys.exit(f"CHANGELOG.md has no notes for {version}")
    print(body)


if __name__ == "__main__":
    main()
