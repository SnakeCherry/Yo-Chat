"""Read-only checks for the three services, separate from the UI request loop."""

from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
import os
import subprocess
import time

import httpx

from . import ROOT, PORT
from .services import WHISPER, SPEECH_PORT, SPARK_PORT


def listeners():
    result = subprocess.run(
        [
            "/usr/sbin/lsof",
            "-nP",
            "-a",
            "-u",
            str(os.getuid()),
            "-iTCP:18178",
            "-iTCP:18179",
            "-iTCP:8002",
            "-sTCP:LISTEN",
            "-Fpcn",
        ],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    entries = {}
    pid = command = ""
    for row in result.stdout.splitlines():
        if row.startswith("p"):
            pid = row[1:]
        elif row.startswith("c"):
            command = row[1:]
        elif row.startswith("n127.0.0.1:"):
            entries[int(row.split(":")[-1])] = (pid, command)
    return entries


def owns(port, entry):
    if not entry:
        return False
    pid, name = entry
    if name != {SPEECH_PORT: "whisper-server", PORT: "llama-server", SPARK_PORT: "ssh"}[port]:
        return False
    argv = subprocess.run(
        ["/bin/ps", "-ww", "-p", pid, "-o", "command="], capture_output=True, text=True, timeout=2, check=False
    ).stdout.strip()
    if port == SPEECH_PORT:
        return argv.startswith(str(WHISPER) + " ") and "--inference-path /v1/audio/transcriptions" in argv
    if port == PORT:
        return (
            argv.startswith(str(ROOT / "engines/llama.cpp/llama-b8500/llama-server") + " ")
            and str(ROOT / "models/qwen3-4b/model.gguf") in argv
        )
    if argv.endswith(" spark") and "8002:127.0.0.1:8002" in argv:
        return True
    if "[mux]" in argv:
        check = subprocess.run(
            ["/usr/bin/ssh", "-o", "BatchMode=yes", "-O", "check", "spark"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return check.returncode == 0 and f"(pid={pid})" in check.stderr
    return False


def check(port, entry, model, key):
    try:
        if not owns(port, entry):
            return "conflict" if entry else "offline"
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=2) as client:
            if port == SPARK_PORT:
                r = client.get(base + "/v1/models", headers={"Authorization": f"Bearer {key}"} if key else {})
                if r.status_code in (401, 403):
                    return "auth error"
                r.raise_for_status()
                return "ready" if any(m.get("id") == model for m in r.json()["data"]) else "wrong model"
            if client.get(base + "/health").json().get("status") != "ok":
                return "starting"
            # Upstream serves a static home page. Check the configured endpoint directly.
            if port == SPEECH_PORT and not client.options(base + "/v1/audio/transcriptions").is_success:
                return "wrong route"
            return "ready"
    except (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return "unavailable"


class Health:
    def __init__(self, cfg):
        self.cfg = cfg
        self.state = {"speech": "starting", "local": "starting", "spark": "starting", "ssh": "checking"}
        if (ROOT / "spark-disabled").exists():
            self.state.update(spark="disabled", ssh="disabled")
        self.updated = {}
        self.retry_at = 0
        self.spark_reads = set()

    def ready(self, key):
        return self.state[key] == "ready" and time.monotonic() - self.updated.get(key, 0) < 25

    async def wait(self, key, seconds):
        end = time.monotonic() + seconds
        while not self.ready(key) and time.monotonic() < end:
            if key == "spark" and self.state[key] != "starting":
                break
            if self.state[key] in ("conflict", "auth error", "wrong route", "wrong model"):
                break
            await asyncio.sleep(0.1)
        return self.ready(key)

    @asynccontextmanager
    async def spark_read(self):
        """Interrupt only a blocked model read, never a local action or confirmation."""
        if not self.ready("spark"):
            raise TimeoutError("Spark unavailable")
        async with asyncio.timeout(None) as deadline:
            self.spark_reads.add(deadline)
            try:
                yield
            finally:
                self.spark_reads.discard(deadline)

    async def probe(self, session, key, port, entry):
        from .. import assistant

        status = await asyncio.to_thread(
            check,
            port,
            entry,
            self.cfg.provider.partition(":")[2],
            self.cfg.api_key("openai-compatible") if key == "spark" else None,
        )
        self.state[key] = status
        self.updated[key] = time.monotonic()
        if key == "spark":
            if status != "ready":
                for deadline in self.spark_reads:
                    if not deadline.expired():
                        deadline.reschedule(0)
            self.state["ssh"] = "connected" if status in ("ready", "wrong model", "auth error") else "check tunnel"
        if (
            key == "local"
            and status == "offline"
            and (ROOT / "runtime/router.pid").exists()
            and time.monotonic() > self.retry_at
        ):
            from .manage import warm

            self.retry_at = time.monotonic() + 60
            warm()
        await session.emit(
            "assistant.services", config="Check local/config JSON" if assistant.config_error else "", **self.state
        )

    async def watch(self, session):
        from .. import assistant

        # A stalled model endpoint must never hold up another service's refresh.
        ports = {"speech": SPEECH_PORT, "local": PORT}
        if self.state["spark"] != "disabled":
            ports["spark"] = SPARK_PORT
        pending = {}
        try:
            while True:
                try:
                    entries = await asyncio.to_thread(listeners)
                except (OSError, subprocess.SubprocessError, ValueError):
                    entries = {}
                assistant.current(self.cfg, session.platform)
                for key, port in ports.items():
                    if key in pending:
                        if not pending[key].done():
                            continue
                        if pending[key].exception() is not None:
                            self.state[key] = "unavailable"
                    pending[key] = asyncio.create_task(self.probe(session, key, port, entries.get(port)))
                await asyncio.sleep(10 if all(self.ready(key) for key in ports) else 3)
        finally:
            for task in pending.values():
                task.cancel()
            await asyncio.gather(*pending.values(), return_exceptions=True)
