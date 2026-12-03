from __future__ import annotations

import json
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .server import AppServer
from .voice import NativeTextBox, start_voice_typing


BACKGROUND = "#101418"
PANEL = "#1a2128"
SURFACE = "#232d36"
BORDER = "#343f48"
TEXT = "#edf1f4"
MUTED = "#a9bac7"
ACCENT = "#b9edcf"
WARNING = "#f2c28a"
FONT = "Yu Gothic UI"
COLUMNS, ROWS = 4, 2
STATE_FILE = Path.home() / ".codex-grid" / "workspace.json"
LEGACY_STATE_FILE = Path(os.environ["LOCALAPPDATA"]) / "CodexGrid" / "workspace.json"
CHAT_LIST = {"limit": 100, "sortKey": "updated_at",
             "sourceKinds": ["appServer", "cli", "vscode", "exec", "unknown"]}


def label(parent, text="", *, color=TEXT, size=10, bold=False, bg=PANEL, **options):
    return tk.Label(
        parent, text=text, bg=bg, fg=color, anchor="w",
        font=(FONT, size, "bold" if bold else "normal"), **options,
    )


def button(parent, text, command, *, primary=False):
    return tk.Button(
        parent, text=text, command=command, cursor="hand2", bd=0, padx=9, pady=3,
        bg=ACCENT if primary else SURFACE, fg=BACKGROUND if primary else TEXT,
        activebackground="#87c7a7" if primary else BORDER,
        activeforeground=BACKGROUND if primary else TEXT, disabledforeground="#8997a3",
        font=(FONT, 10), highlightthickness=1, highlightcolor=ACCENT,
        highlightbackground=ACCENT if primary else SURFACE,
    )


def text_area(parent, *, height):
    return tk.Text(
        parent, height=height, width=1, wrap="char", bd=0, padx=10, pady=7,
        bg=BACKGROUND, fg=TEXT, insertbackground=TEXT, selectbackground="#3b6255",
        highlightthickness=0, font=(FONT, 11),
    )


def chat_title(thread: dict) -> str:
    name = thread.get("name") or thread.get("preview") or "新しいチャット"
    return " ".join(name.split())[:100]


def item_text(item: dict) -> tuple[str, str] | None:
    kind = item.get("type")
    if kind == "userMessage":
        text = "\n".join(
            part.get("text", "") if part.get("type") == "text" else "[添付]"
            for part in item.get("content", [])
        )
        return "あなた", text
    if kind in {"agentMessage", "plan"}:
        return "Codex", item.get("text", "")
    return None


