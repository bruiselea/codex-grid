from __future__ import annotations

import ctypes
from datetime import datetime
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageDraw
import pystray

from .layout import Rect, columns_for_preset, slots_for_preset, split_grid
from .overview import LiveOverview
from .workspace import Workspace
from .zones import WindowZones
from . import win32


PRESETS = {
    "4列×2段（8分割）": "grid-8",
    "縦6段（1列×6段）": "vertical-6",
    "横6列×上下2段（12分割）": "vertical-6x2",
    "横6列（6列×1段）": "columns-6",
    "3列×2段（6分割）": "grid-6",
    "4列×3段（12分割）": "grid-12",
    "自動グリッド": "auto",
}


class CodexGridApp:
    def __init__(self, *, start_hidden: bool = False) -> None:
        self.root = tk.Tk()
        if start_hidden:
            self.root.withdraw()
        self.root.title("Codex Grid")
        self.root.geometry("720x480")
        self.root.minsize(560, 360)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self.events: queue.Queue[tuple[str, object | None]] = queue.Queue()
        self.windows: list[win32.WindowInfo] = []
        self.saved_positions: dict[int, Rect] = {}
        self.zones = WindowZones(self.root, self.remember_position)
        self.overview = LiveOverview(self.root)
        self.workspace: Workspace | None = None
        self.codex_only = tk.BooleanVar(value=True)
        self.status_text = tk.StringVar(value="Codexウィンドウを確認しています…")
        self.preset_text = tk.StringVar(value="横6列×上下2段（12分割）")
        self._build_ui()
        if start_hidden:
            self.enable_zones()
        self.tray = self._build_tray(snap_only=start_hidden)
        threading.Thread(target=self.tray.run, daemon=True).start()
        self.root.after(50, self._drain_events)
        self.refresh()

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.configure("Title.TLabel", font=("Yu Gothic UI", 18, "bold"))
        style.configure("Status.TLabel", foreground="#566276")
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="Codex Grid", style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="8チャット作業画面", command=self.open_workspace).pack(side="left", padx=10)
        ttk.Checkbutton(
            header, text="Codex / ChatGPTだけ", variable=self.codex_only, command=self.refresh
        ).pack(side="right")

        controls = ttk.Frame(outer, padding=(0, 16, 0, 12))
        controls.pack(fill="x")
        preset = ttk.Combobox(
            controls, textvariable=self.preset_text, values=list(PRESETS), state="readonly", width=20
        )
        preset.pack(side="left")
        ttk.Button(controls, text="配置する", command=self.arrange_selected).pack(side="left", padx=8)
        ttk.Button(controls, text="元に戻す", command=self.restore).pack(side="left")
        ttk.Button(controls, text="更新", command=self.refresh).pack(side="right")

        columns = ("number", "status", "title", "process")
        self.tree = ttk.Treeview(outer, columns=columns, show="headings", selectmode="extended")
        self.tree.heading("number", text="#")
        self.tree.heading("status", text="状態")
        self.tree.heading("title", text="セッション / ウィンドウ")
        self.tree.heading("process", text="アプリ")
        self.tree.column("number", width=40, stretch=False, anchor="center")
        self.tree.column("status", width=90, stretch=False)
        self.tree.column("title", width=420)
        self.tree.column("process", width=100, stretch=False)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.activate_selected)

        ttk.Label(outer, textvariable=self.status_text, style="Status.TLabel").pack(
            fill="x", pady=(10, 0)
        )

    def _icon_image(self) -> Image.Image:
        image = Image.new("RGBA", (64, 64), "#101827")
        draw = ImageDraw.Draw(image)
        gap = 5
        cell = 15
        for row in range(3):
            for col in range(3):
                x = 5 + col * (cell + gap)
                y = 5 + row * (cell + gap)
                draw.rounded_rectangle((x, y, x + cell, y + cell), radius=3, fill="#6ee7f2")
        return image

    def _build_tray(self, *, snap_only: bool = False) -> pystray.Icon:
        def post(action: str, value: object | None = None):
            return lambda _icon=None, _item=None: self.events.put((action, value))

        zones = pystray.MenuItem("Shift＋ドラッグでCodex / Claudeを8分割", post("zones"),
                                 checked=lambda _item: self.zones.enabled)
        if snap_only:
            menu = pystray.Menu(
                pystray.MenuItem("公式Codexを4列×2段に整列", post("arrange", "grid-8"), default=True),
                zones,
                pystray.MenuItem("元に戻す", post("restore")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("終了", post("quit")),
            )
            return pystray.Icon("codex-grid", self._icon_image(), "Codex 8分割", menu)
        menu = pystray.Menu(
            pystray.MenuItem("Codex Gridを開く", post("show"), default=True),
            pystray.MenuItem("8チャット作業画面", post("workspace")),
            pystray.Menu.SEPARATOR,
            zones,
            pystray.MenuItem("4列×2段（8分割）", post("arrange", "grid-8")),
            pystray.MenuItem("縦6段（1列×6段）", post("arrange", "vertical-6")),
            pystray.MenuItem("横6列×上下2段（12ライブプレビュー）", post("arrange", "vertical-6x2")),
            pystray.MenuItem("横6列（6列×1段）", post("arrange", "columns-6")),
            pystray.MenuItem("3列×2段（6分割）", post("arrange", "grid-6")),
            pystray.MenuItem("4列×3段（12分割）", post("arrange", "grid-12")),
            pystray.MenuItem("自動グリッド", post("arrange", "auto")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("元に戻す", post("restore")),
            pystray.MenuItem("終了", post("quit")),
        )
        return pystray.Icon("codex-grid", self._icon_image(), "Codex Grid", menu)

    def _drain_events(self) -> None:
        try:
            while True:
                action, value = self.events.get_nowait()
                if action == "show":
                    self.show()
                elif action == "workspace":
                    self.open_workspace()
                elif action == "arrange":
                    self.arrange(str(value))
                elif action == "zones":
                    self.toggle_zones()
                elif action == "restore":
                    self.restore()
                elif action == "quit":
                    if self.quit():
                        return
        except queue.Empty:
            pass
        self.root.after(50, self._drain_events)

    def refresh(self) -> None:
        self.windows = win32.list_windows(self.codex_only.get())
        for item in self.tree.get_children():
            self.tree.delete(item)
        for number, window in enumerate(self.windows, 1):
            state = "● 応答あり" if window.responsive else "● 応答なし"
            self.tree.insert(
                "", "end", iid=str(window.hwnd), values=(number, state, window.title, window.process_name)
            )
        now = datetime.now().strftime("%H:%M:%S")
        self.status_text.set(f"{len(self.windows)}個のウィンドウ · 最終確認 {now} · ダブルクリックで前面化")

    def _targets(self, selected: set[int] | None = None) -> list[win32.WindowInfo]:
        if selected is None:
            selected = {int(item) for item in self.tree.selection()}
        return [w for w in self.windows if not selected or w.hwnd in selected]

    def arrange_selected(self) -> None:
        self.arrange(PRESETS[self.preset_text.get()])

    def arrange(self, preset: str) -> None:
        selected = {int(item) for item in self.tree.selection()}
        self.refresh()
        targets = self._targets(selected)
        if not targets:
            messagebox.showinfo("Codex Grid", "配置できるウィンドウがありません。")
            return
        if preset == "vertical-6x2":
            area = win32.work_area_for_window(targets[0].hwnd)
            self.overview.show(targets, area)
            self.status_text.set(f"{len(targets[:12])}個を12枠ライブプレビューに表示しました。Escで閉じます。")
            return
        if preset == "grid-8":
            targets = targets[:8]
        for window in targets:
            self.saved_positions.setdefault(window.hwnd, window.rect)
        area = win32.work_area_for_window(targets[0].hwnd)
        columns = columns_for_preset(preset, len(targets))
        slots = slots_for_preset(preset, len(targets))
        column_major = preset == "vertical-6"
        cells = split_grid(area, slots, columns, column_major=column_major)
        for window, cell in zip(targets, cells):
            if preset == "grid-8":
                win32.snap_window(window.hwnd, cell)
            else:
                win32.move_window(window.hwnd, cell)
        self.status_text.set(f"{len(targets)}個を配置しました。通知領域から元に戻せます。")

    def restore(self) -> None:
        restored = 0
        for hwnd, rect in list(self.saved_positions.items()):
            try:
                win32.move_window(hwnd, rect)
                restored += 1
            except OSError:
                pass
        self.saved_positions.clear()
        self.status_text.set(f"{restored}個のウィンドウを元の位置へ戻しました。")

    def activate_selected(self, _event=None) -> None:
        selected = self.tree.selection()
        if selected:
            win32.activate_window(int(selected[0]))

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.refresh()

    def hide(self) -> None:
        self.root.withdraw()

    def open_workspace(self) -> None:
        if self.workspace:
            self.workspace.window.deiconify()
            self.workspace.window.lift()
        else:
            self.workspace = Workspace(self.root, self.workspace_closed)

    def workspace_closed(self) -> None:
        self.workspace = None

    def remember_position(self, hwnd: int, rect: Rect) -> None:
        self.saved_positions.setdefault(hwnd, rect)

    def toggle_zones(self) -> None:
        if self.zones.enabled:
            self.zones.disable()
        else:
            self.enable_zones()
        self.tray.update_menu()

    def enable_zones(self) -> None:
        try:
            self.zones.enable()
        except OSError:
            messagebox.showerror("Codex Grid", "8分割の枠を有効にできませんでした。")

    def quit(self) -> bool:
        if self.workspace and not self.workspace.close():
            return False
        self.zones.disable()
        self.overview.close()
        self.tray.stop()
        self.root.destroy()
        return True

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    snap_mode = "--snap" in sys.argv
    if snap_mode:
        win32.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    app = CodexGridApp(start_hidden=snap_mode)
    if not snap_mode and "--workspace" in sys.argv:
        app.hide()
        app.open_workspace()
    elif not snap_mode and "--overview" in sys.argv:
        app.root.after(500, lambda: app.arrange("vertical-6x2"))
    app.run()


if __name__ == "__main__":
    main()
