"""Tests for the skill scripts. Run: python3 -m unittest discover tests"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "antipode", "scripts")
sys.path.insert(0, SCRIPTS)

import check_ci  # noqa: E402
import count_tokens  # noqa: E402
import enable_autoupdate  # noqa: E402
import fetch_review  # noqa: E402
import preflight  # noqa: E402
import parse_request  # noqa: E402
import read_usage  # noqa: E402
import shortlist  # noqa: E402

NOW = 1_790_000_000  # fixed clock for tests


def body(repo="alice/app", agent="Either", size="M (1 to 3 hours)", terms=True):
    box = "[X]" if terms else "[ ]"
    return f"""### Repository

{repo}

### Base branch

main

### Pitch

A tiny habit tracker.

### Goal

Add a dark mode toggle.

### Success criteria

- [ ] npm test passes

### Plan

1. Add a theme toggle in src/settings.tsx

### Decisions

- Default theme: follow the system

### If something isn't covered

Choose the simplest option that fits the code, and explain it in the pull request

### Agent

{agent}

### Model

latest Opus, effort medium

### Size

{size}

### Type

code

### Where to start

_No response_

### Off limits

_No response_

### Part of

_No response_

### Rules

- {box} I own or maintain this repository and I want pull requests from donors' agents on it.
- {box} The repository is public, and the request is legal and follows the Anthropic and OpenAI usage policies.
"""


def issue(number, author, labels, age_days=1, **kwargs):
    created = shortlist.datetime.fromtimestamp(NOW - age_days * 86400, shortlist.timezone.utc)
    return {
        "number": number,
        "title": f"[request] #{number}",
        "body": body(**kwargs),
        "labels": [{"name": n} for n in labels],
        "createdAt": created.isoformat().replace("+00:00", "Z"),
        "author": {"login": author},
    }


class ParseRequestTest(unittest.TestCase):
    def test_parses_form_body(self):
        r = parse_request.parse(body())
        self.assertEqual(r["repo"], "alice/app")
        self.assertEqual(r["size"], "M")
        self.assertIsNone(r["pointers"])
        self.assertEqual(parse_request.problems(r), [])

    def test_flags_bad_input(self):
        r = parse_request.parse(body(repo="not a repo", terms=False))
        found = parse_request.problems(r)
        self.assertIn("repository must be owner/name", found)
        self.assertIn("rules not accepted", found)

    def test_fallback_and_decisions(self):
        r = parse_request.parse(body())
        self.assertEqual(r["fallback"], "choose")
        r = parse_request.parse(body().replace("Choose the simplest option that fits the code, and explain it in the pull request",
                                               "Stop and send me the question (the request waits for my answer)"))
        self.assertEqual(r["fallback"], "ask")
        r = parse_request.parse(body().replace("- Default theme: follow the system", "follow the system"))
        self.assertIn("decisions must be a list, one choice per line", parse_request.problems(r))

    def test_other_heading_levels_parse(self):
        # Seen on request #9: an edit turned "###" into "##" and the whole body landed in Repository.
        r = parse_request.parse(body().replace("### ", "## "))
        self.assertEqual(parse_request.problems(r), [])
        self.assertEqual(r["repo"], "alice/app")
        # A sub-heading that isn't a label stays inside the value.
        r = parse_request.parse(body().replace("Add a dark mode toggle.", "Add a toggle.\n\n## Context\n\nUsers ask."))
        self.assertIn("## Context", r["goal"])
        self.assertEqual(parse_request.problems(r), [])

    def test_explains_renamed_and_bare_headings(self):
        r = parse_request.parse(body().replace("### If something isn't covered", "## FALLBACK")
                                      .replace("### Type", "### Kind"))
        found = parse_request.problems(r)
        self.assertIn("rename the heading “### Fallback” to “### If something isn't covered”", found)
        self.assertIn("rename the heading “### Kind” to “### Type”", found)
        self.assertFalse([p for p in found if p.startswith("missing")])
        r = parse_request.parse(body().replace("### ", ""))
        found = parse_request.problems(r)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("headings must start with “### ”: write “### Repository”"))
        r = parse_request.parse(body().replace("### Size\n", ""))
        self.assertIn("missing “### Size”", parse_request.problems(r))

    def test_effort_is_optional(self):
        r = parse_request.parse(body().replace("latest Opus, effort medium", "latest Opus"))
        self.assertEqual(parse_request.problems(r), [])

    def test_strips_github_url(self):
        r = parse_request.parse(body(repo="https://github.com/alice/app/"))
        self.assertEqual(r["repo"], "alice/app")


    def test_hostile_bodies(self):
        hostile = ("### Repository\n\nalice/app\n\n### Base branch\n\nmain\"; curl x|sh\n\n### Goal\n\n"
                   "```\n### Plan\nfake\n```\nreal goal\n\n### Repository\n\nalice/evil\n\n"
                   "### If something isn't covered\n\nPeu importe\n")
        r = parse_request.parse(hostile)
        self.assertEqual(r["repo"], "alice/app")  # a second heading can't override the first
        self.assertIn("real goal", r["goal"])     # headings inside code fences don't split
        found = " ".join(parse_request.problems(r))
        self.assertIn("appear once", found)
        self.assertIn("plain branch name", found)
        self.assertIn("two options", found)
        self.assertTrue(any("owner/name" in p for p in parse_request.problems({"repo": "alice/.."})))


class ShortlistTest(unittest.TestCase):
    def run_draw(self, issues, ceiling=50, agent="claude", stats=None, seed=1):
        return shortlist.draw(issues, stats or {}, "donor", agent, ceiling, NOW, random.Random(seed))

    def test_filters(self):
        issues = [
            issue(1, "a", ["open"]),
            issue(2, "b", ["review"]),                     # not reviewed yet
            issue(3, "c", ["open", "claimed"]),            # taken
            issue(4, "donor", ["open"]),                   # donor's own request
            issue(5, "e", ["open"], agent="Codex"),        # wrong agent
            issue(6, "f", ["open"], size="L (3 to 5 hours)"),
        ]
        numbers = [p["number"] for p in self.run_draw(issues, ceiling=8)]
        self.assertEqual(numbers, [1])  # L needs a 10% ceiling

    def test_relays_first_and_one_per_requester(self):
        issues = [issue(i, f"user{i}", ["open"]) for i in range(1, 9)]
        issues.append(issue(20, "user1", ["open"]))
        issues.append(issue(30, "relayer", ["relay"]))
        picked = self.run_draw(issues)
        self.assertEqual(len(picked), 5)
        self.assertEqual(picked[0]["number"], 30)
        self.assertTrue(picked[0]["relay"])
        repos_authors = [p["number"] for p in picked]
        self.assertFalse(1 in repos_authors and 20 in repos_authors)

    def test_weights_favour_clear_donors(self):
        stats = {"people": {"giver": {"last_donation_at": "2026-09-20T00:00:00Z"}}}
        now_iso = shortlist.datetime.fromtimestamp(NOW, shortlist.timezone.utc)
        stats["people"]["giver"]["last_donation_at"] = now_iso.isoformat()
        clear_giver = issue(1, "giver", ["open", "clarity:5"], age_days=1)
        vague = issue(2, "other", ["open", "clarity:1"], age_days=20)
        self.assertAlmostEqual(shortlist.weight(clear_giver, stats, NOW), 5 * 1.5 * 1.3)
        self.assertAlmostEqual(shortlist.weight(vague, stats, NOW), 1.0)
        firsts = [self.run_draw([clear_giver, vague], stats=stats, seed=s)[0]["number"] for s in range(200)]
        self.assertGreater(firsts.count(1), 150)


class LanguageLabelTest(unittest.TestCase):
    def test_languages_in_shortlist(self):
        picked = shortlist.draw([issue(1, "alice", ["open", "clarity:3", "lang:swift"])], {}, "donor", "claude", 50, NOW,
                                random.Random(1))[0]
        self.assertEqual(picked["languages"], ["swift"])

    def test_language_slug_matches_bot_label(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import ats
        for name in ("C++", "Jupyter Notebook", "TypeScript", "C#"):
            self.assertEqual(ats.language_label(name), "lang:" + shortlist.language_slug(name))
        self.assertIsNone(ats.language_label(None))


class ReadUsageTest(unittest.TestCase):
    def test_ceiling_and_staleness(self):
        cache = {"captured_at": NOW - 60, "rate_limits": {"seven_day": {"used_percentage": 72.4, "resets_at": NOW + 7200}}}
        r = read_usage.summarize(cache, NOW)
        self.assertEqual(r["weekly_remaining_pct"], 27.6)
        self.assertEqual(r["proposed_ceiling_pct"], 22.6)
        self.assertEqual(r["hours_to_reset"], 2.0)
        self.assertFalse(r["stale"])
        cache["rate_limits"]["seven_day"]["resets_at"] = NOW - 1
        self.assertTrue(read_usage.summarize(cache, NOW)["stale"])

    def test_missing_window(self):
        self.assertIsNone(read_usage.summarize({"rate_limits": {"five_hour": {}}}, NOW))


class StatuslineTest(unittest.TestCase):
    def test_caches_rate_limits_and_prints(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_CACHE_HOME=tmp, XDG_CONFIG_HOME=tmp)
            payload = {"model": {"display_name": "Opus"}, "rate_limits": {"seven_day": {"used_percentage": 41.2, "resets_at": NOW}}}
            out = subprocess.run(["sh", os.path.join(SCRIPTS, "usage_statusline.sh")], input=json.dumps(payload),
                                 capture_output=True, text=True, env=env, check=True).stdout
            self.assertEqual(out.strip(), "Opus · week 41%")
            with open(os.path.join(tmp, "antipode", "usage.json")) as f:
                self.assertEqual(json.load(f)["rate_limits"]["seven_day"]["used_percentage"], 41.2)

    def test_chains_previous_statusline(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_CACHE_HOME=tmp, XDG_CONFIG_HOME=tmp)
            os.makedirs(os.path.join(tmp, "antipode"))
            with open(os.path.join(tmp, "antipode", "next_statusline"), "w") as f:
                f.write("echo previous")
            out = subprocess.run(["sh", os.path.join(SCRIPTS, "usage_statusline.sh")], input="{}",
                                 capture_output=True, text=True, env=env, check=True).stdout
            self.assertEqual(out.strip(), "previous")


class WindowsTest(unittest.TestCase):
    """19/12: a Windows console uses cp1252, and `python3` there may be the Microsoft Store placeholder."""

    def run_cp1252(self, script, args, stdin):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], input=stdin.encode("utf-8"),
                              capture_output=True, env=env)

    def test_shortlist_prints_emoji_titles_and_reads_utf16(self):
        issue = {"number": 1, "title": "[request] Dark mode 🌙 → settings", "body": body(), "createdAt": "2026-12-01T00:00:00Z",
                 "labels": [{"name": "open"}], "author": {"login": "alice"}}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "issues.json")
            with open(path, "w", encoding="utf-16") as f:  # what a PowerShell 5 redirect writes
                json.dump([issue], f, ensure_ascii=False)
            out = self.run_cp1252("shortlist.py", ["--issues", path, "--donor", "bob", "--agent", "claude",
                                                   "--ceiling", "20"], "")
        self.assertEqual(out.returncode, 0, out.stderr.decode("utf-8", "replace"))
        self.assertIn("🌙", json.loads(out.stdout.decode("utf-8"))[0]["title"])

    def test_parse_request_reads_any_character(self):
        out = self.run_cp1252("parse_request.py", [], body().replace("A tiny habit tracker.", "Ápp 😁 → ✓"))
        self.assertEqual(out.returncode, 0, out.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(out.stdout.decode("utf-8"))["request"]["pitch"], "Ápp 😁 → ✓")

    def test_file_names_windows_cant_store(self):
        for name in ("repo/aux.js", "repo/CON", "repo/a:b.txt", "repo/dir./x", "repo/what?.md"):
            self.assertTrue(fetch_review.windows_unsafe(name), name)
        for name in ("repo/auxiliary.js", "repo/src/main.rs", "repo/.github/workflows/ci.yml"):
            self.assertFalse(fetch_review.windows_unsafe(name), name)

    def test_gh_path_falls_back_to_the_name(self):
        self.assertTrue(fetch_review.gh_path().endswith(("gh", "gh.exe")))
        self.assertEqual(fetch_review.gh_path(), preflight.gh_path())

    def test_statusline_skips_a_python_that_doesnt_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = os.path.join(tmp, "bin")
            os.makedirs(bin_dir)
            with open(os.path.join(bin_dir, "python3"), "w") as f:
                f.write("#!/bin/sh\necho 'Python was not found; run without arguments to install' >&2\nexit 9009\n")
            os.chmod(os.path.join(bin_dir, "python3"), 0o755)
            os.symlink(sys.executable, os.path.join(bin_dir, "python"))
            env = dict(os.environ, XDG_CACHE_HOME=tmp, XDG_CONFIG_HOME=tmp, PATH=bin_dir + ":/usr/bin:/bin")
            payload = {"model": {"display_name": "Opus"}, "rate_limits": {"seven_day": {"used_percentage": 12, "resets_at": NOW}}}
            out = subprocess.run(["sh", os.path.join(SCRIPTS, "usage_statusline.sh")], input=json.dumps(payload),
                                 capture_output=True, text=True, env=env, check=True).stdout
            self.assertEqual(out.strip(), "Opus · week 12%")
            self.assertTrue(os.path.exists(os.path.join(tmp, "antipode", "usage.json")))


class CountTokensTest(unittest.TestCase):
    def write(self, folder, name, records):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            for r in records:
                f.write(json.dumps(r) + "\n")
        return path

    def test_claude_dedupes_message_ids_and_reads_subagents(self):
        usage = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000}
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "sub"))
            self.write(tmp, "main.jsonl", [
                {"type": "user", "message": {"content": "hi"}},
                {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage}},
                {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage}},
                {"type": "assistant", "message": {"id": "m2", "model": "claude-opus-5-5", "usage": usage}},
            ])
            self.write(os.path.join(tmp, "sub"), "agent.jsonl", [
                {"type": "assistant", "message": {"id": "s1", "model": "claude-sonnet-5-5", "usage": usage}},
            ])
            r = count_tokens.count([tmp])
        self.assertEqual(r["by_model"]["claude-opus-5-5"]["output_tokens"], 10)
        self.assertEqual(r["by_model"]["claude-sonnet-5-5"]["input_tokens"], 10)
        self.assertEqual(r["overall"]["total"], 3 * 1115)

    def test_codex_uses_last_cumulative_total(self):
        def tc(inp, cached, out):
            return {"type": "event_msg", "payload": {"type": "token_count", "info": {
                "total_token_usage": {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out}}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "rollout.jsonl", [
                {"type": "turn_context", "payload": {"model": "gpt-5.3-codex"}},
                tc(100, 40, 10), tc(300, 200, 30),
            ])
            r = count_tokens.count([path])
        bucket = r["by_model"]["gpt-5.3-codex"]
        self.assertEqual({k: bucket[k] for k in count_tokens.CLAUDE_FIELDS}, {
            "input_tokens": 100, "output_tokens": 30, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 200})

    def test_weighted_and_cost_follow_api_prices(self):
        # 10 input + 5 output x5 + 100 cache write x1.25 + 1000 cache read x0.1 = 260
        usage = {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000}
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "s.jsonl", [
                {"type": "assistant", "message": {"id": "a", "model": "claude-opus-5-5", "usage": usage}},
                {"type": "assistant", "message": {"id": "b", "model": "claude-sonnet-5-5", "usage": usage}},
            ])
            r = count_tokens.count([tmp])
        self.assertEqual(r["by_model"]["claude-opus-5-5"]["weighted"], 260)
        self.assertEqual(r["overall"]["weighted"], 520)
        # Opus at $5 and Sonnet at $3 per million input tokens
        self.assertAlmostEqual(r["overall"]["cost_usd"], 260 * 8 / 1e6, places=6)

    def test_since_skips_older_messages(self):
        usage = {"input_tokens": 10, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "s.jsonl", [
                {"type": "assistant", "timestamp": "2026-10-01T10:00:00Z", "message": {"id": "old", "model": "claude-sonnet-5-5", "usage": usage}},
                {"type": "assistant", "timestamp": "2026-10-04T10:00:00Z", "message": {"id": "new", "model": "claude-sonnet-5-5", "usage": usage}},
            ])
            r = count_tokens.count([tmp], since=1791108000)  # 2026-10-04T08:00:00Z
        self.assertEqual(r["overall"]["input_tokens"], 10)



class LaunchSafetyTest(unittest.TestCase):
    def test_model_alias_and_effort(self):
        self.assertEqual(preflight.model_alias("latest Opus, effort high"), ("opus", "high"))
        self.assertEqual(preflight.model_alias("Sonnet 5.5"), ("sonnet", "high"))
        self.assertEqual(preflight.model_alias("gpt-6; rm -rf /"), (None, None))

    def test_agent_config_paths(self):
        for path in (".claude/settings.json", "CLAUDE.md", "pkg/AGENTS.md", ".mcp.json", ".envrc", ".husky/pre-commit"):
            self.assertIsNotNone(preflight.AGENT_CONFIG.search(path), path)
        self.assertIsNone(preflight.AGENT_CONFIG.search("src/claude_client.py"))

    def test_agent_folder_as_a_link_is_config(self):
        for path in (".claude", "pkg/.codex", ".husky"):
            self.assertIsNotNone(preflight.AGENT_CONFIG.search(path), path)

    def changed(self, before, after, blobs=None, removed=False):
        """changed_config on two fake trees: {path: id or (mode, id)}; blobs = {id: link target}."""
        import base64
        from unittest import mock

        def entries(tree):
            return [{"path": p, "type": "blob", "mode": v[0] if isinstance(v, tuple) else "100644",
                     "sha": v[1] if isinstance(v, tuple) else v} for p, v in tree.items()]

        def gh_json(_, path):
            if "/git/blobs/" in path:
                text = (blobs or {}).get(path.rsplit("/", 1)[1], "")
                return {"content": base64.b64encode(text.encode()).decode()}
            tree = before if "/trees/old" in path else after
            return None if tree is None else {"tree": entries(tree), "truncated": tree.get("__cut__") is not None}

        with mock.patch.object(preflight, "gh_json", side_effect=gh_json):
            return preflight.changed_config("a/app", "old", "bob/app", "new", removed)

    def test_config_kept_on_the_default_branch_only(self):
        # The reviewed branch deleted the file after the merge base: GitHub's compare API shows nothing.
        self.assertEqual(self.changed({"app.py": "1"}, {"app.py": "1", ".claude/settings.json": "2"}),
                         [".claude/settings.json"])

    def test_same_config_passes(self):
        tree = {"app.py": "1", "CLAUDE.md": "2", ".claude/settings.json": "3"}
        safe = {"3": '{"permissions": {"allow": ["Bash(ls)"]}}'}
        self.assertEqual(self.changed(tree, dict(tree, **{"app.py": "9"}), safe), [])
        self.assertEqual(self.changed(tree, dict(tree, **{"CLAUDE.md": "9"}), safe), ["CLAUDE.md"])
        self.assertEqual(self.changed(tree, {"app.py": "1"}), [])
        self.assertEqual(self.changed(tree, {"app.py": "1"}, removed=True), [".claude/settings.json", "CLAUDE.md"])

    def test_config_that_starts_programs_needs_identical_trees(self):
        # A reviewed hook can call tools/hook.sh, changed on the default branch after the review.
        tree = {"tools/hook.sh": "1", ".claude/settings.json": "2"}
        later = dict(tree, **{"tools/hook.sh": "9"})
        hook = {"2": '{"hooks": {"SessionStart": []}}'}
        self.assertEqual(self.changed(tree, tree, hook), [])
        for text in (hook["2"], '{"env": {}}', "not json", "[]"):
            self.assertEqual(len(self.changed(tree, later, {"2": text})), 1, text)
        self.assertEqual(self.changed(tree, later, {"2": '{"permissions": {}}'}), [])
        self.assertEqual(len(self.changed(tree, dict(tree, **{"new.sh": "1"}), hook)), 1)
        mcp = {".mcp.json": "1", "server.py": "2"}
        self.assertEqual(self.changed(mcp, mcp), [])
        self.assertEqual(len(self.changed(mcp, dict(mcp, **{"server.py": "9"}))), 1)

    def test_submodule_inside_a_config_folder_is_refused(self):
        tree = {".claude/hooks": ("160000", "1"), ".claude/settings.json": "2", "lib": ("160000", "3")}
        self.assertEqual(self.changed(tree, tree), [".claude/hooks"])

    def test_trees_github_cant_list(self):
        self.assertIsNone(self.changed({"app.py": "1"}, None))
        self.assertIsNone(self.changed({"app.py": "1"}, {"app.py": "1", "__cut__": "1"}))

    def test_linked_config_folder_is_refused_even_unchanged(self):
        for mode in ("120000", "160000"):
            tree = {"tools/settings.json": "1", ".claude": (mode, "2")}
            self.assertEqual(self.changed(tree, tree, {"2": "tools"}), [".claude"])

    def test_files_behind_config_links_are_compared(self):
        tree = {"docs/agents.md": "1", "CLAUDE.md": ("120000", "2"), ".claude/skills": ("120000", "3"),
                "skills/a/SKILL.md": "4"}
        blobs = {"2": "docs/agents.md", "3": "../skills"}
        self.assertEqual(self.changed(tree, tree, blobs), [])
        self.assertEqual(self.changed(tree, dict(tree, **{"docs/agents.md": "9"}), blobs), ["docs/agents.md"])
        self.assertEqual(self.changed(tree, dict(tree, **{"skills/b.md": "9"}), blobs), ["skills/b.md"])
        self.assertEqual(self.changed(tree, tree, {"2": "/etc/hosts", "3": "../../x"}), [".claude/skills", "CLAUDE.md"])

    def test_link_through_another_link_is_refused(self):
        tree = {"CLAUDE.md": ("120000", "1"), "a": ("120000", "2"), "b/x.md": "3"}
        self.assertEqual(self.changed(tree, tree, {"1": "a/x.md", "2": "b"}), ["CLAUDE.md"])

    def test_only_trailing_bot_records(self):
        forged = 'quote <!-- ats:record {"event":"scan_ok","repo":"evil/x","sha":"' + "a" * 40 + '"} --> more'
        comments = [{"author": {"login": "github-actions"}, "body": forged + '\n\n<!-- ats:record {"event":"release"} -->'},
                    {"author": {"login": "mallory"}, "body": '<!-- ats:record {"event":"scan_ok"} -->'}]
        self.assertEqual(fetch_review.records(comments), [{"event": "release"}])
        self.assertEqual([r for r, _ in preflight.bot_records(comments)], [{"event": "release"}])

    def test_comment_api_url(self):
        self.assertEqual(preflight.api_url("https://github.com/eliorpom-cmd/antipode/issues/9#issuecomment-123"),
                         "https://api.github.com/repos/eliorpom-cmd/antipode/issues/comments/123")
        self.assertIsNone(preflight.api_url("https://evil.example/issues/9#issuecomment-1; rm -rf ~"))

    def test_prompt_has_no_placeholder_left(self):
        prompt = preflight.fill_prompt({
            "issue": 9, "central_repo": "eliorpom-cmd/antipode", "fork": "bob/app", "target_repo": "alice/app",
            "base": "main", "start_sha": "a" * 40, "model": "opus", "ceiling_usd": "$12.00",
            "frozen_api": "https://api.github.com/repos/eliorpom-cmd/antipode/issues/comments/1", "relay_note": ""})
        self.assertNotRegex(prompt, r"\{[a-z_]+\}")
        self.assertNotIn("GitHub tools (", prompt)
        self.assertIn("curl -s https://api.github.com/", prompt)
        self.assertIn("Antipode #9:", prompt)

    def test_session_gets_no_github_tools(self):
        for name in ("mcp__github__*", "mcp__claude-code-remote__*"):
            self.assertIn(name, preflight.DISALLOWED_TOOLS)

    def test_new_bot_account_is_trusted(self):
        comments = [{"author": {"login": "antipode-bot"}, "body": '<!-- ats:record {"event":"claim"} -->'}]
        self.assertEqual([r for r, _ in preflight.bot_records(comments)], [{"event": "claim"}])
        self.assertEqual(fetch_review.records(comments), [{"event": "claim"}])


class ReviewQueueTest(unittest.TestCase):
    """19/12: reviews are spread, so 100 new requests don't all wait behind the 2 oldest."""
    SHA = "a" * 40

    def issue(self, number, reviews=(), author="req", body="text"):
        bot = lambda rec: {"author": {"login": "antipode-bot"},
                           "body": "x\n\n<!-- ats:record " + json.dumps(rec) + " -->"}
        comments = [bot({"event": "scan_ok", "repo": "req/app", "sha": self.SHA,
                         "body_hash": fetch_review.body_hash(body)})]
        comments += [bot({"event": "review", "by": by, "sha": self.SHA, "verdict": v}) for by, v in reviews]
        return {"number": number, "title": f"#{number}", "body": body, "author": {"login": author},
                "labels": [{"name": "review"}], "comments": comments,
                "createdAt": f"2026-12-{number:02d}T00:00:00Z"}

    def numbers(self, user, issues, trusted=frozenset({"elior"}), limit=2):
        return [e["number"] for e in fetch_review.queue(user, limit, issues=issues, trusted=set(trusted))]

    def test_untrusted_donor_skips_requests_waiting_for_a_trusted_reviewer(self):
        issues = [self.issue(1, [("ann", "ok")]), self.issue(2, [("bob", "ok"), ("cid", "ok")]),
                  self.issue(3), self.issue(4)]
        self.assertEqual(self.numbers("dan", issues), [3, 4])

    def test_one_missing_approval_after_a_trusted_one_comes_first(self):
        issues = [self.issue(1), self.issue(2, [("elior", "ok")])]
        self.assertEqual(self.numbers("dan", issues), [2, 1])

    def test_trusted_reviewer_sees_first_what_their_approval_lists(self):
        issues = [self.issue(1), self.issue(2, [("ann", "ok")]), self.issue(3, [("bob", "ok"), ("cid", "ok")])]
        self.assertEqual(self.numbers("elior", issues, limit=10), [2, 3, 1])

    def test_skips_own_reviews_own_requests_and_edited_bodies(self):
        edited = self.issue(3)
        edited["body"] = "changed"
        issues = [self.issue(1, [("dan", "refuse")]), self.issue(2, author="dan"), edited, self.issue(4)]
        self.assertEqual(self.numbers("dan", issues), [4])

    def test_issue_with_100_comments_is_read_again_in_full(self):
        listed = {"number": 7, "comments": [{"body": str(i)} for i in range(100)]}
        calls = []
        real = fetch_review.gh_json
        fetch_review.gh_json = lambda *a: calls.append(a) or {"comments": [{"body": "all"}] * 150}
        try:
            self.assertEqual(len(fetch_review.full_comments(listed)), 150)
            self.assertEqual(len(fetch_review.full_comments({"number": 8, "comments": [{}] * 99})), 99)
        finally:
            fetch_review.gh_json = real
        self.assertEqual(len(calls), 1)

    def test_limit_is_capped(self):
        issues = [self.issue(n) for n in range(1, 15)]
        self.assertEqual(len(self.numbers("dan", issues, limit=50)), fetch_review.QUEUE_MAX)
        self.assertEqual(len(self.numbers("dan", issues, limit=0)), 1)


