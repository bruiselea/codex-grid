from __future__ import annotations

import ctypes
from ctypes import wintypes

from .win32 import kernel32, user32


gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.GetFocus.restype = wintypes.HWND
user32.SetFocus.argtypes = [wintypes.HWND]
user32.SetFocus.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
gdi32.GetStockObject.argtypes = [ctypes.c_int]
gdi32.GetStockObject.restype = wintypes.HANDLE


class NativeTextBox:
    """Use the Windows edit control as the target for Windows voice typing."""

    def __init__(self, parent) -> None:
        parent.update_idletasks()
        ws_child_visible = 0x50000000
        ws_vscroll_tabstop = 0x00210000
        es_multiline_autovscroll_wantreturn = 0x1000 | 0x0004 | 0x0040
        self.hwnd = user32.CreateWindowExW(
            0x0200, "EDIT", "", ws_child_visible | ws_vscroll_tabstop | es_multiline_autovscroll_wantreturn,
            0, 0, parent.winfo_width(), parent.winfo_height(),
            parent.winfo_id(), None, kernel32.GetModuleHandleW(None), None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        user32.SendMessageW(self.hwnd, 0x0030, gdi32.GetStockObject(17), 1)
        parent.bind("<Configure>", self._resize, add="+")

    def _resize(self, event) -> None:
        user32.SetWindowPos(self.hwnd, None, 0, 0, event.width, event.height, 0x0004 | 0x0010)

    def focus(self) -> bool:
        user32.SetFocus(self.hwnd)
        return (
            user32.GetFocus() == self.hwnd
            and user32.GetForegroundWindow() == user32.GetAncestor(self.hwnd, 2)
        )

    def text(self) -> str:
        size = user32.GetWindowTextLengthW(self.hwnd) + 1
        buffer = ctypes.create_unicode_buffer(size)
        user32.GetWindowTextW(self.hwnd, buffer, size)
        return buffer.value.replace("\r\n", "\n")


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("key", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t),
    ]


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.LONG), ("y", wintypes.LONG), ("data", wintypes.DWORD),
        ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t),
    ]


class InputData(ctypes.Union):
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput)]


class Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("data", InputData)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


def start_voice_typing() -> bool:
    windows_key, h_key, key_up = 0x5B, 0x48, 0x0002
    sequence = ((windows_key, 0), (h_key, 0), (h_key, key_up), (windows_key, key_up))
    events = (Input * len(sequence))(
        *(Input(1, InputData(keyboard=KeyboardInput(key, 0, flags, 0, 0))) for key, flags in sequence)
    )
    sent = user32.SendInput(len(events), events, ctypes.sizeof(Input))
    if 0 < sent < len(events):
        releases = (Input * 2)(events[2], events[3])
        user32.SendInput(len(releases), releases, ctypes.sizeof(Input))
    return sent == len(events)
