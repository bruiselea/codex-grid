from __future__ import annotations

from dataclasses import dataclass
import ctypes
from ctypes import wintypes
from pathlib import Path

from .layout import Rect


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

# ctypes defaults function results to 32-bit integers. Window and monitor handles
# are pointer-sized on 64-bit Windows, so declare the handle-returning APIs.
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14
DWMWA_EXTENDED_FRAME_BOUNDS = 9
SW_RESTORE = 9
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
SMTO_ABORTIFHUNG = 0x0002
MONITOR_DEFAULTTONEAREST = 2


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    process_name: str
    rect: Rect
    responsive: bool


def _title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value.strip()


def _process_name(hwnd: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not process:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).stem
        return ""
    finally:
        kernel32.CloseHandle(process)


def _rect(hwnd: int) -> Rect:
    raw = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(raw))
    return Rect(raw.left, raw.top, raw.right - raw.left, raw.bottom - raw.top)


def _responsive(hwnd: int) -> bool:
    result = ctypes.c_size_t()
    return bool(user32.SendMessageTimeoutW(hwnd, 0, 0, 0, SMTO_ABORTIFHUNG, 100, ctypes.byref(result)))


def _is_candidate(hwnd: int) -> bool:
    if not user32.IsWindowVisible(hwnd) or not _title(hwnd):
        return False
    if user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return False
    cloaked = wintypes.DWORD()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
        if cloaked.value:
            return False
    return True


def is_snap_window(hwnd: int) -> bool:
    return _is_candidate(hwnd) and _process_name(hwnd).casefold() in {"chatgpt", "codex", "claude"}


def list_windows(codex_only: bool = True) -> list[WindowInfo]:
    windows: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        if not _is_candidate(hwnd):
            return True
        title = _title(hwnd)
        process_name = _process_name(hwnd)
        # Codex Desktop is currently distributed inside the ChatGPT Windows app.
        # Match executable names, not a title substring: otherwise Codex Grid
        # itself is incorrectly included as a target.
        app = process_name.lower()
        if codex_only and app not in {"chatgpt", "codex"}:
            return True
        windows.append(WindowInfo(int(hwnd), title, process_name, _rect(hwnd), _responsive(hwnd)))
        return True

    user32.EnumWindows(callback, 0)
    return windows


def work_area_for_window(hwnd: int | None = None) -> Rect:
    target = hwnd or user32.GetForegroundWindow()
    monitor = user32.MonitorFromWindow(target, MONITOR_DEFAULTTONEAREST)
    return _work_area(monitor)


def work_area_at(point: wintypes.POINT) -> Rect:
    return _work_area(user32.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST))


def _work_area(monitor: int) -> Rect:
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    r = info.rcWork
    return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def cursor_point() -> wintypes.POINT:
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point


def title_bar_at(hwnd: int, point: wintypes.POINT) -> bool:
    hit = ctypes.c_size_t()
    packed = ((point.y & 0xFFFF) << 16) | (point.x & 0xFFFF)
    if not user32.SendMessageTimeoutW(hwnd, 0x0084, 0, packed, SMTO_ABORTIFHUNG, 40, ctypes.byref(hit)):
        return False
    return hit.value == 2


def snap_window(hwnd: int, cell: Rect) -> None:
    if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    outer = _rect(hwnd)
    frame = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(frame), ctypes.sizeof(frame)) == 0:
        cell = Rect(
            cell.left - (frame.left - outer.left),
            cell.top - (frame.top - outer.top),
            cell.width + outer.width - (frame.right - frame.left),
            cell.height + outer.height - (frame.bottom - frame.top),
        )
    move_window(hwnd, cell)


def move_window(hwnd: int, rect: Rect) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if not user32.SetWindowPos(
        hwnd, None, rect.left, rect.top, rect.width, rect.height, SWP_NOACTIVATE | SWP_NOZORDER
    ):
        raise ctypes.WinError(ctypes.get_last_error())


def activate_window(hwnd: int) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
