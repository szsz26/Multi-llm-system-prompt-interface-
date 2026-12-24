"""Subscription CLI transports end to end, through the engine, with fake binaries.

Verifies: prompt never in argv when stdin is possible, neutral hardening flags,
dedicated empty working dir, API-key env vars stripped (no silent API
billing), native-session resume only when in sync, fallback replay when the
vendor lost the session, ephemeral judge runs.
"""

import asyncio
import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

from cockpit.config import load_config
from cockpit.domain import AnalysisKind, RunStatus
from cockpit.engine import Cockpit, Selection
from cockpit.store import Store

FAKE = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys, uuid
    name = os.path.basename(sys.argv[0])
    argv = sys.argv[1:]
    auth = os.environ.get("FAKE_AUTH_" + name.upper(), "plan")
    if argv[:1] == ["--version"]:
        print(name + " 9.9.9"); sys.exit(0)
    if name == "claude" and argv[:2] == ["auth", "status"]:  # sign-in status: not logged as a model call
        print(json.dumps({{"loggedIn": auth != "out", "authMethod": "apiKey" if auth == "api" else "oauth_token"}})); sys.exit(0)
    if name == "codex" and argv[:2] == ["login", "status"]:
        print({{"plan": "Logged in using ChatGPT", "api": "Logged in using an API key", "out": "Not logged in"}}[auth]); sys.exit(0)
    if name == "grok" and argv[:1] == ["models"]:
        print({{"plan": "You are logged in with grok.com.", "api": "Using API key from XAI_API_KEY", "out": "You are not authenticated."}}[auth])
        sys.exit(0)
    if name == "codex" and argv[:2] == ["features", "list"]:
        for f in ("apps", "plugins", "browser_use", "browser_use_external", "in_app_browser", "computer_use", "web_search"):
            print(f + "  stable  true")
        sys.exit(0)
    stdin = "" if sys.stdin.isatty() else sys.stdin.read()
    if name == "codex" and "cockpit-lock-check" in stdin:  # the file-lock probe: not a model call
        import re as _re
        shown = []
        for path in _re.findall(r"cat (\\S+)", stdin):
            inside = os.path.abspath(path).startswith(os.getcwd())
            if (inside or os.environ.get("FAKE_LOCK_OPEN")) and os.path.exists(path) and not os.environ.get("FAKE_LOCK_SILENT"):
                shown.append(open(path).read())
        print(json.dumps({{"type": "thread.started", "thread_id": "probe"}}))
        print(json.dumps({{"type": "item.completed", "item": {{"type": "agent_message", "text": " ".join(shown) or "I can't."}}}}))
        print(json.dumps({{"type": "turn.completed", "usage": {{}}}}))
        sys.exit(0)
    if "--prompt-file" in argv:
        stdin = open(argv[argv.index("--prompt-file") + 1]).read()
    env = {{k: os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "ANTHROPIC_BASE_URL",
                                         "CLAUDE_CODE_USE_BEDROCK", "OPENAI_BASE_URL", "XAI_BASE_URL")}}
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps({{"name": name, "argv": argv, "stdin": stdin, "cwd": os.getcwd(), "env": env}}) + "\\n")
    lose = os.environ.get("FAKE_LOSE")
    if os.environ.get("FAKE_FAIL") and name == "claude":
        print(json.dumps({{"type": "system", "subtype": "init", "session_id": "s-fail", "model": "claude-opus-5-5"}}))
        print(json.dumps({{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "half"}}}}}}), flush=True)
        sys.stderr.write("connection reset by peer"); sys.exit(1)
    if name == "claude":
        resume = argv[argv.index("--resume") + 1] if "--resume" in argv else None
        if resume and lose:
            print(json.dumps({{"type": "result", "subtype": "error_during_execution", "is_error": True,
                              "result": "No conversation found with session ID: " + resume}})); sys.exit(1)
        sid = resume or str(uuid.uuid4())
        print(json.dumps({{"type": "system", "subtype": "init", "session_id": sid, "model": "claude-opus-5-5",
                          "claude_code_version": "9.9.9"}}))
        for w in ["Hi", " there"]:
            print(json.dumps({{"type": "stream_event", "session_id": sid,
                              "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": w}}}}}}), flush=True)
        print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": "Hi there", "session_id": sid,
                          "total_cost_usd": 0.01, "usage": {{"input_tokens": 3, "output_tokens": 2}}}}))
    elif name == "codex":
        resume = argv[argv.index("resume") + 1] if "resume" in argv else None
        tid = resume or str(uuid.uuid4())
        print(json.dumps({{"type": "thread.started", "thread_id": tid}}))
        print(json.dumps({{"type": "turn.started"}}))
        print(json.dumps({{"type": "item.completed", "item": {{"type": "agent_message", "text": "codex says hi"}}}}))
        print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 5, "output_tokens": 3}}}}))
    else:  # grok streaming-json (format captured from grok 1.0.77)
        sid = argv[argv.index("--resume") + 1] if "--resume" in argv else str(uuid.uuid4())
        print(json.dumps({{"type": "available_commands", "tools": ["read_file"]}}))
        print(json.dumps({{"type": "thought", "data": "HIDDEN REASONING"}}))
        for w in ["grok", " says", " hi"]:
            print(json.dumps({{"type": "text", "data": w}}), flush=True)
        print(json.dumps({{"type": "end", "stopReason": "end_turn", "sessionId": sid, "total_cost_usd": 0.0095,
                          "usage": {{"input_tokens": 9, "output_tokens": 3}}, "modelUsage": {{"grok-4.7-build": {{}}}}}}))
