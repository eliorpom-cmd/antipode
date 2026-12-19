# Setup (first run only)

`ROOT` below is the plugin folder: two levels above the skill's base directory. Right after the
install, before `/reload-plugins`, a skill may be followed from the repository instead: ROOT is then
the `installPath` of `antipode@antipode` in `~/.claude/plugins/installed_plugins.json`. Run the scripts
from there, never from a download of the repository.
`~/.claude` here means `$CLAUDE_CONFIG_DIR` when that variable is set.
The requests live in the public repository `eliorpom-cmd/antipode` (its issues). Write that name in
full in every command (`-R eliorpom-cmd/antipode`), never through a shell variable.
Everything uses the user's own `gh` login and their own subscription. Never ask for, read or
store Claude credentials.

**Language.** Talk to the user in the language they write to you in (if unsure, the language of
their Claude Code settings or system; English as a last resort): every message, question, list and
summary, including the bot's replies, which you translate when you show them. Everything that goes
to GitHub stays in English, because donors come from every country: the request (translate the
user's answers into it), comments, commit messages, branch names and pull requests. Show the user
what will be posted in their language first when they need to check it, then post the English text.

**Every comment you post** on `eliorpom-cmd/antipode` (`/claim`, `/review`, `/release`) ends with this
line, on its own line: `<!-- antipode-plugin 0.5.9 -->`. The bot reads it to know the plugin is up to date; it is
invisible on GitHub. Use `--body-file` (or a body with a real line break) so the line stays separate.

1. `gh auth status` must succeed. Many people arrive without the GitHub CLI: set it up with them
   rather than stopping.
   - `gh` missing: say in one line that Antipode talks to GitHub through it, and offer to install it.
     With a yes: macOS with Homebrew `brew install gh`; Windows `winget install --id GitHub.cli -e`
     (then use the full path `"C:\Program Files\GitHub CLI\gh.exe"` if `gh` isn't found yet);
     anything else, or a failed install: give https://cli.github.com and stop.
   - Not signed in: run `gh auth login --web --git-protocol https --hostname github.com </dev/null` in
     the background (it doesn't need a terminal: it prints a one-time code and a link, then waits until
     the user approves in the browser, up to 15 minutes). Read the code and the link from its output and
     show them to the user: "open the link, paste the code, approve". When the command ends, run
     `gh auth status` again. If it failed, tell the user to run `gh auth login` in a terminal and stop.
     Never ask for a token or a password in the chat.
   Then `gh api user --jq .created_at` gives the account's age. The bot refuses requests from
   accounts younger than 30 days, and reviews and claims from accounts younger than 90 days. Say it
   before any work, with the date the account gets there. In `give` or `review` under 90 days, stop
   there (nothing would be accepted). In `ask` under 30 days, offer to prepare the request now so it
   is ready on that date: sections 1 to 5 of `ask`, but section 5 saves the checked file as
   `~/.cache/antipode/requests/<owner>-<name>.md` instead of posting it (outside the repository, so it
   is never committed); then say to run `/antipode:ask` in that repository on that date to post it. In `start`, show it in the checklist
   and suggest only what the account can already do; under 30 days, that is preparing a request.
2. `gh api repos/eliorpom-cmd/antipode --silent` must succeed. If it fails, show the error in one
   line (GitHub unreachable, or a token without access to public repositories) and stop.
3. Python: try `python3 --version`, then `python --version`, then `py -3 --version` (Windows). The
   first that prints Python 3.9 or later is `PY`; use it for every script. None: say in one line that
   Antipode's scripts need it, and offer to install it. With a yes: Windows
   `winget install --id Python.Python.3.13 -e` (this session doesn't see it yet: use the full path
   `"$LOCALAPPDATA/Programs/Python/Python313/python.exe"` as `PY`); macOS with Homebrew
   `brew install python`; anything else, or a failed install: give https://www.python.org/downloads/
   and stop.
4. Auto-update: `PY ROOT/scripts/enable_autoupdate.py`. Third-party plugins don't update themselves
   by default, and security fixes ship as plugin updates, so this turns it on for the antipode
   marketplace (`autoUpdate` on its `extraKnownMarketplaces` entry in `~/.claude/settings.json`, after
   saving `~/.claude/settings.json.antipode-backup`). No question to ask. By `status`:
   - `enabled`: one line, "Auto-update turned on (turn it off in `/plugin` → Marketplaces → antipode)".
   - `already_on`: say nothing, except in `start`'s checklist.
   - `off_by_user`: the user turned it off on purpose. Leave it, say nothing.
   - `invalid_json`: settings.json isn't valid JSON. Say so in one line, suggest
     `/plugin` → Marketplaces → antipode → Enable auto-update, and go on. Never overwrite the file.
5. Give mode only, when `~/.cache/antipode/usage.json` does not exist. The weekly limit is only
   visible to a status line. Explain this in one sentence and ask permission to install a small
   status line script. With a yes:
   - Copy `ROOT/scripts/usage_statusline.sh` to `~/.config/antipode/statusline.sh` (a stable path
     that survives plugin updates) and make it executable. On Windows without `sh`, say the weekly
     limit can't be read automatically and ask the user to type what `/usage` shows instead.
   - Read `~/.claude/settings.json`. If it is missing, start from `{}`. If it isn't valid JSON, stop
     and tell the user; never overwrite it. Save a copy as `~/.claude/settings.json.antipode-backup`.
   - If `statusLine.command` already points to `antipode/statusline.sh`, change nothing. If there is
     another status line, save its command to `~/.config/antipode/next_statusline` so it keeps working.
   - Set `"statusLine": {"type": "command", "command": "~/.config/antipode/statusline.sh"}` and write
     the file back with the rest untouched.
   - To undo later: restore the backup, or put the saved command back.
   Claude Code reloads its settings by itself, so the new status line runs within seconds: go straight
   on with `PY ROOT/scripts/read_usage.py --wait 30` (no reload, no new message needed).
