"""Interactive cockpit: a thin loop over the same CLI handlers and engine.

Plain text is sent as a follow-up into each active lane's own context (the
first prompt of a chat is a blast). Slash commands map 1:1 onto CLI commands.
"""

from __future__ import annotations

import argparse
import shlex
import shutil
import subprocess
import sys
from typing import Any

from rich.text import Text

HELP = """\
Type a prompt to send it to every active lane (each keeps its own context). Pasting several
lines sends them as ONE prompt. After each round Cockpit compares the answers and asks what each
AI should get with your next message; nothing is sent until you confirm.
  /guide off|on               turn that after-round comparison + menu off or on
  /judge [name]               show or set which AI compares the answers in this chat (Perplexity = copy-paste)
  /compare off|on             turn the automatic AI comparison after each round off or on
  /read                       open the reader page: this chat formatted like a chat app, in your browser
  /reader off|on              read answers here in the terminal instead of on the reader page (or back)
  /saved                      open the folder with your saved chats (a readable copy after every round)
  /search <words>             find past prompts, answers and comparisons in every project and chat
  /backup   /backup list      back up your history now / list backups (a daily backup also happens by itself)
  /clear                      clean screen
  /chat use <topic>           start or switch to a separate conversation (saved as <topic>.md)
  /new <prompt>               fresh lane context (blast)
  /only claude,gemini <p>     one-round subset (not persisted)     /except grok <p>
  /lane claude <p>            one lane only
  /paste perplexity           attach the answer you copied from Perplexity (one-click helper lane)
  /mute grok   /unmute grok [--fresh]   /toggle gemini            persistent per chat
  /stop gemini                (from another terminal while a round runs: `cockpit stop gemini`)
  /retry [lane]   /rerun claude   /attempts claude
  /compare [--full] [--analyze]   /adjudicate [--judge openai] [--reveal]   /synth
  /iterate [instruction]      draft feedback -> review/edit -> send
  /feedback list|show N|edit N|send N
  /edit <round> <new prompt>  rerun from an earlier prompt on a new branch (old branch kept)
  /branches   /branch use <name>   /rounds [--all]   /show [--round N]   /thread claude
  /model claude <id>   /effort openai high   /status   /api   /doctor
  /project use <name>  /chat use <name>  /chats  /projects  /export --dir out   /help  /quit
Ctrl-C interrupts the running round (nothing partial is added to any lane)."""

SHORTCUTS = {"new": "blast", "synth": "synthesize", "q": "quit", "exit": "quit", "pause": "mute", "resume": "unmute",
             "session": "use"}
NO_CHAT = {"doctor", "providers", "lanes", "projects", "project", "chats", "init", "api", "use", "chat", "search", "backup", "restore"}


def _header(app: Any) -> Text:
    ctx = app.ctx()
    lin = app.engine.lineage(ctx)
    t = Text()
    t.append(f"{ctx.project.name} / {ctx.chat.name}", style="bold")
    t.append(f"   branch {ctx.branch.name}   round {lin[-1].seq if lin else 0}\n")
    for row in app.engine.overview(ctx):
        mark, style = ("[x]", "green") if row["enabled"] else ("[ ]", "dim")
        t.append(f"{mark} {row['name']}  ", style=style)
    if app.guide:
        t.append("\nAfter each round you choose what each AI gets next: 1 just your message · 2 plus the comparison"
                 " · 3 plus comparison and every answer · 4 choose per AI · x fresh question.   /read  /saved  /help", style="dim")
    return t


def _last_round(app: Any) -> int:
    lin = app.engine.lineage(app.ctx())
    return lin[-1].seq if lin else 0


def _answers_state(app: Any) -> tuple:
    """Which answers the latest round has: changes after a new round, a pasted answer, a retry or a rerun."""
    lin = app.engine.lineage(app.ctx())
    if not lin:
        return (0, frozenset())
    return (lin[-1].id, frozenset(r.id for r in app.engine.completed_runs(lin[-1])))


def _split(rest: str) -> list[str]:
    """Shell-style words, but an apostrophe ("what's") or a stray quote never breaks the command."""
    try:
        return shlex.split(rest)
    except ValueError:
        return rest.split()


# commands whose last argument is a name or words that may contain spaces
_REST_IS_ONE = {"chat": 1, "project": 1, "use": 0, "delete-chat": 0}
_QUIT_WORDS = {"quit", "exit", "/quit", "/exit", "/q", "bye"}


