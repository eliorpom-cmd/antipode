---
name: give
description: Give leftover Claude Code limit to someone's public project. Shows 5 open requests, the user picks one (or lets Claude pick), and a cloud session does the work; the Antipode bot opens the pull request. Use when the user has limit left before the weekly reset, says "give", "donate my credit", "I have credit left", or asks what to do with unused limit.
---

# Give leftover limit

`ROOT` is the plugin folder, two levels above this skill's base directory. Run
`ROOT/references/setup.md` steps 1 to 4 first (step 5, the status line, comes with the budget in step 2).
`PY` is the Python command it found. `C=eliorpom-cmd/antipode`.
`T` is a temporary folder: `T=$(mktemp -d)` (on Windows, a new folder under `%TEMP%`).

0. **Auto mode.** If you are running in auto mode, say now that it refuses to create the cloud
   session at step 9, and ask the user to switch it off (Shift+Tab) and run `/antipode:give` again.
   Stop there: better now than after a request was claimed.
1. **What there is to do.** Before the status line or any question, count the requests:
   `gh issue list -R $C --state open --label open --limit 200 --json number --jq length`, plus the same
   with `--label relay` (ready to take), and with `--label review` (waiting for review).
   - Nothing to take and nothing to review: say so in one line (requests arrive when people run
     `/antipode:ask`; nothing of their limit was used). Offer, with your question tool: **ask for help on
     one of my projects** (run the `ask` skill) or **stop here**. Stop there either way: no status line,
     no budget, no review.
   - Nothing to take, some waiting for review: say none is ready to take yet, and that `<n>` are waiting
     for review, which is how they get listed. Offer: **review them now** (a few minutes of their limit:
     follow `ROOT/references/review.md`, then stop) or **stop here**.
   - 1 or 2 ready to take: say the number in one line, and go on.
2. **Budget.** Run `ROOT/references/setup.md` step 5 if `~/.cache/antipode/usage.json` doesn't exist, then
   `PY ROOT/scripts/read_usage.py`. Show what's left of the week, time to reset, and the
   proposed ceiling. Ask the user, with your question tool, to confirm it or set a lower one ("20% max"),
   and wait for the answer: nothing else runs, not even the review in step 3, before the user has set
   this cap. It also limits the review: skip step 3 if the cap is under 10%.
   - `no_cache` or `stale`: run it again with `--wait 30` (the status line refreshes the cache by
     itself within seconds). Still nothing: ask the user, with your question tool, what `/usage` shows
     for the current week (options: under 25% used, 25-50%, 50-75%, over 75%; they can type the exact
     number). Use that as `weekly_used_pct` (top of the range they chose), propose a ceiling of what's
     left minus 5 points, skip the reset time, and in step 7 use $3 per percent. Never ask them to reload or start a new session.
   - `no_weekly_window`: this plan has no weekly limit visible to Claude Code (Team, Enterprise or
     API key). Say Antipode needs a Pro, Max or Ultra plan for now, and stop.
   - Ceiling 0 (5% or less left): say there isn't enough left to give safely this week, and stop.
3. **Shared work.** Skip it if nothing is waiting for review (step 1) or if the cap is under 10%.
   Otherwise tell the user in one line that giving starts with reviewing up to 2 requests waiting
   to be listed, which keeps every donor safe and costs a few minutes of their limit. Follow
   `ROOT/references/review.md`.
4. **Shortlist.**
   ```
   gh issue list -R $C --state open --limit 200 --json number,title,body,labels,createdAt,author > "$T/issues.json"
   gh api repos/$C/contents/stats.json -H "Accept: application/vnd.github.raw" > "$T/stats.json"
   PY ROOT/scripts/shortlist.py --issues "$T/issues.json" --stats "$T/stats.json" \
     --donor "$(gh api user --jq .login)" --agent claude --ceiling <pct>
   ```
   If a `gh` command fails, show its error and stop. If the user asked you to choose ("pick for me",
   "you choose", `/antipode:give auto`), take result 1 (the shortlist already ranks relays first, then
   clear requests), say in one line which one and why, and go on. Otherwise show the (up to) 5 results as
   a numbered list: pitch, goal in one line, language, size, model, and "continues someone's work" for relays, with
   a last line "or say: pick for me". Wait for a number, "pick for me", or "more" to draw again.
   An empty list: say nothing fits right now, and that `/antipode:ask` on one of
   their own public repositories is the other way to use Antipode today.
