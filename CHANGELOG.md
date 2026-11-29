# Changelog

## 0.6.0: safety, reliability, history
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
