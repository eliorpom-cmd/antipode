# Changelog

What changed in the Antipode plugin, newest first. Each version also has a
[GitHub release](https://github.com/eliorpom-cmd/antipode/releases) from 0.5.7 on: watch the repository's
releases to be told when one ships. Auto-update installs new versions by itself (on since 0.5.5); to
update by hand, see [SECURITY.md](SECURITY.md#update-your-plugin).

## 0.5.9 (2026-12-19)

- `give` first checks whether any request is ready to take or waiting for review. When there is none,
  it says so before setting up anything or asking for a cap.
- Reviews are spread across waiting requests: your review goes where it moves a request forward,
  instead of every donor reviewing the same two oldest ones. Trusted reviewers can review up to 10 at once.
- Windows: the scripts read and write UTF-8, so an emoji or an arrow in a request no longer stops
  `give` or a review; they find `gh` right after it was installed; the usage status line skips the
  Microsoft Store's placeholder `python3`; a repository with file names Windows can't store is left
  to another reviewer with a clear reason.
- `give` waits up to 12 minutes for the bot's answer to `/claim` when GitHub is busy, instead of
  moving on after 2. Bot: fewer GitHub calls per command (one edit for labels and assignees).
- No Python? Antipode offers to install it (winget on Windows, Homebrew on macOS).
- A GitHub account under 30 days old can prepare its request now: it is saved on your computer and
  posted by `/antipode:ask` once the account is old enough.
- The first tour, run right after the install, finds the installed scripts.

## 0.5.8 (2026-12-18)

- The `/antipode:start` checklist and tour are shown in your language too.
- `give` tells you before the review when fewer than 3 requests are ready to take, so you can stop there.

## 0.5.7 (2026-12-18)

- No GitHub CLI? Antipode offers to install it and signs you in through the browser, without leaving the chat.
- `give` asks you to confirm your spending cap before anything else runs, the review included.
- `give` checks auto mode, your fork and the Claude GitHub app before claiming a request, so a setup
  problem no longer locks someone's request for 45 minutes.
- `ask` waits for the bot's first check, fixes a refused request with you on the spot, then shows the
  steps left and how long they usually take.
- A private project can be made public from `ask` or `start`, after a check of its whole history for
  secrets (deleted ones included).

## 0.5.6 (2026-12-18)

- Antipode speaks your language. Everything posted to GitHub stays in English for donors everywhere.
- The age of your GitHub account is checked first: posting needs 30 days, reviewing and giving 90.
- Bot: waits and tries again when GitHub's rate limit is reached, instead of failing.

## 0.5.5 (2026-12-18)

- Auto-update turns on by itself at your first Antipode command (an explicit "off" is left alone).
- `give` no longer asks you to reload after setting up the usage status line.

## 0.5.4 (2026-11-30)

Security follow-ups to the three advisories of 0.5.3.

- A request whose agent configuration can't be read is refused when it is posted.
- Configuration that can start programs (`.mcp.json`, hooks) must be identical to the reviewed version.
- Commands left waiting are picked up again by the bot.
- Plugins older than 0.5.4 can no longer review or claim.

## 0.5.3 (2026-11-30)

Security fixes, reported by nik-kl:
[GHSA-f8wv-jgjq-7p33](https://github.com/eliorpom-cmd/antipode/security/advisories/GHSA-f8wv-jgjq-7p33),
[GHSA-4vq4-vmqp-75qj](https://github.com/eliorpom-cmd/antipode/security/advisories/GHSA-4vq4-vmqp-75qj),
[GHSA-4c2q-9985-9rhg](https://github.com/eliorpom-cmd/antipode/security/advisories/GHSA-4c2q-9985-9rhg).

- A `.claude` folder that is a symbolic link or a submodule is refused.
- Preflight compares the whole fork with the reviewed version, not only the changes.
- Unknown slash comments no longer block the commands after them.

## 0.5.2 (2026-11-29)

- Bot: no pull request when a delivery changes a workflow file the request doesn't name.

## 0.5.1 (2026-11-29)

- No illegal work: `ask` stops, reviewers refuse it, donor sessions flag it, and the form has a checkbox.

## 0.5.0 (2026-11-28)

- Comments are signed with the plugin version, so the bot can tell outdated plugins to update.

## 0.4.2 (2026-11-28)

- Reviewers refuse work the Linux cloud session can't build or check (Xcode, devices…); `ask` warns first.

## 0.4.1 (2026-11-27)

- Cloud sessions are named "Antipode · #n · repo" and end with a one-line message for phone notifications.

## 0.4.0 (2026-11-27)

- Security: donor sessions run without GitHub tools and report through their last commit; the bot
  opens the pull request.

## 0.3.5 (2026-11-27)

- An expired claim is free at once; renamed donors stay one person; donors push their branch before working.

## 0.3.4 (2026-11-26)

- Security: donor-side fix for GitHub tools in cloud sessions (Claude GitHub app on select repositories).

## 0.3.3 (2026-11-26)

- `ask` warns when the repository's CI runs pull request code with its secrets.

## 0.3.2 (2026-11-26)

- Clearer request checks: other heading levels accepted, the exact heading to fix named; `ask` can edit a request.

## 0.3.1 (2026-11-25)

- `give`: "pick for me".

## 0.3.0 (2026-11-25)

- Public launch: `/antipode:start` tour, no beta gate.