class Pane:
    def __init__(self, app: Workspace, index: int) -> None:
        self.app = app
        self.index = index
        self.thread: dict = {}
        self.cwd = ""
        self.loaded = False
        self.loading = False
        self.sending = False
        self.turn_id = None
        self.cursor = None
        self.history_revision = 0
        self.streaming = None
        self.pending_prompts = set()
        self.tools = {}
        self.frame = tk.Frame(app.grid, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        top = tk.Frame(self.frame, bg=PANEL, padx=9, pady=6)
        top.pack(fill="x")
        label(top, f"{index + 1:02d}", color=ACCENT, size=10, bold=True).pack(side="left", padx=(0, 8))
        self.status = label(top, color=MUTED, size=9)
        self.status.pack(side="left")
        self.zoom = button(top, "拡大", lambda: app.focus(self))
        self.zoom.pack(side="right")
        self.pick = button(top, "開く", lambda: app.open_picker(self))
        self.pick.pack(side="right", padx=(0, 5))

        title_row = tk.Frame(self.frame, bg=PANEL, padx=9)
        title_row.pack(fill="x", pady=(0, 4))
        self.older = button(title_row, "履歴 ↑", self.older_history)
        self.title = label(title_row, size=12, bold=True)
        self.title.pack(side="left", fill="x", expand=True)
        self.path = label(self.frame, color=MUTED, size=9, padx=9)
        self.path.pack(fill="x", pady=(0, 7))

        content = tk.Frame(self.frame, bg=BACKGROUND)
        content.pack(fill="both", expand=True, padx=8)
        self.log = text_area(content, height=3)
        scroll = ttk.Scrollbar(content, orient="vertical", command=self.log.yview)
        scroll.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=scroll.set, state="disabled")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("speaker", foreground=ACCENT, font=(FONT, 9, "bold"))
        self.log.tag_configure("note", foreground=MUTED, font=(FONT, 10))
        self.log.tag_configure("error", foreground=WARNING, font=(FONT, 10))

        self.empty = tk.Frame(content, bg=PANEL)
        button(self.empty, "＋ チャットを開く", lambda: app.open_picker(self)).place(
            relx=0.5, rely=0.43, anchor="center"
        )
        self.composer = tk.Frame(self.frame, bg=SURFACE)
        self.input = text_area(self.composer, height=2)
        self.input.pack(side="left", fill="both", expand=True)
        self.input.bind("<Control-Return>", self.send)
        self.action = button(self.composer, "送信", self.send, primary=True)
        self.action.pack(side="right", padx=5, pady=5)
        self.voice = button(self.composer, "音声入力", lambda: app.open_voice(self))
        self.voice.pack(side="right", pady=5)
        self.refresh()


    @property
    def thread_id(self):
        return self.thread.get("id")

    @property
    def busy(self):
        return self.sending or self.turn_id is not None or bool(self.pending_prompts)

    @property
    def dictating(self) -> bool:
        return self.app.voice_dialog is not None and self.app.voice_dialog.pane is self

    def refresh(self) -> None:
        assigned = bool(self.cwd or self.thread_id)
        state, color = "空き", MUTED
        if self.pending_prompts:
            state, color = "確認待ち", WARNING
        elif self.turn_id:
            state, color = "実行中", ACCENT
        elif self.sending or self.loading:
            state, color = "読み込み中", ACCENT
        elif assigned:
            state = "待機中" if self.app.ready else "未接続"
        self.status.configure(text=f"● {state}", fg=color)
        self.title.configure(text=chat_title(self.thread) if self.thread_id else
                             (Path(self.cwd).name or self.cwd) if self.cwd else "")
        self.path.configure(text=self.cwd)
        self.pick.configure(state="disabled" if self.busy or self.dictating else "normal")
        if self.cursor:
            self.older.pack(side="right", before=self.title)
            self.older.configure(state="normal" if not self.loading and self.app.ready else "disabled")
        else:
            self.older.pack_forget()
        if assigned:
            self.empty.place_forget()
            self.composer.pack(fill="x", padx=8, pady=8)
            self.pick.pack(side="right", padx=(0, 5))
        else:
            self.composer.pack_forget()
            self.pick.pack_forget()
            self.empty.place(relwidth=1, relheight=1)
            self.empty.lift()
        editable = assigned and not (self.busy or self.dictating)
        self.input.configure(state="normal" if editable else "disabled")
        self.voice.configure(state="normal" if editable else "disabled")
        if self.turn_id:
            self.action.configure(text="停止", command=self.interrupt, state="normal" if self.app.ready else "disabled")
        else:
            can_send = self.app.ready and editable and not self.loading
            self.action.configure(text="送信", command=self.send, state="normal" if can_send else "disabled")

    def write(self, speaker: str, text: str, *, tag="", at="end", raw=False) -> None:
        if not text:
            return
        follow = self.log.yview()[1] >= 0.97
        self.log.configure(state="normal")
        self.log.mark_set("append", "end-1c" if at == "end" else at)
        self.log.mark_gravity("append", "right")
        if speaker:
            self.log.insert("append", f"{speaker}\n", "speaker")
        self.log.insert("append", text if raw else text + "\n\n", tag)
        self.log.configure(state="disabled")
        if follow and at == "end":
            self.log.see("end")

    def reset_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def assign(self, thread=None, cwd="") -> bool:
        if self.busy or self.dictating:
            return False
        if self.loaded and self.thread_id and self.app.ready:
            self.app.request("thread/unsubscribe", {"threadId": self.thread_id}, lambda *_: None)
        self.thread = thread or {}
        self.cwd = self.thread.get("cwd") or cwd
        self.loaded = False
        self.cursor = None
        self.history_revision += 1
        self.loading = False
        self.tools.clear()
        self.input.configure(state="normal")
        self.input.delete("1.0", "end")
        self.reset_log()
        self.refresh()
        self.app.save()
        if self.thread_id and self.app.ready:
            self.history()
        return True

    def history(self, cursor=None) -> None:
        revision = self.history_revision
        self.loading = True
        self.refresh()

        def done(result, error):
            if revision != self.history_revision:
                return
            self.loading = False
            if error:
                self.write("", error, tag="error")
            else:
                self.cursor = result.get("nextCursor")
                at = "1.0" if cursor else "end"
                entries = []
                for turn in reversed(result["data"]):
                    for item in turn.get("items", []):
                        if entry := item_text(item):
                            entries.append(entry)
                for speaker, content in reversed(entries) if cursor else entries:
                    self.write(speaker, content, at=at)
                if not cursor:
                    self.log.see("end")
            self.refresh()

        self.app.request("thread/turns/list", {
            "threadId": self.thread_id, "limit": 12, "sortDirection": "desc",
            "itemsView": "full", **({"cursor": cursor} if cursor else {}),
        }, done)

    def older_history(self) -> None:
        if self.cursor and not self.loading:
            self.history(self.cursor)

    def send(self, _event=None):
        prompt = self.input.get("1.0", "end-1c").strip()
        if not prompt or self.busy or self.dictating or self.loading or not self.app.ready:
            return "break"
        self.input.delete("1.0", "end")
        self.sending = True
        self.refresh()

        def failed(error):
            self.sending = False
            self.refresh()
            self.input.insert("1.0", prompt)
            self.write("", error, tag="error")

        def started(_result, error):
            self.sending = False
            if error:
                failed(error)
            self.refresh()

        def start_turn():
            self.app.request("turn/start", {
                "threadId": self.thread_id, "input": [{"type": "text", "text": prompt, "text_elements": []}],
            }, started)

        def ready(result, error):
            if error:
                failed(error)
                return
            self.loaded = True
            self.thread = result["thread"]
            self.app.save()
            start_turn()

        if self.loaded:
            start_turn()
        elif self.thread_id:
            self.app.request("thread/resume", {"threadId": self.thread_id, "excludeTurns": True}, ready)
        else:
            self.app.request("thread/start", {"cwd": self.cwd}, ready)
        return "break"

    def interrupt(self) -> None:
        if self.turn_id:
            self.app.request("turn/interrupt", {
                "threadId": self.thread_id, "turnId": self.turn_id,
            }, lambda _, error: self.write("", error, tag="error") if error else None)

    def event(self, method: str, params: dict) -> None:
        if method == "turn/started":
            self.turn_id = params["turn"]["id"]
        elif method == "turn/completed":
            turn = params["turn"]
            self.turn_id = None
            self.tools.clear()
            self.streaming = None
            if turn["status"] == "failed":
                self.write("", (turn.get("error") or {}).get("message", "実行に失敗しました。"), tag="error")
            elif turn["status"] == "interrupted":
                self.write("", "停止しました。", tag="note")
            self.app.save()
        elif method == "item/agentMessage/delta":
            if self.streaming != params["itemId"]:
                self.streaming = params["itemId"]
                self.write("Codex", params["delta"], raw=True)
            else:
                self.write("", params["delta"], raw=True)
        elif method == "item/started":
            item = params["item"]
            if item["type"] in {"commandExecution", "fileChange"}:
                self.tools[item["id"]] = item
        elif method == "item/completed":
            item = params["item"]
            if self.streaming == item["id"]:
                self.write("", "\n\n", raw=True)
                self.streaming = None
            elif entry := item_text(item):
                self.write(*entry)
                if item["type"] == "userMessage" and not (self.thread.get("name") or self.thread.get("preview")):
                    self.thread["preview"] = entry[1]
                    self.app.save()
            elif item["type"] == "commandExecution":
                command = " ".join(item.get("command", "").split())[:180]
                self.write("", f"コマンド · {item.get('status', '')}\n{command}", tag="note")
            elif item["type"] == "fileChange":
                changes = "\n".join(change["path"] for change in item.get("changes", []))
                self.write("", f"ファイル変更 · {item.get('status', '')}\n{changes}", tag="note")
            self.tools.pop(item["id"], None)
        elif method == "thread/closed":
            self.loaded = False
        elif method == "thread/name/updated":
            self.thread["name"] = params.get("threadName")
            self.app.save()
        elif method == "warning":
            self.write("", params.get("message", ""), tag="note")
        self.refresh()



