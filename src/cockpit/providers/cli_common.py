"""Shared plumbing for subscription CLI transports.

* argv lists only (asyncio.create_subprocess_exec) - never a shell string.
* Prompts go to stdin unless a CLI can only take them as an argv element.
* Env vars that could make a CLI bill an API key instead of the subscription
  are removed from the child environment (``strip_env``).
* Each provider runs in its own empty working directory, never the user's repo.
* Cancelling the consuming task kills the process (that is how `stop` works).
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import errno
import os
import re
import signal
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Sequence

from ..domain import ChatMessage
from ..secrets import redact
from .base import ErrorKind, ProviderError


def clean_env(strip: Sequence[str], keep: Sequence[str] = ()) -> dict[str, str]:
    """The child's environment without settings that could make it bill an API key or send requests elsewhere."""
    env = dict(os.environ)
    for name in strip:
        if name not in keep:
            env.pop(name, None)
    return env


def which(binary: str, override: str | None = None) -> str | None:
    if override:
        p = Path(override).expanduser()
        return str(p) if p.exists() else None
    return shutil.which(binary)


def with_instruction(instruction: str | None, prompt: str) -> str:
    """For clients with no separate instruction setting (Gemini's generic CLI, the Perplexity website):
    put Cockpit's visible instruction - the same text every AI gets - clearly marked in front of the prompt."""
    if not instruction:
        return prompt
    return ("[Instructions from Cockpit, sent the same to every AI]\n" + instruction.strip()
            + "\n[End of instructions]\n\n" + prompt)


def render_replay(messages: list[ChatMessage]) -> str:
    """Flatten canonical history into one prompt for a fresh CLI session."""
    if len(messages) == 1:
        return messages[0].content
    turns = "\n".join(f'<turn role="{m.role}">\n{m.content}\n</turn>' for m in messages[:-1])
    return (
        "Here is our conversation so far (restored from a saved transcript). "
        "Continue it naturally by answering my latest message.\n\n"
        f"<conversation>\n{turns}\n</conversation>\n\n{messages[-1].content}"
    )


def _has(low: str, *patterns: str) -> bool:
    return any(re.search(p, low) for p in patterns)


def classify_cli_error(provider: str, text: str, label: str = "CLI") -> ProviderError:
    """Fallback when a CLI gives no structured error: read the message. Codes are matched as whole numbers
    ("500", never the 500 inside "1500 tokens"), and sign-in errors need sign-in wording, not just "login"."""
    low = text.lower()
    msg = f"{provider} ({label}): {text.strip()[-400:]}"
    if _has(low, r"no conversation found", r"\bsession\b[^.\n]{0,40}\bnot found\b", r"\bno (?:saved )?session\b") \
            and "model" not in low:
        return ProviderError(ErrorKind.NATIVE_SESSION_LOST, msg)
    if _has(low, r"usage limit", r"rate.?limit", r"\bquota\b", r"too many requests", r"\b429\b"):
        return ProviderError(ErrorKind.RATE_LIMIT, msg)
    if _has(low, r"not logged in", r"\b(?:please |must )?log ?in (?:again|first|to)\b", r"login required", r"unauthori[sz]ed",
            r"\b401\b", r"\bnot authenticated\b", r"authentication (?:failed|required|error)", r"invalid api key",
            r"(?:token|credentials?|session|login) (?:has )?expired", r"\boauth\b.{0,30}(?:fail|expired|invalid)"):
        return ProviderError(ErrorKind.AUTH, msg)
    if "model" in low and _has(low, r"not found", r"\binvalid\b", r"not available", r"not supported", r"\bunknown\b"):
        return ProviderError(ErrorKind.MODEL_UNAVAILABLE, msg)
    if _has(low, r"overloaded", r"\b5(?:00|02|03|29)\b", r"internal server"):
        return ProviderError(ErrorKind.SERVER, msg, retryable=True)
    if _has(low, r"\bnetwork\b", r"connection (?:reset|refused|error|closed|aborted)", r"timed out", r"\bdns\b",
            r"name resolution"):
        return ProviderError(ErrorKind.NETWORK, msg, retryable=True)
    return ProviderError(ErrorKind.INTERNAL, msg)


