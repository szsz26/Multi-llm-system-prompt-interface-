"""The interactive shell, driven like a person typing in Terminal (pseudo-terminal, demo AIs, no network)."""

import os
import re
import select
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX pseudo-terminal")

ANSI = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")


class Term:
    def __init__(self, home):
        import pty

        self.out = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # child: the real `cockpit` shell on fake AIs
            os.environ.update(COLUMNS="110", LINES="40", COCKPIT_NO_BROWSER="1", NO_COLOR="1")
            os.execvp(sys.executable, [sys.executable, "-m", "cockpit", "--demo", "--home", str(home)])

    def read(self, until: str | None = None, timeout: float = 30.0) -> str:
        end = time.time() + timeout
        start = len(self.out)
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if r:
                try:
                    chunk = os.read(self.fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                self.out += chunk
            if until and until in self.text(start):
                return self.text(start)
        if until:
            raise AssertionError(f"never saw {until!r}; screen ended with:\n{self.text()[-1500:]}")
        return self.text(start)

    def text(self, start: int = 0) -> str:
        return ANSI.sub(b"", self.out[start:]).decode(errors="replace")

    def send(self, s: str, until: str | None = None, timeout: float = 30.0) -> str:
        os.write(self.fd, s.encode())
        return self.read(until, timeout)

    def alive(self) -> bool:
        pid, _ = os.waitpid(self.pid, os.WNOHANG)
        return pid == 0

    def close(self):
        try:
            os.kill(self.pid, 9)
            os.waitpid(self.pid, 0)
        except OSError:
            pass


@pytest.fixture
def term(tmp_path):
    t = Term(tmp_path / "home")
    t.read("›")
    yield t
    t.close()


def store(tmp_path):
    from cockpit.store import Store

    return Store(tmp_path / "home" / "demo.db")


def test_ctrl_c_and_mistakes_in_the_menu_never_close_cockpit(term, tmp_path):
    term.send("/reader off\n", "›")
    term.send("What is the capital of Bolivia?\n", "Press Enter for a clean screen", timeout=60)
    term.send("\n", "choose 1, 2, 3, 4, j or x")
    screen = term.send("zz\n", "choose 1, 2, 3, 4, j or x")
    assert "isn't one of the choices" in screen  # the mistake stays readable
    term.send("\x03", "Back at the prompt")
    term.send("\n", "›")
    assert term.alive()
    term.send("2\n", "stray key")  # a stray key at the main prompt is not sent to every AI
    assert len(store(tmp_path).list_rounds(1)) == 1


def test_unsent_message_is_kept_and_reused(term, tmp_path):
    term.send("/reader off\n", "›")
    term.send("First question\n", "Press Enter for a clean screen", timeout=60)
    term.send("\n", "choose 1, 2, 3, 4, j or x")
    term.send("1\n", "Your message")
    term.send("Please give sources\n", "  ")
    term.send("\n", "Send this round?")
    term.send("n\n", "Your message is kept")
    term.send("1\n", "reuse your unsent message")
    term.send("\n", "Send this round?")
    term.send("y\n", "Press Enter for a clean screen", timeout=60)
    rounds = store(tmp_path).list_rounds(1)
    assert [r.prompt for r in rounds] == ["First question", "Please give sources"]


def test_topic_names_with_spaces_and_quit_without_slash(term, tmp_path):
    screen = term.send("/chat use my research topic\n", "›")
    assert "my research topic" in screen
    term.send("/search what's new\n", "›")  # an apostrophe no longer breaks the command
    term.send("quit\n")
    term.read(timeout=5)
    assert not term.alive()
    st = store(tmp_path)
    assert any(c["name"] == "my research topic" for c in st.list_chats(st.get_or_create_project("default").id))
    assert not any(r.prompt == "quit" for c in (1, 2) for r in st.list_rounds(c))


def test_failed_recompare_keeps_the_comparison(tmp_path, monkeypatch):
    import argparse
    import asyncio

    import cockpit.cli as cli
    from cockpit.domain import AnalysisKind, CockpitError

    app = cli.make_app(argparse.Namespace(home=str(tmp_path / "data"), demo=True, mode="plain"))
    ctx = app.ctx()
    asyncio.run(app.engine.send(ctx, "Q", fresh=True))
    rnd = app.engine.round(app.ctx())
    first = asyncio.run(app.engine.analyze(app.ctx(), AnalysisKind.ADJUDICATE, judge="claude"))

    async def boom(*a, **k):
        raise CockpitError("judge unavailable")

    monkeypatch.setattr(app.engine, "analyze", boom)
    assert cli.compare_round(app, app.ctx(), rnd, judge="grok") is None
    kept = cli.current_analysis(app, rnd)
    assert kept is not None and kept.id == first.id and kept.status != "superseded"


def test_reader_and_compare_settings_are_remembered(tmp_path):
    t = Term(tmp_path / "home")
    try:
        t.read("›")
        t.send("/reader off\n", "remembered next time")
        t.send("/compare auto off\n", "comparison after each round: off")
        t.send("/quit\n")
        t.read(timeout=5)
    finally:
        t.close()
    t = Term(tmp_path / "home")
    try:
        t.read("›")
        t.send("What is 2+2?\n", "Press Enter for a clean screen", timeout=60)
        t.send("\n", "choose 1, 2, 3, 4, j or x")
        screen = t.text()
        assert "Comparing the answers" not in screen and "c = compare now" in screen  # no automatic comparison
        assert "answering: What is 2+2?" in screen  # full answers in the terminal: /reader off was remembered
    finally:
        t.close()
