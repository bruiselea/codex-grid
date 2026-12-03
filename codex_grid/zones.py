from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
import tkinter as tk

from . import win32
from .layout import Rect, split_grid


MOVESIZE_START = 0x000A
MOVESIZE_END = 0x000B
VK_LEFT_BUTTON = 0x01
VK_SHIFT = 0x10
TRANSPARENT = "#ff00ff"
WIN_EVENT_CALLBACK = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
    wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
)

win32.user32.SetWinEventHook.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WIN_EVENT_CALLBACK,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
]
win32.user32.SetWinEventHook.restype = wintypes.HANDLE
win32.user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]


def pressed(key: int) -> bool:
    return bool(win32.user32.GetAsyncKeyState(key) & 0x8000)


def cell_at(cells: list[Rect], x: int, y: int) -> Rect | None:
    return next((cell for cell in cells if cell.left <= x < cell.left + cell.width
                 and cell.top <= y < cell.top + cell.height), None)


class WindowZones:
    def __init__(self, root: tk.Tk, on_snap) -> None:
        self.root = root
        self.on_snap = on_snap
        self.hook = None
        self.timer = None
        self.callback = WIN_EVENT_CALLBACK(self._window_event)
        self.events = deque()
        self.window = None
        self.dragging = None
        self.start_rect = None
        self.area = None
        self.hovered = None

    @property
    def enabled(self) -> bool:
        return bool(self.hook)

    def enable(self) -> None:
        if self.hook:
            return
        # Out-of-context delivery uses the Tk thread's Windows message loop.
        self.hook = win32.user32.SetWinEventHook(
            MOVESIZE_START, MOVESIZE_END, None, self.callback, 0, 0, 0x0002,
        )
        if not self.hook:
            raise ctypes.WinError(ctypes.get_last_error())
        self.timer = self.root.after(25, self._poll)

    def disable(self) -> None:
        if self.hook:
            win32.user32.UnhookWinEvent(self.hook)
            self.hook = None
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.dragging = None
        self.events.clear()
        self._hide()

    def _window_event(self, _hook, event, hwnd, object_id, child_id, _thread, _time) -> None:
        if not hwnd or object_id or child_id:
            return
        # A WinEvent callback can run while Tcl is dispatching Windows messages.
        # Queue the event so every Tk operation happens in the polling callback.
        if event == MOVESIZE_START and pressed(VK_LEFT_BUTTON):
            self.events.append((event, hwnd, win32.cursor_point()))
        elif event == MOVESIZE_END:
            self.events.append((event, hwnd, None))

    def _poll(self) -> None:
        if not self.hook:
            return
        while self.events:
            event, hwnd, point = self.events.popleft()
            if event == MOVESIZE_START and win32.is_snap_window(hwnd) and win32.title_bar_at(hwnd, point):
                self.dragging = hwnd
                self.start_rect = win32._rect(hwnd)
            elif event == MOVESIZE_END and hwnd == self.dragging:
                self.dragging = None
                self._finish(hwnd, self.start_rect, self.hovered)
        if self.dragging and win32.user32.IsWindow(self.dragging) and pressed(VK_SHIFT):
            point = win32.cursor_point()
            area = win32.work_area_at(point)
            cells = split_grid(area, 8, 4)
            target = cell_at(cells, point.x, point.y)
            if area != self.area or target != self.hovered:
                self._show(area, cells, target)
        elif self.area is not None:
            self._hide()
        self.timer = self.root.after(25, self._poll)

    def _show(self, area: Rect, cells: list[Rect], target: Rect | None) -> None:
        if self.window is None:
            window = tk.Toplevel(self.root)
            window.withdraw()
            window.overrideredirect(True)
            window.title("Codex 8分割")
            window.attributes("-transparentcolor", TRANSPARENT)
            canvas = tk.Canvas(window, bg=TRANSPARENT, bd=0, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            window.update_idletasks()
            hwnd = win32.user32.GetParent(window.winfo_id()) or window.winfo_id()
            ex_style = win32.user32.GetWindowLongPtrW(hwnd, win32.GWL_EXSTYLE)
            win32.user32.SetWindowLongPtrW(
                hwnd, win32.GWL_EXSTYLE, ex_style | 0x08000000 | 0x00000020 | win32.WS_EX_TOOLWINDOW,
            )
            self.window, self.canvas, self.hwnd = window, canvas, hwnd

        if area != self.area:
            self.window.geometry(f"{area.width}x{area.height}+0+0")
            self.window.deiconify()
            self.window.update_idletasks()
            win32.user32.SetWindowPos(
                self.hwnd, wintypes.HWND(-1), area.left, area.top, area.width, area.height, 0x0050,
            )
        self.area = area
        self.hovered = target
        self.canvas.delete("all")
        for cell in cells:
            left, top = cell.left - area.left, cell.top - area.top
            active = cell == target
            self.canvas.create_rectangle(
                left + 4, top + 4, left + cell.width - 4, top + cell.height - 4,
                outline="#91bfff" if active else "#7590ae", width=4 if active else 2,
                fill="#205a9b" if active else "", stipple="gray25",
            )

    def _hide(self) -> None:
        if self.window:
            self.window.withdraw()
        self.area = None
        self.hovered = None

    def _finish(self, hwnd: int, original: Rect, target: Rect | None) -> None:
        self._hide()
        if target is not None and self.hook and win32.user32.IsWindow(hwnd):
            try:
                win32.snap_window(hwnd, target)
            except OSError:
                return
            self.on_snap(hwnd, original)
