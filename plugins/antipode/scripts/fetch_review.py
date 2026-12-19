#!/usr/bin/env python3
"""Find requests waiting for review and download their code safely, without running anything.

  fetch_review.py queue --user <login> [--limit n]   up to 2 (or n, at most 10) requests this user's
                                                     review moves forward now (JSON list)
  fetch_review.py fetch --issue <n>      download the reviewed commit, print the folder (JSON)
  fetch_review.py clean --issue <n>      remove that download

Repository and commit come only from the bot's latest scan record, never from the issue body.
Archives are extracted without links, devices, absolute paths or "..", with size limits.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile

CENTRAL = "eliorpom-cmd/antipode"
BOT = ("antipode-bot", "github-actions[bot]", "github-actions")
RECORD_RE = re.compile(r"<!-- ats:record (\{[^\n]*\}) -->\s*\Z")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.+$)[A-Za-z0-9._-]{1,100}$")
MAX_ARCHIVE = 200 * 1024 * 1024
MAX_FILES = 50_000
ROOT = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "antipode", "reviews")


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


def gh(*args, binary=False):
    result = subprocess.run([gh_path(), *args], capture_output=True,
                            **({} if binary else {"encoding": "utf-8", "errors": "replace"}))
    return result.stdout if result.returncode == 0 else None


def gh_json(*args):
    out = gh(*args)
    try:
        return json.loads(out) if out else None
    except ValueError:
        return None


def records(comments):
    out = []
    for c in comments or []:
        if (c.get("author") or {}).get("login") not in BOT:
            continue
        m = RECORD_RE.search(c.get("body") or "")
        if m:
            try:
                rec = json.loads(m.group(1))
                if isinstance(rec, dict):
                    out.append(rec)
            except ValueError:
                pass
    return out


def body_hash(body):
    return hashlib.sha256((body or "").replace("\r\n", "\n").strip().encode()).hexdigest()[:16]


# GitHub's issue list returns at most this many comments per issue: past it, records go missing.
LIST_COMMENTS_CAP = 100
QUEUE_MAX = 10


def trusted_reviewers():
    """The maintainer and donors with a merged pull request, as the bot counts them (stats.json)."""
    trusted = {CENTRAL.split("/")[0].lower()}
    stats = gh_json("api", f"repos/{CENTRAL}/contents/stats.json", "-H", "Accept: application/vnd.github.raw") or {}
    people = stats.get("people") if isinstance(stats, dict) else None
    trusted |= {login.lower() for login, p in (people or {}).items() if isinstance(p, dict) and p.get("merged", 0) > 0}
    return trusted


def full_comments(issue):
    """All comments of an issue: the list call stops at 100 per issue, the view call reads them all."""
    if len(issue.get("comments") or []) < LIST_COMMENTS_CAP:
        return issue.get("comments") or []
    view = gh_json("issue", "view", str(issue["number"]), "-R", CENTRAL, "--json", "comments") or {}
    return view.get("comments") or issue.get("comments") or []


def queue(user, limit=2, issues=None, trusted=None):
    """Requests whose review by `user` moves them forward, the most useful first.

    A request is listed after 2 approvals, one of them from a trusted reviewer. Without spreading,
    every donor got the same 2 oldest requests: new donors piled approvals on requests that only
    waited for a trusted reviewer, and the others never got a first review. So a donor who isn't
    trusted skips requests that already have an approval and no trusted one (theirs can't list them),
    and a trusted reviewer sees first the requests their approval lists.
    """
    if issues is None:
        issues = gh_json("issue", "list", "-R", CENTRAL, "--label", "review", "--state", "open", "--limit", "200",
                         "--json", "number,title,body,author,labels,comments,createdAt") or []
    if trusted is None:
        trusted = trusted_reviewers()
    me = user.lower()
    ranked = []
    for issue in sorted(issues, key=lambda i: i["createdAt"]):
        labels = {l["name"] for l in issue["labels"]}
        if "flagged" in labels or issue["author"]["login"].lower() == me:
            continue
        recs = records(full_comments(issue))
        scans = [i for i, r in enumerate(recs) if r.get("event") == "scan_ok"]
        if not scans:
            continue
        scan = recs[scans[-1]]
        if scan.get("body_hash") and scan["body_hash"] != body_hash(issue["body"]):
            continue  # edited since the checks: wait for the new scan
        if not (REPO_RE.match(scan.get("repo") or "") and SHA_RE.match(scan.get("sha") or "")):
            continue
        reviews = [r for r in recs[scans[-1] + 1:] if r.get("event") == "review" and r.get("sha") == scan["sha"]]
        if any((r.get("by") or "").lower() == me for r in reviews):
            continue
        oks = [r for r in reviews if r.get("verdict") == "ok"]
        trusted_ok = any((r.get("by") or "").lower() in trusted for r in oks)
        if me in trusted:
            rank = 0 if oks else 1  # with one approval already, a trusted approval lists it
        elif trusted_ok:
            rank = 0  # only one approval missing, and any approval will do
        elif oks:
            continue  # an approval that isn't trusted can't list it: leave it to a trusted reviewer
        else:
            rank = 1  # first approval
        ranked.append((rank, {"number": issue["number"], "title": issue["title"], "repo": scan["repo"],
                              "sha": scan["sha"], "risky": scan.get("risky", []), "request": issue["body"]}))
    ranked.sort(key=lambda pair: pair[0])  # stable: oldest first within a rank
    return [entry for _, entry in ranked[:max(1, min(limit, QUEUE_MAX))]]


WINDOWS_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.IGNORECASE)


def windows_unsafe(name):
    """True when Windows can't create this path: reserved names, characters it forbids, a trailing
    dot or space."""
    return any(WINDOWS_RESERVED.match(part) or re.search(r'[<>:"|?*\\\x00-\x1f]', part)
               or part.endswith((".", " ")) for part in name.split("/") if part)


def folder(number):
    return os.path.join(ROOT, str(int(number)))


def fetch(number):
    issue = gh_json("issue", "view", str(number), "-R", CENTRAL, "--json", "comments")
    scans = [r for r in records((issue or {}).get("comments")) if r.get("event") == "scan_ok"]
    if not scans:
        return {"ok": False, "reason": "no automatic checks recorded"}
    repo, sha = scans[-1].get("repo") or "", scans[-1].get("sha") or ""
    if not (REPO_RE.match(repo) and SHA_RE.match(sha)):
        return {"ok": False, "reason": "invalid repository or commit in the scan record"}
    data = gh("api", f"repos/{repo}/tarball/{sha}", binary=True)
    if not data:
        return {"ok": False, "reason": "download failed"}
    if len(data) > MAX_ARCHIVE:
        return {"ok": False, "reason": "archive larger than 200 MB"}
    dest = folder(number)
    clean(number)
    os.makedirs(dest)
    count = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            name = member.name
            if name.startswith("/") or ".." in name.split("/") or not (member.isfile() or member.isdir()):
                continue  # links, devices and escapes are dropped, never written
            count += 1
            if count > MAX_FILES:
                return {"ok": False, "reason": "more than 50,000 files"}
            target = os.path.realpath(os.path.join(dest, name))
            if not target.startswith(os.path.realpath(dest) + os.sep):
                continue
            if member.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            if os.name == "nt" and windows_unsafe(name):
                # Skipping it would hide a file from the reviewer: refuse the whole download instead.
                return {"ok": False, "reason": f"a file name Windows can't store ({name[:120]}): review this "
                                               "request from macOS or Linux, or leave it to another donor"}
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
            except OSError as error:
                return {"ok": False, "reason": f"can't write {name[:120]}: {error.strerror or error}"}
            os.chmod(target, 0o644)  # nothing extracted is executable
    return {"ok": True, "folder": dest, "repo": repo, "sha": sha, "files": count}


def clean(number):
    dest = folder(number)
    # Only ever removes our own download folder for that request.
    if os.path.isdir(dest) and os.path.realpath(dest).startswith(os.path.realpath(ROOT) + os.sep):
        shutil.rmtree(dest)
    return {"ok": True}


def main():
    use_utf8()
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("queue")
    q.add_argument("--user", required=True)
    q.add_argument("--limit", type=int, default=2, help=f"how many requests, at most {QUEUE_MAX}")
    sub.add_parser("fetch").add_argument("--issue", type=int, required=True)
    sub.add_parser("clean").add_argument("--issue", type=int, required=True)
    args = parser.parse_args()
    if args.cmd == "queue":
        print(json.dumps(queue(args.user, args.limit), indent=2, ensure_ascii=False))
        return 0
    result = fetch(args.issue) if args.cmd == "fetch" else clean(args.issue)
    print(json.dumps(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