class Workspace:
    def __init__(self, owner: tk.Tk, on_close) -> None:
        self.on_close = on_close
        self.ready = False
        self.server = None
        self.focused = None
        self.picker = None
        self.voice_dialog = None
        self.prompts = {}
        self.closed = False
        self.window = tk.Toplevel(owner, bg=BACKGROUND)
        self.window.title("Codex Grid — ワークスペース")
        self.window.geometry("1500x830")
        self.window.minsize(1000, 580)
        self.window.state("zoomed")
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", self.leave_focus)
        header = tk.Frame(self.window, bg=BACKGROUND, padx=18, pady=13)
        header.pack(fill="x")
        label(header, "Codex Grid", bg=BACKGROUND, size=21, bold=True).pack(side="left")
        label(header, "4列 × 2段", bg=BACKGROUND, color=MUTED).pack(side="left", padx=(12, 0))
        self.connection = label(header, bg=BACKGROUND, color=MUTED)
        self.connection.pack(side="right")
        self.reconnect = button(header, "再接続", self.connect)
        self.recent = button(header, "最近のプロジェクト", self.open_recent, primary=True)
        self.recent.pack(side="left", padx=15)
        self.grid = tk.Frame(self.window, bg=BACKGROUND, padx=12, pady=1)
        self.grid.pack(fill="both", expand=True)
        self.panes = [Pane(self, index) for index in range(COLUMNS * ROWS)]
        self.layout()
        self.restore()
        self.connect()
        self.window.after(25, self.poll)

    def layout(self) -> None:
        uniform = "panes" if self.focused is None else ""
        for column in range(COLUMNS):
            self.grid.columnconfigure(column, weight=int(self.focused is None or column == 0), uniform=uniform)
        for row in range(ROWS):
            self.grid.rowconfigure(row, weight=int(self.focused is None or row == 0), uniform=uniform)
        for pane in self.panes:
            pane.frame.grid_remove()
            pane.zoom.configure(text="一覧" if self.focused is pane else "拡大")
        if self.focused is not None:
            self.focused.frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        else:
            for pane in self.panes:
                row, column = divmod(pane.index, COLUMNS)
                pane.frame.grid(row=row, column=column, sticky="nsew", padx=5, pady=5)

    def focus(self, pane: Pane) -> None:
        self.focused = None if self.focused is pane else pane
        self.layout()
        pane.input.focus_set()

    def leave_focus(self, _event=None) -> None:
        if self.focused:
            self.focus(self.focused)

    def request(self, method: str, params: dict, callback) -> None:
        if self.server:
            self.server.request(method, params, callback)
        else:
            callback(None, "Codex に接続してください。")

    def connect(self) -> None:
        if self.server:
            return
        self.connection.configure(text="Codex に接続中…", fg=MUTED)
        self.reconnect.pack_forget()
        self.recent.configure(state="disabled")
        try:
            self.server = AppServer(self.event)
        except OSError as error:
            self.disconnected(str(error))
            return

        def initialized(_, error):
            if error:
                self.disconnected(error)
                return
            try:
                self.server.initialized()
            except (OSError, ValueError) as failure:
                self.disconnected(str(failure))
                return
            self.ready = True
            self.connection.configure(text="● Codex に接続済み", fg=ACCENT)
            self.recent.configure(state="normal")
            for pane in self.panes:
                if pane.thread_id:
                    pane.reset_log()
                    pane.history()
                pane.refresh()

        self.request("initialize", {"clientInfo": {
            "name": "codex_grid", "title": "Codex Grid", "version": "1.0.0",
        }}, initialized)

    def disconnected(self, error: str) -> None:
        if self.server:
            self.server.close()
            self.server = None
        self.ready = False
        self.connection.configure(text=f"未接続 · {error}", fg=WARNING)
        self.reconnect.pack(side="right", padx=(8, 12))
        self.recent.configure(state="disabled")
        for request_id in list(self.prompts):
            self.dismiss_prompt(request_id)
        for pane in self.panes:
            pane.loaded = False
            pane.turn_id = None
            pane.streaming = None
            pane.refresh()

    def poll(self) -> None:
        if self.closed:
            return
        server = self.server
        if server and not server.poll() and self.server is server:
            self.disconnected("Codex のプロセスが終了しました。")
        self.window.after(25, self.poll)

    def restore(self) -> None:
        try:
            try:
                saved_text = STATE_FILE.read_text(encoding="utf-8")
            except FileNotFoundError:
                saved_text = LEGACY_STATE_FILE.read_text(encoding="utf-8")
            saved = json.loads(saved_text)
            if not isinstance(saved, list):
                return
        except (OSError, ValueError):
            return
        for pane, data in zip(self.panes, saved):
            if not isinstance(data, dict):
                continue
            thread = data.get("thread")
            pane.thread = thread if isinstance(thread, dict) else {}
            pane.cwd = str(data.get("cwd", ""))
            pane.refresh()

    def save(self) -> None:
        data = []
        for pane in self.panes:
            thread = {key: pane.thread.get(key) for key in ("id", "name", "preview", "cwd") if key in pane.thread}
            data.append({"thread": thread, "cwd": pane.cwd})
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temp = STATE_FILE.with_suffix(f".{os.getpid()}.tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temp.replace(STATE_FILE)
        except OSError as error:
            self.connection.configure(text=f"配置を保存できませんでした · {error}", fg=WARNING)

    def open_picker(self, pane: Pane) -> None:
        if self.picker:
            self.picker.window.lift()
            return
        self.picker = ChatPicker(self, pane)

    def open_voice(self, pane: Pane) -> None:
        if self.voice_dialog:
            self.voice_dialog.window.lift()
            return
        if pane.busy or not (pane.cwd or pane.thread_id):
            return
        try:
            self.voice_dialog = VoiceDialog(self, pane)
        except OSError:
            messagebox.showerror("音声入力", "音声入力欄を開けませんでした。", parent=self.window)
            return
        pane.refresh()

    def open_recent(self) -> None:
        if not any(not (pane.cwd or pane.thread_id) for pane in self.panes):
            messagebox.showinfo("Codex Grid", "すべての枠を使用中です。", parent=self.window)
            return
        self.recent.configure(state="disabled")

        def done(result, error):
            self.recent.configure(state="normal")
            if error:
                messagebox.showerror("Codex Grid", error, parent=self.window)
                return
            empty = iter(pane for pane in self.panes if not (pane.cwd or pane.thread_id))
            seen = {os.path.normcase(os.path.normpath(pane.cwd)) for pane in self.panes if pane.cwd}
            opened = 0
            for chat in result["data"]:
                cwd = chat.get("cwd")
                if not cwd:
                    continue
                key = os.path.normcase(os.path.normpath(cwd))
                if key in seen:
                    continue
                pane = next(empty, None)
                if pane is None:
                    break
                pane.assign(thread=chat)
                seen.add(key)
                opened += 1
            if not opened:
                messagebox.showinfo("Codex Grid", "追加できる最近のプロジェクトがありません。", parent=self.window)

        self.request("thread/list", CHAT_LIST, done)

    def event(self, message: dict) -> None:
        method = message["method"]
        params = message.get("params") or {}
        pane = next((p for p in self.panes if p.thread_id and p.thread_id == params.get("threadId")), None)
        if "id" in message:
            if pane and method in {
                "item/commandExecution/requestApproval", "item/fileChange/requestApproval",
                "item/permissions/requestApproval", "item/tool/requestUserInput", "mcpServer/elicitation/request",
            }:
                self.prompt(pane, message["id"], method, params)
            else:
                self.server.reply(message["id"], error={"code": -32601, "message": "Unsupported by Codex Grid"})
            return
        if method == "serverRequest/resolved":
            self.dismiss_prompt(params["requestId"])
        elif pane:
            pane.event(method, params)

    def prompt(self, pane: Pane, request_id, method: str, params: dict) -> None:
        dialog = tk.Toplevel(self.window, bg=PANEL)
        dialog.title(f"Codex Grid — 枠 {pane.index + 1} の確認")
        dialog.geometry("630x390")
        dialog.transient(self.window)
        label(dialog, chat_title(pane.thread), size=13, bold=True, padx=12, pady=9).pack(fill="x")
        details = text_area(dialog, height=5)
        details.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        footer = tk.Frame(dialog, bg=PANEL, padx=12, pady=8)
        footer.pack(fill="x")
        pane.pending_prompts.add(request_id)
        pane.refresh()
        self.prompts[request_id] = (pane, dialog)

        def respond(result):
            self.server.reply(request_id, result=result)
            self.dismiss_prompt(request_id)

        def choose(text, result, primary=False):
            button(footer, text, lambda: respond(result), primary=primary).pack(side="right", padx=(5, 0))

        tool = pane.tools.get(params.get("itemId"), {})
        body = params.get("reason") or params.get("message") or ""
        if method == "item/tool/requestUserInput":
            fields = {}
            for question in params.get("questions", []):
                body += f"\n{question.get('header', '')}\n{question.get('question', '')}\n"
                body += "\n".join(f"• {o['label']}　{o.get('description', '')}" for o in question.get("options") or [])
                line = tk.Frame(footer, bg=PANEL)
                line.pack(fill="x", pady=3)
                label(line, question.get("header") or "回答", padx=3).pack(side="left")
                entry = ttk.Entry(line, show="•" if question.get("isSecret") else "")
                entry.pack(side="left", fill="x", expand=True)
                fields[question["id"]] = entry

            def answers():
                values = {key: {"answers": [entry.get()]} for key, entry in fields.items() if entry.get().strip()}
                respond({"answers": values})

            button(footer, "回答する", answers, primary=True).pack(side="right")
            cancel = {"answers": {}}
        elif method == "item/permissions/requestApproval":
            permissions = params.get("permissions") or {}
            body += "\n" + json.dumps(permissions, ensure_ascii=False, indent=2)
            choose("このターンのみ許可", {"permissions": permissions, "scope": "turn"}, True)
            cancel = {"permissions": {}, "scope": "turn"}
        elif method == "mcpServer/elicitation/request":
            body += f"\n{params.get('serverName', '')}\n{params.get('url') or ''}"
            cancel = {"action": "decline", "content": None}
        else:
            network = params.get("networkApprovalContext")
            if network:
                body += f"\n接続先: {network.get('host', '')} ({network.get('protocol', '')})"
            elif method == "item/commandExecution/requestApproval":
                body += f"\n{params.get('cwd') or tool.get('cwd', '')}\n{params.get('command') or tool.get('command', '')}"
            else:
                body += "\n" + "\n\n".join(
                    f"{change['path']}\n{change.get('diff', '')}" for change in tool.get("changes", [])
                )
            if params.get("additionalPermissions"):
                body += "\n" + json.dumps(params["additionalPermissions"], ensure_ascii=False, indent=2)
            decisions = params.get("availableDecisions")
            if decisions is None or "accept" in decisions:
                choose("今回のみ承認", {"decision": "accept"}, True)
            cancel = {"decision": "decline" if decisions is None or "decline" in decisions else "cancel"}
        details.insert("1.0", body.strip())
        details.configure(state="disabled")
        choose("拒否 / 閉じる", cancel)
        dialog.protocol("WM_DELETE_WINDOW", lambda: respond(cancel))

    def dismiss_prompt(self, request_id) -> None:
        prompt = self.prompts.pop(request_id, None)
        if prompt:
            pane, dialog = prompt
            pane.pending_prompts.discard(request_id)
            dialog.destroy()
            pane.refresh()

    def close(self, *, force=False) -> bool:
        if not force and any(pane.busy for pane in self.panes):
            if not messagebox.askyesno("Codex Grid", "実行中のチャットがあります。作業画面を閉じますか？", parent=self.window):
                return False
        self.closed = True
        if self.voice_dialog:
            self.voice_dialog.close()
        if self.server:
            self.server.close()
        self.window.destroy()
        self.on_close()
        return True


class VoiceDialog:
    def __init__(self, app: Workspace, pane: Pane) -> None:
        self.app = app
        self.pane = pane
        self.insertion = pane.input.index("insert")
        self.window = tk.Toplevel(app.window, bg=PANEL, padx=14, pady=12)
        self.window.title(f"枠 {pane.index + 1} · 音声入力")
        self.window.geometry("590x270")
        self.window.minsize(470, 235)
        self.window.transient(app.window)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _: self.close())
        label(self.window, chat_title(pane.thread) if pane.thread_id else Path(pane.cwd).name,
              size=13, bold=True).pack(fill="x")
        self.status = label(self.window, "Windowsの「聞き取り中」が表示されたら話してください。", color=MUTED)
        self.status.pack(fill="x", pady=(4, 8))
        holder = tk.Frame(self.window, bg=BACKGROUND)
        holder.pack(fill="both", expand=True)
        footer = tk.Frame(self.window, bg=PANEL)
        footer.pack(fill="x", pady=(10, 0))
        button(footer, "聞き取りを開始", self.start).pack(side="left")
        button(footer, "入力欄に入れる", self.insert, primary=True).pack(side="right")
        button(footer, "キャンセル", self.close).pack(side="right", padx=6)
        try:
            self.text = NativeTextBox(holder)
        except OSError:
            self.window.destroy()
            raise
        self.window.focus_force()
        self.start_timer = self.window.after(120, self.start)

    def start(self) -> None:
        if not self.text.focus() or not start_voice_typing():
            self.status.configure(text="入力欄をクリックし、Windowsキー＋Hで聞き取りを開始してください。", fg=WARNING)
        else:
            self.status.configure(text="Windowsの「聞き取り中」が表示されたら話してください。", fg=MUTED)

    def insert(self) -> None:
        text = self.text.text().strip()
        self.close()
        if text:
            self.pane.input.insert(self.insertion, text)
        self.pane.input.focus_set()

    def close(self) -> None:
        self.window.after_cancel(self.start_timer)
        self.app.voice_dialog = None
        self.window.destroy()
        self.pane.refresh()


