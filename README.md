# LLM Cockpit

Ask Claude, ChatGPT, Grok, Perplexity (and optionally Gemini) the same question at once, using **your own subscriptions**. Each AI keeps its own separate conversation, Cockpit compares their answers for you, and you decide what each one sees next. It **never spends API money without your approval**.

```
YOUR QUESTION → EVERY AI ANSWERS ON ITS OWN → COMPARISON (who agrees, who differs, and why)
      → YOU CHOOSE WHAT EACH AI GETS NEXT → NEXT ROUND
```

- **What's tested and what isn't:** [docs/STATUS.md](docs/STATUS.md)
- **For engineers:** [docs/ENGINEERING_BRIEF.md](docs/ENGINEERING_BRIEF.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/REVIEW.md](docs/REVIEW.md)

## Install on a Mac (about 20 minutes, once)

Open the **Terminal** app (⌘ + Space, type Terminal, Enter). Paste each command and press Enter. None of them asks for your Mac password.

1. **Install `uv`**, which installs Cockpit and the right Python for it:
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
   Then **close Terminal and open it again**.
2. **Install Cockpit:**
   ```bash
   uv tool install --python 3.12 "llm-cockpit @ https://github.com/szsz26/Multi-llm-system-prompt-interface-/archive/refs/heads/llm-cockpit.zip"
   ```
3. **Install each AI's official app**, only the ones you use, then sign in with your normal account. A browser page opens for each sign-in.

   | AI | Install | Sign in |
   |---|---|---|
   | Claude | `curl -fsSL https://claude.ai/install.sh \| bash` | type `claude`, sign in, then `/exit` |
   | ChatGPT | `brew install --cask codex`, or the download in "ChatGPT without Homebrew" below | `codex login` |
   | Grok | `curl -fsSL https://x.ai/cli/install.sh \| bash` | `grok login` |
   | Perplexity | nothing: Cockpit opens Perplexity in your browser and you paste its answer back | be signed in at perplexity.ai |
   | Gemini *(off by default)* | `brew install gemini-cli` | type `gemini`, choose **Sign in with Google** |

   Close Terminal and open it again after installing, so it finds the new apps.
4. **Start Cockpit:**
   ```bash
   cockpit
   ```
   The first time, it saves its settings and shows which AIs are ready and what to do about any that aren't. `cockpit doctor` shows the same check any time. Running `cockpit doctor --live` once also proves on your computer that ChatGPT's tool can't read your files; it uses a little of your allowance.

**Update to the newest version** (your topics and history are kept, and a backup is made first):
```bash
uv tool install --reinstall --python 3.12 "llm-cockpit @ https://github.com/szsz26/Multi-llm-system-prompt-interface-/archive/refs/heads/llm-cockpit.zip"
```
`cockpit --version` shows which version you have. To install one exact release instead of the newest, use that release's commit link listed in [CHANGELOG.md](CHANGELOG.md).

**ChatGPT without Homebrew:** download OpenAI's Codex program directly:
```bash
mkdir -p ~/.local/bin && A=$([ "$(uname -m)" = arm64 ] && echo aarch64 || echo x86_64) && curl -fsSL "https://github.com/openai/codex/releases/latest/download/codex-$A-apple-darwin.tar.gz" | tar xz -C ~/.local/bin && mv ~/.local/bin/codex-$A-apple-darwin ~/.local/bin/codex
```

**If `cockpit doctor` says an app is "missing" but you installed it**, tell Cockpit where it is. In the settings file (`cockpit status` shows where it is), under that AI's section, add for example `cli_path = "~/.grok/bin/grok"`.

**Where your work is saved:** a private, non-syncing folder at `~/.local/share/cockpit/saved` (type `/saved` to open it). Backups are in `~/.local/share/cockpit/backups`.

**Windows (not yet tested):**
1. Install uv in PowerShell with `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`.
2. Run the same `uv tool install` command as above.
3. Install each AI's Windows app from its own website.