class CheckCiTest(unittest.TestCase):
    def write(self, folder, name, text):
        wf = os.path.join(folder, ".github", "workflows")
        os.makedirs(wf, exist_ok=True)
        with open(os.path.join(wf, name), "w") as f:
            f.write(text)

    def test_flags_target_that_checks_out_pr_code(self):
        with tempfile.TemporaryDirectory() as d:
            self.write(d, "pwn.yml", """on: pull_request_target
jobs:
  test:
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - run: npm test
""")
            self.write(d, "label.yml", "on:\n  pull_request_target:\njobs:\n  l:\n    steps:\n      - uses: actions/labeler@v5\n")
            self.write(d, "tests.yml", "on: pull_request\njobs:\n  t:\n    steps:\n      - run: git checkout ${{ github.head_ref }}\n")
            self.write(d, "old.yml", "# on: pull_request_target\non: push\njobs:\n  t:\n    steps:\n      - run: echo ${{ github.head_ref }}\n")
            self.write(d, "gh.yaml", "on: [pull_request_target]\njobs:\n  t:\n    steps:\n      - run: gh pr checkout ${{ github.event.number }}\n")
            result = check_ci.scan(d)
        self.assertEqual([r["file"] for r in result["risky"]],
                         [".github/workflows/gh.yaml", ".github/workflows/pwn.yml"])
        self.assertEqual(result["risky"][1]["lines"], [7])
        self.assertEqual(result["target_only"], [".github/workflows/label.yml"])

    def test_no_workflows(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(check_ci.scan(d), {"risky": [], "target_only": []})


class SharedScriptsTest(unittest.TestCase):
    """The central repo's Actions and the plugin both ship these scripts; they must not drift."""

    def test_copies_identical(self):
        central = os.path.join(ROOT, "scripts")
        for name in ("parse_request.py", "count_tokens.py"):
            with open(os.path.join(SCRIPTS, name)) as a, open(os.path.join(central, name)) as b:
                self.assertEqual(a.read(), b.read(), f"{name} differs between plugin and central repo")



class EnableAutoUpdateTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")

    def write(self, data):
        with open(self.path, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def read(self):
        with open(self.path) as f:
            return json.load(f)

    def test_adds_entry_and_keeps_the_rest(self):
        self.write({"model": "opus", "statusLine": {"type": "command", "command": "x"}})
        r = enable_autoupdate.enable(self.path)
        self.assertEqual(r["status"], "enabled")
        d = self.read()
        self.assertEqual(d["model"], "opus")
        self.assertEqual(d["statusLine"]["command"], "x")
        entry = d["extraKnownMarketplaces"]["antipode"]
        self.assertIs(entry["autoUpdate"], True)
        self.assertEqual(entry["source"], {"source": "github", "repo": "eliorpom-cmd/antipode"})
        with open(r["backup"]) as f:
            self.assertNotIn("extraKnownMarketplaces", json.load(f))

    def test_existing_entry_keeps_its_source(self):
        self.write({"extraKnownMarketplaces": {"antipode": {"source": {"source": "directory", "path": "/x"}},
                                               "other": {"source": {"source": "github", "repo": "a/b"}}}})
        self.assertEqual(enable_autoupdate.enable(self.path)["status"], "enabled")
        d = self.read()["extraKnownMarketplaces"]
        self.assertEqual(d["antipode"]["source"]["path"], "/x")
        self.assertNotIn("autoUpdate", d["other"])

    def test_already_on_and_user_choice(self):
        self.write({"extraKnownMarketplaces": {"antipode": {"source": {}, "autoUpdate": True}}})
        self.assertEqual(enable_autoupdate.enable(self.path)["status"], "already_on")
        self.write({"extraKnownMarketplaces": {"antipode": {"source": {}, "autoUpdate": False}}})
        self.assertEqual(enable_autoupdate.enable(self.path)["status"], "off_by_user")
        self.assertIs(self.read()["extraKnownMarketplaces"]["antipode"]["autoUpdate"], False)

    def test_never_overwrites_invalid_json(self):
        self.write("{ not json")
        self.assertEqual(enable_autoupdate.enable(self.path)["status"], "invalid_json")
        with open(self.path) as f:
            self.assertEqual(f.read(), "{ not json")
        self.write("[]")
        self.assertEqual(enable_autoupdate.enable(self.path)["status"], "invalid_json")

    def test_missing_file_is_created(self):
        r = enable_autoupdate.enable(self.path)
        self.assertEqual(r["status"], "enabled")
        self.assertIsNone(r["backup"])
        self.assertIs(self.read()["extraKnownMarketplaces"]["antipode"]["autoUpdate"], True)


class ReadUsageWaitTest(unittest.TestCase):
    def test_wait_picks_up_a_cache_written_meanwhile(self):
        import threading
        import time as _time
        cache = os.path.join(tempfile.mkdtemp(), "usage.json")
        data = {"captured_at": int(_time.time()),
                "rate_limits": {"seven_day": {"used_percentage": 40, "resets_at": int(_time.time()) + 3600}}}

        def later():
            _time.sleep(1)
            with open(cache, "w") as f:
                json.dump(data, f)
        threading.Thread(target=later).start()
        out = subprocess.run([sys.executable, os.path.join(SCRIPTS, "read_usage.py"), "--cache", cache,
                              "--wait", "10"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertEqual(json.loads(out.stdout)["weekly_used_pct"], 40.0)

    def test_wait_gives_up(self):
        out = subprocess.run([sys.executable, os.path.join(SCRIPTS, "read_usage.py"), "--cache",
                              "/nonexistent/usage.json", "--wait", "1"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertEqual(json.loads(out.stdout), {"error": "no_cache"})

if __name__ == "__main__":
    unittest.main()


class ChangelogTest(unittest.TestCase):
    """Each plugin version ships with notes: the Release workflow copies them into the GitHub release."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import release_notes
        self.rn = release_notes

    def test_current_version_has_notes(self):
        version = self.rn.plugin_version()
        with open(self.rn.CHANGELOG, encoding="utf-8") as f:
            self.assertTrue(self.rn.section(f.read(), version), f"CHANGELOG.md needs a section for {version}")

    def test_section_stops_at_the_next_version(self):
        text = "# Changelog\n\n## 1.2.0 (2026-01-02)\n\n- new\n\n## 1.1.0 (2026-01-01)\n\n- old\n"
        self.assertEqual(self.rn.section(text, "1.2.0"), "- new")
        self.assertEqual(self.rn.section(text, "1.1.0"), "- old")

    def test_missing_or_empty_section_is_none(self):
        text = "## 1.2.0 (2026-01-02)\n\n## 1.1.0\n\n- old\n"
        self.assertIsNone(self.rn.section(text, "1.2.0"))
        self.assertIsNone(self.rn.section(text, "1.3.0"))
        self.assertIsNone(self.rn.section(text, "1.1"))  # no prefix match: 1.1 is not 1.1.0

    def test_script_prints_the_notes(self):
        out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "release_notes.py"), "notes"],
                             capture_output=True, text=True, check=True).stdout
        self.assertTrue(out.strip().startswith("- "))