def to_argv(line: str) -> list[str] | None:
    """Translate one shell line to CLI argv. None means quit."""
    if not line.startswith("/"):
        return ["followup", "--", line]
    head, _, rest = line[1:].partition(" ")
    cmd = SHORTCUTS.get(head, head)
    if cmd == "quit":
        return None
    if cmd in ("only", "except"):
        provs, _, prompt = rest.strip().partition(" ")
        return ["followup", "--only" if cmd == "only" else "--exclude", provs, "--", prompt]
    if cmd == "blast":
        return ["blast", "--", rest]
    if cmd == "lane":
        provider, _, prompt = rest.strip().partition(" ")
        return ["lane", "prompt", provider, "--", prompt]
    if cmd == "compare" and rest.strip() in ("on", "off"):
        return ["auto-compare", rest.strip()]
    if cmd == "paste":
        return ["lane", "paste", *shlex.split(rest)]
    if cmd == "edit":  # /edit 3 [--context fresh] [--only a,b] new prompt...
        words = rest.split(" ")
        seq, opts = words[0], []
        i = 1
        while i + 1 < len(words) and words[i] in ("--context", "--only", "--exclude"):
            opts += [words[i], words[i + 1]]
            i += 2
        return ["edit", seq, *opts, "--", " ".join(words[i:])]
    if cmd == "search":
        words = rest.split()
        flags = [w for w in words if w in ("--here",)]
        return ["search", *flags, "--", *[w for w in words if w not in flags]]
    if cmd == "show" and rest.strip().isdigit():
        return ["show", "--round", rest.strip()]
    if cmd in _REST_IS_ONE:  # /chat use my research topic  ->  one name
        n = _REST_IS_ONE[cmd]
        rest, yes = rest.strip(), []
        if rest.endswith(" --yes") or rest == "--yes":
            rest, yes = rest[: -len("--yes")].strip(), ["--yes"]
        parts = rest.split(" ", n) if n else [rest]
        if n and len(parts) > n:
            return [cmd, *parts[:n], parts[n].strip(), *yes] if parts[n].strip() else [cmd, *parts[:n], *yes]
        return [cmd, *[p for p in parts if p], *yes]
    return [cmd, *_split(rest)]


def run_shell(app: Any, parser: argparse.ArgumentParser) -> int:
    from .cli import dispatch, drain_input, next_step, read_block
    from .domain import CockpitError

    try:
        import readline

        hist = app.config.home / "shell_history"
        try:
            readline.read_history_file(hist)
        except OSError:
            pass
    except ImportError:
        readline, hist = None, None  # type: ignore[assignment]

    app.interactive = True
    con = app.renderer.console
    con.print("[bold]LLM Cockpit[/]" + ("  [yellow](demo mode: fake lanes)[/]" if app.config.demo else "") + "   /help")
    app.remember()
    interrupted = False
    while True:
        con.print(_header(app))
        try:
            line = read_block("› ").strip()  # a multi-line paste stays ONE prompt
        except EOFError:
            con.print()
            break
        except KeyboardInterrupt:
            if interrupted:
                con.print()
                break
            interrupted = True
            con.print("\n(Press Ctrl-C again, or type /quit, to leave Cockpit.)", markup=False)
            continue
        interrupted = False
        if not line:
            continue
        if line.lower() in _QUIT_WORDS:
            break
        if not line.startswith("/") and len(line) < 2:
            con.print(f"'{line}' looks like a stray key, so nothing was sent. Type your whole message (or /help).",
                      markup=False)
            continue
        if line.split()[0] == "/saved":
            from .cli import saved_root

            root = saved_root(app)
            if root is None:
                con.print("saving copies is turned off (autosave_dir in config.toml)", markup=False)
            else:
                root.mkdir(parents=True, exist_ok=True)
                con.print(f"Your saved chats: {root}", markup=False)
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                if shutil.which(opener):
                    subprocess.run([opener, str(root)], check=False)
            continue
        if line.split()[0] == "/reader":
            app.reader_on = not line.endswith("off")
            con.print("answers are shown " + ("on the reader page in your browser" if app.reader_on else "here in the terminal"),
                      markup=False)
            continue
        if line.split()[0] == "/clear":
            con.clear()
            continue
        if line.split()[0] == "/guide":
            app.guide = not line.endswith("off")
            con.print(f"after-round comparison + menu: {'on' if app.guide else 'off'}", markup=False)
            continue
        if line in ("/help", "/?", "help"):
            con.print(HELP, markup=False)
            continue
        try:
            argv = to_argv(line)
        except ValueError as e:
            con.print(f"error: {e}", markup=False)
            continue
        if argv is None:
            break
        if argv[0] == "followup" and not line.startswith("/") and not app.engine.lineage(app.ctx()):
            argv[0] = "blast"  # first prompt of a chat
        try:
            args = parser.parse_args(argv)
        except SystemExit:
            continue
        if getattr(args, "func", None) is None:
            continue
        before = _answers_state(app)
        topic = (app.project_name, app.chat_name)
        code = dispatch(app, args)
        if code == 130:
            drain_input()  # Ctrl-C: drop anything typed/pasted meanwhile so it can't start new rounds
        elif app.guide and app.renderer.mode != "json" and _answers_state(app) != before:
            # a new round, or a pasted / retried / rerun answer: compare, then you choose what each AI gets
            try:
                next_step(app)
            except CockpitError as e:
                con.print(f"error: {e}", markup=False)
        # project/chat switches made inside the shell become the shell's context
        app.project_override = app.store.get_meta("current_project") or app.project_override
        app.chat_override = app.store.get_meta("current_chat") or app.chat_override
        if (app.project_name, app.chat_name) != topic:  # new topic: its own reader page opens next time
            app.reader_shown, app.reader_page, app.menu_shown_for = False, None, None
    if readline is not None and hist is not None:
        try:
            readline.write_history_file(hist)
        except OSError:
            pass
    return 0