Everything should work, but pasting long text and stopping a running AI haven't been tried on Windows yet.

**Try it without any accounts** (practice AIs that give made-up answers):
```bash
cockpit --demo
```

## How a round works

**Perplexity, the one-click helper.** Perplexity has no approved way for programs to use a Pro subscription, and its terms forbid automating its website, so Cockpit never does:
1. Cockpit copies the question to your clipboard and opens Perplexity in your own browser.
2. You press Enter there.
3. When the other AIs have finished, you copy Perplexity's answer and press Enter in Cockpit (or later: `/paste perplexity`; `/paste perplexity --skip` gives up on it).

It then takes part like the others, with its own separate conversation, at no API cost.

**Web search is on for every AI that can do it** (Claude, ChatGPT, Grok, Gemini), on your subscriptions:
- Each answer lists the searches that AI ran.
- "I'll search for..." narration before the answer is trimmed (the full output is kept).
- To turn search off for one AI, set `web_search = false` in its settings.
- The AI that does the comparing never searches; it only judges the answers it's given.

**Grok searches X on its own**, even with its tools off. Every search it ran is listed under its answer, so you can see when its evidence comes from X posts.

> **Tested for real:** Claude (Claude Code), ChatGPT (Codex 0.167) and Grok (Grok Build 1.0.77), all signed in with subscriptions. Gemini uses Google's official Gemini CLI, but hasn't yet been tried with a real Google sign-in.

## Using it from scripts (every step as one command)

```bash
cockpit project create iris
```

```bash
cockpit chat use "Bolivia Treasury"
```

```bash
cockpit blast "What are the best on/off-ramp structures for Bolivia?"
```

All lanes stream concurrently. A free local comparison prints after every round.

```bash
cockpit mute grok perplexity
```

```bash
cockpit followup "Assume the telco already has direct banking relationships."
```

```bash
cockpit unmute grok
```

Grok continues from its own last context. Add `--fresh` to re-enter clean instead.

```bash
cockpit compare --full
```

```bash
cockpit adjudicate --judge openai
```

This is a blind, stateless judge. You get agreements, typed disagreements with each side's reasoning, evidence and assumptions, a **mandatory challenge** section, and source-dependency warnings.

```bash
cockpit iterate "Give me your revised recommendation."
```

This drafts a feedback packet. You review, edit and approve it before anything is sent.

```bash
cockpit edit 2 "Assume NO direct banking relationships."
```

This creates a new branch from before round 2. The old branch is preserved.

```bash
cockpit synthesize --judge claude
```

Synthesis only runs when you ask for it.

## Everyday use: the interactive Cockpit

Run `cockpit`, type your question and press Enter. `/help` lists everything, for example `/mute grok`, `/only claude,chatgpt ...`, `/edit 3 ...` and `/search ...`.

**After every round (interactive mode)**, Cockpit compares the answers with a blind judge and shows you the result with names. Press Enter and you get a **clean screen**: a one-line recap per AI, where the chat is saved, and these options (also shown as a reminder at every prompt):

| Choice | What each AI gets with your next message |
|---|---|
| 1 | just your message |
| 2 (Enter) | your message plus the comparison |
| 3 | your message plus the comparison plus every AI's full answer |
| 4 | choose separately for each AI |
| x | nothing; go back to asking a fresh question |

No AI ever sees which AI wrote what. Then type or paste your message (several lines are fine) and press Enter on an empty line. Nothing is sent until you confirm, so rounds never run on by themselves. `/guide off` turns this off, `/clear` cleans the screen. Pasting several lines at the normal prompt sends them as **one** prompt, and Ctrl-C stops a round and throws away anything typed meanwhile.

**The reader page: read in your browser, type in the Terminal.** After each round Cockpit writes a formatted page and opens it in your browser (once; after that the page updates itself). It is laid out for reading, the way a chat app shows answers:

