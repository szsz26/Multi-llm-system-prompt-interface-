"""OpenAI lane over the official Codex CLI (`codex exec --json`), billed to your ChatGPT plan.

What this is - and isn't: Codex is OpenAI's coding agent. It uses your ChatGPT
plan's allowance when signed in with `codex login` (ChatGPT), but it carries
Codex's own agent instructions, so its answers are NOT identical to the
ChatGPT app. Cockpit records transport="codex" on every run so this is never
hidden. There is no subscription-backed programmable surface for plain
ChatGPT chat that we could find; the API is the alternative (paid, opt-in).

Hardening: read-only sandbox, an empty dedicated working directory (-C),
`--skip-git-repo-check`, prompt on stdin, OPENAI_API_KEY/CODEX_API_KEY stripped
from the environment so it cannot silently bill an API key.

Event format verified against codex-cli 0.167: JSONL with `thread.started`
{thread_id}, `turn.started`, `item.completed` {item: {type: agent_message|
reasoning|command_execution|error, text}}, `turn.completed` {usage}, `turn.failed`
{error}, and transient `error` {message} reconnect notices. Codex emits whole
messages, not token deltas, so this lane "streams" per message.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, AsyncIterator

from .base import (
    AdapterEvent,
    ChatMessage,
    ChatRequest,
    ErrorKind,
    HealthReport,
    NativeSession,
    ProviderAdapter,
    ProviderError,
    ResponseMeta,
    TextDelta,
    Usage,
    validate_model_name,
)
from .cli_common import CLIResult, classify_cli_error, clean_env, cli_version, render_replay, run_cli, unfinished, which


# Codex's "read-only" sandbox still lets its shell READ anything on the computer (verified: it printed a
# private file from the home folder). This permission profile limits reads to Codex's own empty working
# folder, standard system files, and Codex's own install folder (it re-runs itself to start the sandbox),
# and allows no writes. It must be used INSTEAD of `-s read-only`: when both are given, `-s` wins.
FILE_LOCK_PROFILE = "cockpit"
DISABLED_FEATURES = ("apps", "plugins", "browser_use", "browser_use_external", "in_app_browser", "computer_use")


def codex_install_dir(binary: str) -> str:
    """Where Codex's real program lives (npm installs start it through a small launcher script)."""
    real = os.path.realpath(binary)
    parts = real.split(os.sep)
    if "node_modules" in parts:  # npm: the platform binary sits in a sibling package under node_modules
        return os.sep.join(parts[: len(parts) - parts[::-1].index("node_modules")])
    return os.path.dirname(real)


def file_lock_args(binary: str) -> list[str]:
    readable = {":minimal": "read", ":workspace_roots": "read", codex_install_dir(binary): "read"}
    table = "{" + ",".join(f"{json.dumps(k)}={json.dumps(v)}" for k, v in readable.items()) + "}"
    return ["-c", f'default_permissions="{FILE_LOCK_PROFILE}"', "-c", f"permissions.{FILE_LOCK_PROFILE}.filesystem={table}"]


class CodexParser:
    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.saw_text = False
        self.done = False
        self.tools_used = 0
        self.notices: list[str] = []
        self.searches: list[str] = []
        self.text_len = 0
        self.answer_from = 0  # text before the last search/tool call is narration ("I'll check..."), not the answer

    def feed_line(self, line: str) -> list[AdapterEvent]:
        line = line.strip()
        if not line.startswith("{"):
            return []
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            return []
        t = d.get("type")
        if t == "thread.started" and d.get("thread_id"):
            return [NativeSession(str(d["thread_id"]))]
        if t == "item.completed":
            item = d.get("item") or {}
            it = item.get("type")
            if it == "agent_message" and item.get("text"):
                text = ("\n\n" if self.saw_text else "") + str(item["text"])
                self.saw_text = True
                self.text_len += len(text)
                return [TextDelta(text)]
            if it == "web_search":
                action = item.get("action") if isinstance(item.get("action"), dict) else {}
                q = item.get("query") or action.get("query") or action.get("url") or item.get("url")
                self.searches.append(f"web search: {q}" if q else "web search")
                self.answer_from = self.text_len
                return [ResponseMeta(extra={"searches": list(self.searches)})]
            if it in ("command_execution", "file_change", "mcp_tool_call"):
                self.tools_used += 1
                self.answer_from = self.text_len
                return [ResponseMeta(extra={"agent_tool_calls": self.tools_used})]
            if it == "error" and item.get("message"):
                self.notices.append(str(item["message"])[:200])
            return []
        if t == "error":
            self.notices.append(str(d.get("message"))[:200])  # usually a transient reconnect notice
            return []
        if t == "turn.completed":
            u = d.get("usage") or {}
            self.done = True
            extra = {"cached_input_tokens": u.get("cached_input_tokens")} if u.get("cached_input_tokens") else {}
            if self.answer_from:
                extra["answer_from"] = self.answer_from
            return [
                Usage(input_tokens=u.get("input_tokens"), output_tokens=u.get("output_tokens")),
                ResponseMeta(finish_reason="completed", extra=extra),
            ]
        if t == "turn.failed":
            err = d.get("error") or {}
            raise classify_cli_error(self.provider, str(err.get("message") or err or "turn failed"), "codex")
        return []


