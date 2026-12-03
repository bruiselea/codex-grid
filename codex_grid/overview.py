from __future__ import annotations

import ctypes
from ctypes import wintypes
import tkinter as tk

from .layout import Rect, split_grid
from .win32 import WindowInfo, activate_window, user32


dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

DWM_TNP_RECTDESTINATION = 0x00000001
DWM_TNP_OPACITY = 0x00000004
DWM_TNP_VISIBLE = 0x00000008
DWM_TNP_SOURCECLIENTAREAONLY = 0x00000010


class DWM_THUMBNAIL_PROPERTIES(ctypes.Structure):
    _fields_ = [
        ("dwFlags", wintypes.DWORD),
        ("rcDestination", wintypes.RECT),
        ("rcSource", wintypes.RECT),
        ("opacity", ctypes.c_ubyte),
        ("fVisible", wintypes.BOOL),
        ("fSourceClientAreaOnly", wintypes.BOOL),
    ]


dwmapi.DwmRegisterThumbnail.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.POINTER(wintypes.HANDLE)]
dwmapi.DwmRegisterThumbnail.restype = ctypes.c_long
dwmapi.DwmUpdateThumbnailProperties.argtypes = [wintypes.HANDLE, ctypes.POINTER(DWM_THUMBNAIL_PROPERTIES)]
dwmapi.DwmUpdateThumbnailProperties.restype = ctypes.c_long
dwmapi.DwmUnregisterThumbnail.argtypes = [wintypes.HANDLE]
dwmapi.DwmUnregisterThumbnail.restype = ctypes.c_long


class LiveOverview:
    """A 6-column x 2-row live DWM preview of Codex windows."""

    def __init__(self, owner: tk.Tk) -> None:
        self.owner = owner
        self.window: tk.Toplevel | None = None
        self.thumbnails: list[wintypes.HANDLE] = []
        self.sources: list[WindowInfo] = []
        self.area: Rect | None = None

    def show(self, sources: list[WindowInfo], area: Rect) -> None:
        self.close()
        self.sources = sources[:12]
        self.area = area
        window = tk.Toplevel(self.owner)
        self.window = window
        window.title("Codex Grid — 12セッション一覧")
        window.configure(bg="#0b1120")
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.bind("<Escape>", lambda _event: self.close())
        window.bind("<Button-1>", self._click)
        # Let Tk commit its requested size before the native move. Otherwise
        # Tk's first idle layout resets the externally-sized window to 200x200.
        window.geometry(f"{area.width}x{area.height}+0+0")
        window.update_idletasks()
        top_hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        user32.SetWindowPos(
            top_hwnd, wintypes.HWND(-1), area.left, area.top, area.width, area.height, 0x0040
        )
        window.focus_force()
        window.after(100, self._register)

    def _cells(self) -> list[Rect]:
        assert self.area is not None
        # Tk coordinates are DPI-scaled while Win32 monitor coordinates are
        # physical for this process. Use the actual Tk client dimensions so
        # all six columns remain inside the destination at 125/150% scaling.
        width = self.window.winfo_width() if self.window else self.area.width
        height = self.window.winfo_height() if self.window else self.area.height
        return split_grid(Rect(0, 0, width, height), 12, 6)

    def _register(self) -> None:
        if not self.window or not self.window.winfo_exists():
            return
        destination = user32.GetParent(self.window.winfo_id()) or self.window.winfo_id()
        gap, label_height = 5, 24
        for index, cell in enumerate(self._cells()):
            label = tk.Label(
                self.window,
                text=(f"{index + 1:02d}  {self.sources[index].title}" if index < len(self.sources) else f"{index + 1:02d}  空き"),
                bg="#172033" if index < len(self.sources) else "#111827",
                fg="#dff9ff" if index < len(self.sources) else "#64748b",
                anchor="w",
                padx=8,
                font=("Yu Gothic UI", 9, "bold"),
            )
            label.place(x=cell.left + gap, y=cell.top + gap, width=cell.width - gap * 2, height=label_height)
            if index >= len(self.sources):
                continue
            thumb = wintypes.HANDLE()
            hr = dwmapi.DwmRegisterThumbnail(destination, self.sources[index].hwnd, ctypes.byref(thumb))
            if hr != 0:
                continue
            props = DWM_THUMBNAIL_PROPERTIES()
            props.dwFlags = (
                DWM_TNP_RECTDESTINATION
                | DWM_TNP_OPACITY
                | DWM_TNP_VISIBLE
                | DWM_TNP_SOURCECLIENTAREAONLY
            )
            props.rcDestination = wintypes.RECT(
                cell.left + gap,
                cell.top + gap + label_height,
                cell.left + cell.width - gap,
                cell.top + cell.height - gap,
            )
            props.opacity = 255
            props.fVisible = True
            props.fSourceClientAreaOnly = True
            if dwmapi.DwmUpdateThumbnailProperties(thumb, ctypes.byref(props)) == 0:
                self.thumbnails.append(thumb)
            else:
                dwmapi.DwmUnregisterThumbnail(thumb)

    def _click(self, event: tk.Event) -> None:
        for index, cell in enumerate(self._cells()):
            if cell.left <= event.x < cell.left + cell.width and cell.top <= event.y < cell.top + cell.height:
                if index < len(self.sources):
                    hwnd = self.sources[index].hwnd
                    self.close()
                    activate_window(hwnd)
                return

    def close(self) -> None:
        for thumbnail in self.thumbnails:
            dwmapi.DwmUnregisterThumbnail(thumbnail)
        self.thumbnails.clear()
        if self.window:
            try:
                self.window.destroy()
            except tk.TclError:
                pass
        self.window = None