class ChatPicker:
    def __init__(self, app: Workspace, pane: Pane) -> None:
        self.app, self.pane = app, pane
        self.chats = {}
        self.cursor = None
        self.closed = False
        self.window = tk.Toplevel(app.window, bg=PANEL, padx=14, pady=12)
        self.window.title(f"枠 {pane.index + 1} · チャットを開く")
        self.window.geometry("860x500")
        self.window.minsize(640, 340)
        self.window.transient(app.window)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _: self.close())
        toolbar = tk.Frame(self.window, bg=PANEL)
        toolbar.pack(fill="x", pady=(0, 9))
        label(toolbar, "タイトル・フォルダー名で検索", padx=5).pack(side="left")
        self.query = tk.StringVar()
        self.query.trace_add("write", self.filter)
        entry = ttk.Entry(toolbar, textvariable=self.query)
        entry.pack(side="left", fill="x", expand=True, padx=6)
        button(toolbar, "新規 · フォルダーを選択", self.new_project, primary=True).pack(side="right")

        body = tk.Frame(self.window, bg=PANEL)
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("chat", "folder"), show="headings", selectmode="browse")
        self.tree.heading("chat", text="チャット")
        self.tree.heading("folder", text="プロジェクトフォルダー")
        self.tree.column("chat", width=400, minwidth=210)
        self.tree.column("folder", width=380, minwidth=200)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.select)
        self.tree.bind("<Return>", self.select)

        footer = tk.Frame(self.window, bg=PANEL)
        footer.pack(fill="x", pady=(8, 0))
        self.info = label(footer, color=MUTED)
        self.info.pack(side="left", fill="x", expand=True)
        button(footer, "開く", self.select, primary=True).pack(side="right")
        self.more = button(footer, "さらに読み込む", self.load)
        self.more.pack(side="right", padx=(0, 7))
        if pane.thread_id or pane.cwd:
            button(footer, "枠を空ける", self.clear).pack(side="right", padx=(0, 7))
        entry.focus_set()
        self.load()

    def load(self) -> None:
        self.more.configure(state="disabled")
        self.info.configure(text="チャットを読み込み中…")

        def done(result, error):
            if self.closed:
                return
            if error:
                self.info.configure(text=error)
                self.more.configure(state="normal")
                return
            self.chats.update((chat["id"], chat) for chat in result["data"])
            self.cursor = result.get("nextCursor")
            self.more.configure(state="normal" if self.cursor else "disabled")
            self.filter()

        self.app.request("thread/list", {
            **CHAT_LIST,
            **({"cursor": self.cursor} if self.cursor else {}),
        }, done)

    def filter(self, *_args) -> None:
        query = self.query.get().strip().casefold()
        self.tree.delete(*self.tree.get_children())
        count = 0
        for chat in self.chats.values():
            title, folder = chat_title(chat), chat.get("cwd") or ""
            if query in f"{title} {folder}".casefold():
                self.tree.insert("", "end", iid=chat["id"], values=(title, folder))
                count += 1
        self.info.configure(text=f"{count}件のチャット")

    def select(self, event=None) -> None:
        ids = self.tree.selection()
        if not ids or (event and event.num == 1 and not self.tree.identify_row(event.y)):
            return
        thread = self.chats[ids[0]]
        other = next((p for p in self.app.panes if p is not self.pane and p.thread_id == thread["id"]), None)
        if other:
            self.info.configure(text=f"このチャットは枠 {other.index + 1} で開いています。")
            return
        if self.pane.assign(thread=thread):
            self.close()
        else:
            self.info.configure(text="この枠は実行中です。")

    def new_project(self) -> None:
        cwd = filedialog.askdirectory(parent=self.window, title="作業フォルダーを選択", mustexist=True)
        if cwd and self.pane.assign(cwd=cwd):
            self.close()
            self.pane.input.focus_set()

    def clear(self) -> None:
        if self.pane.assign():
            self.close()

    def close(self) -> None:
        self.closed = True
        self.window.destroy()
        self.app.picker = None