def unfinished(provider: str, label: str, res: "CLIResult", version: str | None, detail: str = "") -> ProviderError:
    """The CLI ended without the 'finished' event Cockpit expects. A clean exit with nothing Cockpit understood means
    its output format probably changed in an update - say so instead of a vague error."""
    if res.returncode == 0 and not (detail or res.stderr).strip():
        return ProviderError(ErrorKind.PROTOCOL, f"{provider}: {label} ({version or 'unknown version'}) finished but "
                             "printed nothing Cockpit recognises - its output format may have changed. Update Cockpit.")
    return classify_cli_error(provider, detail or res.stderr or f"exit code {res.returncode}", label)


@dataclass
class CLIResult:
    returncode: int | None = None
    stderr: str = ""
    lines: list[str] = field(default_factory=list)


async def run_cli(
    provider: str,
    argv: list[str],
    *,
    stdin_text: str | None,
    cwd: Path,
    env: dict[str, str],
    idle_timeout: float,
    result: CLIResult,
    read_chunks: bool = False,
) -> AsyncIterator[str]:
    """Run a CLI and yield stdout lines (or raw chunks). Fills `result` when done."""
    cwd.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd),
            env=env,
            limit=16 * 1024 * 1024,
            # its own process group, so a stop also ends whatever it started (npm's launcher, agent commands)
            start_new_session=os.name == "posix",
        )
    except OSError as e:
        if getattr(e, "errno", None) == errno.E2BIG:
            raise ProviderError(ErrorKind.BAD_REQUEST, f"{provider}: the conversation is too long to pass to "
                                f"{Path(argv[0]).name} on its command line") from e
        raise ProviderError(ErrorKind.NOT_INSTALLED, f"{provider}: cannot start {argv[0]}: {e}") from e

    stderr_buf = bytearray()

    async def drain_stderr() -> None:
        assert proc.stderr is not None
        while chunk := await proc.stderr.read(4096):
            stderr_buf.extend(chunk)
            if len(stderr_buf) > 40000:  # keep the END: that's where the real error usually is
                del stderr_buf[: len(stderr_buf) - 20000]

    err_task = asyncio.create_task(drain_stderr())
    decoder = codecs.getincrementaldecoder("utf-8")("replace")  # never split a multi-byte char
    try:
        assert proc.stdout is not None
        if stdin_text is not None:
            assert proc.stdin is not None
            try:
                proc.stdin.write(stdin_text.encode())
                await proc.stdin.drain()
                proc.stdin.close()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the CLI exited before reading its input; its output and exit code tell us why
        while True:
            try:
                if read_chunks:
                    data = await asyncio.wait_for(proc.stdout.read(4096), timeout=idle_timeout)
                else:
                    data = await asyncio.wait_for(proc.stdout.readline(), timeout=idle_timeout)
            except asyncio.TimeoutError as e:
                raise ProviderError(ErrorKind.TIMEOUT, f"{provider}: CLI produced no output for {idle_timeout:.0f}s") from e
            if not data:
                tail = decoder.decode(b"", final=True)
                if tail:
                    yield tail
                break
            text = decoder.decode(data)
            if not text:
                continue
            if not read_chunks:
                result.lines.append(text)
            yield text
        await proc.wait()
        await err_task
        result.returncode = proc.returncode
        result.stderr = redact(stderr_buf.decode("utf-8", "replace"))
    finally:
        if proc.returncode is None:
            await stop_process(proc)
        err_task.cancel()


async def stop_process(proc: asyncio.subprocess.Process, grace: float = 2.0) -> None:
    """Stop a CLI and everything it started: polite stop to the whole group, then force after `grace` seconds."""
    def signal_all(sig: int) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            if os.name == "posix":
                os.killpg(proc.pid, sig)
            else:
                proc.kill()

    signal_all(signal.SIGTERM if os.name == "posix" else signal.SIGINT)
    try:
        await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=grace)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        pass
    signal_all(signal.SIGKILL if os.name == "posix" else signal.SIGINT)  # anything left in the group
    with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
        await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=grace)


async def cli_version(binary: str, args: Sequence[str] = ("--version",)) -> str | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            binary, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        return out.decode("utf-8", "replace").strip()[:200] or None
    except (OSError, asyncio.TimeoutError):
        return None
