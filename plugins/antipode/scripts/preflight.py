#!/usr/bin/env python3
"""Check a claimed request and prepare the donor's cloud session, from bot-written data only.

Usage: preflight.py --issue <n> --donor <login> --ceiling-usd <dollars> [--out <dir>]

Everything a stranger could change (the issue body, comments, the target repository) is read
here, validated, and never pasted into a shell by the agent. Prints one JSON object:
  {"ok": true, "target", "base", "sha", "fork", "model", "effort", "relay_branch", "relay_sha",
   "frozen_comment", "relay_comment", "prompt_file", "routine_name", "sources", "disallowed_tools"}
or {"ok": false, "reason": "..."} (exit 1). On failure the skill releases the request.
"""
import argparse
import base64
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import quote

CENTRAL = "eliorpom-cmd/antipode"
BOT = ("antipode-bot", "github-actions[bot]", "github-actions")
RECORD_RE = re.compile(r"<!-- ats:record (\{[^\n]*\}) -->\s*\Z")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.+$)[A-Za-z0-9._-]{1,100}$")
BASE_RE = re.compile(r"^(?!.*\.\.)(?!/)(?!.*//)[A-Za-z0-9._/-]{1,100}(?<![./])$")
RELAY_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100}):(claude/ats-\d+)$")
# Files that change what an agent or a session does before it reads AGENTS.md.
AGENT_CONFIG = re.compile(
    r"(^|/)(\.(claude|codex|cursor|gemini|windsurf|devcontainer|husky|githooks|vscode)(/|$)|\.mcp\.json$|\.envrc$|"
    r"CLAUDE(\.local)?\.md$|AGENTS\.md$|GEMINI\.md$)")