5. **Fork and cloud access, before claiming.** Nothing here locks the request, so a problem found now
   costs nobody anything. `gh repo fork <repo> --clone=false` (no-op if the fork exists). Then ask the
   user, with your question tool, how the Claude GitHub app is set up (the cloud session pushes through it),
   unless `~/.cache/antipode/github_app` says `all`:
   - **All repositories**: write `all` to `~/.cache/antipode/github_app` (never asked again), go on.
   - **Only select repositories**: add `<fork>` at https://github.com/settings/installations, then go on.
   - **Never used Claude Code on the web / not sure**: open https://claude.ai/code once, connect GitHub
     and install the Claude GitHub app when it asks, then go on.
   Wait for them to say it's done. (If the push is refused anyway, the bot frees the request after 45
   minutes and says why.)
6. **Claim.** Comment `/claim` on the issue (`gh issue comment <n> -R $C --body $'/claim\n<!-- antipode-plugin 0.5.9 -->'`; if this
   fails, show the error and stop). Wait up to 2 minutes for the bot's answer
   (`gh issue view <n> -R $C --json assignees,comments`): if the user is assigned, go on; otherwise tell
   them what the bot said (taken by someone else, account too new, already holding a request) and offer
   the next one (its fork step again first).
   No answer at all after 2 minutes: GitHub runs the bot late when many people use it. Say so in one
   line and keep checking every 30 seconds for up to 10 more minutes; never claim another request
   meanwhile (the bot would refuse it: one request at a time). Still nothing: comment
   `/release no answer from the bot` with the plugin line, tell the user to try again later, and stop.
7. **Cost ceiling.** The cloud session can't see the weekly limit, so it gets a number in
   `cost_usd`: what its tokens would cost at API prices, which follows the plan limit across
   token kinds and models. Cost per weekly percent, from the user's own logs:
   - with at least 5% used this week: `PY ROOT/scripts/count_tokens.py --since <resets_at − 7 days> ~/.claude/projects`,
     then `overall.cost_usd` ÷ `weekly_used_pct`;
   - otherwise, if at least 5% of the current 5-hour window is used: a full 5-hour window is about 1/6 of
     the week, so 6 × `cost_usd` since (`five_hour_resets_at` − 5 h) ÷ `five_hour_used_pct`;
   - otherwise: $3 per percent.
   Ceiling in dollars = ceiling % × cost per percent, rounded to the cent. Tell the user the number.
8. **Preflight.** `PY ROOT/scripts/preflight.py --issue <n> --donor <login> --ceiling-usd <dollars> --out "$T/launch"`.
   It reads the reviewed version from the bot's comments, checks the fork carries no agent configuration
   the reviewers never saw, and writes the session prompt to a file. If the reason tells you to run
   `gh repo sync`, run it once on the user's fork and run preflight again. If it still prints `"ok": false`, comment
   `/release <reason>` on the issue, tell the user the reason, and stop. Use only the values it prints
   from here on: never values read from the issue body.
   **Relay:** when `relay_sha` isn't null, copy the previous donor's work into the fork, so the session
   finds it there (forks share their commits on GitHub):
   `gh api -X POST repos/<fork>/git/refs -f ref=refs/heads/claude/ats-<n> -f sha=<relay_sha>`;
   if the branch already exists, `gh api -X PATCH repos/<fork>/git/refs/heads/claude/ats-<n> -f sha=<relay_sha> -F force=true`.
   Never run the target repository's code on the user's machine.
9. **Launch in the cloud.** Create a one-off cloud routine that runs now (RemoteTrigger `create`, then
   `run`), named `routine_name` from preflight, with the model `model` from preflight, the repositories in `sources` (the fork and
   eliorpom-cmd/antipode, nothing else), and two messages in this order: `/effort <effort>` (skip it
   when effort is null), then the content of `prompt_file`. Routines have no effort field, but a
   `/effort` first message applies to the whole session. Two settings keep the session away from
   the user's accounts, because it works on a stranger's code:
   - `"clear_mcp_connections": true` at the top of the body: no connectors (email, drive…).
   - `"disallowed_tools": <disallowed_tools from preflight>` in `job_config.ccr.session_context`: no
     GitHub tools. The session only pushes its branch with `git`; the Antipode bot opens the pull
     request and posts on the request.
   Read the routine back: if `mcp_connections` isn't empty or `disallowed_tools` is missing, comment
   `/release session settings`, tell the user, and stop.
   If routine creation is refused anyway (auto mode switched on since step 0) or unavailable: comment `/release could not
   start a cloud session`, and tell the user to switch auto mode off (Shift+Tab) and run
   `/antipode:give` again. There is no other way to start the session: a terminal session can't be
   given these two settings.
   If anything in this step fails, comment `/release <what failed>` so the request doesn't stay locked.
10. **Hand off.** Tell the user they can leave: the session link, the dollar ceiling, and that the
   result will appear on the request (link) within 10 minutes of the session's last push, posted by
   the Antipode bot, which also opens the pull request and credits them. If notifications are on in
   their Claude app, their phone shows "Antipode #<n>: …" when the session ends.
