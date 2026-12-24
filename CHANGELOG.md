# Changelog

To install one exact version instead of the newest, use the command under that version.

## 0.6.2: plainer wording, Gemini, word-by-word comparison, docs
**Plainer wording**
- Plain words on screen: "Topic: X · Round 3", "Didn't answer this round", round headers without jargon.
- Inside Cockpit, hints show the `/command` you'd type, not `cockpit ...`.
- A new `/help` screen, grouped by what you want to do.

**Comparing and judging**
- `/compare` compares now; `/compare auto off|on` sets the automatic comparison.
- `/judge grok --default` makes a judge the choice for every topic.
- Gemini is left out of the judge choices while it's off.

**Settings and the menu**
- `/reader off` and `/guide off` are remembered next time.
- Slash commands typed in the after-round menu (`/read`, `/saved`, `/mute` ...) run, then the menu comes back.

**Gemini**
- Gemini now uses Google's official Gemini CLI (`brew install gemini-cli`, "Sign in with Google") instead of Antigravity.
- Its sign-in is read from its own settings, and an API-key setup is blocked.
- An old settings file that named Antigravity switches automatically.
- Still off by default, and not yet tried with a real Google sign-in.

**Reader page**
- Compare any two answers word by word: red only in the first, green only in the second.

**First run and settings**
- The first `cockpit` saves the settings file and shows which AIs are ready and how to fix the rest.
- `cockpit status` shows the exact instruction every AI gets and the judge in use.
- The settings template now lists every option (`web_search`, `billing_check`, `cli_path`, `keep_env`, `file_lock`, ...).

**Docs and packaging**
- README rewritten around the one-line `uv` install and daily use.
- Engineering brief, architecture, review and status docs corrected.
- Codex install hint now uses `brew install --cask codex`.
- Packaging: version ceilings on dependencies, and project links.

181 tests.

## 0.6.1: fixes from a full review
Install exactly this version: `uv tool install --reinstall --python 3.12 "llm-cockpit @ https://github.com/szsz26/Multi-llm-system-prompt-interface-/archive/96fccba55245ee2cec54bb1aa78ab1b364bddd3c.zip"`

**In the after-round menu**
- Ctrl-C now returns you to the prompt instead of closing Cockpit.
- Mistakes and errors stay on screen.
- An unsent message is kept for reuse.
- `j` keeps the current comparison until a new one succeeds.
- The judge is never re-run just because you made a typo.
- New: `c` compares now; under option 4, `0` skips an AI for the next round.

**At the prompt**
- Topic names with spaces work (`/chat use my topic`), and so do apostrophes in `/search`. `/show 3` works too.
- `quit` and `exit` work without a slash.
- A stray single key is never sent to every AI.
- Ctrl-C asks before leaving.

**Answers and comparisons**
- A pasted Perplexity answer, `/retry` and `/rerun` refresh the saved page, and offer a new comparison when the answers changed.
- Switching topic opens that topic's reader page.

**Perplexity**
- Asking Perplexity again before pasting no longer leaves it stuck as "waiting" forever.
- `/paste perplexity --skip` gives up on an answer.
- A wait on one branch no longer blocks another.

**Stop**
- Stop and timeouts end the AI tool and everything it started, such as npm's Codex launcher.

**Claude**
- An answer that used all its web-search steps is kept and marked as cut short.
- If Claude reports it would bill an API key (e.g. a key in its settings file), the run stops at once.

**ChatGPT (Codex)**
- The file lock is now proven automatically, once per Codex version. ChatGPT is blocked if the lock is open, or not yet confirmed.
- The check has a built-in control, so a reply that ran nothing can't pass.
- Only feature switches that this Codex knows are used.

**Other**
- `doctor --live` no longer pings an app that isn't confirmed to be on your subscription.
- Unexpected judge errors are recorded, not crashes.
- Clearer errors: codes are matched as whole numbers, the end of the error output is kept, and output-format changes are named.
- Deleted chats disappear from search.
- Restore refuses while a round runs or when a backup is from a newer Cockpit, and reopens the database afterwards.
- Perplexity API keys are removed from AI tools' environments, and leftover prompt files are cleaned up.

**Tests**
- 176 tests.
- Every test runs in its own empty home folder.
- New tests drive the real shell through a pseudo-terminal.

## 0.6.0: safety, reliability, history
Install exactly this version: `uv tool install --reinstall --python 3.12 "llm-cockpit @ https://github.com/szsz26/Multi-llm-system-prompt-interface-/archive/ade2e84345cac7324b8aaa754833abc955ade13a.zip"`

- **ChatGPT (Codex) can no longer read your files.**
  - Codex's "read-only" mode still let it read any file on the computer (checked live). It now runs with a file lock: only its own empty folder and system files.
  - Its browser, computer-control, apps and plugin features are off.
  - `cockpit doctor --live` proves the lock on your computer.
- **Billing guard:**
  - Before every subscription run, and every judge run, Cockpit checks that the app is signed in with your plan. If it's signed in with an API key, or its status can't be read, the run is blocked.
  - API keys and redirect settings for every vendor are removed from each app's environment.
  - Codex is pinned to OpenAI's own service.
- **Reader page safety:**
  - AI-written pages carry their own lockdown, which holds even when the file is opened directly.
  - Drawings are cleaned of scripts.
  - Web images load only when you click them.
  - Fixed a `<header>`/`<head>` mix-up.
- **Clean retries:** after a failed or stopped answer, Cockpit replays its own record instead of resuming the AI's possibly half-finished session.
- **History:**
  - Saved copies moved from Documents (which may sync to iCloud) to a private folder next to the database. Old copies are moved once.
  - Daily, pre-upgrade and pre-restore backups, each checked for damage.
  - `cockpit backup`, `cockpit backup list` and `cockpit restore`.
  - Optional `backup_copy_to` folder (e.g. Google Drive).
  - `/search` across all projects and chats.
- **Judging:**
  - `/judge <AI>` per chat.
  - `j` after a round compares again with another judge.
  - Perplexity can judge by copy and paste (`cockpit judgment ID`).
  - `/compare off|on`.
- **Same instruction for every AI:** the visible "answer like your chat app" line now also reaches Gemini's tool and the Perplexity copy-paste text.
- `docs/STATUS.md` lists what is live-tested, mock-tested, unverified and deferred.
- 160 tests.

## 0.5.0
- Reader page: answers formatted like a chat app, with tables, math, code, and artifacts (pages, diagrams, drawings, documents) in sandboxed frames.
- The visible `chat_style` instruction.
- "OpenAI" renamed to ChatGPT.

## 0.4.x
- After every round you choose what each AI gets next.
- Pasted text stays one prompt.
- Clean screen with the options.
- Readable autosave.

## 0.3.x
- First release with Claude, ChatGPT (Codex), Grok and Perplexity lanes.
- Rounds, branches, attempts.
- Blind judge and feedback packets.
- Paid API guard.