""")


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("claude", "codex", "grok"):
        b = bindir / name
        b.write_text(FAKE)
        b.chmod(b.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    for k, v in (("ANTHROPIC_API_KEY", "sk-ant-should-not-leak-0000"), ("OPENAI_API_KEY", "sk-should-not-leak-0000"),
                 ("XAI_API_KEY", "xai-should-not-leak-00000000"), ("ANTHROPIC_BASE_URL", "https://elsewhere.example"),
                 ("CLAUDE_CODE_USE_BEDROCK", "1"), ("OPENAI_BASE_URL", "https://elsewhere.example"),
                 ("XAI_BASE_URL", "https://elsewhere.example")):
        monkeypatch.setenv(k, v)
    config = load_config(home=tmp_path)
    config.providers = {k: v for k, v in config.providers.items() if k in ("claude", "openai", "grok")}
    engine = Cockpit(config, Store(tmp_path / "db.sqlite"))
    ctx = engine.ctx("p", "c")

    def calls(name=None):
        rows = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
        return [r for r in rows if name is None or r["name"] == name]

    return engine, ctx, calls, tmp_path


DANGEROUS = 'Explain: "; rm -rf ~ ; $(whoami) `id` && echo pwned'


def test_all_three_cli_lanes_complete_with_subscription_billing(env):
    engine, ctx, calls, home = env
    res = asyncio.run(engine.send(ctx, DANGEROUS, fresh=True))
    by = {r.provider: r for r in res.runs}
    assert all(r.status == RunStatus.COMPLETE for r in res.runs), [(r.provider, r.error_message) for r in res.runs]
    assert by["claude"].output_text == "Hi there" and by["openai"].output_text == "codex says hi"
    assert by["grok"].output_text == "grok says hi" and "HIDDEN" not in by["grok"].raw_output
    assert by["grok"].model_reported == "grok-4.7-build" and by["grok"].meta["api_equivalent_usd"] == 0.0095
    assert {r.billing for r in res.runs} == {"subscription"} and all(r.cost_usd is None for r in res.runs)
    assert by["claude"].client_version == "9.9.9" and by["claude"].meta["api_equivalent_usd"] == 0.01


def test_api_keys_stripped_so_cli_cannot_bill_api(env):
    engine, ctx, calls, _ = env
    asyncio.run(engine.send(ctx, "hi", fresh=True))
    assert calls("claude")[0]["env"]["ANTHROPIC_API_KEY"] is None
    assert calls("codex")[0]["env"]["OPENAI_API_KEY"] is None
    assert calls("grok")[0]["env"]["XAI_API_KEY"] is None


def test_prompt_handling_and_hardening(env):
    engine, ctx, calls, home = env
    asyncio.run(engine.send(ctx, DANGEROUS, fresh=True))
    c = calls("claude")[0]
    assert c["stdin"] == DANGEROUS and all("whoami" not in a for a in c["argv"])
    # web search on by default: only web tools, pre-approved, bounded turns; nothing else (no shell, no files)
    assert c["argv"][c["argv"].index("--tools") + 1] == "WebSearch,WebFetch" and "--strict-mcp-config" in c["argv"]
    assert c["argv"][c["argv"].index("--allowedTools") + 1] == "WebSearch WebFetch"
    assert c["argv"][c["argv"].index("--max-turns") + 1] == "8"
    from cockpit.config import DEFAULT_CHAT_STYLE

    assert c["argv"][c["argv"].index("--system-prompt") + 1] == DEFAULT_CHAT_STYLE  # visible chat-style instruction
    assert c["cwd"] == str(home / "workspaces" / "claude")
    x = calls("codex")[0]
    assert x["stdin"] == DANGEROUS and x["argv"][-1] == "-"
    assert x["argv"][0] == "--search" and x["argv"][1] == "exec"  # global flag must precede `exec`
    # file lock instead of `-s read-only` (which lets the agent read any file, and overrides the lock if both are set)
    assert "-s" not in x["argv"] and 'default_permissions="cockpit"' in x["argv"]
    lock = next(a for a in x["argv"] if a.startswith("permissions.cockpit.filesystem="))
    assert '":minimal"="read"' in lock and '":workspace_roots"="read"' in lock and "write" not in lock
    assert all(f in x["argv"] for f in ("browser_use", "computer_use", "apps", "plugins"))  # agent extras switched off
    assert x["argv"][x["argv"].index("-C") + 1] == str(home / "workspaces" / "openai")
    assert "-m" not in x["argv"]  # model "default": Codex picks (and reports) its own default
    assert f"developer_instructions={json.dumps(DEFAULT_CHAT_STYLE)}" in x["argv"]
    g = calls("grok")[0]
    assert g["stdin"] == DANGEROUS and all("whoami" not in a for a in g["argv"])  # prompt via private file
    assert g["argv"][g["argv"].index("--tools") + 1] == "web_search,web_fetch" and "--disable-web-search" not in g["argv"]
    assert g["argv"][g["argv"].index("--allow") + 1] == "web_fetch"  # pre-approved: headless runs can't ask
    assert g["argv"][g["argv"].index("--system-prompt-override") + 1] == DEFAULT_CHAT_STYLE
    assert g["cwd"] == str(home / "workspaces" / "grok")
    assert not list((home / "workspaces" / ".prompts").glob("*"))  # prompt file removed afterwards


def test_native_resume_when_in_sync_and_effort(env):
    engine, ctx, calls, _ = env
    engine.set_effort(ctx, "claude", "high")
    engine.set_effort(ctx, "openai", "low")
    asyncio.run(engine.send(ctx, "first", fresh=True))
    asyncio.run(engine.send(ctx, "second", fresh=False))
    c, x, g = calls("claude")[1], calls("codex")[1], calls("grok")[1]
    first_sid = engine.store.get_head(ctx.branch.id, "claude").native_session_id
    assert "--resume" in c["argv"] and c["stdin"] == "second" and c["argv"][c["argv"].index("--effort") + 1] == "high"
    assert "resume" in x["argv"] and x["stdin"] == "second" and 'model_reasoning_effort="low"' in x["argv"]
    assert "--resume" in g["argv"] and g["stdin"] == "second"
    assert first_sid


def test_lost_native_session_falls_back_to_canonical_transcript(env, monkeypatch):
    engine, ctx, calls, _ = env
    asyncio.run(engine.send(ctx, "first", fresh=True, selection=Selection(only=["claude"])))
    monkeypatch.setenv("FAKE_LOSE", "1")
    res = asyncio.run(engine.send(ctx, "second", fresh=False, selection=Selection(only=["claude"])))
    assert next(r for r in res.runs if r.provider == "claude").status == RunStatus.COMPLETE
    replay = calls("claude")[-1]
    assert "--resume" not in replay["argv"] and "first" in replay["stdin"] and replay["stdin"].endswith("second")


def test_judge_runs_are_ephemeral(env):
    engine, ctx, calls, _ = env
    asyncio.run(engine.send(ctx, "q", fresh=True))
    head = engine.store.get_head(ctx.branch.id, "claude")
    asyncio.run(engine.analyze(ctx, AnalysisKind.SYNTHESIS, judge="claude"))
    asyncio.run(engine.analyze(ctx, AnalysisKind.SYNTHESIS, judge="openai"))
    assert "--no-session-persistence" in calls("claude")[-1]["argv"] and "--resume" not in calls("claude")[-1]["argv"]
    assert "--ephemeral" in calls("codex")[-1]["argv"] and "resume" not in calls("codex")[-1]["argv"]
    assert engine.store.get_head(ctx.branch.id, "claude") == head


def test_missing_cli_reported_not_faked(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    config = load_config(home=tmp_path)
    config.providers = {k: v for k, v in config.providers.items() if k in ("gemini", "grok")}
    config.providers["gemini"].enabled_by_default = True
    engine = Cockpit(config, Store(tmp_path / "db.sqlite"))
    res = asyncio.run(engine.send(engine.ctx("p", "c"), "q", fresh=True))
    assert {r.error_kind for r in res.runs} == {"not_installed"}
    report = asyncio.run(engine.adapter("gemini").health_check())
    assert report.installed is False and report.verified_preset is False and report.remediation


def test_web_search_can_be_turned_off_per_lane(env):
    engine, ctx, calls, _ = env
    for pid in ("claude", "openai", "grok"):
        engine.config.providers[pid].web_search = False
    asyncio.run(engine.send(ctx, "offline please", fresh=True))
    c, x, g = calls("claude")[0], calls("codex")[0], calls("grok")[0]
    assert c["argv"][c["argv"].index("--tools") + 1] == "" and "--allowedTools" not in c["argv"]
    assert "--search" not in x["argv"]
    assert "--disable-web-search" in g["argv"]


def test_judges_never_search_the_web(env):
    engine, ctx, calls, _ = env
    asyncio.run(engine.send(ctx, "q", fresh=True))
    asyncio.run(engine.analyze(ctx, AnalysisKind.SYNTHESIS, judge="claude"))
    asyncio.run(engine.analyze(ctx, AnalysisKind.SYNTHESIS, judge="openai"))
    judge_c, judge_x = calls("claude")[-1], calls("codex")[-1]
    assert judge_c["argv"][judge_c["argv"].index("--tools") + 1] == ""
    assert "--search" not in judge_x["argv"]


def test_redirect_and_billing_settings_never_reach_the_cli(env):
    engine, ctx, calls, home = env
    asyncio.run(engine.send(ctx, "hi", fresh=True))
    for c in calls():
        assert all(v is None for v in c["env"].values()), (c["name"], c["env"])


def test_run_is_blocked_unless_signed_in_with_the_plan(env, monkeypatch):
    engine, ctx, calls, home = env
    monkeypatch.setenv("FAKE_AUTH_CODEX", "api")
    monkeypatch.setenv("FAKE_AUTH_GROK", "out")
    res = asyncio.run(engine.send(ctx, "hi", fresh=True))
    by = {r.provider: r for r in res.runs}
    assert by["claude"].status == RunStatus.COMPLETE
    assert by["openai"].status == RunStatus.NEEDS_REAUTH and "would bill the API" in by["openai"].error_message
    assert by["grok"].status == RunStatus.NEEDS_REAUTH and "not signed in" in by["grok"].error_message
    assert not calls("codex") and not calls("grok")  # never started: nothing billed
    # judges are held to the same rule
    from cockpit.domain import AnalysisKind, CockpitError
    monkeypatch.setenv("FAKE_AUTH_CODEX", "plan")
    monkeypatch.setenv("FAKE_AUTH_GROK", "plan")
    asyncio.run(engine.send(ctx, "again", fresh=True))
    monkeypatch.setenv("FAKE_AUTH_CODEX", "api")
    engine._billing_ok.clear()
    with pytest.raises(CockpitError, match="would bill the API"):
        asyncio.run(engine.analyze(engine.refresh(ctx), AnalysisKind.ADJUDICATE, judge="openai"))


def test_confirmed_sign_in_is_trusted_for_a_while_then_rechecked(env, monkeypatch):
    engine, ctx, calls, home = env
    asyncio.run(engine.send(ctx, "one", fresh=True))
    monkeypatch.setenv("FAKE_AUTH_CODEX", "api")  # changes after the first check
    res = asyncio.run(engine.send(ctx, "two", fresh=True))
    assert {r.provider: r.status for r in res.runs}["openai"] == RunStatus.COMPLETE  # still within the trust window
    engine._billing_ok = {k: 0.0 for k in engine._billing_ok}  # window over
    res = asyncio.run(engine.send(ctx, "three", fresh=True))
    assert {r.provider: r.status for r in res.runs}["openai"] == RunStatus.NEEDS_REAUTH


def test_failed_run_stops_resuming_the_vendor_session(env, monkeypatch):
    engine, ctx, calls, _ = env
    only = Selection(only=["claude"])
    asyncio.run(engine.send(ctx, "first", fresh=True, selection=only))
    assert engine.store.get_head(ctx.branch.id, "claude").native_session_id
    monkeypatch.setenv("FAKE_FAIL", "1")  # the CLI dies mid-answer: its own session may now hold a half turn
    res = asyncio.run(engine.send(ctx, "second", fresh=False, selection=only))
    assert next(r for r in res.runs if r.provider == "claude").status != RunStatus.COMPLETE
    head = engine.store.get_head(ctx.branch.id, "claude")
    assert head.native_session_id is None and head.native_head_id is None
    monkeypatch.delenv("FAKE_FAIL")
    res = asyncio.run(engine.retry(ctx, ["claude"]) if hasattr(engine, "retry") else engine.rerun(ctx, ["claude"]))
    replay = calls("claude")[-1]
    assert "--resume" not in replay["argv"]  # fresh session, rebuilt from Cockpit's record
    assert replay["stdin"].count("second") == 1 and "first" in replay["stdin"]  # no duplicated prompt
    assert next(r for r in res.runs if r.provider == "claude").status == RunStatus.COMPLETE


def _fake_gemini(tmp_path, monkeypatch, auth="oauth-personal"):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    g = bindir / "gemini"
    g.write_text(f"#!{sys.executable}\nimport sys, json\n"
                 "if sys.argv[1:] == ['--version']:\n    print('0.74.1'); sys.exit(0)\n"
                 f"open({str(tmp_path / 'gemini.json')!r}, 'w').write(json.dumps({{'argv': sys.argv[1:], 'stdin': sys.stdin.read()}}))\n"
                 "print(json.dumps({'session_id': 'g1', 'response': 'Gemini answer', 'stats': {}}, indent=2))\n")
    g.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    settings = Path(os.environ["HOME"]) / ".gemini" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"security": {"auth": {"selectedType": auth}}}))
    config = load_config(home=tmp_path)
    config.providers = {"gemini": config.providers["gemini"]}
    config.providers["gemini"].enabled_by_default = True
    return Cockpit(config, Store(tmp_path / "db.sqlite"))


def test_gemini_uses_googles_cli_with_the_same_visible_instruction(tmp_path, monkeypatch):
    from cockpit.config import DEFAULT_CHAT_STYLE

    engine = _fake_gemini(tmp_path, monkeypatch)
    res = asyncio.run(engine.send(engine.ctx("p", "c"), "What is 2+2?", fresh=True))
    assert res.runs[0].status == RunStatus.COMPLETE, res.runs[0].error_message
    assert res.runs[0].output_text == "Gemini answer"
    call = json.loads((tmp_path / "gemini.json").read_text())
    assert call["argv"][:4] == ["-p", "", "-o", "json"] and "--approval-mode" in call["argv"]  # read-only, headless
    assert call["stdin"].startswith("[Instructions from Cockpit, sent the same to every AI]")  # never on the command line
    assert DEFAULT_CHAT_STYLE in call["stdin"] and call["stdin"].endswith("\n\nWhat is 2+2?")


def test_gemini_set_to_an_api_key_is_blocked(tmp_path, monkeypatch):
    engine = _fake_gemini(tmp_path, monkeypatch, auth="gemini-api-key")
    res = asyncio.run(engine.send(engine.ctx("p", "c"), "q", fresh=True))
    assert res.runs[0].status == RunStatus.NEEDS_REAUTH and "bill" in res.runs[0].error_message
    assert not (tmp_path / "gemini.json").exists()  # never started

def test_stop_ends_the_launcher_and_everything_it_started(tmp_path):
    """npm installs Codex as a small launcher that starts the real program: stopping must end both."""
    from cockpit.providers.cli_common import CLIResult, run_cli

    pidfile = tmp_path / "child.pid"
    launcher = tmp_path / "launcher"
    launcher.write_text(
        f"#!{sys.executable}\nimport subprocess, sys, time\n"
        f"child = subprocess.Popen([{sys.executable!r}, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(child.pid))\n"
        "print('started', flush=True)\ntime.sleep(60)\n")
    launcher.chmod(0o755)

    async def go():
        res = CLIResult()
        async for line in run_cli("x", [str(launcher)], stdin_text=None, cwd=tmp_path / "w", env=dict(os.environ),
                                  idle_timeout=30, result=res):
            assert line.startswith("started")
            break  # like a stop: the generator is closed while the CLI is still running

    asyncio.run(go())
    child = int(pidfile.read_text())
    import time as _t

    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        _t.sleep(0.1)
    else:
        os.kill(child, 9)
        raise AssertionError("the program the launcher started was left running")


def test_chatgpt_runs_only_once_its_file_lock_is_proven(env, monkeypatch):
    engine, ctx, calls, home = env
    only = Selection(only=["openai"])
    monkeypatch.setenv("FAKE_LOCK_SILENT", "1")  # the check can't tell: not run this time, checked again next time
    res = asyncio.run(engine.send(ctx, "q1", fresh=True, selection=only))
    r = res.runs[[x.provider for x in res.runs].index("openai")]
    assert r.status == RunStatus.FAILED and "could not yet confirm" in r.error_message and not calls("codex")
    monkeypatch.delenv("FAKE_LOCK_SILENT")
    res = asyncio.run(engine.send(ctx, "q2", fresh=True, selection=only))  # proven locked: runs, and it's remembered
    assert [x for x in res.runs if x.provider == "openai"][0].status == RunStatus.COMPLETE
    assert [v for k, v in engine.store.db.execute("SELECT key, value FROM meta WHERE key LIKE 'file_lock_ok:%'")] == ["ok"]


def test_chatgpt_is_blocked_when_its_file_lock_is_open(env, monkeypatch):
    engine, ctx, calls, home = env
    monkeypatch.setenv("FAKE_LOCK_OPEN", "1")  # this Codex version reads the home-folder file
    res = asyncio.run(engine.send(ctx, "q", fresh=True, selection=Selection(only=["openai"])))
    r = [x for x in res.runs if x.provider == "openai"][0]
    assert r.status == RunStatus.FAILED and "does not work with this version of Codex" in r.error_message
    assert not calls("codex")  # the question was never sent
    from cockpit.domain import AnalysisKind, CockpitError
    asyncio.run(engine.send(ctx, "q2", fresh=True, selection=Selection(only=["claude", "grok"])))
    with pytest.raises(CockpitError, match="file lock"):
        asyncio.run(engine.analyze(engine.refresh(ctx), AnalysisKind.ADJUDICATE, judge="openai"))