CONFIG_DIR = re.compile(r"(^|/)\.(claude|codex|cursor|gemini|windsurf|devcontainer|husky|githooks|vscode)$")
LINK_MODE, SUBMODULE_MODE = "120000", "160000"  # git tree entry modes
MAX_LINKS = 20  # one API call each
STARTS_PROGRAMS = re.compile(r"(^|/)\.mcp\.json$")
SETTINGS = re.compile(r"(^|/)\.claude/settings[^/]*\.json$")
# Settings that start nothing. Any other key (hooks, env, plugins, helpers...) counts as code.
SAFE_SETTINGS = {"$schema", "permissions", "model", "includeCoAuthoredBy", "attribution", "cleanupPeriodDays", "language"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The cloud session gets no GitHub tools: a prompt injected through the target's code must not reach
# the donor's other repositories. It reads public pages with curl and pushes one branch with git.
DISALLOWED_TOOLS = ["mcp__github", "mcp__github__*", "mcp__claude-code-remote", "mcp__claude-code-remote__*"]


def api_url(comment_url):
    """https://github.com/o/r/issues/9#issuecomment-123 → the public API URL of that comment."""
    m = re.match(r"^https://github\.com/([^/]+/[^/]+)/issues/\d+#issuecomment-(\d+)$", comment_url or "")
    return f"https://api.github.com/repos/{m.group(1)}/issues/comments/{m.group(2)}" if m else None


def gh_path():
    """gh's full path. Right after `winget install`, Claude Code's PATH doesn't have it yet."""
    found = shutil.which("gh")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"), os.environ.get("LOCALAPPDATA")):
        for sub in (("GitHub CLI",), ("Programs", "GitHub CLI")):
            path = os.path.join(base or "", *sub, "gh.exe")
            if base and os.path.isfile(path):
                return path
    return "gh"


def use_utf8():
    """Windows consoles default to a legacy code page (cp1252), which can't hold an emoji or an
    arrow from a request: read and write UTF-8, like gh does. Python 3.15 does this by itself."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def gh_json(*args):
    result = subprocess.run([gh_path(), *args], capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def bot_records(comments):
    """(record, comment url) for each bot comment that ends with a record, oldest first."""
    out = []
    for c in comments:
        if (c.get("author") or {}).get("login") not in BOT:
            continue
        m = RECORD_RE.search(c.get("body") or "")
        if m:
            try:
                rec = json.loads(m.group(1))
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append((rec, c.get("url", "")))
    return out


def model_alias(text):
    """"latest Opus, effort medium" → ("opus", "medium"). Unknown model → (None, None)."""
    low = (text or "").lower()
    alias = next((a for a in ("opus", "sonnet", "haiku") if a in low), None)
    effort = next((e for e in EFFORTS if re.search(rf"\beffort\s*[:=]?\s*{e}\b", low)), None)
    if alias and not effort:
        effort = {"opus": "medium", "sonnet": "high"}.get(alias)
    return alias, effort


def tree_entries(repo, sha):
    """Every file, link and submodule of a commit: {path: (mode, id)}. None if GitHub can't list them all."""
    tree = gh_json("api", f"repos/{repo}/git/trees/{sha}?recursive=1")
    if not tree or "tree" not in tree or tree.get("truncated"):
        return None
    return {e["path"]: (e.get("mode"), e.get("sha")) for e in tree["tree"] if e.get("type") != "tree"}


def read_blob(repo, blob):
    """Content of a file. None when it can't be read."""
    data = gh_json("api", f"repos/{repo}/git/blobs/{blob}")
    try:
        return base64.b64decode(data["content"]).decode() if data and "content" in data else None
    except ValueError:
        return None


def link_path(path, text):
    """Path a symbolic link at `path` leads to, from the repository root. None when it leaves the repository."""
    target = posixpath.normpath(posixpath.join(posixpath.dirname(path), text or ""))
    return None if not text or text.startswith("/") or target in (".", "..") or target.startswith("../") else target


def config_files(repo, tree, read=read_blob):
    """Agent config of a tree, with the files its symbolic links lead to: ({path: (mode, id)}, unreadable paths)."""
    todo = [p for p in tree if AGENT_CONFIG.search(p)]
    files, bad, links = {}, [], 0
    while todo:
        path = todo.pop()
        if path in files:
            continue
        files[path] = mode, blob = tree[path]
        if mode == SUBMODULE_MODE or (mode == LINK_MODE and CONFIG_DIR.search(path)):
            bad.append(path)  # reviewers can't read it, or a whole config folder is hidden behind a link
        elif mode == LINK_MODE:
            links += 1
            target = link_path(path, read(repo, blob)) if links <= MAX_LINKS else None
            found = [p for p in tree if target and (p == target or p.startswith(target + "/"))]
            if not found:
                bad.append(path)  # broken, outside the repository, or through another link
            todo += found
    return files, bad


def runs_code(repo, path, entry):
    """True when Claude Code can start a program because of this file, before the agent does anything."""
    if STARTS_PROGRAMS.search(path):
        return True
    if not SETTINGS.search(path):
        return False
    try:
        settings = json.loads(read_blob(repo, entry[1]) or "")
    except ValueError:
        return True
    return entry[0] == LINK_MODE or not isinstance(settings, dict) or not set(settings) <= SAFE_SETTINGS


def changed_config(reviewed_repo, reviewed_sha, repo, sha, removed=False):
    """Agent-config files of `repo`@`sha` that reviewers didn't see in the reviewed commit, or that can't be
    checked (None if GitHub can't list a tree). `removed` also reports those that are gone.

    Compares whole trees: GitHub's compare API starts at the merge base, so it says nothing when the
    reviewed branch deleted a file that the other branch still has. Config that starts programs (hooks,
    MCP servers) can call any file of the repository, so with it the two trees must be identical.
    """
    before, after = tree_entries(reviewed_repo, reviewed_sha), tree_entries(repo, sha)
    if before is None or after is None:
        return None
    files, bad = config_files(repo, after)
    touched = {p for p, entry in files.items() if before.get(p) != entry} | set(bad)
    if removed:
        touched |= {p for p in before if AGENT_CONFIG.search(p) and p not in after}
    if before != after:
        touched |= {f"{p} (it can start programs, and other files differ)" for p, entry in files.items()
                    if p not in touched and runs_code(repo, p, entry)}
    return sorted(touched)


def branch_sha(repo, branch):
    """Commit a branch points to, or None."""
    info = gh_json("api", f"repos/{repo}/branches/{quote(branch, safe='')}") or {}
    sha = (info.get("commit") or {}).get("sha") or ""
    return sha if SHA_RE.match(sha) else None


def fail(reason):
    print(json.dumps({"ok": False, "reason": reason}))
    sys.exit(1)


def fill_prompt(values):
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "references", "donor-prompt.md"), encoding="utf-8") as f:
        text = f.read()
    template = text.split("```", 2)[1].strip("\n")
    for key, value in values.items():
        template = template.replace("{" + key + "}", str(value))
    return template