- large, well-spaced text, light or dark to match your computer;
- real tables, formatted code with a Copy button, math, and images from the web;
- **artifacts**: when an AI writes a standalone piece (a web page or small interactive tool, a chart, a diagram, a drawing, a long document) it appears as a card with a live preview, a Code tab, Copy and Expand. Each one is also saved as its own file;
- an **At a glance** box built from the comparison: where the AIs agree, where they differ and why (with names), weak claims, the strongest challenge, what to ask next;
- each AI in its own section, a bar to jump between them, and a **Side by side** button for wide screens. Older rounds are folded.

While the reader page is open, the Terminal shows only a short recap, the options and a clean place to type. `/read` opens the page again; `/reader off` puts full answers back in the Terminal; `reader = false` in `config.toml` turns it off for good. No extra tools or accounts are needed: it is one file on your computer, opened in your own browser.

So that answers read like chat answers instead of terse terminal replies, every AI gets one **visible** instruction (`chat_style` in `config.toml`; `""` turns it off): answer as you would in your chat app, well formatted, and put standalone pieces in labelled blocks so they can be shown as artifacts. Judges never get it.

What the reader page cannot do: pictures generated by an AI (the command-line tools don't offer image generation) and Word/Excel files. Diagrams, charts and drawings an AI writes as code do work.

Safety: nothing an AI writes runs in the page itself. Artifacts run in sandboxed frames that cannot reach the page, your files, or the network (beyond loading libraries from three script CDNs); drawings are shown as images.

**Your saved copy.** These conversations do not appear in the ChatGPT, Claude or Grok apps' history: the official command-line tools Cockpit uses don't write there. Instead, after every round Cockpit saves a readable copy in a **private folder next to its database** (not Documents, which may sync to iCloud): `<topic>.md` and `<topic>.html` (the reader page), plus a folder with every round, comparison and exactly what each AI was sent. Type `/saved` to open it. Copies saved by older versions in Documents → LLM Cockpit are moved there once, automatically. Start a separate topic with `/chat use <topic>`; each topic is its own file. Choose another folder, or turn saving off, with `autosave_dir` in `config.toml`.

**Backups and search.** Cockpit backs up its whole history once a day (and before any upgrade) into a `backups` folder next to the database, checks each backup, and keeps the last 14. `cockpit backup` makes one now, `cockpit backup list` shows them, `cockpit restore <file>` brings one back (it saves the current state first). To also keep a copy somewhere else, such as a Google Drive or iCloud folder, set `backup_copy_to` in `config.toml`; it is off by default because chats can be confidential. `/search <words>` finds past prompts, answers and comparisons in every project and chat.

**Choosing the judge.**
- `/judge grok` sets which AI compares the answers in this topic; `/judge grok --default` makes that the choice for every topic.
- After each round, `j` compares again with a different judge; `c` compares now.
- Perplexity can judge too, by copy and paste: Cockpit copies the blind request and opens Perplexity, and you paste its reply back.
- `/compare auto off` turns the automatic comparison off, and `/compare` still runs one when you want it.
- The reader page can also compare any two answers word by word.

## Commands

| Area | Commands |
|---|---|
| Workspace | `projects` · `project create\|use\|delete NAME` · `chats` · `chat create\|use\|delete NAME` · `use NAME` |
| Prompting | `blast` (fresh lane context) · `followup` / `ask` (each lane's own context) · `lane prompt claude "..."` · `--only a,b` / `--exclude c` (this round only) · `--first N` (stop the rest once N have answered) · `--force` (repeat an identical run) |
| Lanes | `lane paste perplexity [--file F]` (attach the answer you copied) · `mute` / `unmute [--fresh]` / `toggle` (persistent per chat) · `model claude <id>` · `effort openai high` · `providers` |
| Control | `stop gemini` (works from another terminal; others keep going) · `retry [lane]` · `rerun claude` (all attempts kept) · `attempts claude` |
| History | `rounds [--all]` · `show [--round N] [--input]` · `thread claude` · `branches` · `branch use NAME` · `edit N "..." [--only ...] [--context fresh]` |
| Analysis | `compare [--full] [--analyze]` · `adjudicate [--judge X] [--attributed] [--reveal]` · `synthesize` · `show-analysis ID [--prompt]` |
| Feedback | `iterate` · `feedback draft [--disclosure summary\|anonymized\|selected\|everything\|custom] [--include A,C]` · `feedback edit ID [--file F]` · `feedback send ID [--only ...] [--instruction ...]` · `feedback list\|show\|discard` |
| Money | `api` (status) · `api enable --limit 20 [--until-disabled]` · `api disable` · `--allow-api` · `retry X --via-api` |
| Judge | `judge [name] [--default]` · `auto-compare on\|off` · `judgment ID [--file F]` (paste a copy-and-paste judge's reply) |
| Data | `status` · `search WORDS [--here]` · `backup [list]` · `restore FILE` · `read` · `export [--format md\|json] [-o file] [--dir out/]` · `delete-chat NAME --yes` |

Global flags: `-P/--project`, `-c/--chat`, `--demo`, `--plain`, `--json`, `--raw`, `--no-color`, `--home DIR`, `--config FILE`, `--version`.

**Exit codes:**

| Code | Meaning |
|---|---|
| 0 | every lane completed |
| 1 | nothing completed, or an error |
| 2 | partial success |
| 130 | interrupted |

## Guarantees (each covered by tests)

- **Isolation:** a lane only ever sees its own context on the current branch. Other models' content reaches it only through a feedback packet you reviewed.
- **Rounds:** each round records every lane, and comparisons never mix rounds or branches.
- **Branches:** editing an old prompt creates a branch. The old path is kept, and later rounds never leak into the new branch.
- **Attempts:** every attempt is kept, and a failed rerun never replaces a good answer.
- **Judges** never enter any lane's history.
- **No silent spending:** paid API use is off by default. It needs a hard monthly limit plus per-run approval (or `--until-disabled`). A subscription lane that hits its limit is marked `rate_limited` and **never** falls back to the API. Before a subscription lane (or judge) runs, Cockpit checks that its app is signed in with your plan and blocks the run if it is signed in with an API key or the status can't be read. It also removes API keys and redirect settings (`*_BASE_URL`, Bedrock/Vertex switches) for every vendor from each app's environment.
- **Your files stay private:**
  - Claude and Grok get web tools only. Gemini runs in its read-only mode.
  - ChatGPT's tool (Codex) has a shell, so Cockpit runs it with a file lock: it can read only its own empty folder and system files, never your files.
  - The lock is proven automatically on your computer, once per Codex version, before ChatGPT is used. If the lock doesn't hold, or can't be confirmed, ChatGPT is blocked.
  - Codex's browser, computer-control, apps and plugin features are switched off.
- **Retries stay clean:** after a failed or stopped answer, Cockpit stops resuming that AI's own session and replays its own record, so nothing half-finished or duplicated carries over.
- **No hidden prompts:** the only instruction sent is the visible `chat_style` line (identical for every lane, editable, `""` turns it off) plus any visible `system_prompt` you set. Every lane gets your prompt verbatim.

## Tests

```bash
pytest
```

181 tests run on practice AIs and mocked connections, so they cost nothing and need no accounts. Each test runs in its own empty home folder.

They cover:
- isolation, round and branch integrity, and muting versus one-round selection;
- stop, retry and rerun, including stopping everything an AI's app started;
- judge isolation, blind labels and false consensus (the spec's §54 fixtures);
- feedback editing and disclosure, the API billing guard and the sign-in checks;
- the Codex file lock, every parser, and CLI transports (fake `claude`, `codex`, `grok` and `gemini` apps);
- backups, restore and search, the reader page, file permissions and secure deletion;
- the interactive shell, driven like a person typing (Ctrl-C, typos, unsent messages, topic names with spaces).

Developer setup:
```bash
git clone -b llm-cockpit https://github.com/szsz26/Multi-llm-system-prompt-interface-.git llm-cockpit && cd llm-cockpit
```
```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && pytest
```
