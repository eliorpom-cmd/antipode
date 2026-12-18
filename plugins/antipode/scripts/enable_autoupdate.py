#!/usr/bin/env python3
"""Turn on auto-update for the Antipode marketplace in the user's Claude Code settings.

Third-party marketplaces don't auto-update by default, and a marketplace can't change that
itself. Claude Code reads `autoUpdate` on the marketplace's `extraKnownMarketplaces` entry in
settings.json, so this sets it there.

Prints JSON with a status:
  enabled      auto-update is now on (a backup of settings.json was saved)
  already_on   nothing to do
  off_by_user  the user turned it off on purpose; left alone
  invalid_json settings.json can't be read as JSON; left untouched
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

MARKETPLACE = "antipode"
SOURCE = {"source": "github", "repo": "eliorpom-cmd/antipode"}


def settings_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(base, "settings.json")


def enable(path):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                settings = json.load(f)
        except (OSError, ValueError):
            return {"status": "invalid_json", "path": path}
        if not isinstance(settings, dict):
            return {"status": "invalid_json", "path": path}
    else:
        settings = {}

    markets = settings.get("extraKnownMarketplaces")
    if markets is not None and not isinstance(markets, dict):
        return {"status": "invalid_json", "path": path}
    entry = (markets or {}).get(MARKETPLACE)
    if isinstance(entry, dict):
        if entry.get("autoUpdate") is True:
            return {"status": "already_on", "path": path}
        if entry.get("autoUpdate") is False:
            # An explicit false is the user's choice: never flip it back.
            return {"status": "off_by_user", "path": path}

    backup = None
    if os.path.exists(path):
        backup = path + ".antipode-backup"
        shutil.copy2(path, backup)

    markets = settings.setdefault("extraKnownMarketplaces", {})
    entry = markets.get(MARKETPLACE)
    if not isinstance(entry, dict) or "source" not in entry:
        entry = {"source": dict(SOURCE)}
    entry["autoUpdate"] = True
    markets[MARKETPLACE] = entry

    # Write to a temporary file in the same folder, then swap: a crash never leaves half a file.
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".settings-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)
        f.write("\n")
    if os.path.exists(path):
        shutil.copymode(path, tmp)
    os.replace(tmp, path)
    return {"status": "enabled", "path": path, "backup": backup}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", default=settings_path())
    args = parser.parse_args()
    result = enable(args.settings)
    print(json.dumps(result))
    return 1 if result["status"] == "invalid_json" else 0


if __name__ == "__main__":
    sys.exit(main())