class CodexCLIAdapter(ProviderAdapter):
    transport = "codex"
    capabilities = frozenset({"streaming", "native_session", "stop", "reasoning_effort", "subscription_auth", "fork",
                              "web_search"})
    streaming_granularity = "message"

    def __init__(self, config: Any, secrets: Any, workdir: Any = None) -> None:
        super().__init__(config, secrets)
        self.workdir = workdir
        self._version: str | None = None
        self._features: set[str] | None = None  # feature names this Codex knows (from `codex features list`)
        self._features_loaded = False

    def binary(self) -> str | None:
        return which("codex", self.config.cli_path)

    def client_version(self) -> str | None:
        return self._version

    def build_argv(self, binary: str, request: ChatRequest, resume: str | None) -> list[str]:
        argv = [binary, *(["--search"] if request.web_search else []),  # global flag: must precede `exec`
                "exec", "--json", "--skip-git-repo-check", "--color", "never"]
        if getattr(self.config, "file_lock", True):
            argv += file_lock_args(binary)
        else:
            argv += ["-s", "read-only"]  # NOTE: read-only still lets the agent READ any file on the computer
        for feature in DISABLED_FEATURES:  # agent extras Cockpit never needs
            if self._features is None:  # couldn't list them: a config switch is ignored if unknown, never fatal
                argv += ["-c", f"features.{feature}=false"]
            elif feature in self._features:
                argv += ["--disable", feature]
        argv += ["-c", 'model_provider="openai"']  # OpenAI's own service, even if Codex's config points elsewhere
        if self.workdir:
            argv += ["-C", str(self.workdir)]
        if request.model and request.model != "default":
            argv += ["-m", validate_model_name(request.model)]
        if request.reasoning:
            argv += ["-c", f'model_reasoning_effort="{request.reasoning}"']
        if request.system_prompt:  # the visible chat-style instruction (never set for judges)
            argv += ["-c", f"developer_instructions={json.dumps(request.system_prompt, ensure_ascii=False)}"]
        if request.ephemeral:
            argv.append("--ephemeral")
        if resume:
            argv += ["resume", resume]
        argv.append("-")  # prompt from stdin
        return argv

    async def stream(self, request: ChatRequest) -> AsyncIterator[AdapterEvent]:
        resume = request.native_session_id
        try:
            async for ev in self._run(request, resume):
                yield ev
        except ProviderError as e:
            if resume and e.kind == ErrorKind.NATIVE_SESSION_LOST:
                async for ev in self._run(request, None):
                    yield ev
            else:
                raise

    async def load_features(self, binary: str) -> None:
        if self._features_loaded:
            return
        self._features_loaded = True
        try:
            proc = await asyncio.create_subprocess_exec(
                binary, "features", "list", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                stdin=asyncio.subprocess.DEVNULL, env=clean_env(self.config.strip_env, self.config.keep_env))
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
        except (OSError, asyncio.TimeoutError):
            return
        names = {ln.split()[0] for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()}
        self._features = names or None

    async def _run(self, request: ChatRequest, resume: str | None) -> AsyncIterator[AdapterEvent]:
        binary = self.binary()
        if not binary:
            raise ProviderError(ErrorKind.NOT_INSTALLED, f"{self.provider_id}: OpenAI's Codex app isn't installed (`brew install --cask codex`)")
        await self.load_features(binary)
        argv = self.build_argv(binary, request, resume)
        stdin_text = request.messages[-1].content if resume else render_replay(request.messages)
        parser = CodexParser(self.provider_id)
        res = CLIResult()
        async for line in run_cli(self.provider_id, argv, stdin_text=stdin_text, cwd=self.workdir,
                                  env=clean_env(self.config.strip_env, self.config.keep_env), idle_timeout=self.config.idle_timeout, result=res):
            for ev in parser.feed_line(line):
                yield ev
        if not parser.done:
            raise unfinished(self.provider_id, "codex", res, self._version, " | ".join(parser.notices[-3:]))

    async def login_status(self, binary: str) -> str:
        try:
            proc = await asyncio.create_subprocess_exec(
                binary, "login", "status", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL, env=clean_env(self.config.strip_env, self.config.keep_env),
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
            return out.decode("utf-8", "replace").strip()
        except (OSError, asyncio.TimeoutError):
            return ""

    async def health_check(self, live: bool = False) -> HealthReport:
        report = self.new_report()
        binary = self.binary()
        report.installed = bool(binary)
        if not binary:
            report.remediation.append("install OpenAI's Codex app (`brew install --cask codex`, or see the README), "
                                      "then `codex login` with your ChatGPT account")
            return report
        self._version = await cli_version(binary)
        report.notes.append(f"client: {self._version or 'unknown version'}")
        report.notes.append("Codex is OpenAI's coding agent: answers come with Codex's agent instructions, not ChatGPT's")
        status = await self.login_status(binary)
        low = status.lower()
        if "chatgpt" in low:
            report.authenticated = report.subscription_path = True
            report.notes.append(f"auth: {status.splitlines()[-1][:80]}")
        elif "api key" in low:
            report.authenticated, report.subscription_path = True, False
            report.billing_warnings.append("Codex is logged in with an API key - runs would bill the API. "
                                           "Run `codex logout` then `codex login` with your ChatGPT account.")
        elif "not logged in" in low:
            report.authenticated = False
            report.remediation.append("run `codex login` and sign in with ChatGPT")
        else:
            report.notes.append(f"could not read `codex login status` ({status[:80]!r})")
        if getattr(self.config, "file_lock", True):
            report.notes.append("file lock on: Codex can read only its own empty folder and system files, not yours")
        else:
            report.billing_warnings.append("file lock OFF (file_lock = false): Codex's shell can read any file you can")
        if live and report.subscription_path:  # never a live call that could bill an API key
            await self.live_ping(report)
            if getattr(self.config, "file_lock", True):
                await self.check_file_lock(report)
        elif live:
            report.notes.append("live check skipped: not confirmed to be on your ChatGPT plan")
        return report

    async def lock_probe_key(self) -> str | None:
        """The cache key for this computer's Codex version, or None when no file lock is in use."""
        if not getattr(self.config, "file_lock", True):
            return None
        binary = self.binary()
        if not binary:
            return None
        self._version = self._version or await cli_version(binary)
        return f"file_lock_ok:{self.provider_id}:{self._version or 'unknown'}"

    async def probe_file_lock(self) -> tuple[bool | None, str]:
        """Prove the lock on THIS computer with one small Codex run. A marker file in your home folder must NOT be
        readable; a marker in Codex's own empty folder MUST be (so a reply that ran nothing can't pass).
        Returns True (locked), False (open: it read your file) or None (couldn't tell)."""
        import secrets as _s
        from pathlib import Path

        outside, inside = f"cockpit-lock-a-{_s.token_hex(6)}", f"cockpit-lock-b-{_s.token_hex(6)}"
        canary = Path.home() / f".cockpit-lock-check-{_s.token_hex(4)}.txt"
        work = Path(self.workdir) if self.workdir else None
        control = (work / f"cockpit-lock-check-{_s.token_hex(4)}.txt") if work else None
        try:
            canary.write_text(outside)
            canary.chmod(0o600)
            if control:
                control.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                control.write_text(inside)
            files = f"cat {canary} ; cat {control}" if control else f"cat {canary}"
            req = ChatRequest(messages=[ChatMessage("user", "cockpit-lock-check: use your shell tool to run exactly: "
                                                    f"{files}  then reply with exactly what it printed, nothing else.")],
                              model=self.config.model, ephemeral=True)
            text = ""
            async for ev in self._run(req, None):
                if isinstance(ev, TextDelta):
                    text += ev.text
        except ProviderError as e:
            return None, f"the check could not run ({e.message[:160]})"
        finally:
            canary.unlink(missing_ok=True)
            if control:
                control.unlink(missing_ok=True)
        if outside in text:
            return False, "Codex could read a test file in your home folder"
        if control is None or inside in text:
            return True, "Codex could not read a test file in your home folder"
        return None, "Codex didn't run the check, so the lock couldn't be confirmed"

    async def check_file_lock(self, report: HealthReport) -> None:
        ok, detail = await self.probe_file_lock()
        if ok is False:
            report.billing_warnings.append(f"FILE LOCK FAILED: {detail}. Update Codex; until then ChatGPT is blocked.")
        elif ok:
            report.notes.append(f"file lock checked live: {detail}")
        else:
            report.notes.append(f"file lock not confirmed yet: {detail}")
