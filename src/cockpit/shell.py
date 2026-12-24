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
Type your question and press Enter: it goes to every AI that's on (each keeps its own conversation).
Pasting several lines sends them as one message. After each round Cockpit compares the answers and asks
what each AI should get next - nothing is sent until you confirm.

Topics and history
  /new <question>          start fresh with every AI (they forget this topic's earlier rounds)
  /chat use <topic>        switch to (or start) a separate topic; each topic is its own conversation and file
  /chats                   list topics          /rounds    list this topic's rounds    /show 3   show round 3
  /search <words>          find past questions, answers and comparisons in every topic
  /edit 3 <new question>   change an earlier question and continue from there (the original is kept)
  /read                    open this topic in your browser       /saved     open the folder with your saved topics

Choosing which AIs answer
  /mute grok   /unmute grok          pause or resume an AI for this topic
  /only claude,chatgpt <question>    ask just these AIs this once       /lane claude <question>   just one AI
  /paste perplexity                  add Perplexity's answer you copied   (/paste perplexity --skip to give up on it)
  /retry [ai]   /rerun claude        try again after an error / ask for a new answer (every answer is kept)

Comparing
  /compare                 compare this round's answers now
  /compare auto off|on     turn the automatic comparison after each round off or on
  /judge grok              which AI compares, in this topic   (/judge grok --default: in every topic)

Settings and safety
  /reader off|on           read answers here in the terminal, or on the reader page in your browser
  /guide off|on            the after-round comparison and menu
  /model claude <name>   /effort chatgpt high   /status   /doctor   /api
  /backup   /backup list   /restore <file>      your history is also backed up once a day by itself
  /clear   /help   /quit
  To stop one AI while it's answering, open a second Terminal and type: cockpit stop grok
Ctrl-C stops the round that's running (nothing half-finished is kept). At the prompt, Ctrl-C twice leaves Cockpit."""

SHORTCUTS = {"new": "blast", "synth": "synthesize", "q": "quit", "exit": "quit", "pause": "mute", "resume": "unmute",
             "session": "use", "topics": "chats", "topic": "chat"}


def _header(app: Any) -> Text:
    ctx = app.ctx()
    lin = app.engine.lineage(ctx)
    t = Text()
    where = f"Topic: {ctx.chat.name}" + (f"  (project {ctx.project.name})" if ctx.project.name != "default" else "")
    t.append(where, style="bold")
    t.append(f"   · Round {lin[-1].seq if lin else 0}" + (f" · branch {ctx.branch.name}" if ctx.branch.name != "main" else "")
             + "\n")
    for row in app.engine.overview(ctx):
        mark, style = ("[x]", "green") if row["enabled"] else ("[ ]", "dim")
        t.append(f"{mark} {row['name']}  ", style=style)
    if app.guide:
        t.append("\nAfter each round you choose what each AI gets next: 1 just your message · 2 plus the comparison"
                 " · 3 plus comparison and every answer · 4 choose per AI · x back to the prompt.   /read  /saved  /help", style="dim")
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
    if cmd == "compare":
        words = rest.split()
        if words[-1:] and words[-1] in ("on", "off") and words[:-1] in ([], ["auto"]):
            return ["auto-compare", words[-1]]  # /compare auto off  (or the older /compare off)
        if not words:
            return ["adjudicate", "--reveal"]  # /compare: compare this round's answers now
        return ["compare", *words]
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


_LOCAL = {"/saved", "/reader", "/clear", "/guide"}


def _local_command(app: Any, line: str) -> None:
    """Commands that only change this window (they don't need the command parser)."""
    con = app.renderer.console
    word = line.split()[0]
    if word == "/saved":
        from .cli import saved_root

        root = saved_root(app)
        if root is None:
            con.print("saving copies is turned off (autosave_dir in config.toml)", markup=False)
        else:
            root.mkdir(parents=True, exist_ok=True)
            con.print(f"Your saved topics: {root}", markup=False)
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            if shutil.which(opener):
                subprocess.run([opener, str(root)], check=False)
    elif word == "/reader":
        app.reader_on = not line.endswith("off")
        app.store.set_meta("reader_on", "on" if app.reader_on else "off")
        con.print("Answers are shown " + ("on the reader page in your browser" if app.reader_on else "here in the terminal")
                  + " (remembered next time).", markup=False)
    elif word == "/clear":
        con.clear()
    elif word == "/guide":
        app.guide = not line.endswith("off")
        app.store.set_meta("guide_on", "on" if app.guide else "off")
        con.print(f"After-round comparison and menu: {'on' if app.guide else 'off'} (remembered next time).", markup=False)


def run_slash(app: Any, parser: argparse.ArgumentParser, line: str) -> None:
    """Run one /command typed somewhere other than the main prompt (e.g. in the after-round menu)."""
    from .cli import dispatch

    con = app.renderer.console
    if line.split()[0] in _LOCAL:
        _local_command(app, line)
        return
    if line in ("/help", "/?"):
        con.print(HELP, markup=False)
        return
    argv = to_argv(line)
    if argv is None or argv[0] in ("followup", "blast", "lane", "edit"):
        con.print("Finish or leave this menu first (x), then send a new question.", markup=False)
        return
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return
    if getattr(args, "func", None) is not None:
        dispatch(app, args)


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

    from . import render

    render.SHELL = True  # hints show /commands, not `cockpit ...`
    app.interactive = True
    app.parser = parser
    app.reader_on = app.store.get_meta("reader_on") != "off"  # remembered between sessions
    app.guide = app.store.get_meta("guide_on") != "off"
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
        if line.startswith("/") and line.split()[0] in _LOCAL:
            _local_command(app, line)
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
