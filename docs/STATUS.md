# LLM Cockpit: feature status (v0.6.2)

How to read this:

| Label | Meaning |
|---|---|
| **live-tested** | run for real with the owner's subscriptions |
| **mock-tested** | covered by the automated tests (fake AIs, no network) |
| **unverified** | built but not yet run for real |
| **blocked** | waiting on something outside Cockpit |
| **deferred** | planned for a later release |

The test suite has 181 tests, collected and passing with `pytest`. It needs no network or accounts and costs nothing, and each test runs in its own empty home folder.

## Roadmap phase 1: security, billing, reliability, history

| Feature | Status | Notes |
|---|---|---|
| Separate conversation per AI, with Cockpit's copy as the source of truth | live-tested | |
| Rounds, attempts kept, a failed rerun never replaces a good answer | mock-tested | Also seen live |
| Edit an old prompt to start a branch | mock-tested | Includes lanes that skipped or failed before the fork |
| After a failure, stop resuming the AI's own session and replay instead | mock-tested | New in 0.6.0 |
| Two Cockpit windows on one database | mock-tested | Compare-and-swap inside `BEGIN IMMEDIATE`; race test |
| No paid API by default: hard cap, per-run approval, no fallback | mock-tested | |
| Sign-in check before every subscription run and judge run | mock-tested, live-tested | Blocks API-key or signed-out apps |
| API keys and redirect settings removed for every vendor | mock-tested | `keep_env` exempts names for unusual setups |
| ChatGPT (Codex) file lock | live-tested here (Linux) | Run `cockpit doctor --live` on the Mac to prove it there |
| Codex extras switched off (browser, computer use, apps, plugins) | live-tested | |
| Reader page safety | mock-tested, live-tested | Lockdown inside each artifact file, cleaned drawings, click-to-load images |
| Private save folder, moving old copies out of Documents | mock-tested | |
| Daily, pre-upgrade and pre-restore backups; integrity check; restore | mock-tested | |
| Optional backup copy to a chosen folder (e.g. Google Drive) | mock-tested | Off by default |
| Search across all history (SQLite FTS5) | mock-tested | Falls back to plain search if FTS5 is missing |
| Error types from structured fields first, keywords second | partial | Codex and Grok read structured events; keyword fallback stays |
| Encryption at rest | deferred | Files are private to your user account (0600 / 0700) |

## New in 0.6.1 and 0.6.2

| Feature | Status | Notes |
|---|---|---|
| Ctrl-C, typos and errors in the after-round menu return to the prompt; an unsent message is kept | mock-tested | Pseudo-terminal tests |
| Topic names with spaces; `quit` without a slash; stray keys never sent | mock-tested | |
| Stop ends the AI app and everything it started (process group) | mock-tested | Fake npm-style launcher with a child |
| Perplexity can't get stuck waiting; `/paste perplexity --skip` | mock-tested | |
| Claude: answers that used all search steps are kept; an API-key setup stops the run at once | mock-tested, live-tested | `apiKeySource` checked live as `none` |
| ChatGPT file lock proven automatically once per Codex version, fail-closed | mock-tested | Live check on the Mac: `cockpit doctor --live` |
| Word-by-word comparison of two answers on the reader page | mock-tested, browser-checked | |
| Plain wording; `/compare`, `/compare auto off`; `/judge X --default`; remembered `/reader` and `/guide` | mock-tested | |
| First-run welcome showing which AIs are ready | mock-tested | |
| Safer restore; deleted topics leave search | mock-tested | |
| Version tags on GitHub | blocked | This cloud session can push branches but not tags; each release's commit link is in the changelog |

## Comparison and judging

| Feature | Status | Notes |
|---|---|---|
| Free local comparison after every round | mock-tested, live-tested | |
| Automatic blind AI comparison after every round | live-tested | `/compare off` to switch off |
| Choose the judge per chat (`/judge`), re-compare with another (`j`) | mock-tested | |
| Perplexity as a copy-and-paste judge | mock-tested | |
| Mandatory challenge section, source-independence counts | mock-tested | |
| You choose what each AI gets next (just your message / + comparison / + all answers, per AI) | mock-tested, live-tested | |

## Providers

| Lane | Status | Notes |
|---|---|---|
| Claude (Claude Code CLI) | live-tested | Subscription sign-in |
| ChatGPT (Codex CLI) | live-tested | ChatGPT plan; Codex is a coding agent, not the ChatGPT app |
| Grok (Grok Build CLI) | live-tested | grok.com plan; it searches X on its own |
| Perplexity | mock-tested | Copy and paste in your own browser; the site is never automated |
| Gemini (Google's Gemini CLI) | unverified | Off by default. Flags and output checked against gemini-cli 0.74.1; its sign-in (Google account vs API key) is read from its settings file and API keys are blocked. Not yet tried with a real Google sign-in |
| Same visible instruction to every AI (`chat_style`) | mock-tested | Gemini and Perplexity get it marked at the top of the message |

## Reading and saving

| Feature | Status | Notes |
|---|---|---|
| Reader page: tables, code, math, artifacts, comparison box, side by side | live-tested | |
| Readable copies `<topic>.md` and `<topic>.html` | mock-tested | |

## Later phases

| Feature | Status | Notes |
|---|---|---|
| Browser chat app (type and read on one page, per-AI controls, branches) | deferred | v0.7 |
| Pick arguments or evidence per AI, a different instruction per AI, catch-up summaries, reasoning ledger, compact checkpoints, delta view | deferred | v0.8 |
| File attachments, Google Drive as a source, project brief for the team's AI apps | deferred | v0.9 |
| Remote access (phone, other laptop) over a private network | deferred | |
| Obsidian second brain | deferred | The memory interface exists |

## Known limits
- AI-generated pictures are not available through these command-line tools on a subscription. Diagrams, charts and drawings written as code do work.
- The reader page loads three display libraries from cdnjs: code colours, math and diagrams. No conversation content is sent to it.
- Each company's terms for driving its official app from another program can change. Re-check them at each release.