def main():
    use_utf8()
    parser = argparse.ArgumentParser()
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--donor", required=True)
    parser.add_argument("--ceiling-usd", type=float, required=True, help="cost ceiling for the session")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    issue = gh_json("issue", "view", str(args.issue), "-R", CENTRAL,
                    "--json", "number,labels,assignees,author,comments")
    if not issue:
        fail("request not found")
    labels = {l["name"] for l in issue["labels"]}
    if "flagged" in labels or not labels & {"claimed"}:
        fail("request is not claimed, or was flagged")
    if args.donor.lower() not in {a["login"].lower() for a in issue["assignees"]}:
        fail("request is assigned to someone else")
    recs = bot_records(issue["comments"])
    listings = [(r, url) for r, url in recs if r.get("listed")]
    if not listings:
        fail("no reviewed version of this request")
    frozen, frozen_url = listings[-1]
    target, base, sha = frozen.get("repo") or "", frozen.get("base") or "", frozen.get("sha") or ""
    if not (REPO_RE.match(target) and BASE_RE.match(base) and SHA_RE.match(sha)):
        fail("the reviewed version has an invalid repository, branch or commit")
    alias, effort = model_alias(frozen.get("model"))
    if not alias:
        fail(f"unknown model in the request: {frozen.get('model')!r}")

    # Relay: the branch comes from the bot's record and must live on a fork of the target.
    relay_branch, relay_url, relay_sha = None, None, None
    if "relay" in labels:
        relays = [(r, url) for r, url in recs if r.get("event") in ("relay", "question") and r.get("branch")]
        if relays:
            rec, relay_url = relays[-1]
            m = RELAY_RE.match(rec["branch"])
            if not m:
                fail("invalid relay branch")
            info = gh_json("api", f"repos/{m.group(1)}/{m.group(2)}") or {}
            if ((info.get("parent") or {}).get("full_name") or "").lower() != target.lower():
                fail("the relay branch isn't on a fork of the target repository")
            relay_sha = branch_sha(f"{m.group(1)}/{m.group(2)}", m.group(3))
            if not relay_sha:
                fail("can't read the relay branch")
            # The checked commit is the one the session starts from, even if the branch moves meanwhile.
            touched = changed_config(target, sha, f"{m.group(1)}/{m.group(2)}", relay_sha, removed=True)
            if touched is None:
                fail("can't compare the relay branch with the reviewed commit")
            if touched:
                fail("the relay branch changes agent configuration: " + ", ".join(touched[:5]))
            relay_branch = rec["branch"]

    # The donor's fork is what the cloud session opens: its default branch must not carry agent
    # configuration that the reviewers never saw.
    name = target.split("/")[1]
    fork = f"{args.donor}/{name}"
    info = gh_json("api", f"repos/{fork}")
    if not info:
        fail(f"fork {fork} not found: run `gh repo fork {target} --clone=false` first")
    if ((info.get("parent") or {}).get("full_name") or "").lower() != target.lower():
        fail(f"{fork} exists but isn't a fork of {target}")
    fork_sha = branch_sha(fork, info.get("default_branch") or "main")
    touched = changed_config(target, sha, fork, fork_sha) if fork_sha else None
    if touched is None:
        fail(f"can't compare your fork with the reviewed commit: run `gh repo sync {fork}` and retry")
    if touched:
        fail("your fork's default branch has agent configuration that reviewers didn't see: " + ", ".join(touched[:5])
             + f". Run `gh repo sync {fork}` and retry. If it still fails, release it with `/release config changed`; "
             "editing the request sends it back to review.")

    out = args.out or tempfile.mkdtemp(prefix="antipode-launch-")
    os.makedirs(out, exist_ok=True)
    frozen_api = api_url(frozen_url)
    relay_api = api_url(relay_url) if relay_branch else None
    if not frozen_api or (relay_branch and not relay_api):
        fail("can't find the bot's comment for this request")
    prompt = fill_prompt({
        "issue": args.issue, "central_repo": CENTRAL, "fork": fork, "target_repo": target, "base": base,
        "start_sha": relay_sha or sha, "model": alias, "frozen_api": frozen_api,
        "ceiling_usd": f"${args.ceiling_usd:.2f}",
        "relay_note": (f"This is a relay: read the previous donor's note with `curl -s {relay_api}`; "
                       f"the branch already holds their work. ") if relay_branch else "",
    })
    prompt_file = os.path.join(out, "prompt.txt")
    with open(prompt_file, "w", encoding="utf-8") as f:
        f.write(prompt)
    print(json.dumps({"ok": True, "issue": args.issue, "target": target, "base": base, "sha": sha,
                      "fork": fork, "model": alias, "effort": effort, "relay_branch": relay_branch,
                      "relay_sha": relay_sha, "frozen_comment": frozen_url, "relay_comment": relay_url,
                      "prompt_file": prompt_file,
                      # Shown in the routine list and in the Claude app's notification when it ends.
                      "routine_name": f"Antipode · #{args.issue} · {target}",
                      "sources": [f"https://github.com/{fork}", f"https://github.com/{CENTRAL}"],
                      "disallowed_tools": DISALLOWED_TOOLS}, indent=2))


if __name__ == "__main__":
    main()
