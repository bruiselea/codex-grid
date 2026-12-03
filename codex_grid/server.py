from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import shutil
import subprocess
import threading


def codex_executable() -> Path:
    runtime = os.environ.get("CODEX_APP_RUNTIME_CLI_PATH")
    if runtime and Path(runtime).is_file():
        return Path(runtime)

    desktop_bin = Path(os.environ["LOCALAPPDATA"]) / "OpenAI" / "Codex" / "bin"
    candidates = list(desktop_bin.glob("*/codex.exe"))
    if candidates:
        return max(candidates, key=lambda path: path.stat().st_mtime)

    executable = shutil.which("codex.exe")
    if executable:
        return Path(executable)
    npm_dir = Path(os.environ["APPDATA"]) / "npm" / "node_modules" / "@openai"
    for package in (npm_dir / "codex" / "node_modules" / "@openai", npm_dir):
        for candidate in package.glob("codex-win32-*/vendor/*/bin/codex.exe"):
            return candidate
    raise FileNotFoundError("Codex Desktop または Codex CLI をインストールしてください。")


class AppServer:
    """One stdio connection, shared by all eight panes."""

    def __init__(self, on_event, executable: Path | None = None) -> None:
        self.on_event = on_event
        self.inbox = SimpleQueue()
        self.pending = {}
        self.sequence = 0
        env = os.environ.copy()
        for key in (
            "CODEX_INTERNAL_ORIGINATOR_OVERRIDE", "CODEX_APP_TOOLS_PIPE_PATH",
            "CODEX_SESSION_ID", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID",
            "CODEX_PERMISSION_PROFILE", "CODEX_TASK_WORKSPACE_VERIFYING_IDENTITY",
        ):
            env.pop(key, None)
        self.process = subprocess.Popen(
            [executable or codex_executable(), "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        with self.process.stdout as stdout:
            for line in stdout:
                try:
                    self.inbox.put(json.loads(line))
                except ValueError:
                    continue
        self.inbox.put(None)

    def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict, callback) -> None:
        self.sequence += 1
        try:
            self._send({"id": self.sequence, "method": method, "params": params})
        except (OSError, ValueError):
            callback(None, "Codex との接続が切れました。")
        else:
            self.pending[self.sequence] = callback

    def initialized(self) -> None:
        self._send({"method": "initialized"})

    def reply(self, request_id, *, result=None, error=None) -> None:
        try:
            self._send({"id": request_id, **({"error": error} if error else {"result": result})})
        except (OSError, ValueError):
            pass

    def poll(self) -> bool:
        for _ in range(200):
            try:
                message = self.inbox.get_nowait()
            except Empty:
                break
            if message is None:
                callbacks, self.pending = self.pending, {}
                for callback in callbacks.values():
                    callback(None, "Codex との接続が切れました。")
                return False
            if "method" in message:
                self.on_event(message)
            else:
                callback = self.pending.pop(message.get("id"), None)
                if callback:
                    error = message.get("error")
                    callback(message.get("result"), error.get("message") if error else None)
        return True

    def close(self) -> None:
        self.process.stdin.close()
