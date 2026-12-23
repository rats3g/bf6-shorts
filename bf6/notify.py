"""A notification of Windows' own (bottom right, and in its list of notifications), for when a long
job ends while nobody looks at the page. Nothing elsewhere, nor with BF6_NOTIFY=0 (the tests).

It's an icon in the taskbar's corner with a balloon (Shell_NotifyIconW; no extra packages). Taking the
icon away takes the notification away too, so it stays a few minutes, on a thread of its own.
"""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes

from .util import log

STAYS = 300         # seconds


class _Icon(ctypes.Structure):     # NOTIFYICONDATAW
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON), ("szTip", ctypes.c_wchar * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD), ("szInfo", ctypes.c_wchar * 256),
                ("uVersion", wintypes.UINT), ("szInfoTitle", ctypes.c_wchar * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


def notify(title: str, text: str):
    """Shows it, without waiting."""
    if sys.platform == "win32" and os.environ.get("BF6_NOTIFY") != "0":
        threading.Thread(target=_notify, args=(title, text), daemon=True).start()


def _notify(title: str, text: str):
    try:
        show(title, text, STAYS)
    except Exception as e:
        log(f"Could not show a notification: {e}")


def show(title: str, text: str, stays: float) -> bool:
    """Shows it and waits until it's gone. False when there is no taskbar to show it."""
    user, shell = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32")
    user.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
                                     wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user.CreateWindowExW.restype = wintypes.HWND
    user.DestroyWindow.argtypes = [wintypes.HWND]
    user.LoadIconW.argtypes, user.LoadIconW.restype = [wintypes.HINSTANCE, ctypes.c_void_p], wintypes.HICON
    user.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, *[wintypes.UINT] * 3]
    user.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_Icon)]
    NIM_ADD, NIM_DELETE, NIF_ICON, NIF_TIP, NIF_INFO, NIIF_INFO, IDI_APPLICATION, PM_REMOVE = 0, 2, 2, 4, 16, 1, 32512, 1
    window = user.CreateWindowExW(0, "STATIC", "bf6-shorts", 0, 0, 0, 0, 0, None, None, None, None)    # never shown
    if not window:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        icon = _Icon(cbSize=ctypes.sizeof(_Icon), hWnd=window, uID=1, uFlags=NIF_ICON | NIF_TIP | NIF_INFO,
                     hIcon=user.LoadIconW(None, IDI_APPLICATION), szTip=f"bf6-shorts: {title}"[:127],
                     szInfo=text[:255], szInfoTitle=title[:63], dwInfoFlags=NIIF_INFO)
        if not shell.Shell_NotifyIconW(NIM_ADD, ctypes.byref(icon)):
            return False
        try:
            end, msg = time.monotonic() + stays, wintypes.MSG()
            while time.monotonic() < end:       # a window that doesn't take its messages holds up other programs
                while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    user.DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.2)
        finally:
            shell.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(icon))
        return True
    finally:
        user.DestroyWindow(window)
