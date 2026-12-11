from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
import os
import random
import shutil
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

if os.name == "nt":
    import msvcrt
else:
    msvcrt = None  # type: ignore


RESET = "\x1b[0m"
QUADRANT_CHARS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"
SHADE_RAMP = " .'`^\",:;Il!i><~+_-?][}{1)(|\\/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$"
RENDER_MODES = [
    "2x2 Dual-Axis HD",
    "1x2 Half-Block HD",
    "2x2 Quadrant Ultra",
    "1x1 Dense ASCII",
]


# ---------------------------------------------------------------------------
# Windows Console ANSI, UTF-8, Dynamic HD Font Scaling & Real-Time Input
# ---------------------------------------------------------------------------
class COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [
        ("Left", ctypes.c_short),
        ("Top", ctypes.c_short),
        ("Right", ctypes.c_short),
        ("Bottom", ctypes.c_short),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", COORD),
        ("dwCursorPosition", COORD),
        ("wAttributes", wintypes.WORD),
        ("srWindow", SMALL_RECT),
        ("dwMaximumWindowSize", COORD),
    ]


class CONSOLE_FONT_INFOEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.ULONG),
        ("nFont", wintypes.DWORD),
        ("dwFontSize", COORD),
        ("FontFamily", wintypes.UINT),
        ("FontWeight", wintypes.UINT),
        ("FaceName", wintypes.WCHAR * 32),
    ]


class ConsoleHDManager:
    CONHOST_PRESETS = [
        ("1x Native", 0),
        ("2x HD (10px)", 10),
        ("3x Ultra-HD (7px)", 7),
        ("4x Extreme (5px)", 5),
    ]

    def __init__(self) -> None:
        self.is_wt = bool(os.environ.get("WT_SESSION"))
        self.conhost_ok = False
        self.preset_idx = 0
        self._orig_font: Optional[CONSOLE_FONT_INFOEX] = None
        self._orig_buf: Optional[Tuple[int, int]] = None
        self._orig_win: Optional[Tuple[int, int]] = None
        self._client_px: Tuple[int, int] = (1100, 680)

        if os.name != "nt" or self.is_wt:
            return

        try:
            k32 = ctypes.windll.kernel32
            u32 = ctypes.windll.user32
            h_out = k32.GetStdHandle(-11)
            font = CONSOLE_FONT_INFOEX()
            font.cbSize = ctypes.sizeof(CONSOLE_FONT_INFOEX)
            csbi = CONSOLE_SCREEN_BUFFER_INFO()
            if k32.GetCurrentConsoleFontEx(h_out, False, ctypes.byref(font)) and k32.GetConsoleScreenBufferInfo(
                h_out, ctypes.byref(csbi)
            ):
                win_w = csbi.srWindow.Right - csbi.srWindow.Left + 1
                win_h = csbi.srWindow.Bottom - csbi.srWindow.Top + 1
                if win_w > 10 and win_h > 5:
                    self._orig_font = font
                    self._orig_win = (win_w, win_h)
                    self._orig_buf = (csbi.dwSize.X, csbi.dwSize.Y)

                    hwnd = k32.GetConsoleWindow()
                    rc = RECT()
                    if hwnd and u32.GetClientRect(hwnd, ctypes.byref(rc)) and (rc.right - rc.left) > 100:
                        self._client_px = (rc.right - rc.left, rc.bottom - rc.top)
                    else:
                        fy = max(8, font.dwFontSize.Y)
                        fx = font.dwFontSize.X if font.dwFontSize.X > 0 else max(4, fy // 2)
                        self._client_px = (win_w * fx, win_h * fy)

                    test_font = CONSOLE_FONT_INFOEX()
                    test_font.cbSize = ctypes.sizeof(CONSOLE_FONT_INFOEX)
                    test_font.nFont = 0
                    test_font.dwFontSize = COORD(0, max(10, font.dwFontSize.Y))
                    test_font.FontFamily = 54
                    test_font.FontWeight = 400
                    test_font.FaceName = "Consolas"
                    if k32.SetCurrentConsoleFontEx(h_out, False, ctypes.byref(test_font)):
                        k32.SetCurrentConsoleFontEx(h_out, False, ctypes.byref(self._orig_font))
                        self.conhost_ok = True
                        atexit.register(self.restore)
        except Exception:
            self.conhost_ok = False

    @property
    def label(self) -> str:
        return self.CONHOST_PRESETS[self.preset_idx][0]

    def cycle(self) -> str:
        if self.conhost_ok:
            nxt = (self.preset_idx + 1) % len(self.CONHOST_PRESETS)
            self.set_conhost_preset(nxt)
            term = shutil.get_terminal_size((120, 38))
            return f"[F] Font: {self.label} ({term.columns}x{term.lines})"
        return "[F] In Windows Terminal: use [Ctrl + -] to shrink font, or run shooter.bat for Ultra-HD cmd!"

    def set_conhost_preset(self, idx: int) -> None:
        if not self.conhost_ok or self._orig_font is None or self._orig_win is None:
            return
        self.preset_idx = idx
        _, target_h = self.CONHOST_PRESETS[idx]
        if target_h == 0:
            self.restore()
            return

        try:
            k32 = ctypes.windll.kernel32
            u32 = ctypes.windll.user32
            h_out = k32.GetStdHandle(-11)

            hwnd = k32.GetConsoleWindow()
            rc = RECT()
            if hwnd and u32.GetClientRect(hwnd, ctypes.byref(rc)) and (rc.right - rc.left) > 200:
                self._client_px = (rc.right - rc.left, rc.bottom - rc.top)

            small = SMALL_RECT(0, 0, 10, 5)
            k32.SetConsoleWindowInfo(h_out, True, ctypes.byref(small))

            new_font = CONSOLE_FONT_INFOEX()
            new_font.cbSize = ctypes.sizeof(CONSOLE_FONT_INFOEX)
            new_font.nFont = 0
            new_font.dwFontSize = COORD(0, target_h)
            new_font.FontFamily = 54
            new_font.FontWeight = 400
            new_font.FaceName = "Consolas"
            k32.SetCurrentConsoleFontEx(h_out, False, ctypes.byref(new_font))

            applied = CONSOLE_FONT_INFOEX()
            applied.cbSize = ctypes.sizeof(CONSOLE_FONT_INFOEX)
            k32.GetCurrentConsoleFontEx(h_out, False, ctypes.byref(applied))
            act_y = applied.dwFontSize.Y if applied.dwFontSize.Y > 0 else target_h
            act_x = applied.dwFontSize.X if applied.dwFontSize.X > 0 else max(3, act_y // 2)

            max_coord = k32.GetLargestConsoleWindowSize(h_out)
            max_w = max(80, (max_coord & 0xFFFF) - 2)
            max_h = max(25, ((max_coord >> 16) & 0xFFFF) - 2)

            target_cols = min(max_w, max(90, self._client_px[0] // act_x))
            target_rows = min(max_h, max(32, self._client_px[1] // act_y))

            k32.SetConsoleScreenBufferSize(h_out, COORD(target_cols, target_rows))
            rect = SMALL_RECT(0, 0, target_cols - 1, target_rows - 1)
            k32.SetConsoleWindowInfo(h_out, True, ctypes.byref(rect))
        except Exception:
            pass

    def restore(self) -> None:
        if not self.conhost_ok or self._orig_font is None or self._orig_win is None or self._orig_buf is None:
            return
        try:
            k32 = ctypes.windll.kernel32
            h_out = k32.GetStdHandle(-11)
            small = SMALL_RECT(0, 0, 10, 5)
            k32.SetConsoleWindowInfo(h_out, True, ctypes.byref(small))
            k32.SetCurrentConsoleFontEx(h_out, False, ctypes.byref(self._orig_font))
            bw, bh = self._orig_buf
            ww, wh = self._orig_win
            k32.SetConsoleScreenBufferSize(h_out, COORD(max(bw, ww), max(bh, wh)))
            rect = SMALL_RECT(0, 0, ww - 1, wh - 1)
            k32.SetConsoleWindowInfo(h_out, True, ctypes.byref(rect))
            self.preset_idx = 0
        except Exception:
            pass


class INPUT_RECORD_KEY(ctypes.Structure):
    _fields_ = [
        ("bKeyDown", wintypes.BOOL),
        ("wRepeatCount", wintypes.WORD),
        ("wVirtualKeyCode", wintypes.WORD),
        ("wVirtualScanCode", wintypes.WORD),
        ("uChar", wintypes.WCHAR),
        ("dwControlKeyState", wintypes.DWORD),
    ]


class INPUT_RECORD_MOUSE(ctypes.Structure):
    _fields_ = [
        ("dwMousePosition", COORD),
        ("dwButtonState", wintypes.DWORD),
        ("dwControlKeyState", wintypes.DWORD),
        ("dwEventFlags", wintypes.DWORD),
    ]


class INPUT_RECORD_UNION(ctypes.Union):
    _fields_ = [
        ("KeyEvent", INPUT_RECORD_KEY),
        ("MouseEvent", INPUT_RECORD_MOUSE),
    ]


class INPUT_RECORD(ctypes.Structure):
    _fields_ = [
        ("EventType", wintypes.WORD),
        ("Event", INPUT_RECORD_UNION),
    ]


def setup_console() -> Optional[Tuple[int, int]]:
    """Enable ANSI VT output, UTF-8, Console Mouse Input, and disable cmd.exe QuickEdit click-freeze!"""
    orig_in_state: Optional[Tuple[int, int]] = None
    if os.name == "nt":
        os.system("")
        try:
            k32 = ctypes.windll.kernel32
            k32.SetConsoleOutputCP(65001)
            h_out = k32.GetStdHandle(-11)
            out_mode = ctypes.c_ulong()
            if k32.GetConsoleMode(h_out, ctypes.byref(out_mode)):
                k32.SetConsoleMode(h_out, out_mode.value | 0x0005)

            # Disable QuickEdit (0x0040) so Left/Right clicking in cmd.exe never pauses the game,
            # and enable Mouse Input (0x0010) + Extended Flags (0x0080) for scroll-wheel & click events!
            h_in = k32.GetStdHandle(-10)
            in_mode = ctypes.c_ulong()
            if k32.GetConsoleMode(h_in, ctypes.byref(in_mode)):
                orig_in_state = (h_in, in_mode.value)
                # Also enable VT mouse wheel sequences in Windows Terminal if supported
                new_in = (in_mode.value & ~0x0040) | 0x0080 | 0x0010
                k32.SetConsoleMode(h_in, new_in)

                def _restore_input_mode() -> None:
                    try:
                        k32.SetConsoleMode(h_in, orig_in_state[1])  # type: ignore[index]
                    except Exception:
                        pass

                atexit.register(_restore_input_mode)
        except Exception:
            pass
    try:
        sys.stdout.reconfigure(encoding="utf-8", buffering=1)  # type: ignore[attr-defined]
    except Exception:
        pass
    return orig_in_state


def launch_dedicated_conhost_hd() -> bool:
    if os.name != "nt":
        return False
    conhost = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "conhost.exe")
    if not os.path.exists(conhost):
        return False
    try:
        env = os.environ.copy()
        env.pop("WT_SESSION", None)
        subprocess.Popen(
            [conhost, sys.executable, os.path.abspath(__file__), "--hd"],
            env=env,
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010),
        )
        return True
    except Exception:
        return False


class RealTimeInput:
    """
    Full Win32 FPS Input for cmd.exe & Windows Terminal:
      - Pixel-smooth 360° Mouse Aiming (enabled by default, toggle cursor lock with [Tab])
      - Left-Click Fire, Right-Click Scope, Middle-Click Reload, Scroll-Wheel Weapon Switch
      - Simultaneous held WASD + Shift + Arrow keys via GetAsyncKeyState
      - Clean Console INPUT_RECORD draining (no QuickEdit freeze & no leaked keys on exit)
    """

    VK_LBUTTON = 0x01
    VK_RBUTTON = 0x02
    VK_MBUTTON = 0x04
    VK_TAB = 0x09
    VK_RETURN = 0x0D
    VK_SHIFT = 0x10
    VK_ESCAPE = 0x1B
    VK_SPACE = 0x20
    VK_LEFT = 0x25
    VK_UP = 0x26
    VK_RIGHT = 0x27
    VK_DOWN = 0x28

    KEY_EVENT = 0x0001
    MOUSE_EVENT = 0x0002
    MOUSE_WHEELED = 0x0004

    def __init__(self, start_mouse_look: bool = True) -> None:
        self.win32_ok = os.name == "nt"
        self.mouse_aim_pref = start_mouse_look and self.win32_ok
        self.mouse_look = False
        self.sensitivity = 1.0
        self.mouse_cell: Optional[Tuple[int, int]] = None
        self._u32 = ctypes.windll.user32 if self.win32_ok else None
        self._k32 = ctypes.windll.kernel32 if self.win32_ok else None
        self._h_in = self._k32.GetStdHandle(-10) if self._k32 else 0
        self._console_hwnd = self._k32.GetConsoleWindow() if self._k32 else 0
        self._init_fg = self._u32.GetForegroundWindow() if self._u32 else 0
        self._last_kb_hwnd = self._init_fg
        self._was_locked = False
        self._lbtn_was_down = False
        self._rbtn_was_down = False
        self._mbtn_was_down = False

    def set_cursor_lock(self, locked: bool) -> None:
        if not self._u32:
            self.mouse_look = False
            return
        new_state = bool(locked and self.win32_ok)
        if new_state != self.mouse_look:
            self.mouse_look = new_state
            self._was_locked = False

    def get_menu_cell(self, cols: int, total_lines: int) -> Optional[Tuple[int, int]]:
        """Return current (col, row) 0-based terminal cell under mouse cursor for menu hover/click."""
        if self.mouse_cell is not None:
            return self.mouse_cell
        if not self._u32 or not self.is_focused():
            return None
        pt = POINT()
        self._u32.GetCursorPos(ctypes.byref(pt))
        rect = self._active_window_rect()
        if rect is None or not (rect[0] <= pt.x <= rect[2] and rect[1] <= pt.y <= rect[3]):
            return None
        w_px = max(1, rect[2] - rect[0])
        h_px = max(1, rect[3] - rect[1])
        c = int((pt.x - rect[0]) / w_px * cols)
        r = int((pt.y - rect[1]) / h_px * total_lines)
        return (max(0, min(cols - 1, c)), max(0, min(total_lines - 1, r)))

    def is_focused(self) -> bool:
        if not self._u32:
            return False
        fg = self._u32.GetForegroundWindow()
        if fg == 0:
            return False
        return fg in (self._console_hwnd, self._init_fg, self._last_kb_hwnd)

    def vk_down(self, vk: int) -> bool:
        if not self._u32:
            return False
        return bool(self._u32.GetAsyncKeyState(vk) & 0x8000)

    def toggle_mouse_look(self) -> bool:
        if not self._u32:
            return False
        self.mouse_look = not self.mouse_look
        self._was_locked = False
        return self.mouse_look

    def _active_window_rect(self) -> Optional[Tuple[int, int, int, int]]:
        if not self._u32:
            return None
        fg = self._u32.GetForegroundWindow() or self._console_hwnd
        rc = RECT()
        if fg and self._u32.GetWindowRect(fg, ctypes.byref(rc)) and (rc.right - rc.left) > 80:
            # Inset slightly below titlebar so center & click checks stay inside client area
            return (rc.left + 8, rc.top + 34, rc.right - 8, rc.bottom - 8)
        return None

    def _screen_center(self) -> Tuple[int, int]:
        rect = self._active_window_rect()
        if rect is not None:
            return ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        if not self._u32:
            return (640, 360)
        return (self._u32.GetSystemMetrics(0) // 2, self._u32.GetSystemMetrics(1) // 2)

    def _cursor_in_client(self, x: int, y: int) -> bool:
        rect = self._active_window_rect()
        if rect is None:
            return True
        return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]

    def poll_mouse(self) -> Tuple[float, float, bool, bool, bool, bool]:
        """
        Returns (dyaw, dpitch, lmb_down, lmb_clicked, rmb_clicked, mmb_clicked).
        Avoids any camera snap when Alt-Tabbing back in, and ignores titlebar clicks when unlocked!
        """
        if not self._u32 or not self.is_focused():
            self._was_locked = False
            self._lbtn_was_down = False
            self._rbtn_was_down = False
            self._mbtn_was_down = False
            return (0.0, 0.0, False, False, False, False)

        pt = POINT()
        self._u32.GetCursorPos(ctypes.byref(pt))

        in_client = self.mouse_look or self._cursor_in_client(pt.x, pt.y)
        lmb = self.vk_down(self.VK_LBUTTON) and in_client
        rmb = self.vk_down(self.VK_RBUTTON) and in_client
        mmb = self.vk_down(self.VK_MBUTTON) and in_client

        lmb_click = lmb and not self._lbtn_was_down
        rmb_click = rmb and not self._rbtn_was_down
        mmb_click = mmb and not self._mbtn_was_down
        self._lbtn_was_down = lmb
        self._rbtn_was_down = rmb
        self._mbtn_was_down = mmb

        if not self.mouse_look:
            self._was_locked = False
            return (0.0, 0.0, lmb, lmb_click, rmb_click, mmb_click)

        cx, cy = self._screen_center()
        if not self._was_locked:
            self._u32.SetCursorPos(cx, cy)
            self._was_locked = True
            return (0.0, 0.0, lmb, lmb_click, rmb_click, mmb_click)

        dx = pt.x - cx
        dy = pt.y - cy
        if dx != 0 or dy != 0:
            self._u32.SetCursorPos(cx, cy)

        sens = self.sensitivity
        return (dx * 0.0030 * sens, -dy * 0.0022 * sens, lmb, lmb_click, rmb_click, mmb_click)

    def drain_events(self) -> Tuple[List[str], Dict[str, float], int]:
        """
        Drain Win32 Console INPUT_RECORD queue (both KEY_EVENT and MOUSE_EVENT including Scroll Wheel!),
        falling back to msvcrt if standard input isn't a native console handle.
        Returns (events, fallback_impulses, wheel_steps).
        """
        events: List[str] = []
        imp = {"fwd": 0.0, "str": 0.0, "yaw": 0.0, "pit": 0.0, "fire": 0.0}
        wheel_steps = 0

        if self._k32 and self._h_in:
            n_avail = wintypes.DWORD(0)
            if self._k32.GetNumberOfConsoleInputEvents(self._h_in, ctypes.byref(n_avail)):
                count = min(int(n_avail.value), 64)
                if count > 0:
                    if self._u32:
                        fg = self._u32.GetForegroundWindow()
                        if fg:
                            self._last_kb_hwnd = fg
                    buf = (INPUT_RECORD * count)()
                    n_read = wintypes.DWORD(0)
                    if self._k32.ReadConsoleInputW(self._h_in, buf, count, ctypes.byref(n_read)):
                        for i in range(int(n_read.value)):
                            rec = buf[i]
                            if rec.EventType == self.MOUSE_EVENT:
                                me = rec.Event.MouseEvent
                                self.mouse_cell = (int(me.dwMousePosition.X), int(me.dwMousePosition.Y))
                                if me.dwEventFlags & self.MOUSE_WHEELED:
                                    # High word of dwButtonState is signed 16-bit wheel delta
                                    hi = (me.dwButtonState >> 16) & 0xFFFF
                                    delta = hi - 0x10000 if hi >= 0x8000 else hi
                                    if delta > 0:
                                        wheel_steps -= 1
                                    elif delta < 0:
                                        wheel_steps += 1
                            elif rec.EventType == self.KEY_EVENT:
                                ke = rec.Event.KeyEvent
                                if not ke.bKeyDown:
                                    continue
                                vk = ke.wVirtualKeyCode
                                ch = (ke.uChar or "").lower()
                                if vk == self.VK_ESCAPE:
                                    events.append("esc")
                                elif vk == self.VK_TAB:
                                    events.append("tab")
                                elif vk in (self.VK_SPACE, self.VK_RETURN):
                                    imp["fire"] = 1.0
                                    events.append("fire_tap")
                                elif vk == self.VK_UP:
                                    imp["pit"] += 1.0
                                    events.append("nav_up")
                                elif vk == self.VK_DOWN:
                                    imp["pit"] -= 1.0
                                    events.append("nav_down")
                                elif vk == self.VK_LEFT:
                                    imp["yaw"] -= 1.0
                                    events.append("nav_left")
                                elif vk == self.VK_RIGHT:
                                    imp["yaw"] += 1.0
                                    events.append("nav_right")
                                elif ch == "w":
                                    imp["fwd"] += 1.0
                                    events.append("nav_up")
                                elif ch == "s":
                                    imp["fwd"] -= 1.0
                                    events.append("nav_down")
                                elif ch == "a":
                                    imp["str"] -= 1.0
                                    events.append("nav_left")
                                elif ch == "d":
                                    imp["str"] += 1.0
                                    events.append("nav_right")
                                elif ch in ("q", "j"):
                                    imp["yaw"] -= 1.0
                                elif ch in ("e", "l"):
                                    imp["yaw"] += 1.0
                                elif ch == "i":
                                    imp["pit"] += 1.0
                                elif ch == "k":
                                    imp["pit"] -= 1.0
                                elif ch:
                                    events.append(ch)
                return events, imp, wheel_steps

        # Fallback if stdin is redirected / non-console
        if msvcrt is None:
            return events, imp, wheel_steps

        while msvcrt.kbhit():
            key = msvcrt.getch()
            if key in (b"\x00", b"\xe0"):
                ext = msvcrt.getch()
                if ext == b"H":
                    imp["pit"] += 1.0
                    events.append("nav_up")
                elif ext == b"P":
                    imp["pit"] -= 1.0
                    events.append("nav_down")
                elif ext == b"K":
                    imp["yaw"] -= 1.0
                    events.append("nav_left")
                elif ext == b"M":
                    imp["yaw"] += 1.0
                    events.append("nav_right")
            else:
                ch = key.decode("latin1", errors="ignore").lower()
                if ch == "\x1b":
                    events.append("esc")
                elif ch == "\t":
                    events.append("tab")
                elif ch in ("\r", " "):
                    imp["fire"] = 1.0
                    events.append("fire_tap")
                elif ch == "w":
                    events.append("nav_up")
                elif ch == "s":
                    events.append("nav_down")
                elif ch == "a":
                    events.append("nav_left")
                elif ch == "d":
                    events.append("nav_right")
                else:
                    events.append(ch)
        return events, imp, wheel_steps


# ---------------------------------------------------------------------------
# Mini 3D Phong Baking Engine (Bakes True 3D Models into RGBA Sprites & Guns!)
# ---------------------------------------------------------------------------
def _bake_3d_primitives_to_rgba(
    ellipsoids: List[Tuple[float, float, float, float, float, float, Tuple[int, int, int], float]],
    out_w: int,
    out_h: int,
    scale: float = 1.0,
) -> np.ndarray:
    """
    Analytic ray-ellipsoid orthographic Phong baker!
    Each item: (cx, cy, cz, rx, ry, rz, (R, G, B), spec_strength)
    Camera looks along +Z (smaller cz is closer to camera; larger cz is farther).
    Coordinates: x in [-1, 1] (right), y in [-1, 1] (up).
    Returns uint8 RGBA array of shape (out_h, out_w, 4).
    """
    xs = np.linspace(-1.0 / scale, 1.0 / scale, out_w, dtype=np.float32)
    ys = np.linspace(1.0 / scale, -1.0 / scale, out_h, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys, indexing="xy")

    zbuf = np.full((out_h, out_w), 1e9, dtype=np.float32)
    rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)

    lx, ly, lz = -0.42, 0.65, -0.63

    for cx, cy, cz, rx, ry, rz, (cr, cg, cb), spec_s in ellipsoids:
        dx = (gx - cx) / rx
        dy = (gy - cy) / ry
        r2 = dx * dx + dy * dy
        hit = r2 <= 1.0
        if not np.any(hit):
            continue
        dz = np.sqrt(np.maximum(0.0, 1.0 - r2))
        z_surf = cz - rz * dz
        closer = hit & (z_surf < zbuf)
        if not np.any(closer):
            continue

        zbuf[closer] = z_surf[closer]

        nx = dx[closer] / rx
        ny = dy[closer] / ry
        nz = -dz[closer] / rz
        inv_n = 1.0 / np.maximum(1e-6, np.sqrt(nx * nx + ny * ny + nz * nz))
        nx, ny, nz = nx * inv_n, ny * inv_n, nz * inv_n

        ndotl = np.maximum(0.0, nx * lx + ny * ly + nz * lz)
        rim = np.power(np.maximum(0.0, 1.0 - np.abs(nz)), 2.2) * 0.28
        hx, hy, hz = -0.22, 0.35, -0.91
        spec = np.power(np.maximum(0.0, nx * hx + ny * hy + nz * hz), 22.0) * spec_s

        diff = 0.28 + 0.74 * ndotl + rim
        r_col = np.clip(cr * diff + spec * 230.0, 0, 255).astype(np.uint8)
        g_col = np.clip(cg * diff + spec * 230.0, 0, 255).astype(np.uint8)
        b_col = np.clip(cb * diff + spec * 230.0, 0, 255).astype(np.uint8)

        rgba[closer, 0] = r_col
        rgba[closer, 1] = g_col
        rgba[closer, 2] = b_col
        rgba[closer, 3] = 255

    return rgba


def build_enemy_sprites() -> Dict[str, List[np.ndarray]]:
    """Pre-bake 3D Phong-shaded RGBA sprites for Monkey Guerilla, Rogue CS Trooper, and Cyber-Ape Boss!"""
    sprites: Dict[str, List[np.ndarray]] = {}

    # 1. MONKEY GUERILLA SCOUT (Chestnut fur, big round ears, tan snout, gold goggles, banana vest, curled tail!)
    FUR = (128, 74, 36)
    SKIN = (228, 178, 134)
    BDU = (62, 88, 46)
    VEST = (88, 74, 52)
    HELM = (52, 76, 42)
    GOLD = (255, 196, 35)
    BANA = (252, 218, 36)
    GUN = (56, 62, 70)
    BOOT = (46, 36, 26)
    FLASH = (255, 235, 95)

    monkey_frames: List[np.ndarray] = []
    for f_mode in range(3):  # 0 = stride A, 1 = stride B, 2 = firing!
        leg_l = 0.07 if f_mode == 0 else (-0.06 if f_mode == 1 else 0.0)
        leg_r = -leg_l
        tail_x = 0.34 if f_mode != 1 else 0.24
        prims = [
            # Curled 3D Prehensile Monkey Tail rising behind!
            (0.14, -0.10, 0.25, 0.07, 0.14, 0.07, FUR, 0.2),
            (0.26, 0.08, 0.26, 0.065, 0.18, 0.065, FUR, 0.2),
            (tail_x, 0.30, 0.26, 0.06, 0.16, 0.06, FUR, 0.2),
            (tail_x - 0.05, 0.43, 0.25, 0.08, 0.06, 0.06, FUR, 0.2),
            # Rolled Cargo Pants + Furry Calves + Combat Boots
            (-0.17, -0.44 + leg_l, 0.05, 0.12, 0.19, 0.12, BDU, 0.2),
            (0.17, -0.44 + leg_r, 0.05, 0.12, 0.19, 0.12, BDU, 0.2),
            (-0.19, -0.70 + leg_l, 0.04, 0.095, 0.16, 0.095, FUR, 0.25),
            (0.19, -0.70 + leg_r, 0.04, 0.095, 0.16, 0.095, FUR, 0.25),
            (-0.20, -0.88 + leg_l, 0.0, 0.115, 0.09, 0.14, BOOT, 0.4),
            (0.20, -0.88 + leg_r, 0.0, 0.115, 0.09, 0.14, BOOT, 0.4),
            # Torso + Kevlar Rig + Tactical Bananas on Chest!
            (0.0, -0.22, 0.06, 0.21, 0.14, 0.16, BDU, 0.2),
            (0.0, 0.04, 0.04, 0.27, 0.25, 0.19, VEST, 0.35),
            (-0.12, -0.02, -0.14, 0.048, 0.11, 0.05, BANA, 0.65),
            (0.12, -0.02, -0.14, 0.048, 0.11, 0.05, BANA, 0.65),
            # Rolled BDU Shoulders + Furry Monkey Arms + Tan Hands
            (-0.31, 0.14, 0.04, 0.11, 0.12, 0.11, BDU, 0.2),
            (0.31, 0.14, 0.04, 0.11, 0.12, 0.11, BDU, 0.2),
            (-0.32, -0.04, -0.06, 0.095, 0.14, 0.095, FUR, 0.25),
            (0.24, -0.02, -0.12, 0.095, 0.13, 0.095, FUR, 0.25),
            (-0.18, -0.08, -0.18, 0.075, 0.07, 0.08, SKIN, 0.3),
            (0.10, -0.07, -0.22, 0.075, 0.07, 0.08, SKIN, 0.3),
            # Banana-47 Rifle + Curved Yellow Banana Mag!
            (-0.04, -0.06, -0.26, 0.22, 0.065, 0.12, GUN, 0.9),
            (-0.02, -0.20, -0.27, 0.055, 0.13, 0.06, BANA, 0.7),
            # Big Round Monkey Ears (Outer Fur + Inner Tan Cup!)
            (-0.27, 0.44, 0.02, 0.095, 0.115, 0.05, FUR, 0.25),
            (0.27, 0.44, 0.02, 0.095, 0.115, 0.05, FUR, 0.25),
            (-0.27, 0.44, -0.01, 0.065, 0.082, 0.04, SKIN, 0.3),
            (0.27, 0.44, -0.01, 0.065, 0.082, 0.04, SKIN, 0.3),
            # Monkey Cranium + Tan Face + Protruding Snout + Nostrils!
            (0.0, 0.45, 0.0, 0.21, 0.21, 0.20, FUR, 0.25),
            (0.0, 0.45, -0.08, 0.165, 0.13, 0.13, SKIN, 0.35),
            (0.0, 0.36, -0.18, 0.135, 0.098, 0.13, SKIN, 0.38),
            (-0.038, 0.38, -0.30, 0.024, 0.020, 0.02, BOOT, 0.2),
            (0.038, 0.38, -0.30, 0.024, 0.020, 0.02, BOOT, 0.2),
            # High-Cut Jungle Commando Helmet + Reflective Gold Goggles!
            (0.0, 0.57, -0.01, 0.23, 0.135, 0.22, HELM, 0.55),
            (-0.08, 0.48, -0.18, 0.072, 0.052, 0.05, GOLD, 1.25),
            (0.08, 0.48, -0.18, 0.072, 0.052, 0.05, GOLD, 1.25),
        ]
        if f_mode == 2:
            prims.append((-0.04, -0.05, -0.42, 0.15, 0.15, 0.08, FLASH, 1.2))
        monkey_frames.append(_bake_3d_primitives_to_rgba(prims, 68, 68))
    sprites["monkey"] = monkey_frames

    # 2. ROGUE CS TROOPER (Urban Gray BDU, Black Kevlar, Crimson Visor, AK-47)
    U_BDU = (78, 86, 98)
    U_VEST = (34, 38, 46)
    U_BALA = (28, 30, 36)
    U_VIS = (245, 50, 42)
    AK_WOOD = (162, 84, 34)
    trooper_frames: List[np.ndarray] = []
    for f_mode in range(3):
        leg_l = 0.07 if f_mode == 0 else (-0.07 if f_mode == 1 else 0.0)
        leg_r = -leg_l
        prims = [
            (-0.15, -0.46 + leg_l, 0.04, 0.12, 0.22, 0.12, U_BDU, 0.25),
            (0.15, -0.46 + leg_r, 0.04, 0.12, 0.22, 0.12, U_BDU, 0.25),
            (-0.16, -0.72 + leg_l, 0.03, 0.105, 0.18, 0.105, U_BDU, 0.25),
            (0.16, -0.72 + leg_r, 0.03, 0.105, 0.18, 0.105, U_BDU, 0.25),
            (-0.16, -0.58 + leg_l, -0.07, 0.08, 0.08, 0.05, U_VEST, 0.5),
            (0.16, -0.58 + leg_r, -0.07, 0.08, 0.08, 0.05, U_VEST, 0.5),
            (-0.17, -0.90 + leg_l, 0.0, 0.11, 0.085, 0.14, U_VEST, 0.5),
            (0.17, -0.90 + leg_r, 0.0, 0.11, 0.085, 0.14, U_VEST, 0.5),
            (0.0, -0.22, 0.04, 0.21, 0.15, 0.16, U_BDU, 0.25),
            (0.0, 0.08, 0.03, 0.27, 0.27, 0.19, U_VEST, 0.55),
            (-0.11, 0.02, -0.15, 0.055, 0.09, 0.05, U_BDU, 0.3),
            (0.0, 0.02, -0.15, 0.055, 0.09, 0.05, U_BDU, 0.3),
            (0.11, 0.02, -0.15, 0.055, 0.09, 0.05, U_BDU, 0.3),
            (-0.31, 0.16, 0.03, 0.115, 0.14, 0.115, U_BDU, 0.25),
            (0.31, 0.16, 0.03, 0.115, 0.14, 0.115, U_BDU, 0.25),
            (-0.28, -0.03, -0.09, 0.095, 0.14, 0.095, U_BDU, 0.25),
            (0.22, -0.01, -0.12, 0.095, 0.13, 0.095, U_BDU, 0.25),
            (-0.03, -0.04, -0.26, 0.22, 0.06, 0.12, GUN, 0.9),
            (0.06, -0.04, -0.28, 0.10, 0.055, 0.08, AK_WOOD, 0.6),
            (-0.01, -0.18, -0.26, 0.048, 0.12, 0.05, GUN, 0.8),
            (0.0, 0.49, 0.0, 0.185, 0.22, 0.19, U_BALA, 0.25),
            (0.0, 0.57, -0.01, 0.22, 0.15, 0.22, U_VEST, 0.7),
            (0.0, 0.50, -0.16, 0.165, 0.065, 0.08, U_VIS, 1.3),
        ]
        if f_mode == 2:
            prims.append((-0.03, -0.04, -0.42, 0.15, 0.15, 0.08, FLASH, 1.2))
        trooper_frames.append(_bake_3d_primitives_to_rgba(prims, 68, 68))
    sprites["trooper"] = trooper_frames

    # 3. ASIIMOV CYBER-APE JUGGERNAUT BOSS (Heavy White Ceramic Armor, Neon Orange Visor & Dual Plasma!)
    CERAM = (232, 236, 244)
    CARBON = (40, 44, 54)
    ORANGE = (255, 102, 18)
    PLASMA = (90, 245, 255)
    boss_frames: List[np.ndarray] = []
    for f_mode in range(3):
        leg_l = 0.06 if f_mode == 0 else (-0.06 if f_mode == 1 else 0.0)
        leg_r = -leg_l
        prims = [
            (-0.22, -0.48 + leg_l, 0.04, 0.16, 0.24, 0.16, CARBON, 0.6),
            (0.22, -0.48 + leg_r, 0.04, 0.16, 0.24, 0.16, CARBON, 0.6),
            (-0.23, -0.72 + leg_l, 0.02, 0.15, 0.19, 0.15, CERAM, 0.85),
            (0.23, -0.72 + leg_r, 0.02, 0.15, 0.19, 0.15, CERAM, 0.85),
            (-0.23, -0.90 + leg_l, -0.02, 0.16, 0.09, 0.18, ORANGE, 0.8),
            (0.23, -0.90 + leg_r, -0.02, 0.16, 0.09, 0.18, ORANGE, 0.8),
            (0.0, 0.05, 0.04, 0.36, 0.34, 0.25, CERAM, 0.9),
            (0.0, 0.06, -0.17, 0.22, 0.18, 0.10, ORANGE, 0.85),
            (0.0, 0.06, -0.25, 0.09, 0.09, 0.06, PLASMA, 1.3),
            (-0.44, 0.18, 0.02, 0.17, 0.19, 0.17, CERAM, 0.9),
            (0.44, 0.18, 0.02, 0.17, 0.19, 0.17, CERAM, 0.9),
            (-0.44, -0.06, -0.14, 0.13, 0.16, 0.18, CARBON, 0.8),
            (0.44, -0.06, -0.14, 0.13, 0.16, 0.18, CARBON, 0.8),
            (-0.44, -0.08, -0.30, 0.08, 0.08, 0.12, PLASMA, 1.2),
            (0.44, -0.08, -0.30, 0.08, 0.08, 0.12, PLASMA, 1.2),
            # Cyber Ape Ears, Armored Snout & Glowing Asiimov Visor
            (-0.31, 0.50, 0.02, 0.09, 0.11, 0.06, ORANGE, 0.85),
            (0.31, 0.50, 0.02, 0.09, 0.11, 0.06, ORANGE, 0.85),
            (0.0, 0.52, 0.0, 0.25, 0.24, 0.23, CERAM, 0.9),
            (0.0, 0.43, -0.18, 0.16, 0.11, 0.14, CARBON, 0.75),
            (0.0, 0.54, -0.18, 0.20, 0.075, 0.09, ORANGE, 1.3),
        ]
        if f_mode == 2:
            prims.append((-0.44, -0.08, -0.44, 0.15, 0.15, 0.08, PLASMA, 1.3))
            prims.append((0.44, -0.08, -0.44, 0.15, 0.15, 0.08, PLASMA, 1.3))
        boss_frames.append(_bake_3d_primitives_to_rgba(prims, 72, 72))
    sprites["boss"] = boss_frames

    # 4. PICKUPS & PROJECTILES
    medkit_prims = [
        (0.0, -0.15, 0.0, 0.52, 0.38, 0.30, (235, 242, 248), 0.7),
        (0.0, -0.15, -0.26, 0.13, 0.26, 0.08, (40, 225, 95), 0.9),
        (0.0, -0.15, -0.26, 0.28, 0.11, 0.08, (40, 225, 95), 0.9),
    ]
    sprites["medkit"] = [_bake_3d_primitives_to_rgba(medkit_prims, 44, 44)]

    ammo_prims = [
        (0.0, -0.18, 0.0, 0.52, 0.34, 0.32, (92, 76, 46), 0.4),
        (-0.14, 0.05, -0.15, 0.14, 0.28, 0.12, (255, 218, 38), 0.8),
        (0.14, 0.05, -0.15, 0.14, 0.28, 0.12, (255, 218, 38), 0.8),
    ]
    sprites["ammo"] = [_bake_3d_primitives_to_rgba(ammo_prims, 44, 44)]

    proj_banana = [
        (0.0, 0.0, 0.0, 0.55, 0.55, 0.55, (255, 210, 45), 1.3),
        (0.0, 0.0, -0.35, 0.30, 0.30, 0.30, (255, 250, 180), 1.3),
    ]
    sprites["proj_gold"] = [_bake_3d_primitives_to_rgba(proj_banana, 28, 28)]

    proj_plasma = [
        (0.0, 0.0, 0.0, 0.58, 0.58, 0.58, (255, 70, 45), 1.3),
        (0.0, 0.0, -0.35, 0.32, 0.32, 0.32, (255, 215, 140), 1.3),
    ]
    sprites["proj_red"] = [_bake_3d_primitives_to_rgba(proj_plasma, 28, 28)]

    # Live RPG Rocket Warhead (Olive/Banana-Gold warhead + blazing exhaust core!)
    proj_rocket = [
        (0.0, 0.0, 0.10, 0.38, 0.38, 0.45, (82, 118, 56), 0.7),
        (0.0, 0.0, -0.15, 0.48, 0.48, 0.35, (252, 212, 38), 1.1),
        (0.0, 0.0, -0.45, 0.62, 0.62, 0.40, (255, 140, 28), 1.3),
        (0.0, 0.0, -0.65, 0.34, 0.34, 0.28, (255, 250, 195), 1.4),
    ]
    sprites["proj_rocket"] = [_bake_3d_primitives_to_rgba(proj_rocket, 36, 36)]

    # Throwable Bouncing HE Banana-Frag Grenade
    proj_grenade = [
        (0.0, -0.05, 0.0, 0.46, 0.54, 0.46, (64, 92, 48), 0.55),
        (0.0, -0.05, -0.04, 0.49, 0.18, 0.48, (252, 216, 36), 0.85),
        (0.0, 0.50, 0.0, 0.18, 0.16, 0.18, (150, 160, 175), 0.95),
        (0.10, 0.52, -0.18, 0.12, 0.12, 0.12, (255, 45, 45), 1.4),
    ]
    sprites["proj_grenade"] = [_bake_3d_primitives_to_rgba(proj_grenade, 32, 32)]

    # Shootable Red Hazard Explosive Barrel!
    barrel_prims = [
        (0.0, -0.05, 0.0, 0.48, 0.82, 0.48, (205, 34, 32), 0.65),
        (0.0, 0.58, -0.02, 0.50, 0.08, 0.50, (48, 52, 60), 0.8),
        (0.0, -0.68, -0.02, 0.50, 0.08, 0.50, (48, 52, 60), 0.8),
        (0.0, -0.05, -0.03, 0.495, 0.20, 0.495, (245, 195, 32), 0.75),
    ]
    sprites["barrel"] = [_bake_3d_primitives_to_rgba(barrel_prims, 56, 64)]

    # 3-Frame Expanding 3D Volumetric Fireball Explosion!
    exp0 = [
        (0.0, 0.0, 0.0, 0.62, 0.62, 0.62, (255, 165, 30), 1.3),
        (0.0, 0.0, -0.35, 0.44, 0.44, 0.44, (255, 252, 205), 1.4),
    ]
    exp1 = [
        (-0.24, -0.12, 0.08, 0.52, 0.50, 0.50, (235, 78, 22), 1.1),
        (0.26, -0.08, 0.06, 0.50, 0.48, 0.48, (245, 95, 24), 1.1),
        (0.0, 0.24, 0.04, 0.54, 0.52, 0.52, (255, 145, 28), 1.2),
        (0.0, -0.02, -0.25, 0.52, 0.50, 0.48, (255, 230, 95), 1.35),
    ]
    exp2 = [
        (-0.30, -0.14, 0.10, 0.48, 0.46, 0.46, (72, 62, 60), 0.3),
        (0.30, 0.06, 0.08, 0.46, 0.46, 0.46, (82, 68, 64), 0.3),
        (0.0, 0.28, 0.06, 0.50, 0.48, 0.46, (95, 72, 62), 0.35),
        (-0.06, 0.04, -0.15, 0.34, 0.32, 0.32, (235, 92, 24), 1.1),
    ]
    sprites["explosion"] = [
        _bake_3d_primitives_to_rgba(exp0, 64, 64),
        _bake_3d_primitives_to_rgba(exp1, 64, 64),
        _bake_3d_primitives_to_rgba(exp2, 64, 64),
    ]

    return sprites


# ---------------------------------------------------------------------------
# Analytic 3D Ray-Traced Perspective Weapon Baker (Watertight CS2 Viewmodels!)
# ---------------------------------------------------------------------------
def _vm_rot(yaw: float, pitch: float, roll: float) -> np.ndarray:
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    return np.array(
        [
            [cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp],
            [cp * sr, cp * cr, -sp],
            [-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp],
        ],
        dtype=np.float32,
    )


@dataclass
class AnalyticBox:
    center: Tuple[float, float, float]
    half: Tuple[float, float, float]
    color: Tuple[int, int, int]
    spec: float = 0.75
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    chamfer: bool = True


@dataclass
class AnalyticCyl:
    p1: Tuple[float, float, float]
    p2: Tuple[float, float, float]
    radius: float
    color: Tuple[int, int, int]
    spec: float = 0.85
    hollow_p2: bool = False


class AnalyticScene:
    def __init__(self) -> None:
        self.boxes: List[AnalyticBox] = []
        self.cyls: List[AnalyticCyl] = []

    def add_box(
        self,
        cx: float,
        cy: float,
        cz: float,
        hx: float,
        hy: float,
        hz: float,
        color: Tuple[int, int, int],
        spec: float = 0.75,
        yaw: float = 0.0,
        pitch: float = 0.0,
        roll: float = 0.0,
        chamfer: bool = True,
    ) -> None:
        self.boxes.append(AnalyticBox((cx, cy, cz), (hx, hy, hz), color, spec, yaw, pitch, roll, chamfer))

    def add_cyl(
        self,
        p1: Tuple[float, float, float],
        p2: Tuple[float, float, float],
        radius: float,
        color: Tuple[int, int, int],
        spec: float = 0.85,
        hollow_p2: bool = False,
    ) -> None:
        self.cyls.append(AnalyticCyl(p1, p2, radius, color, spec, hollow_p2))

    def add_curved_tube(
        self,
        pts: List[Tuple[float, float, float]],
        rads: List[float],
        color: Tuple[int, int, int],
        spec: float = 0.75,
    ) -> None:
        for i in range(len(pts) - 1):
            r_mid = 0.5 * (rads[i] + rads[i + 1])
            self.cyls.append(AnalyticCyl(pts[i], pts[i + 1], r_mid, color, spec, False))


def _project_aabb_slice(
    corners: np.ndarray, rw: int, rh: int
) -> Optional[Tuple[int, int, int, int]]:
    """Conservative 2D pixel bounding box for 8 world-space 3D corners in frustum x[-0.14..0.78], y[0.14..-0.62]."""
    zs = corners[:, 2]
    if np.max(zs) <= 0.03:
        return None
    if np.min(zs) <= 0.045:
        return (0, rh, 0, rw)
    tx = corners[:, 0] / zs
    ty = corners[:, 1] / zs
    u0 = max(0, int(math.floor((float(np.min(tx)) - (-0.14)) / 0.92 * rw)) - 2)
    u1 = min(rw, int(math.ceil((float(np.max(tx)) - (-0.14)) / 0.92 * rw)) + 3)
    v0 = max(0, int(math.floor((0.14 - float(np.max(ty))) / 0.76 * rh)) - 2)
    v1 = min(rh, int(math.ceil((0.14 - float(np.min(ty))) / 0.76 * rh)) + 3)
    if u0 >= u1 or v0 >= v1:
        return None
    return (v0, v1, u0, u1)


_UNIT_CORNERS = np.array(
    [
        [-1, -1, -1],
        [-1, -1, 1],
        [-1, 1, -1],
        [-1, 1, 1],
        [1, -1, -1],
        [1, -1, 1],
        [1, 1, -1],
        [1, 1, 1],
    ],
    dtype=np.float32,
)


def _raytrace_perspective_viewmodel(
    scene: AnalyticScene,
    anchor: Tuple[float, float, float],
    gun_yaw: float,
    gun_pitch: float,
    gun_roll: float,
    out_w: int = 160,
    out_h: int = 100,
) -> np.ndarray:
    """
    Exact per-pixel 2x-SSAA perspective ray-tracer for watertight 3D boxes & cylinders!
    Uses conservative screen-space 2D bounding-box culling for sub-0.4s startup baking.
    """
    ssaa = 2
    rw, rh = out_w * ssaa, out_h * ssaa

    xs = np.linspace(-0.14, 0.78, rw, dtype=np.float32)
    ys = np.linspace(0.14, -0.62, rh, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    inv_len = (1.0 / np.sqrt(gx * gx + gy * gy + 1.0)).astype(np.float32)
    rd = np.stack([gx * inv_len, gy * inv_len, inv_len], axis=-1)

    t_best = np.full((rh, rw), 1e9, dtype=np.float32)
    nrm_buf = np.zeros((rh, rw, 3), dtype=np.float32)
    col_buf = np.zeros((rh, rw, 3), dtype=np.float32)
    spc_buf = np.zeros((rh, rw), dtype=np.float32)
    edge_buf = np.zeros((rh, rw), dtype=np.float32)

    g_rot = _vm_rot(gun_yaw, gun_pitch, gun_roll)
    anc = np.array(anchor, dtype=np.float32)

    # 1. Ray-trace all Oriented 3D Boxes within their projected 2D tile
    for b in scene.boxes:
        l_rot = _vm_rot(b.yaw, b.pitch, b.roll)
        w_rot = g_rot @ l_rot
        c_world = (np.array(b.center, dtype=np.float32) @ g_rot.T) + anc
        h_vec = np.array(b.half, dtype=np.float32)

        corners_w = c_world + (_UNIT_CORNERS * h_vec) @ w_rot.T
        sl = _project_aabb_slice(corners_w, rw, rh)
        if sl is None:
            continue
        v0, v1, u0, u1 = sl

        rd_sub = rd[v0:v1, u0:u1]
        tb_sub = t_best[v0:v1, u0:u1]

        ro_loc = (-c_world) @ w_rot
        rd_loc = rd_sub @ w_rot

        safe_d = np.where(np.abs(rd_loc) < 1e-7, np.where(rd_loc >= 0, 1e-7, -1e-7), rd_loc)
        inv_d = 1.0 / safe_d

        t1 = (-h_vec - ro_loc) * inv_d
        t2 = (h_vec - ro_loc) * inv_d
        tmin = np.max(np.minimum(t1, t2), axis=-1)
        tmax = np.min(np.maximum(t1, t2), axis=-1)

        hit = (tmax >= np.maximum(tmin, 0.03)) & (tmin > 0.03) & (tmin < tb_sub)
        if not np.any(hit):
            continue

        t_hit = tmin[hit]
        tb_sub[hit] = t_hit

        p_loc = ro_loc + t_hit[:, None] * rd_loc[hit]
        rel = p_loc / h_vec
        abs_rel = np.abs(rel)
        axis = np.argmax(abs_rel, axis=-1)

        n_loc = np.zeros_like(p_loc)
        rows_idx = np.arange(len(t_hit))
        n_loc[rows_idx, axis] = np.sign(rel[rows_idx, axis])

        if b.chamfer:
            sorted_rel = np.sort(abs_rel, axis=-1)
            on_bevel = sorted_rel[:, 1] > 0.84
            if np.any(on_bevel):
                bev_n = np.where(abs_rel[on_bevel] > 0.84, np.sign(rel[on_bevel]) * 0.72, n_loc[on_bevel])
                bev_n /= np.maximum(1e-6, np.linalg.norm(bev_n, axis=-1, keepdims=True))
                n_loc[on_bevel] = bev_n
            edge_buf[v0:v1, u0:u1][hit] = np.where(sorted_rel[:, 1] > 0.86, 0.16, 0.0)
        else:
            edge_buf[v0:v1, u0:u1][hit] = 0.0

        nrm_buf[v0:v1, u0:u1][hit] = n_loc @ w_rot.T
        col_buf[v0:v1, u0:u1][hit] = b.color
        spc_buf[v0:v1, u0:u1][hit] = b.spec

    # 2. Ray-trace all Finite 3D Cylinders within their projected 2D tile
    for c in scene.cyls:
        a = (np.array(c.p1, dtype=np.float32) @ g_rot.T) + anc
        b_pt = (np.array(c.p2, dtype=np.float32) @ g_rot.T) + anc
        ba = b_pt - a
        length = float(np.linalg.norm(ba))
        if length < 1e-5:
            continue
        rad = c.radius
        lo = np.minimum(a, b_pt) - rad
        hi = np.maximum(a, b_pt) + rad
        c_mid = 0.5 * (lo + hi)
        c_half = 0.5 * (hi - lo)
        sl = _project_aabb_slice(c_mid + _UNIT_CORNERS * c_half, rw, rh)
        if sl is None:
            continue
        v0, v1, u0, u1 = sl

        rd_sub = rd[v0:v1, u0:u1]
        tb_sub = t_best[v0:v1, u0:u1]

        v_ax = ba / length
        r2 = rad * rad
        oa = -a
        d_dot_v = np.sum(rd_sub * v_ax, axis=-1)
        oa_dot_v = float(np.dot(oa, v_ax))

        d_perp = rd_sub - d_dot_v[:, :, None] * v_ax
        oa_perp = oa - oa_dot_v * v_ax

        qa = np.sum(d_perp * d_perp, axis=-1)
        qb = np.sum(d_perp * oa_perp, axis=-1)
        qc = float(np.dot(oa_perp, oa_perp)) - r2

        disc = qb * qb - qa * qc
        valid_q = (disc >= 0.0) & (qa > 1e-7)
        if np.any(valid_q):
            sq = np.sqrt(np.maximum(0.0, disc))
            tc = (-qb - sq) / np.maximum(qa, 1e-7)
            m = oa_dot_v + tc * d_dot_v
            hit_side = valid_q & (tc > 0.03) & (tc < tb_sub) & (m >= 0.0) & (m <= length)
            if np.any(hit_side):
                th = tc[hit_side]
                mh = m[hit_side]
                tb_sub[hit_side] = th
                p_hit = th[:, None] * rd_sub[hit_side]
                n_w = (p_hit - a - mh[:, None] * v_ax) / rad
                nrm_buf[v0:v1, u0:u1][hit_side] = n_w
                col_buf[v0:v1, u0:u1][hit_side] = c.color
                spc_buf[v0:v1, u0:u1][hit_side] = c.spec
                edge_buf[v0:v1, u0:u1][hit_side] = 0.0

        safe_dv = np.where(np.abs(d_dot_v) < 1e-6, 1e-6, d_dot_v)
        for cap_pt, cap_n, is_p2 in ((a, -v_ax, False), (b_pt, v_ax, True)):
            t_cap = float(np.dot(cap_pt, v_ax)) / safe_dv
            p_cap = t_cap[:, :, None] * rd_sub - cap_pt
            dist2_cap = np.sum(p_cap * p_cap, axis=-1)
            hit_cap = (np.abs(d_dot_v) > 1e-6) & (t_cap > 0.03) & (t_cap < tb_sub) & (dist2_cap <= r2)
            if np.any(hit_cap):
                tb_sub[hit_cap] = t_cap[hit_cap]
                nrm_buf[v0:v1, u0:u1][hit_cap] = cap_n
                if is_p2 and c.hollow_p2:
                    in_bore = dist2_cap[hit_cap] < (r2 * 0.52)
                    c_arr = np.tile(np.array(c.color, dtype=np.float32), (int(np.sum(hit_cap)), 1))
                    c_arr[in_bore] = (14.0, 16.0, 20.0)
                    col_buf[v0:v1, u0:u1][hit_cap] = c_arr
                    spc_buf[v0:v1, u0:u1][hit_cap] = np.where(in_bore, 0.05, c.spec)
                else:
                    col_buf[v0:v1, u0:u1][hit_cap] = c.color
                    spc_buf[v0:v1, u0:u1][hit_cap] = c.spec
                edge_buf[v0:v1, u0:u1][hit_cap] = 0.06

    # 3. Three-Point Tactical Studio Phong Lighting
    lit = t_best < 1e8
    rgb_hr = np.zeros((rh, rw, 3), dtype=np.uint8)
    if np.any(lit):
        wn = nrm_buf[lit]
        wc = col_buf[lit]
        ws = spc_buf[lit]
        we = edge_buf[lit]
        vd = -rd[lit]

        # Key light (upper-left-front) + cool sky top light + warm lower-right bounce
        l1 = np.array([-0.42, 0.74, -0.52], dtype=np.float32)
        ndotl1 = np.maximum(0.0, wn @ l1)
        sky = np.maximum(0.0, wn[:, 1]) * 0.25
        fill = np.maximum(0.0, wn[:, 0] * 0.55 - wn[:, 1] * 0.20 - wn[:, 2] * 0.40) * 0.22
        fresnel = np.power(np.maximum(0.0, 1.0 - np.maximum(0.0, np.sum(wn * vd, axis=-1))), 2.6) * 0.24

        h_vec = l1 + vd
        h_vec /= np.maximum(1e-6, np.linalg.norm(h_vec, axis=-1, keepdims=True))
        spec = np.power(np.maximum(0.0, np.sum(wn * h_vec, axis=-1)), 26.0) * ws

        shaded = wc * (0.34 + 0.72 * ndotl1 + sky + fill + fresnel + we)[:, None] + (spec * 215.0 + we * 140.0)[:, None]
        emissive = ws >= 1.95
        if np.any(emissive):
            shaded[emissive] = np.minimum(255.0, wc[emissive] * 1.15 + 40.0)

        rgb_hr[lit] = np.clip(shaded, 0.0, 255.0).astype(np.uint8)

    # 4. 2x2 SSAA Downsample + Crisp 1px Outer Silhouette Edge
    rgb_blk = rgb_hr.reshape(out_h, ssaa, out_w, ssaa, 3).astype(np.uint16)
    lit_blk = lit.reshape(out_h, ssaa, out_w, ssaa)
    cnt = np.sum(lit_blk, axis=(1, 3))
    alpha_mask = cnt >= 2

    out_rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    safe_cnt = np.maximum(1, cnt)[:, :, None]
    avg_rgb = (np.sum(rgb_blk, axis=(1, 3)) // safe_cnt).astype(np.uint8)
    out_rgba[:, :, :3] = np.where(alpha_mask[:, :, None], avg_rgb, 0)
    out_rgba[:, :, 3] = np.where(alpha_mask, 255, 0)

    pad = np.pad(alpha_mask, 1, mode="constant", constant_values=False)
    dilated = pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
    outline = dilated & (~alpha_mask)
    out_rgba[outline] = (16, 18, 24, 255)

    return out_rgba


def _add_muzzle_flash_analytic(sc: AnalyticScene, mx: float, my: float, mz: float, s: float = 1.0) -> None:
    CORE = (255, 252, 200)
    FLAME = (255, 178, 36)
    BRASS = (248, 204, 68)
    sc.add_cyl((mx, my, mz - 0.01), (mx, my, mz + 0.18 * s), 0.026 * s, CORE, 2.2)
    for ang in (0.2, 0.2 + 0.5 * math.pi, 0.2 + math.pi, 0.2 + 1.5 * math.pi):
        dx = math.cos(ang) * 0.12 * s
        dy = math.sin(ang) * 0.12 * s
        sc.add_cyl((mx, my, mz + 0.01), (mx + dx, my + dy, mz + 0.06 * s), 0.017 * s, FLAME, 2.2)
    # Hot ejected brass casing flying up-right from ejection port!
    sc.add_cyl((0.09, 0.08, 0.14), (0.125, 0.098, 0.115), 0.0085, BRASS, 1.4)


def _add_fp_hands_analytic(
    sc: AnalyticScene,
    fore_z: float,
    fore_y: float = -0.035,
    two_handed: bool = True,
    left_target: Optional[Tuple[float, float, float]] = None,
) -> None:
    BDU = (64, 92, 48)
    CUFF = (40, 44, 50)
    FUR = (138, 80, 38)
    GLOVE = (34, 38, 46)
    SKIN = (228, 178, 134)

    # Right arm & gloved hand gripping pistol grip
    sc.add_cyl((0.22, -0.32, -0.22), (0.09, -0.20, -0.08), 0.060, BDU, 0.25)
    sc.add_cyl((0.09, -0.20, -0.08), (0.02, -0.13, 0.00), 0.046, FUR, 0.30)
    sc.add_box(0.055, -0.165, -0.04, 0.050, 0.020, 0.022, CUFF, 0.60, yaw=-0.4, pitch=0.4)
    sc.add_box(0.005, -0.095, 0.018, 0.032, 0.040, 0.036, GLOVE, 0.50, pitch=-0.25)
    sc.add_box(-0.020, -0.085, 0.045, 0.016, 0.030, 0.020, SKIN, 0.35)

    if left_target is not None:
        lx, ly, lz = left_target
        elb = (-0.20, min(-0.22, ly - 0.11), lz - 0.11)
        sc.add_cyl((-0.36, -0.36, 0.02), elb, 0.055, BDU, 0.25)
        sc.add_cyl(elb, (lx - 0.02, ly - 0.02, lz - 0.01), 0.042, FUR, 0.30)
        sc.add_box(lx, ly, lz, 0.032, 0.026, 0.038, GLOVE, 0.50)
        sc.add_box(lx + 0.020, ly + 0.010, lz + 0.012, 0.016, 0.018, 0.026, SKIN, 0.35)
    elif two_handed:
        # Left support arm sweeping from bottom-left to grip the forend handguard
        sc.add_cyl((-0.34, -0.34, 0.06), (-0.16, -0.19, fore_z - 0.12), 0.056, BDU, 0.25)
        sc.add_cyl((-0.16, -0.19, fore_z - 0.12), (-0.04, fore_y - 0.04, fore_z - 0.01), 0.043, FUR, 0.30)
        sc.add_box(-0.015, fore_y - 0.026, fore_z, 0.034, 0.022, 0.048, GLOVE, 0.50)
        for fz in (fore_z - 0.026, fore_z, fore_z + 0.026):
            sc.add_box(-0.033, fore_y + 0.002, fz, 0.010, 0.020, 0.010, SKIN, 0.35)


ViewmodelPack = Tuple[np.ndarray, np.ndarray, List[np.ndarray]]  # (idle_rgba, fire_rgba, reload_frames[5])


def build_viewmodel_sprites() -> List[ViewmodelPack]:
    """
    Bake 4 watertight, analytic 3D ray-traced CS2 First-Person Weapons + 5-Stage 3D Reload Animations!
      0: USP-S Silenced Tactical Pistol
      1: Banana-47 Assault Rifle (AK-47 with Open Reflex Sight & Curved Ripe Banana Mag)
      2: XM1014 Combat Auto-Shotgun (Side-Saddle 12G Shells + Bottom-Port Shell Reload & Pump Rack!)
      3: AWP Magnum Sniper Rifle (Olive Chassis + Telescopic Scope + Box Mag & Bolt-Action Rack!)
    """
    STEEL = (128, 138, 156)
    DARK_STEEL = (74, 82, 96)
    POLY = (42, 46, 56)
    WOOD = (178, 92, 36)
    BANA = (252, 216, 36)
    BANA_TIP = (64, 48, 28)
    AWP_GREEN = (78, 128, 60)
    SHELL_RED = (225, 42, 42)
    BRASS = (242, 198, 66)
    TRITIUM = (80, 255, 120)
    RED_DOT = (255, 52, 52)
    SCOPE_GLASS = (70, 230, 255)

    # 5 reload stage specs: (d_anchor, d_yaw, d_pitch, d_roll, mag_off, bolt_back, stage_id)
    RELOAD_SPECS = [
        ((-0.020, 0.025, 0.02), -0.13, 0.20, 0.34, (0.0, 0.0, 0.0), 0.0, 1),          # 1: Tilt & grab mag
        ((-0.025, 0.035, 0.03), -0.17, 0.25, 0.44, (-0.045, -0.155, 0.03), 0.0, 2),   # 2: Pull empty mag out!
        ((-0.020, 0.028, 0.02), -0.15, 0.22, 0.38, (-0.015, -0.070, 0.01), 0.0, 3),   # 3: Align fresh mag
        ((-0.010, 0.040, 0.01), -0.10, 0.16, 0.24, (0.0, 0.0, 0.0), 0.0, 4),          # 4: Slam mag home!
        ((0.005, 0.018, -0.015), -0.05, 0.11, -0.18, (0.0, 0.0, 0.0), -0.058, 5),     # 5: Rack slide / bolt / pump!
    ]

    def bake_weapon_pack(
        builder_fn,
        muzzle_pos: Tuple[float, float, float],
        flash_scale: float,
        anchor: Tuple[float, float, float],
        yaw: float,
        pitch: float,
        roll: float,
    ) -> ViewmodelPack:
        sc_idle = AnalyticScene()
        builder_fn(sc_idle, (0.0, 0.0, 0.0), 0.0, 0)
        idle_rgba = _raytrace_perspective_viewmodel(sc_idle, anchor, yaw, pitch, roll)

        sc_fire = AnalyticScene()
        builder_fn(sc_fire, (0.0, 0.0, 0.0), 0.0, 0)
        _add_muzzle_flash_analytic(sc_fire, muzzle_pos[0], muzzle_pos[1], muzzle_pos[2], flash_scale)
        fire_anc = (anchor[0] + 0.008, anchor[1] + 0.012, anchor[2] - 0.032)
        fire_rgba = _raytrace_perspective_viewmodel(sc_fire, fire_anc, yaw, pitch + 0.05, roll)

        rel_frames: List[np.ndarray] = []
        for (dax, day, daz), dyaw, dpit, drol, mag_off, bolt_z, stg in RELOAD_SPECS:
            sc_r = AnalyticScene()
            builder_fn(sc_r, mag_off, bolt_z, stg)
            r_anc = (anchor[0] + dax, anchor[1] + day, anchor[2] + daz)
            rel_frames.append(
                _raytrace_perspective_viewmodel(
                    sc_r, r_anc, yaw + dyaw, pitch + dpit, roll + drol, out_w=140, out_h=88
                )
            )
        return idle_rgba, fire_rgba, rel_frames

    models: List[ViewmodelPack] = []

    # --- [1] USP-S TACTICAL SUPPRESSED PISTOL ---
    def build_usp(sc: AnalyticScene, mag_off: Tuple[float, float, float], bolt_z: float, stage: int) -> None:
        mx, my, mz = mag_off
        l_tgt: Optional[Tuple[float, float, float]] = None
        if stage in (1, 2, 3, 4):
            l_tgt = (-0.02 + mx, -0.15 + my, -0.01 + mz)
        elif stage == 5:
            l_tgt = (-0.018, 0.028, 0.06 + bolt_z)
        _add_fp_hands_analytic(sc, 0.06, two_handed=False, left_target=l_tgt)

        # Pistol Grip, Frame & Detachable Steel Magazine!
        sc.add_box(0.0, -0.088, 0.012, 0.019, 0.070, 0.030, POLY, 0.45, pitch=-0.26)
        sc.add_box(mx, -0.105 + my, 0.006 + mz, 0.015, 0.068, 0.022, DARK_STEEL, 0.90, pitch=-0.26)
        if stage in (2, 3):
            sc.add_cyl((mx, -0.036 + my, 0.022 + mz), (mx, -0.036 + my, 0.044 + mz), 0.007, BRASS, 1.3)
        sc.add_box(0.0, -0.018, 0.095, 0.019, 0.016, 0.105, POLY, 0.50)
        sc.add_box(0.0, -0.048, 0.072, 0.007, 0.015, 0.025, POLY, 0.45)
        # Brushed Stainless Slide (slides backward on stage 5 rack, revealing brass barrel hood!)
        if bolt_z < -0.01:
            sc.add_cyl((0.0, 0.015, 0.04), (0.0, 0.015, 0.21), 0.011, BRASS, 1.1)
        sc.add_box(0.0, 0.018, 0.092 + bolt_z, 0.021, 0.023, 0.112, STEEL, 1.15)
        sc.add_box(0.008, 0.024, 0.088 + bolt_z, 0.015, 0.014, 0.032, POLY, 0.35, chamfer=False)
        for sz in (0.00, 0.016, 0.032):
            sc.add_box(-0.021, 0.018, sz + bolt_z, 0.002, 0.016, 0.004, DARK_STEEL, 0.4, chamfer=False)
        sc.add_box(-0.011, 0.045, -0.010 + bolt_z, 0.004, 0.007, 0.008, TRITIUM, 2.2, chamfer=False)
        sc.add_box(0.011, 0.045, -0.010 + bolt_z, 0.004, 0.007, 0.008, TRITIUM, 2.2, chamfer=False)
        sc.add_box(0.0, 0.045, 0.192 + bolt_z, 0.004, 0.007, 0.008, TRITIUM, 2.2, chamfer=False)
        sc.add_cyl((0.0, 0.015, 0.20), (0.0, 0.015, 0.47), 0.020, DARK_STEEL, 0.85, hollow_p2=True)

    models.append(bake_weapon_pack(build_usp, (0.0, 0.015, 0.48), 0.85, (0.145, -0.115, 0.29), -0.22, 0.08, -0.05))

    # --- [2] BANANA-47 ASSAULT RIFLE (AK-47 + Open Reflex Red-Dot + Detachable Curved Banana Mag!) ---
    def build_ak(sc: AnalyticScene, mag_off: Tuple[float, float, float], bolt_z: float, stage: int) -> None:
        mx, my, mz = mag_off
        l_tgt: Optional[Tuple[float, float, float]] = None
        if stage in (1, 2, 3, 4):
            l_tgt = (-0.025 + mx, -0.14 + my, 0.23 + mz)
        elif stage == 5:
            l_tgt = (0.028, 0.026, 0.13 + bolt_z)
        _add_fp_hands_analytic(sc, 0.35, fore_y=-0.012, two_handed=True, left_target=l_tgt)

        sc.add_box(0.0, -0.028, -0.17, 0.022, 0.046, 0.13, WOOD, 0.55, pitch=0.14)
        sc.add_box(0.0, -0.100, 0.01, 0.019, 0.068, 0.028, WOOD, 0.55, pitch=-0.28)
        sc.add_box(0.0, 0.002, 0.12, 0.027, 0.040, 0.142, DARK_STEEL, 0.95)
        sc.add_cyl((0.0, 0.040, -0.02), (0.0, 0.038, 0.26), 0.026, STEEL, 1.05)
        # Silver AK Bolt Carrier & Charging Handle (racks backward in stage 5!)
        sc.add_box(0.022, 0.024, 0.13 + bolt_z, 0.009, 0.011, 0.048, (205, 214, 226), 1.25)
        sc.add_cyl((0.024, 0.024, 0.15 + bolt_z), (0.052, 0.026, 0.15 + bolt_z), 0.007, STEEL, 1.2)
        # Open-Frame Reflex Sight + Red Dot
        sc.add_box(0.0, 0.066, 0.10, 0.021, 0.008, 0.042, POLY, 0.70)
        sc.add_box(-0.019, 0.090, 0.11, 0.003, 0.018, 0.008, POLY, 0.75, chamfer=False)
        sc.add_box(0.019, 0.090, 0.11, 0.003, 0.018, 0.008, POLY, 0.75, chamfer=False)
        sc.add_box(0.0, 0.109, 0.11, 0.021, 0.003, 0.008, POLY, 0.75, chamfer=False)
        sc.add_box(0.0, 0.090, 0.11, 0.005, 0.005, 0.005, RED_DOT, 2.3, chamfer=False)
        # Curved Ripe Yellow Banana Magazine (detaches cleanly during reload stages 2 & 3!)
        sc.add_curved_tube(
            [
                (mx, -0.03 + my, 0.18 + mz),
                (mx, -0.12 + my, 0.21 + mz),
                (mx, -0.21 + my, 0.29 + mz),
                (mx, -0.27 + my, 0.40 + mz),
            ],
            [0.027, 0.030, 0.028, 0.019],
            BANA,
            0.75,
        )
        sc.add_cyl((mx, -0.27 + my, 0.40 + mz), (mx, -0.29 + my, 0.44 + mz), 0.012, BANA_TIP, 0.35)
        if stage in (2, 3):
            # Brass cartridge visible at top feed lips of the Banana Mag!
            sc.add_cyl((mx, -0.012 + my, 0.165 + mz), (mx, -0.012 + my, 0.205 + mz), 0.008, BRASS, 1.35)
        sc.add_box(0.0, -0.004, 0.36, 0.026, 0.028, 0.110, WOOD, 0.60)
        sc.add_box(0.0, 0.030, 0.35, 0.023, 0.015, 0.096, BANA, 0.80)
        sc.add_cyl((0.0, 0.004, 0.47), (0.0, 0.004, 0.84), 0.015, STEEL, 1.10, hollow_p2=True)
        sc.add_cyl((0.0, 0.032, 0.45), (0.0, 0.026, 0.63), 0.012, DARK_STEEL, 0.90)
        sc.add_box(0.0, 0.038, 0.78, 0.006, 0.032, 0.016, DARK_STEEL, 0.90)

    models.append(bake_weapon_pack(build_ak, (0.0, 0.004, 0.85), 1.05, (0.165, -0.135, 0.31), -0.20, 0.07, -0.04))

    # --- [3] XM1014 TACTICAL AUTO-SHOTGUN (Bottom-Port 12G Shell Thumb-Loading + Forend Pump Rack!) ---
    def build_sg(sc: AnalyticScene, mag_off: Tuple[float, float, float], bolt_z: float, stage: int) -> None:
        l_tgt: Optional[Tuple[float, float, float]] = None
        pump_z = bolt_z * 1.15 if stage == 5 else 0.0
        if stage == 1:
            l_tgt = (-0.045, 0.00, 0.13)   # Grabbing red 12G shell off side-saddle!
        elif stage == 2:
            l_tgt = (-0.025, -0.085, 0.15)  # Bringing shell under bottom loading gate
            sc.add_cyl((-0.012, -0.062, 0.12), (-0.002, -0.050, 0.175), 0.010, SHELL_RED, 0.8)
            sc.add_cyl((-0.015, -0.066, 0.108), (-0.012, -0.062, 0.12), 0.0105, BRASS, 1.3)
        elif stage in (3, 4):
            ins = 0.018 if stage == 3 else 0.036
            l_tgt = (-0.012, -0.055 + ins * 0.5, 0.16 + ins)  # Thumb-pushing shell into tube!
            sc.add_cyl((0.0, -0.036 + ins * 0.4, 0.14 + ins), (0.0, -0.028 + ins * 0.4, 0.19 + ins), 0.0095, SHELL_RED, 0.8)
        elif stage == 5:
            l_tgt = (-0.018, -0.042, 0.38 + pump_z)
        _add_fp_hands_analytic(sc, 0.36, fore_y=-0.018, two_handed=True, left_target=l_tgt)

        sc.add_box(0.0, -0.026, -0.17, 0.024, 0.050, 0.13, POLY, 0.50, pitch=0.12)
        sc.add_box(0.0, -0.100, 0.01, 0.020, 0.068, 0.028, POLY, 0.50, pitch=-0.24)
        sc.add_box(0.0, 0.008, 0.12, 0.029, 0.042, 0.142, STEEL, 1.05)
        sc.add_box(0.0, 0.055, 0.11, 0.015, 0.007, 0.112, POLY, 0.75)
        sc.add_box(0.0, 0.068, 0.015, 0.014, 0.010, 0.007, TRITIUM, 2.1, chamfer=False)
        for z_s in (0.065, 0.100, 0.135, 0.170):
            sc.add_cyl((-0.032, 0.020, z_s), (-0.032, -0.022, z_s), 0.0085, SHELL_RED, 0.75)
            sc.add_cyl((-0.032, 0.029, z_s), (-0.032, 0.020, z_s), 0.0090, BRASS, 1.25)
        sc.add_box(0.0, -0.016, 0.38 + pump_z, 0.030, 0.026, 0.120, POLY, 0.55)
        sc.add_cyl((0.0, 0.024, 0.26), (0.0, 0.024, 0.82), 0.019, STEEL, 1.15, hollow_p2=True)
        sc.add_cyl((0.0, -0.015, 0.26), (0.0, -0.015, 0.76), 0.016, DARK_STEEL, 0.90)
        sc.add_box(0.0, 0.048, 0.79, 0.005, 0.009, 0.010, TRITIUM, 2.2, chamfer=False)

    models.append(bake_weapon_pack(build_sg, (0.0, 0.024, 0.83), 1.25, (0.165, -0.135, 0.29), -0.21, 0.07, -0.03))

    # --- [4] AWP MAGNUM SNIPER RIFLE (Detachable Steel Box Mag + Bolt-Action Lift & Pull!) ---
    def build_awp(sc: AnalyticScene, mag_off: Tuple[float, float, float], bolt_z: float, stage: int) -> None:
        mx, my, mz = mag_off
        l_tgt: Optional[Tuple[float, float, float]] = None
        if stage in (1, 2, 3, 4):
            l_tgt = (-0.02 + mx, -0.11 + my, 0.16 + mz)
        elif stage == 5:
            l_tgt = (0.045, 0.055, 0.06 + bolt_z)
        _add_fp_hands_analytic(sc, 0.38, fore_y=-0.015, two_handed=True, left_target=l_tgt)

        sc.add_box(0.0, -0.022, -0.17, 0.025, 0.054, 0.14, AWP_GREEN, 0.58)
        sc.add_box(0.0, -0.100, 0.01, 0.020, 0.068, 0.028, AWP_GREEN, 0.58, pitch=-0.20)
        sc.add_box(0.0, -0.006, 0.23, 0.028, 0.036, 0.26, AWP_GREEN, 0.62)
        # Detachable Magnum Box Mag + Brass .338 Lapua Cartridge!
        sc.add_box(mx, -0.078 + my, 0.16 + mz, 0.021, 0.045, 0.055, DARK_STEEL, 0.90)
        if stage in (2, 3):
            sc.add_cyl((mx, -0.030 + my, 0.125 + mz), (mx, -0.030 + my, 0.195 + mz), 0.0085, BRASS, 1.35)
        sc.add_box(0.0, 0.036, 0.13, 0.024, 0.023, 0.140, STEEL, 1.05)
        # Bolt Handle lifts up & pulls back on stage 5!
        knob_y = 0.058 if stage == 5 else 0.022
        sc.add_cyl((0.022, 0.036, 0.07 + bolt_z), (0.058, knob_y, 0.06 + bolt_z), 0.010, DARK_STEEL, 1.1)
        sc.add_box(0.0, 0.070, 0.08, 0.015, 0.016, 0.016, POLY, 0.80)
        sc.add_box(0.0, 0.070, 0.23, 0.015, 0.016, 0.016, POLY, 0.80)
        sc.add_cyl((0.0, 0.104, -0.02), (0.0, 0.104, 0.05), 0.033, POLY, 0.95)
        sc.add_cyl((0.0, 0.104, 0.05), (0.0, 0.104, 0.27), 0.022, DARK_STEEL, 1.0)
        sc.add_cyl((0.0, 0.104, 0.27), (0.0, 0.104, 0.41), 0.038, POLY, 0.95, hollow_p2=True)
        sc.add_cyl((0.0, 0.104, -0.024), (0.0, 0.104, -0.019), 0.026, SCOPE_GLASS, 2.1)
        sc.add_cyl((-0.026, -0.044, 0.48), (-0.026, -0.050, 0.28), 0.009, DARK_STEEL, 0.9)
        sc.add_cyl((0.026, -0.044, 0.48), (0.026, -0.050, 0.28), 0.009, DARK_STEEL, 0.9)
        sc.add_cyl((0.0, 0.025, 0.48), (0.0, 0.025, 0.98), 0.017, STEEL, 1.15, hollow_p2=True)
        sc.add_box(0.0, 0.025, 1.01, 0.023, 0.019, 0.035, DARK_STEEL, 1.0)

    models.append(bake_weapon_pack(build_awp, (0.0, 0.025, 1.04), 1.30, (0.165, -0.145, 0.31), -0.20, 0.07, -0.02))

    # --- [5] TACTICAL COMBAT KNIFE (Brushed Bowie/Karambit Blade + Slash, Heavy Stab & CS2 Flip Inspect!) ---
    BLADE_STEEL = (186, 198, 218)
    SLASH_GLOW = (190, 245, 255)

    def build_knife_mesh(sc: AnalyticScene, slash_trail: bool = False) -> None:
        _add_fp_hands_analytic(sc, 0.04, two_handed=False, left_target=None)
        # Golden Karambit/M9 Pommel Ring + Ribbed Tactical Handle + Wide M9 Crossguard
        sc.add_cyl((0.0, -0.142, -0.020), (0.0, -0.142, -0.004), 0.020, BANA, 1.15, hollow_p2=True)
        sc.add_box(0.0, -0.075, 0.012, 0.015, 0.056, 0.022, POLY, 0.55, pitch=-0.20)
        sc.add_box(0.0, -0.014, 0.026, 0.024, 0.009, 0.038, DARK_STEEL, 1.0, pitch=-0.20)
        # Tapered M9 Bayonet / Bowie Steel Blade (aligned cleanly along pitch=-0.20 to a razor point!)
        sc.add_box(0.0, 0.068, 0.044, 0.0050, 0.074, 0.023, BLADE_STEEL, 1.45, pitch=-0.20)
        sc.add_box(0.0, 0.152, 0.064, 0.0044, 0.024, 0.017, BLADE_STEEL, 1.48, pitch=-0.20)
        sc.add_box(0.0, 0.184, 0.073, 0.0036, 0.016, 0.011, BLADE_STEEL, 1.50, pitch=-0.20)
        sc.add_box(0.0, 0.204, 0.079, 0.0028, 0.010, 0.005, BLADE_STEEL, 1.55, pitch=-0.20)
        # Dark Fuller Blood-Groove + Golden Tiger-Spine Serrations
        sc.add_box(-0.0055, 0.066, 0.040, 0.0018, 0.056, 0.005, DARK_STEEL, 0.50, pitch=-0.20, chamfer=False)
        sc.add_box(0.0, 0.065, 0.023, 0.0058, 0.070, 0.004, BANA, 1.20, pitch=-0.20, chamfer=False)
        for st_i in range(4):
            sy_t = 0.025 + st_i * 0.026
            sz_t = 0.014 + st_i * 0.005
            sc.add_box(0.0, sy_t, sz_t, 0.0055, 0.006, 0.005, DARK_STEEL, 0.9, pitch=-0.20, chamfer=False)
        if slash_trail:
            # Sleek cyan-silver slash motion arc trailing behind the cutting edge
            sc.add_curved_tube(
                [(0.12, 0.19, 0.10), (0.05, 0.17, 0.09), (-0.01, 0.12, 0.07)],
                [0.003, 0.008, 0.012],
                SLASH_GLOW,
                2.2,
            )

    sc_k_idle = AnalyticScene()
    build_knife_mesh(sc_k_idle, slash_trail=False)
    k_idle = _raytrace_perspective_viewmodel(sc_k_idle, (0.145, -0.088, 0.31), -0.34, 0.26, -0.18)

    sc_k_slash = AnalyticScene()
    build_knife_mesh(sc_k_slash, slash_trail=True)
    k_slash = _raytrace_perspective_viewmodel(sc_k_slash, (0.055, -0.065, 0.27), -0.78, 0.16, -0.95)

    # Reload frames for Knife: [0] = Heavy Forward Stab Thrust!, [1..4] = CS2 Tactical Knife Spin/Inspect!
    sc_k_stab = AnalyticScene()
    build_knife_mesh(sc_k_stab, slash_trail=True)
    k_stab = _raytrace_perspective_viewmodel(sc_k_stab, (0.065, -0.085, 0.22), -0.16, -0.52, -0.25, out_w=140, out_h=88)

    k_inspect = [k_stab]
    for k_rol, k_pit, k_yaw in ((0.55, 0.50, -0.55), (1.45, 0.42, -0.45), (2.40, 0.38, -0.35), (0.15, 0.40, -0.30)):
        sc_ki = AnalyticScene()
        build_knife_mesh(sc_ki, slash_trail=False)
        k_inspect.append(
            _raytrace_perspective_viewmodel(sc_ki, (0.11, -0.11, 0.28), k_yaw, k_pit, k_rol, out_w=140, out_h=88)
        )
    models.append((k_idle, k_slash, k_inspect))

    # --- [6] RPG-7 "BANANA-ZOOKA" ROCKET LAUNCHER (With Conical PG-7V Warhead & Muzzle-Loading Reload!) ---
    RPG_OLIVE = (72, 106, 52)

    def build_rpg(sc: AnalyticScene, mag_off: Tuple[float, float, float], bolt_z: float, stage: int) -> None:
        # stage 0 = loaded idle; stage -1 = just fired (no warhead!); stages 1..5 = muzzle-loading fresh warhead!
        has_warhead = stage != -1 and stage != 1
        wx, wy, wz = 0.0, 0.0, 0.0
        l_tgt: Optional[Tuple[float, float, float]] = None
        if stage == 1:
            l_tgt = (-0.08, -0.12, 0.34)  # Reaching down for spare RPG rocket
        elif stage == 2:
            wx, wy, wz = -0.065, 0.025, 0.24  # Bringing fresh PG-7V warhead in front of muzzle!
            l_tgt = (-0.075, -0.01, 0.66)
        elif stage == 3:
            wx, wy, wz = -0.012, 0.005, 0.14  # Aligning warhead spigot with barrel mouth
            l_tgt = (-0.045, -0.015, 0.60)
        elif stage == 4:
            wx, wy, wz = 0.0, 0.0, 0.05       # Sliding warhead down into launcher tube!
            l_tgt = (-0.040, -0.020, 0.52)
        elif stage == 5:
            wx, wy, wz = 0.0, 0.0, 0.0        # Warhead seated, locking trigger/primer
            l_tgt = (-0.032, -0.035, 0.30)

        _add_fp_hands_analytic(sc, 0.26, fore_y=-0.045, two_handed=True, left_target=l_tgt)

        # Heavy Shoulder-Fired RPG-7 Steel Tube + Redwood Thermal Shroud + Flared Rear Venturi Cone
        sc.add_cyl((0.0, 0.015, -0.24), (0.0, 0.015, -0.08), 0.040, DARK_STEEL, 0.85)
        sc.add_cyl((0.0, 0.015, -0.08), (0.0, 0.015, 0.24), 0.034, WOOD, 0.55)
        sc.add_cyl((0.0, 0.015, 0.24), (0.0, 0.015, 0.50), 0.030, RPG_OLIVE, 0.75, hollow_p2=(not has_warhead))
        sc.add_cyl((0.0, 0.015, 0.48), (0.0, 0.015, 0.51), 0.035, DARK_STEEL, 0.95, hollow_p2=(not has_warhead))
        # Dual RPG Pistol Grip + Foregrip + Flip-Up Ladder Iron Sights
        sc.add_box(0.0, -0.092, 0.02, 0.019, 0.068, 0.026, WOOD, 0.55, pitch=-0.22)
        sc.add_box(0.0, -0.082, 0.25, 0.018, 0.058, 0.024, POLY, 0.50, pitch=-0.12)
        sc.add_box(0.0, 0.064, 0.10, 0.010, 0.018, 0.006, DARK_STEEL, 0.80, chamfer=False)
        sc.add_box(0.0, 0.068, 0.45, 0.014, 0.024, 0.006, DARK_STEEL, 0.85, chamfer=False)
        sc.add_box(0.0, 0.082, 0.45, 0.004, 0.007, 0.007, TRITIUM, 2.2, chamfer=False)

        # Bulbous Conical PG-7V Explosive Warhead (Olive + Ripe Banana-Gold Band + Silver Piezo Fuse Tip!)
        if has_warhead:
            sc.add_cyl((wx, 0.015 + wy, 0.48 + wz), (wx, 0.015 + wy, 0.58 + wz), 0.024, RPG_OLIVE, 0.75)
            sc.add_cyl((wx, 0.015 + wy, 0.57 + wz), (wx, 0.015 + wy, 0.67 + wz), 0.052, RPG_OLIVE, 0.80)
            sc.add_cyl((wx, 0.015 + wy, 0.64 + wz), (wx, 0.015 + wy, 0.70 + wz), 0.054, BANA, 0.90)
            sc.add_cyl((wx, 0.015 + wy, 0.70 + wz), (wx, 0.015 + wy, 0.77 + wz), 0.036, RPG_OLIVE, 0.80)
            sc.add_cyl((wx, 0.015 + wy, 0.77 + wz), (wx, 0.015 + wy, 0.84 + wz), 0.014, STEEL, 1.30)

    rpg_anc = (0.175, -0.135, 0.30)
    sc_rpg_idle = AnalyticScene()
    build_rpg(sc_rpg_idle, (0.0, 0.0, 0.0), 0.0, 0)
    rpg_idle = _raytrace_perspective_viewmodel(sc_rpg_idle, rpg_anc, -0.20, 0.07, -0.02)

    sc_rpg_fire = AnalyticScene()
    build_rpg(sc_rpg_fire, (0.0, 0.0, 0.0), 0.0, -1)  # Warhead launched out of tube!
    _add_muzzle_flash_analytic(sc_rpg_fire, 0.0, 0.015, 0.53, 1.55)
    rpg_fire = _raytrace_perspective_viewmodel(
        sc_rpg_fire, (rpg_anc[0] + 0.012, rpg_anc[1] + 0.020, rpg_anc[2] - 0.045), -0.20, 0.14, -0.02
    )

    rpg_reloads: List[np.ndarray] = []
    RPG_REL_POSES = [
        ((-0.015, -0.015, 0.01), -0.10, -0.08, 0.18, 1),
        ((-0.015, -0.010, 0.02), -0.14, -0.05, 0.22, 2),
        ((-0.010, -0.005, 0.02), -0.12, -0.03, 0.18, 3),
        ((-0.005, 0.010, 0.01), -0.08, 0.03, 0.10, 4),
        ((0.000, 0.018, 0.00), -0.03, 0.06, -0.05, 5),
    ]
    for (dax, day, daz), dyw, dpt, drl, stg in RPG_REL_POSES:
        sc_rr = AnalyticScene()
        build_rpg(sc_rr, (0.0, 0.0, 0.0), 0.0, stg)
        rpg_reloads.append(
            _raytrace_perspective_viewmodel(
                sc_rr,
                (rpg_anc[0] + dax, rpg_anc[1] + day, rpg_anc[2] + daz),
                -0.20 + dyw,
                0.07 + dpt,
                -0.02 + drl,
                out_w=140,
                out_h=88,
            )
        )
    models.append((rpg_idle, rpg_fire, rpg_reloads))

    return models


def build_wall_textures() -> np.ndarray:
    """
    Build 5 procedural 64x64 RGB wall textures (shape [6, 64, 64, 3]):
      1: Dust2 Sandstone Brick
      2: Jungle Mossy Bunker Concrete
      3: Hazard Blast Pillar / Door
      4: Glowing Cyber / Tactical Server Panel
      5: Asiimov White/Orange Composite Wall
    """
    tex = np.zeros((6, 64, 64, 3), dtype=np.float32)
    u = np.arange(64)[:, None]  # row (v)
    v = np.arange(64)[None, :]  # col (u)
    rng = np.random.default_rng(42)
    noise = rng.uniform(-10.0, 10.0, (64, 64, 1)).astype(np.float32)

    # 1: Dust2 Sandstone Masonry Bricks
    brick_row = u // 16
    offset_v = (v + (brick_row % 2) * 16) % 32
    mortar = (u % 16 < 2) | (offset_v < 2)
    base1 = np.where(mortar[:, :, None], np.array([92, 78, 58]), np.array([176, 146, 102])) + noise * 0.9
    tex[1] = np.clip(base1, 20, 255)

    # 2: Jungle Mossy Tactical Concrete Panels
    panel_seam = (u < 2) | (u > 61) | (v < 2) | (v > 61) | (u == 32)
    moss = (np.sin(v * 0.19) * 8 + 46) < u
    c2 = np.full((64, 64, 3), [96, 104, 98], dtype=np.float32) + noise
    c2 = np.where(moss[:, :, None], np.array([58, 92, 46], dtype=np.float32) + noise * 0.8, c2)
    c2 = np.where(panel_seam[:, :, None], np.array([46, 50, 48], dtype=np.float32), c2)
    tex[2] = np.clip(c2, 15, 255)

    # 3: Hazard Stripe Reinforced Blast Door / Pillar
    in_band = (u > 22) & (u < 42)
    stripe = ((u + v) // 6) % 2 == 0
    c3 = np.full((64, 64, 3), [74, 80, 92], dtype=np.float32) + noise * 0.6
    haz = np.where(stripe[:, :, None], np.array([238, 185, 28]), np.array([32, 34, 38]))
    c3 = np.where(in_band[:, :, None], haz, c3)
    rivet = ((u % 16 == 4) & (v % 16 == 4))
    c3 = np.where(rivet[:, :, None], np.array([180, 190, 205]), c3)
    tex[3] = np.clip(c3, 15, 255)

    # 4: Glowing Tactical Radar / Cyber Tech Wall
    grid_line = (u % 16 == 0) | (v % 16 == 0)
    led = (u > 26) & (u < 38) & ((v % 16) > 4) & ((v % 16) < 12)
    c4 = np.full((64, 64, 3), [38, 48, 68], dtype=np.float32) + noise * 0.5
    c4 = np.where(grid_line[:, :, None], np.array([65, 135, 185]), c4)
    c4 = np.where(led[:, :, None], np.array([80, 235, 255]), c4)
    tex[4] = np.clip(c4, 15, 255)

    # 5: Asiimov White / Orange Sci-Fi Bunker Wall
    trim = (u > 24) & (u < 34)
    dark_band = (u < 6) | (u > 57) | (v < 3) | (v > 60)
    c5 = np.full((64, 64, 3), [208, 214, 224], dtype=np.float32) + noise * 0.5
    c5 = np.where(trim[:, :, None], np.array([245, 102, 20]), c5)
    c5 = np.where(dark_band[:, :, None], np.array([42, 46, 56]), c5)
    tex[5] = np.clip(c5, 15, 255)

    return tex.astype(np.uint8)


# ---------------------------------------------------------------------------
# Arena Maps, Weapons, Enemies, Pickups & Particles
# ---------------------------------------------------------------------------
ARENA_MAPS: List[Tuple[str, Tuple[int, int, int], Tuple[int, int, int], List[str]]] = [
    (
        "Dust2 Sandstone Courtyard",
        (78, 68, 52),   # Floor tint
        (46, 58, 82),   # Sky/Ceiling tint
        [
            "1111111111111111",
            "1000000110000001",
            "1000000000000001",
            "1000330000330001",
            "1000300000030001",
            "1000000000000001",
            "1000000440000001",
            "1100000440000011",
            "1100000000000011",
            "1000000000000001",
            "1000300000030001",
            "1000330000330001",
            "1000000000000001",
            "1000000110000001",
            "1000000110000001",
            "1111111111111111",
        ],
    ),
    (
        "Monkey Guerilla Jungle Outpost",
        (52, 66, 42),
        (32, 46, 36),
        [
            "2222222222222222",
            "2000020000200002",
            "2000000000000002",
            "2003000220003002",
            "2000000220000002",
            "2200000000000022",
            "2000220000220002",
            "2000240000420002",
            "2000000000000002",
            "2000000330000002",
            "2200000330000022",
            "2000200000020002",
            "2000200000020002",
            "2000000000000002",
            "2000020000200002",
            "2222222222222222",
        ],
    ),
    (
        "Asiimov Cyber Reactor Core",
        (48, 54, 68),
        (26, 32, 48),
        [
            "5555555555555555",
            "5000000440000005",
            "5000000000000005",
            "5005400000045005",
            "5004000000004005",
            "5000000330000005",
            "5000000330000005",
            "5400000000000045",
            "5400000000000045",
            "5000000330000005",
            "5000000000000005",
            "5004000000004005",
            "5005400000045005",
            "5000000000000005",
            "5000000440000005",
            "5555555555555555",
        ],
    ),
]


@dataclass
class WeaponDef:
    name: str
    short: str
    mag_size: int
    fire_cooldown: float
    damage: int
    pellets: int
    spread: float
    auto: bool
    reload_time: float
    infinite_reserve: bool = False


WEAPONS_DEF = [
    WeaponDef("USP-S Tactical", "USP-S", 12, 0.19, 34, 1, 0.008, False, 1.05, infinite_reserve=True),
    WeaponDef("Banana-47 Rifle", "BANANA-47", 30, 0.105, 28, 1, 0.022, True, 1.35),
    WeaponDef("XM1014 Shotgun", "XM1014", 7, 0.42, 18, 7, 0.085, False, 1.45),
    WeaponDef("AWP Sniper", "AWP", 5, 0.78, 115, 1, 0.002, False, 1.65),
    WeaponDef("Combat Knife", "KNIFE", 1, 0.40, 58, 1, 0.0, False, 1.60, infinite_reserve=True),
    WeaponDef("RPG-7 Banana-Zooka", "RPG-7", 1, 0.55, 0, 1, 0.0, False, 2.10),
]


@dataclass
class Enemy:
    kind: str  # "monkey", "trooper", "boss"
    x: float
    y: float
    hp: int
    max_hp: int
    speed: float
    radius: float
    height: float
    fire_cd: float
    strafe_dir: float = 1.0
    strafe_timer: float = 1.2
    hit_flash: float = 0.0
    muzzle_timer: float = 0.0
    anim_t: float = 0.0


@dataclass
class Projectile:
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    damage: int
    sprite_key: str
    ttl: float = 4.5
    owner: str = "enemy"          # "enemy" or "player"
    explosive_radius: float = 0.0
    blast_dmg: int = 0
    bounce: bool = False          # True = bouncing HE grenade
    fuse: float = 0.0


@dataclass
class Pickup:
    kind: str  # "medkit" or "ammo"
    x: float
    y: float
    bob_phase: float = 0.0


@dataclass
class Particle:
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    color: Tuple[int, int, int]
    ttl: float


@dataclass
class Explosion:
    x: float
    y: float
    z: float
    radius: float
    t: float = 0.0
    ttl: float = 0.55


@dataclass
class Barrel:
    x: float
    y: float
    hp: int = 30
    fuse: float = -1.0
    alive: bool = True


# ---------------------------------------------------------------------------
# Vectorized NumPy 3D Raycasting + Depth-Buffered Sprite & HUD Compositor
# ---------------------------------------------------------------------------
def has_line_of_sight(grid: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> bool:
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 0.15:
        return True
    steps = max(2, int(dist * 5.0))
    h, w = grid.shape
    for i in range(1, steps):
        t = i / steps
        gx = int(x0 + dx * t)
        gy = int(y0 + dy * t)
        if gx < 0 or gx >= w or gy < 0 or gy >= h or grid[gy, gx] > 0:
            return False
    return True


def render_3d_viewport(
    grid: np.ndarray,
    wall_tex: np.ndarray,
    floor_tint: Tuple[int, int, int],
    ceil_tint: Tuple[int, int, int],
    px: float,
    py: float,
    pz: float,
    yaw: float,
    pitch: float,
    fov_scale: float,
    muzzle_light: float,
    sub_w: int,
    sub_h: int,
    x_aspect: float,
    enemies: List[Enemy],
    pickups: List[Pickup],
    projectiles: List[Projectile],
    particles: List[Particle],
    sprites_db: Dict[str, List[np.ndarray]],
    viewmodel_rgba: Optional[np.ndarray],
    vm_offset: Tuple[int, int],
    scoped: bool,
    hitmarker_timer: float,
    hitmarker_crit: bool,
    hurt_flash: float,
    bonus_flash: float,
    show_minimap: bool,
    barrels: Optional[list] = None,
    explosions: Optional[list] = None,
) -> np.ndarray:
    """Vectorized 3D raycast of walls/floor/ceiling + depth-sorted 3D sprites + particles + viewmodel + radar."""
    map_h, map_w = grid.shape
    dir_x = math.cos(yaw)
    dir_y = math.sin(yaw)
    plane_x = -dir_y * fov_scale
    plane_y = dir_x * fov_scale

    cam_x = (2.0 * (np.arange(sub_w, dtype=np.float32) + 0.5) / sub_w) - 1.0
    ray_dx = dir_x + plane_x * cam_x
    ray_dy = dir_y + plane_y * cam_x

    safe_dx = np.where(np.abs(ray_dx) < 1e-7, 1e-7, ray_dx)
    safe_dy = np.where(np.abs(ray_dy) < 1e-7, 1e-7, ray_dy)
    delta_x = np.abs(1.0 / safe_dx)
    delta_y = np.abs(1.0 / safe_dy)

    map_x = np.full(sub_w, int(px), dtype=np.int32)
    map_y = np.full(sub_w, int(py), dtype=np.int32)

    step_x = np.where(ray_dx < 0.0, -1, 1).astype(np.int32)
    step_y = np.where(ray_dy < 0.0, -1, 1).astype(np.int32)

    side_x = np.where(ray_dx < 0.0, (px - map_x) * delta_x, (map_x + 1.0 - px) * delta_x)
    side_y = np.where(ray_dy < 0.0, (py - map_y) * delta_y, (map_y + 1.0 - py) * delta_y)

    side = np.zeros(sub_w, dtype=np.int32)
    wall_id = np.ones(sub_w, dtype=np.int32)
    active = np.ones(sub_w, dtype=bool)

    for _ in range(34):
        if not np.any(active):
            break
        cx_mask = active & (side_x < side_y)
        cy_mask = active & (~cx_mask)

        side_x[cx_mask] += delta_x[cx_mask]
        map_x[cx_mask] += step_x[cx_mask]
        side[cx_mask] = 0

        side_y[cy_mask] += delta_y[cy_mask]
        map_y[cy_mask] += step_y[cy_mask]
        side[cy_mask] = 1

        np.clip(map_x, 0, map_w - 1, out=map_x)
        np.clip(map_y, 0, map_h - 1, out=map_y)

        cell = grid[map_y, map_x]
        hit = active & (cell > 0)
        wall_id[hit] = cell[hit]
        active[hit] = False

    perp_dist = np.where(side == 0, side_x - delta_x, side_y - delta_y)
    perp_dist = np.maximum(perp_dist, 0.10)

    wall_hit_pos = np.where(side == 0, py + perp_dist * ray_dy, px + perp_dist * ray_dx)
    wall_u = wall_hit_pos - np.floor(wall_hit_pos)
    flip_u = ((side == 0) & (ray_dx > 0)) | ((side == 1) & (ray_dy < 0))
    wall_u = np.where(flip_u, 1.0 - wall_u, wall_u)
    tex_u = np.clip((wall_u * 64.0).astype(np.int32), 0, 63)

    # Vertical projection parameters (corrected for sub-pixel aspect ratio)
    eff_w = sub_w / x_aspect
    v_focal = (eff_w * 0.5) / fov_scale
    horizon = sub_h * 0.5 + math.tan(pitch) * v_focal

    line_h = v_focal / perp_dist
    wall_top = horizon - line_h * (1.0 - pz)
    wall_bot = horizon + line_h * pz

    rows = np.arange(sub_h, dtype=np.float32)[:, None]

    # --- Floor & Ceiling Vectorized World Projection ---
    denom_fl = np.maximum(rows - horizon, 0.5)
    fl_dist = (pz * v_focal) / denom_fl
    denom_cl = np.maximum(horizon - rows, 0.5)
    cl_dist = ((1.0 - pz) * v_focal) / denom_cl

    is_below = rows >= horizon
    plane_dist = np.where(is_below, fl_dist, cl_dist)

    wx = px + plane_dist * ray_dx[None, :]
    wy = py + plane_dist * ray_dy[None, :]

    checker = ((np.floor(wx * 2.0).astype(np.int32) + np.floor(wy * 2.0).astype(np.int32)) & 1).astype(np.float32)
    fx_frac = (wx * 2.0) - np.floor(wx * 2.0)
    fy_frac = (wy * 2.0) - np.floor(wy * 2.0)
    grout = ((fx_frac < 0.07) | (fy_frac < 0.07)).astype(np.float32)

    fl_shade = (0.82 + 0.18 * checker) * (1.0 - 0.25 * grout)
    cl_rib = (np.abs((wx - np.floor(wx)) - 0.5) < 0.08) | (np.abs((wy - np.floor(wy)) - 0.5) < 0.08)
    cl_shade = np.where(cl_rib, 0.65, 1.05).astype(np.float32)

    fog_plane = 1.0 / (1.0 + 0.075 * (plane_dist ** 1.35))
    flash_boost_plane = (muzzle_light * 1.15) / (1.0 + 0.45 * (plane_dist ** 2))

    fl_rgb = np.array(floor_tint, dtype=np.float32)[None, None, :] * (
        (fl_shade * fog_plane + flash_boost_plane)[:, :, None]
    )
    cl_rgb = np.array(ceil_tint, dtype=np.float32)[None, None, :] * (
        (cl_shade * fog_plane + flash_boost_plane * 0.5)[:, :, None]
    )
    frame = np.where(is_below[:, :, None], fl_rgb, cl_rgb)

    # --- Textured Walls ---
    is_wall = (rows >= wall_top[None, :]) & (rows < wall_bot[None, :])
    tex_v = np.clip(((rows - wall_top[None, :]) / np.maximum(line_h[None, :], 1e-4) * 64.0).astype(np.int32), 0, 63)

    sampled_wall = wall_tex[wall_id[None, :], tex_v, tex_u[None, :]].astype(np.float32)
    side_shade = np.where(side == 1, 0.74, 1.0)[None, :, None]
    fog_wall = (1.0 / (1.0 + 0.055 * (perp_dist ** 1.35)))[None, :, None]
    flash_wall = ((muzzle_light * 1.35) / (1.0 + 0.35 * (perp_dist ** 2)))[None, :, None]

    lit_wall = sampled_wall * (side_shade * fog_wall) + np.array([255.0, 200.0, 110.0])[None, None, :] * (
        flash_wall * 0.38
    )
    frame = np.where(is_wall[:, :, None], lit_wall, frame)
    frame = np.clip(frame, 0.0, 255.0).astype(np.uint8)

    # --- Depth-Sorted 3D Sprites (Enemies, Pickups, Projectiles) ---
    inv_det = 1.0 / (plane_x * dir_y - dir_x * plane_y)

    # Collect renderables: (dist_sq, tx, ty, z_bot, height, width_world, rgba_img, flash_white)
    renderables = []
    for en in enemies:
        if en.hp <= 0:
            continue
        dx, dy = en.x - px, en.y - py
        ty = inv_det * (-plane_y * dx + plane_x * dy)
        if ty <= 0.16:
            continue
        tx = inv_det * (dir_y * dx - dir_x * dy)
        frames_list = sprites_db[en.kind]
        f_idx = 2 if en.muzzle_timer > 0.0 else (int(en.anim_t * 5.0) % 2)
        w_world = en.height * 0.88
        renderables.append((dx * dx + dy * dy, tx, ty, 0.0, en.height, w_world, frames_list[f_idx], en.hit_flash > 0.0))

    for pk in pickups:
        dx, dy = pk.x - px, pk.y - py
        ty = inv_det * (-plane_y * dx + plane_x * dy)
        if ty <= 0.15:
            continue
        tx = inv_det * (dir_y * dx - dir_x * dy)
        z_bob = 0.06 + 0.04 * math.sin(pk.bob_phase)
        renderables.append((dx * dx + dy * dy, tx, ty, z_bob, 0.36, 0.36, sprites_db[pk.kind][0], False))

    for pr in projectiles:
        dx, dy = pr.x - px, pr.y - py
        ty = inv_det * (-plane_y * dx + plane_x * dy)
        if ty <= 0.12:
            continue
        tx = inv_det * (dir_y * dx - dir_x * dy)
        renderables.append((dx * dx + dy * dy, tx, ty, pr.z - 0.11, 0.22, 0.22, sprites_db[pr.sprite_key][0], False))

    for br in barrels or []:
        if not br.alive:
            continue
        dx, dy = br.x - px, br.y - py
        ty = inv_det * (-plane_y * dx + plane_x * dy)
        if ty <= 0.15:
            continue
        tx = inv_det * (dir_y * dx - dir_x * dy)
        renderables.append((dx * dx + dy * dy, tx, ty, 0.0, 0.62, 0.46, sprites_db["barrel"][0], br.fuse >= 0.0))

    for ex in explosions or []:
        dx, dy = ex.x - px, ex.y - py
        ty = inv_det * (-plane_y * dx + plane_x * dy)
        if ty <= 0.15:
            continue
        tx = inv_det * (dir_y * dx - dir_x * dy)
        e_prog = max(0.0, min(0.999, ex.t / ex.ttl))
        e_frames = sprites_db["explosion"]
        e_img = e_frames[min(len(e_frames) - 1, int(e_prog * len(e_frames)))]
        e_size = ex.radius * (0.55 + 0.80 * e_prog)
        # Slightly negative distance bias so fireballs render in front of the thing that exploded
        renderables.append((dx * dx + dy * dy - 0.3, tx, ty, ex.z - e_size * 0.5, e_size, e_size, e_img, False))

    # Painter's algorithm from farthest to nearest + per-column Z-buffer occlusion against walls!
    renderables.sort(key=lambda item: item[0], reverse=True)

    for _, tx, ty, z_bot, h_world, w_world, spr_rgba, hit_flash in renderables:
        scr_cx = int((sub_w * 0.5) * (1.0 + tx / ty))
        spr_h = max(2, int((v_focal * h_world) / ty))
        spr_w = max(2, int((v_focal * w_world * x_aspect) / ty))

        y1 = int(horizon + (v_focal * (pz - (z_bot + h_world))) / ty)
        y2 = y1 + spr_h
        x1 = scr_cx - spr_w // 2
        x2 = x1 + spr_w

        cx1 = max(0, x1)
        cx2 = min(sub_w, x2)
        cy1 = max(0, y1)
        cy2 = min(sub_h, y2)
        if cx1 >= cx2 or cy1 >= cy2:
            continue

        vis_cols = perp_dist[cx1:cx2] > (ty - 0.08)
        if not np.any(vis_cols):
            continue

        sh_img, sw_img, _ = spr_rgba.shape
        u_idx = np.clip(((np.arange(cx1, cx2) - x1) * sw_img) // spr_w, 0, sw_img - 1)
        v_idx = np.clip(((np.arange(cy1, cy2) - y1) * sh_img) // spr_h, 0, sh_img - 1)

        patch = spr_rgba[v_idx[:, None], u_idx[None, :]]
        mask = (patch[:, :, 3] > 128) & vis_cols[None, :]
        if not np.any(mask):
            continue

        if hit_flash:
            rgb_patch = np.minimum(255, patch[:, :, :3].astype(np.uint16) + 135).astype(np.uint8)
        else:
            fog_s = min(1.05, 1.0 / (1.0 + 0.038 * (ty ** 1.25)))
            rgb_patch = np.clip(patch[:, :, :3].astype(np.float32) * fog_s, 0, 255).astype(np.uint8)

        dst = frame[cy1:cy2, cx1:cx2]
        dst[mask] = rgb_patch[mask]

    # --- 3D World Particles (Hit Sparks, Blood/Banana Splatter, Wall Chips) ---
    for pt in particles:
        dx, dy = pt.x - px, pt.y - py
        ty = inv_det * (-plane_y * dx + plane_x * dy)
        if ty <= 0.14:
            continue
        tx = inv_det * (dir_y * dx - dir_x * dy)
        sx = int((sub_w * 0.5) * (1.0 + tx / ty))
        if sx < 0 or sx >= sub_w or ty >= perp_dist[sx]:
            continue
        sy = int(horizon + (v_focal * (pz - pt.z)) / ty)
        rad = max(1, int((v_focal * 0.035) / ty))
        y0, y1_p = max(0, sy - rad), min(sub_h, sy + rad + 1)
        x0, x1_p = max(0, sx - rad), min(sub_w, sx + rad + 1)
        if y0 < y1_p and x0 < x1_p:
            frame[y0:y1_p, x0:x1_p] = pt.color

    # --- AWP Optical Sniper Scope Overlay OR 3D First-Person Weapon Viewmodel ---
    mid_x, mid_y = sub_w // 2, sub_h // 2
    if scoped:
        yy, xx = np.ogrid[:sub_h, :sub_w]
        rx_s = (xx - mid_x) / x_aspect
        ry_s = yy - mid_y
        scope_r = min(sub_w / x_aspect, sub_h) * 0.44
        dist2 = rx_s * rx_s + ry_s * ry_s
        outside = dist2 > (scope_r * scope_r)
        rim = (~outside) & (dist2 > ((scope_r - 2.2) ** 2))
        frame[outside] = (frame[outside] >> 3)
        frame[rim] = (30, 36, 44)
        # Crisp mil-dot sniper reticle lines
        frame[mid_y, max(0, int(mid_x - scope_r * x_aspect)) : min(sub_w, int(mid_x + scope_r * x_aspect))] = (
            20,
            25,
            30,
        )
        frame[max(0, int(mid_y - scope_r)) : min(sub_h, int(mid_y + scope_r)), mid_x] = (20, 25, 30)
        frame[max(0, mid_y - 1) : min(sub_h, mid_y + 2), max(0, mid_x - 1) : min(sub_w, mid_x + 2)] = (255, 45, 45)
    elif viewmodel_rgba is not None:
        # Prominent CS2-scale viewmodel (58% viewport height, flush with right/bottom edge, pointing at crosshair!)
        vm_h = max(14, int(sub_h * 0.58))
        vm_w = max(18, int(vm_h * 1.25 * x_aspect))
        vx1 = sub_w - vm_w + vm_offset[0]
        vy1 = sub_h - vm_h + vm_offset[1]
        vx2, vy2 = vx1 + vm_w, vy1 + vm_h

        cx1, cx2 = max(0, vx1), min(sub_w, vx2)
        cy1, cy2 = max(0, vy1), min(sub_h, vy2)
        if cx1 < cx2 and cy1 < cy2:
            vh_src, vw_src, _ = viewmodel_rgba.shape
            u_vm = np.clip(((np.arange(cx1, cx2) - vx1) * vw_src) // vm_w, 0, vw_src - 1)
            v_vm = np.clip(((np.arange(cy1, cy2) - vy1) * vh_src) // vm_h, 0, vh_src - 1)
            vm_patch = viewmodel_rgba[v_vm[:, None], u_vm[None, :]]
            vm_mask = vm_patch[:, :, 3] > 128
            dst = frame[cy1:cy2, cx1:cx2]
            dst[vm_mask] = vm_patch[:, :, :3][vm_mask]

        # Dynamic Tactical Crosshair
        ch_c = (95, 255, 115)
        gap = max(2, int(2 * x_aspect))
        arm = max(3, int(4 * x_aspect))
        if mid_x - gap - arm >= 0 and mid_x + gap + arm < sub_w:
            frame[mid_y, mid_x - gap - arm : mid_x - gap] = ch_c
            frame[mid_y, mid_x + gap + 1 : mid_x + gap + arm + 1] = ch_c
        if mid_y - 5 >= 0 and mid_y + 6 < sub_h:
            frame[mid_y - 5 : mid_y - 1, mid_x] = ch_c
            frame[mid_y + 2 : mid_y + 6, mid_x] = ch_c

    # Hitmarker 'X' around crosshair on hitting an enemy!
    if hitmarker_timer > 0.0:
        hm_col = (255, 215, 35) if hitmarker_crit else (255, 255, 255)
        for d in range(2, 6):
            dx_h = int(d * x_aspect)
            for sx_s, sy_s in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                hx_p, hy_p = mid_x + sx_s * dx_h, mid_y + sy_s * d
                if 0 <= hx_p < sub_w and 0 <= hy_p < sub_h:
                    frame[hy_p, hx_p] = hm_col

    # --- Top-Left Tactical Radar Minimap ---
    if show_minimap and sub_w >= 80 and sub_h >= 48:
        cell_h = max(1, min(3, sub_h // 54))
        cell_w = max(1, int(round(cell_h * x_aspect)))
        pad_x, pad_y = max(2, int(2 * x_aspect)), 3
        mh_px = map_h * cell_h
        mw_px = map_w * cell_w
        if pad_x + mw_px + 2 < sub_w and pad_y + mh_px + 2 < sub_h:
            # Dark translucent radar backing
            bg_slice = frame[pad_y - 1 : pad_y + mh_px + 1, pad_x - 1 : pad_x + mw_px + 1]
            bg_slice[:] = (bg_slice.astype(np.uint16) >> 2).astype(np.uint8)

            grid_up = np.repeat(np.repeat(grid > 0, cell_h, axis=0), cell_w, axis=1)
            radar_box = frame[pad_y : pad_y + mh_px, pad_x : pad_x + mw_px]
            radar_box[grid_up] = (95, 118, 142)
            radar_box[~grid_up] = np.minimum(255, radar_box[~grid_up].astype(np.uint16) + 22).astype(np.uint8)

            for br in barrels or []:
                if not br.alive:
                    continue
                rx_b = pad_x + int(br.x * cell_w)
                ry_b = pad_y + int(br.y * cell_h)
                frame[max(0, ry_b) : min(sub_h, ry_b + cell_h), max(0, rx_b) : min(sub_w, rx_b + cell_w)] = (235, 95, 28)

            for pk in pickups:
                rx_p = pad_x + int(pk.x * cell_w)
                ry_p = pad_y + int(pk.y * cell_h)
                c_pk = (50, 240, 110) if pk.kind == "medkit" else (255, 215, 45)
                frame[max(0, ry_p) : min(sub_h, ry_p + cell_h), max(0, rx_p) : min(sub_w, rx_p + cell_w)] = c_pk

            for en in enemies:
                if en.hp <= 0:
                    continue
                rx_e = pad_x + int(en.x * cell_w)
                ry_e = pad_y + int(en.y * cell_h)
                c_en = (255, 130, 20) if en.kind == "boss" else (255, 50, 50)
                frame[max(0, ry_e) : min(sub_h, ry_e + cell_h), max(0, rx_e) : min(sub_w, rx_e + cell_w)] = c_en

            # Player dot + forward aim ray
            for step_r in range(1, 5):
                fx_r = pad_x + int((px + dir_x * step_r * 0.6) * cell_w)
                fy_r = pad_y + int((py + dir_y * step_r * 0.6) * cell_h)
                if pad_x <= fx_r < pad_x + mw_px and pad_y <= fy_r < pad_y + mh_px:
                    frame[fy_r, fx_r] = (80, 235, 255)
            rx_pl = pad_x + int(px * cell_w)
            ry_pl = pad_y + int(py * cell_h)
            frame[
                max(0, ry_pl) : min(sub_h, ry_pl + max(1, cell_h)),
                max(0, rx_pl) : min(sub_w, rx_pl + max(1, cell_w)),
            ] = (80, 255, 255)

    # --- Screen Vignette Flashes (Damage Red / Pickup-Wave Gold) ---
    if hurt_flash > 0.01:
        b_h = max(2, sub_h // 10)
        b_w = max(3, sub_w // 12)
        alpha = min(0.75, hurt_flash)
        red_tint = np.array([240, 25, 25], dtype=np.float32)
        for sl in (
            np.s_[:b_h, :],
            np.s_[-b_h:, :],
            np.s_[b_h:-b_h, :b_w],
            np.s_[b_h:-b_h, -b_w:],
        ):
            frame[sl] = (frame[sl].astype(np.float32) * (1.0 - alpha) + red_tint * alpha).astype(np.uint8)
    elif bonus_flash > 0.01:
        b_h = max(2, sub_h // 14)
        alpha = min(0.55, bonus_flash)
        gold_tint = np.array([255, 220, 65], dtype=np.float32)
        for sl in (np.s_[:b_h, :], np.s_[-b_h:, :]):
            frame[sl] = (frame[sl].astype(np.float32) * (1.0 - alpha) + gold_tint * alpha).astype(np.uint8)

    return frame


# ---------------------------------------------------------------------------
# Sub-Pixel TrueColor Terminal Encoders
# ---------------------------------------------------------------------------
def encode_halfblock(rgb: np.ndarray) -> str:
    h2, w, _ = rgb.shape
    rows = h2 // 2
    q_rgb = (rgb & 0xFC).tolist()
    lines: List[str] = []

    for r in range(rows):
        top_rgb, bot_rgb = q_rgb[2 * r], q_rgb[2 * r + 1]
        parts: List[str] = []
        cur_fg: Optional[Tuple[int, int, int]] = None
        cur_bg: Optional[Tuple[int, int, int]] = None

        for c in range(w):
            fg, bg = tuple(top_rgb[c]), tuple(bot_rgb[c])
            if fg == bg:
                if fg != cur_fg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                    cur_fg = fg  # type: ignore[assignment]
                parts.append("█")
            else:
                if fg != cur_fg and bg != cur_bg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m")
                    cur_fg, cur_bg = fg, bg  # type: ignore[assignment]
                elif fg != cur_fg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                    cur_fg = fg  # type: ignore[assignment]
                elif bg != cur_bg:
                    parts.append(f"\x1b[48;2;{bg[0]};{bg[1]};{bg[2]}m")
                    cur_bg = bg  # type: ignore[assignment]
                parts.append("▀")

        parts.append(RESET)
        lines.append("".join(parts))

    return "\n".join(lines)


def encode_dual_axis_2x2(rgb: np.ndarray) -> str:
    h2, w2, _ = rgb.shape
    rows, cols = h2 // 2, w2 // 2

    cells = rgb[: rows * 2, : cols * 2].reshape(rows, 2, cols, 2, 3).transpose(0, 2, 1, 3, 4).astype(np.int32)
    tl, tr, bl, br = cells[:, :, 0, 0], cells[:, :, 0, 1], cells[:, :, 1, 0], cells[:, :, 1, 1]

    err_h = np.sum((tl - tr) ** 2 + (bl - br) ** 2, axis=2)
    err_v = np.sum((tl - bl) ** 2 + (tr - br) ** 2, axis=2)
    use_v = err_v < err_h

    top_c, bot_c = ((tl + tr) >> 1) & 0xFC, ((bl + br) >> 1) & 0xFC
    lft_c, rgt_c = ((tl + bl) >> 1) & 0xFC, ((tr + br) >> 1) & 0xFC

    fg_arr = np.where(use_v[:, :, None], lft_c, top_c).astype(np.uint8)
    bg_arr = np.where(use_v[:, :, None], rgt_c, bot_c).astype(np.uint8)

    fg_l, bg_l, uv_l = fg_arr.tolist(), bg_arr.tolist(), use_v.tolist()

    lines: List[str] = []
    for r in range(rows):
        r_uv, r_fg, r_bg = uv_l[r], fg_l[r], bg_l[r]
        parts: List[str] = []
        cur_fg: Optional[Tuple[int, int, int]] = None
        cur_bg: Optional[Tuple[int, int, int]] = None

        for c in range(cols):
            fg, bg = tuple(r_fg[c]), tuple(r_bg[c])
            if fg == bg:
                if fg != cur_fg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                    cur_fg = fg  # type: ignore[assignment]
                parts.append("█")
            else:
                if fg != cur_fg and bg != cur_bg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m")
                    cur_fg, cur_bg = fg, bg  # type: ignore[assignment]
                elif fg != cur_fg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                    cur_fg = fg  # type: ignore[assignment]
                elif bg != cur_bg:
                    parts.append(f"\x1b[48;2;{bg[0]};{bg[1]};{bg[2]}m")
                    cur_bg = bg  # type: ignore[assignment]
                parts.append("▌" if r_uv[c] else "▀")

        parts.append(RESET)
        lines.append("".join(parts))

    return "\n".join(lines)


def encode_quadrant_2x2(rgb: np.ndarray) -> str:
    h2, w2, _ = rgb.shape
    rows, cols = h2 // 2, w2 // 2

    cells = (
        rgb[: rows * 2, : cols * 2]
        .reshape(rows, 2, cols, 2, 3)
        .transpose(0, 2, 1, 3, 4)
        .reshape(rows, cols, 4, 3)
        .astype(np.int32)
    )
    lum = cells[:, :, :, 0] * 3 + cells[:, :, :, 1] * 6 + cells[:, :, :, 2]
    mid = (np.max(lum, axis=2, keepdims=True) + np.min(lum, axis=2, keepdims=True)) >> 1
    mask_bits = lum >= mid

    bit_vals = (
        mask_bits[:, :, 0].astype(np.uint8)
        | (mask_bits[:, :, 1].astype(np.uint8) << 1)
        | (mask_bits[:, :, 2].astype(np.uint8) << 2)
        | (mask_bits[:, :, 3].astype(np.uint8) << 3)
    )

    fg_count = np.maximum(1, np.sum(mask_bits, axis=2, keepdims=True))
    bg_mask = ~mask_bits
    bg_count = np.maximum(1, np.sum(bg_mask, axis=2, keepdims=True))

    fg_rgb = ((np.sum(cells * mask_bits[:, :, :, None], axis=2) // fg_count) & 0xFC).astype(np.uint8)
    bg_rgb = ((np.sum(cells * bg_mask[:, :, :, None], axis=2) // bg_count) & 0xFC).astype(np.uint8)

    bits_l, fg_l, bg_l = bit_vals.tolist(), fg_rgb.tolist(), bg_rgb.tolist()
    lines: List[str] = []

    for r in range(rows):
        rb, rfg, rbg = bits_l[r], fg_l[r], bg_l[r]
        parts: List[str] = []
        cur_fg: Optional[Tuple[int, int, int]] = None
        cur_bg: Optional[Tuple[int, int, int]] = None

        for c in range(cols):
            b = rb[c]
            fg = tuple(rfg[c])
            if b == 15:
                if fg != cur_fg:
                    parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                    cur_fg = fg  # type: ignore[assignment]
                parts.append("█")
            else:
                bg = tuple(rbg[c])
                ch = QUADRANT_CHARS[b]
                if fg == bg:
                    if fg != cur_fg:
                        parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                        cur_fg = fg  # type: ignore[assignment]
                    parts.append("█")
                else:
                    if fg != cur_fg and bg != cur_bg:
                        parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m")
                        cur_fg, cur_bg = fg, bg  # type: ignore[assignment]
                    elif fg != cur_fg:
                        parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                        cur_fg = fg  # type: ignore[assignment]
                    elif bg != cur_bg:
                        parts.append(f"\x1b[48;2;{bg[0]};{bg[1]};{bg[2]}m")
                        cur_bg = bg  # type: ignore[assignment]
                    parts.append(ch)

        parts.append(RESET)
        lines.append("".join(parts))

    return "\n".join(lines)


def encode_dense_ascii(rgb: np.ndarray) -> str:
    rows, cols, _ = rgb.shape
    ramp = SHADE_RAMP
    rmax = len(ramp) - 1
    lum = (rgb[:, :, 0].astype(np.float32) * 0.30 + rgb[:, :, 1] * 0.59 + rgb[:, :, 2] * 0.11) / 255.0
    idx_arr = np.clip((lum * rmax).astype(np.int32), 1, rmax).tolist()
    q_rgb = (rgb & 0xFC).tolist()

    lines: List[str] = []
    for r in range(rows):
        rrgb, ridx = q_rgb[r], idx_arr[r]
        parts: List[str] = []
        cur_fg: Optional[Tuple[int, int, int]] = None
        for c in range(cols):
            fg = tuple(rrgb[c])
            if fg != cur_fg:
                parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
                cur_fg = fg  # type: ignore[assignment]
            parts.append(ramp[ridx[c]])
        parts.append(RESET)
        lines.append("".join(parts))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Game State & Wave Logic
# ---------------------------------------------------------------------------
DIFFICULTIES = [
    ("Recruit", 0.72),
    ("Operative", 1.00),
    ("Elite Ape", 1.35),
]


class ShooterGame:
    def __init__(self, wall_tex: np.ndarray, sprites_db: Dict[str, List[np.ndarray]], viewmodels: List[ViewmodelPack]) -> None:
        self.wall_tex = wall_tex
        self.sprites_db = sprites_db
        self.viewmodels = viewmodels
        self.rng = random.Random()
        self.diff_idx = 1  # 0 = Recruit, 1 = Operative, 2 = Elite Ape

        self.wave = 1
        self.score = 0
        self.kills = 0
        self.headshots = 0
        self.hp = 100
        self.max_hp = 100
        self.armor = 50
        self.game_over = False

        self.px = 2.5
        self.py = 2.5
        self.yaw = 0.78
        self.pitch = 0.0
        self.walk_phase = 0.0
        self.scoped = False

        self.wpn_idx = 1  # Start with iconic Banana-47 Rifle!
        self.mags = [12, 30, 7, 5, 1, 1]
        self.reserve = [999, 120, 28, 15, 999, 4]
        self.grenades = 3
        self.fire_timer = 0.0
        self.reload_timer = 0.0
        self.muzzle_timer = 0.0
        self.recoil = 0.0

        self.hitmarker_timer = 0.0
        self.hitmarker_crit = False
        self.hurt_flash = 0.0
        self.bonus_flash = 0.0
        self.toast_msg = (
            "MOUSE AIM ACTIVE! [WASD]Move [L-Click]Fire [R-Click]Scope [Wheel]Weapon [Tab]Free Cursor"
        )
        self.toast_until = time.perf_counter() + 5.0

        self.map_name = ""
        self.floor_tint = (70, 65, 50)
        self.ceil_tint = (40, 50, 70)
        self.grid = np.zeros((16, 16), dtype=np.int32)
        self.enemies: List[Enemy] = []
        self.pickups: List[Pickup] = []
        self.projectiles: List[Projectile] = []
        self.particles: List[Particle] = []
        self.barrels: List[Barrel] = []
        self.explosions: List[Explosion] = []
        self.total_blasts = 0

        # Melee / Knife / Grenade state
        self.melee_timer = 0.0
        self.melee_dur = 0.24
        self.melee_cd = 0.0
        self.melee_heavy = False
        self.inspect_timer = 0.0
        self.grenade_cd = 0.0
        self.shake = 0.0

        self.load_wave(1)

    def set_toast(self, msg: str, duration: float = 2.6) -> None:
        self.toast_msg = msg
        self.toast_until = time.perf_counter() + duration

    def restart(self) -> None:
        self.score = 0
        self.kills = 0
        self.headshots = 0
        self.hp = 100
        self.armor = 50
        self.game_over = False
        self.wpn_idx = 1
        self.mags = [12, 30, 7, 5, 1, 1]
        self.reserve = [999, 120, 28, 15, 999, 4]
        self.grenades = 3
        self.scoped = False
        self.load_wave(1)
        self.set_toast("NEW OPERATION STARTED — Good hunting, Operator!", 3.2)

    def load_wave(self, wave_num: int) -> None:
        self.wave = wave_num
        m_name, fl_t, cl_t, rows_str = ARENA_MAPS[(wave_num - 1) % len(ARENA_MAPS)]
        self.map_name = m_name
        self.floor_tint = fl_t
        self.ceil_tint = cl_t
        self.grid = np.array([[int(ch) for ch in row] for row in rows_str], dtype=np.int32)

        self.px, self.py = 2.5, 2.5
        self.yaw, self.pitch = 0.72, 0.0
        self.projectiles.clear()
        self.particles.clear()
        self.enemies.clear()
        self.pickups.clear()
        self.barrels.clear()
        self.explosions.clear()

        # Collect open tiles far enough from player spawn
        open_far: List[Tuple[float, float]] = []
        open_mid: List[Tuple[float, float]] = []
        h, w = self.grid.shape
        for gy in range(1, h - 1):
            for gx in range(1, w - 1):
                if self.grid[gy, gx] == 0:
                    cx, cy = gx + 0.5, gy + 0.5
                    d = math.hypot(cx - self.px, cy - self.py)
                    if d >= 5.2:
                        open_far.append((cx, cy))
                    elif d >= 3.0:
                        open_mid.append((cx, cy))

        self.rng.shuffle(open_far)
        self.rng.shuffle(open_mid)

        n_enemies = min(14, 4 + wave_num * 2)
        hp_scale = 1.0 + 0.14 * (wave_num - 1)

        for i in range(n_enemies):
            sx, sy = open_far[i % len(open_far)]
            # Spawn Cyber-Ape Boss every 2nd wave on last slot (or multiple on high waves!)
            if i == 0 and wave_num >= 2:
                self.enemies.append(
                    Enemy(
                        kind="boss",
                        x=sx,
                        y=sy,
                        hp=int(240 * hp_scale),
                        max_hp=int(240 * hp_scale),
                        speed=1.35,
                        radius=0.40,
                        height=0.96,
                        fire_cd=1.2,
                        strafe_dir=1.0 if i % 2 == 0 else -1.0,
                    )
                )
            elif i % 2 == 0:
                self.enemies.append(
                    Enemy(
                        kind="monkey",
                        x=sx,
                        y=sy,
                        hp=int(65 * hp_scale),
                        max_hp=int(65 * hp_scale),
                        speed=2.15,
                        radius=0.31,
                        height=0.80,
                        fire_cd=0.6 + self.rng.random() * 0.8,
                        strafe_dir=1.0 if i % 3 == 0 else -1.0,
                    )
                )
            else:
                self.enemies.append(
                    Enemy(
                        kind="trooper",
                        x=sx,
                        y=sy,
                        hp=int(90 * hp_scale),
                        max_hp=int(90 * hp_scale),
                        speed=1.65,
                        radius=0.33,
                        height=0.86,
                        fire_cd=0.8 + self.rng.random() * 0.9,
                        strafe_dir=-1.0,
                    )
                )

        # Spawn Medkits & Banana Ammo Crates
        supply_pts = (open_mid + open_far[-4:])[:5]
        for idx, (kx, ky) in enumerate(supply_pts):
            self.pickups.append(
                Pickup(kind="medkit" if idx % 2 == 0 else "ammo", x=kx, y=ky, bob_phase=idx * 1.3)
            )

        # Scatter red hazard explosive barrels around the arena (shoot them near enemies!)
        barrel_pts = open_mid[5:8] + open_far[-8:-5]
        for bx, by in barrel_pts[:5]:
            if all(math.hypot(bx - pk.x, by - pk.y) > 0.9 for pk in self.pickups):
                self.barrels.append(Barrel(bx + self.rng.uniform(-0.2, 0.2), by + self.rng.uniform(-0.2, 0.2)))

    def can_stand(self, nx: float, ny: float, rad: float = 0.25) -> bool:
        h, w = self.grid.shape
        for ox in (-rad, rad):
            for oy in (-rad, rad):
                gx, gy = int(nx + ox), int(ny + oy)
                if gx < 0 or gx >= w or gy < 0 or gy >= h or self.grid[gy, gx] > 0:
                    return False
        return True

    def try_move_entity(self, x: float, y: float, dx: float, dy: float, rad: float) -> Tuple[float, float]:
        if self.can_stand(x + dx, y, rad):
            x += dx
        if self.can_stand(x, y + dy, rad):
            y += dy
        return x, y

    def switch_weapon(self, new_idx: int) -> None:
        if 0 <= new_idx < len(WEAPONS_DEF) and new_idx != self.wpn_idx:
            self.wpn_idx = new_idx
            self.reload_timer = 0.0
            self.inspect_timer = 0.0
            if new_idx != 3:
                self.scoped = False
            self.set_toast(f"Equipped [{new_idx + 1}] {WEAPONS_DEF[new_idx].name}", 1.8)

    def start_reload(self) -> None:
        if self.wpn_idx == 4:  # Knife: [R] plays the CS2-style flip inspect instead
            if self.inspect_timer <= 0.0 and self.melee_timer <= 0.0:
                self.inspect_timer = 1.6
            return
        wdef = WEAPONS_DEF[self.wpn_idx]
        if self.reload_timer > 0.0 or self.mags[self.wpn_idx] >= wdef.mag_size:
            return
        if not wdef.infinite_reserve and self.reserve[self.wpn_idx] <= 0:
            self.set_toast("NO RESERVE AMMO — Pick up golden Banana Ammo Crates!", 2.0)
            return
        self.scoped = False
        self.reload_timer = wdef.reload_time
        self.set_toast(f"Reloading {wdef.name}...", wdef.reload_time)

    def finish_reload(self) -> None:
        wdef = WEAPONS_DEF[self.wpn_idx]
        need = wdef.mag_size - self.mags[self.wpn_idx]
        if need <= 0:
            return
        if wdef.infinite_reserve:
            self.mags[self.wpn_idx] = wdef.mag_size
        else:
            take = min(need, self.reserve[self.wpn_idx])
            self.mags[self.wpn_idx] += take
            self.reserve[self.wpn_idx] -= take

    def fire_weapon(self) -> None:
        if self.game_over:
            return
        if self.wpn_idx == 4:
            self.do_melee(heavy=False)
            return
        if self.reload_timer > 0.0 or self.fire_timer > 0.0 or self.melee_timer > 0.0:
            return
        wdef = WEAPONS_DEF[self.wpn_idx]
        if self.mags[self.wpn_idx] <= 0:
            self.start_reload()
            return

        self.mags[self.wpn_idx] -= 1
        self.fire_timer = wdef.fire_cooldown
        self.muzzle_timer = 0.09
        self.inspect_timer = 0.0
        self.recoil = min(1.0, self.recoil + (0.85 if self.wpn_idx in (2, 3) else 0.42))

        if self.wpn_idx == 5:  # RPG-7: launch a live explosive rocket!
            self.muzzle_timer = 0.16
            self.recoil = 1.0
            self.shake = max(self.shake, 0.20)
            cp = math.cos(self.pitch)
            rdx, rdy, rdz = math.cos(self.yaw) * cp, math.sin(self.yaw) * cp, math.sin(self.pitch)
            sx, sy = self.px + rdx * 0.30, self.py + rdy * 0.30
            if self.grid[int(sy), int(sx)] > 0:
                sx, sy = self.px, self.py
            spd = 9.5
            self.projectiles.append(
                Projectile(
                    sx, sy, 0.47, rdx * spd, rdy * spd, rdz * spd, 0, "proj_rocket",
                    ttl=3.0, owner="player", explosive_radius=2.3, blast_dmg=170,
                )
            )
            self.set_toast("RPG AWAY!", 1.0)
            return

        spread_mult = 0.25 if self.scoped else 1.0
        pz_eye = 0.52

        best_crit = False
        any_hit = False
        killed_names: List[str] = []

        for _ in range(wdef.pellets):
            ryaw = self.yaw + self.rng.uniform(-wdef.spread, wdef.spread) * spread_mult
            rpitch = self.pitch + self.rng.uniform(-wdef.spread * 0.7, wdef.spread * 0.7) * spread_mult

            rdx = math.cos(ryaw)
            rdy = math.sin(ryaw)
            rdz = math.tan(rpitch)

            # Find distance to nearest wall along pellet ray
            wall_d = 30.0
            h, w = self.grid.shape
            for step_i in range(1, 150):
                td = step_i * 0.16
                gx, gy = int(self.px + rdx * td), int(self.py + rdy * td)
                if gx < 0 or gx >= w or gy < 0 or gy >= h or self.grid[gy, gx] > 0:
                    wall_d = td
                    break

            # Ray-cylinder intersection against all alive enemies closer than wall_d
            hit_enemy: Optional[Enemy] = None
            hit_d = wall_d
            hit_z = pz_eye

            for en in self.enemies:
                if en.hp <= 0:
                    continue
                vx, vy = en.x - self.px, en.y - self.py
                proj = vx * rdx + vy * rdy
                if proj <= 0.15 or proj >= hit_d:
                    continue
                perp2 = (vx * vx + vy * vy) - proj * proj
                if perp2 > (en.radius * en.radius):
                    continue
                z_at = pz_eye + rdz * proj
                if -0.05 <= z_at <= (en.height + 0.04):
                    hit_d = proj
                    hit_enemy = en
                    hit_z = z_at

            # Explosive barrels can block / catch bullets too
            hit_barrel: Optional[Barrel] = None
            for br in self.barrels:
                if not br.alive:
                    continue
                vx, vy = br.x - self.px, br.y - self.py
                proj = vx * rdx + vy * rdy
                if proj <= 0.15 or proj >= hit_d:
                    continue
                if (vx * vx + vy * vy) - proj * proj > 0.27 * 0.27:
                    continue
                z_at = pz_eye + rdz * proj
                if 0.0 <= z_at <= 0.64:
                    hit_d, hit_barrel, hit_enemy, hit_z = proj, br, None, z_at

            if hit_barrel is not None:
                any_hit = True
                hit_barrel.hp -= wdef.damage
                if hit_barrel.hp <= 0 and hit_barrel.fuse < 0.0:
                    hit_barrel.fuse = 0.05
                for _ in range(4):
                    self.particles.append(
                        Particle(
                            hit_barrel.x - rdx * 0.25, hit_barrel.y - rdy * 0.25, hit_z,
                            self.rng.uniform(-1.3, 1.3), self.rng.uniform(-1.3, 1.3), self.rng.uniform(0.0, 1.6),
                            (255, 205, 90), 0.25,
                        )
                    )
            elif hit_enemy is not None:
                any_hit = True
                is_head = hit_z >= (hit_enemy.height * 0.70)
                dmg = int(wdef.damage * (2.4 if is_head else 1.0))
                hit_enemy.hp -= dmg
                hit_enemy.hit_flash = 0.14
                # Slight knockback
                hit_enemy.x, hit_enemy.y = self.try_move_entity(
                    hit_enemy.x, hit_enemy.y, rdx * 0.10, rdy * 0.10, hit_enemy.radius
                )
                if is_head:
                    best_crit = True

                ix, iy = self.px + rdx * (hit_d - 0.1), self.py + rdy * (hit_d - 0.1)
                p_col = (255, 220, 45) if is_head else (245, 45, 45)
                for _ in range(5):
                    self.particles.append(
                        Particle(
                            ix,
                            iy,
                            max(0.1, min(0.9, hit_z)),
                            self.rng.uniform(-1.6, 1.6),
                            self.rng.uniform(-1.6, 1.6),
                            self.rng.uniform(-0.8, 1.8),
                            p_col,
                            0.32,
                        )
                    )

                if hit_enemy.hp <= 0:
                    self.kills += 1
                    if is_head:
                        self.headshots += 1
                    pts = (350 if hit_enemy.kind == "boss" else (140 if hit_enemy.kind == "trooper" else 110))
                    if is_head:
                        pts = int(pts * 1.5)
                    self.score += pts
                    label = (
                        "Cyber-Ape Boss"
                        if hit_enemy.kind == "boss"
                        else ("Monkey Guerilla" if hit_enemy.kind == "monkey" else "Rogue Trooper")
                    )
                    killed_names.append(f"{'HEADSHOT! ' if is_head else ''}{label} +{pts}")
                    # Death burst particles + chance to drop banana ammo/medkit!
                    for _ in range(10):
                        self.particles.append(
                            Particle(
                                hit_enemy.x,
                                hit_enemy.y,
                                0.45,
                                self.rng.uniform(-2.4, 2.4),
                                self.rng.uniform(-2.4, 2.4),
                                self.rng.uniform(-0.6, 2.2),
                                (255, 210, 40) if hit_enemy.kind == "monkey" else (255, 75, 40),
                                0.48,
                            )
                        )
                    if self.rng.random() < 0.42:
                        self.pickups.append(
                            Pickup("medkit" if self.hp < 65 else "ammo", hit_enemy.x, hit_enemy.y)
                        )
            else:
                # Wall impact sparks!
                wx_h = self.px + rdx * (wall_d - 0.08)
                wy_h = self.py + rdy * (wall_d - 0.08)
                wz_h = pz_eye + rdz * (wall_d - 0.08)
                if 0.02 <= wz_h <= 0.98:
                    for _ in range(3):
                        self.particles.append(
                            Particle(
                                wx_h,
                                wy_h,
                                wz_h,
                                self.rng.uniform(-1.2, 1.2),
                                self.rng.uniform(-1.2, 1.2),
                                self.rng.uniform(-0.5, 1.4),
                                (255, 215, 110),
                                0.22,
                            )
                        )

        if any_hit:
            self.hitmarker_timer = 0.16
            self.hitmarker_crit = best_crit
        if killed_names:
            self.set_toast(" | ".join(killed_names[:2]), 2.0)

        if self.mags[self.wpn_idx] == 0:
            self.start_reload()

    # ------------------------------------------------------------------
    # Melee, Grenades & Explosions
    # ------------------------------------------------------------------
    def _kill_enemy(self, en: Enemy, tag: str = "", mult: float = 1.0) -> str:
        self.kills += 1
        pts = int((350 if en.kind == "boss" else (140 if en.kind == "trooper" else 110)) * mult)
        self.score += pts
        label = "Cyber-Ape Boss" if en.kind == "boss" else ("Monkey Guerilla" if en.kind == "monkey" else "Rogue Trooper")
        for _ in range(10):
            self.particles.append(
                Particle(
                    en.x, en.y, 0.45,
                    self.rng.uniform(-2.4, 2.4), self.rng.uniform(-2.4, 2.4), self.rng.uniform(-0.6, 2.2),
                    (255, 210, 40) if en.kind == "monkey" else (255, 75, 40), 0.48,
                )
            )
        if self.rng.random() < 0.42:
            self.pickups.append(Pickup("medkit" if self.hp < 65 else "ammo", en.x, en.y))
        return f"{tag}{label} +{pts}"

    def do_melee(self, heavy: bool = False, quick: bool = False) -> None:
        """Knife slash (wide arc, cleaves 2 targets) or heavy stab lunge (single target, huge damage)."""
        if self.game_over or self.melee_cd > 0.0:
            return
        self.melee_heavy = heavy
        self.melee_dur = 0.34 if heavy else 0.24
        self.melee_timer = self.melee_dur
        self.melee_cd = 0.80 if heavy else 0.40
        self.inspect_timer = 0.0
        self.scoped = False
        if quick and self.reload_timer > 0.0:
            self.reload_timer = 0.0  # Quick-melee cancels a reload

        fx, fy = math.cos(self.yaw), math.sin(self.yaw)
        if heavy:  # Short forward lunge
            self.px, self.py = self.try_move_entity(self.px, self.py, fx * 0.22, fy * 0.22, 0.25)
        reach = 1.50 if heavy else 1.30
        min_dot = 0.86 if heavy else 0.70
        dmg = 135 if heavy else 58

        cands: List[Tuple[float, Enemy]] = []
        for en in self.enemies:
            if en.hp <= 0:
                continue
            dx, dy = en.x - self.px, en.y - self.py
            d = max(0.01, math.hypot(dx, dy))
            if d - en.radius > reach:
                continue
            if (dx * fx + dy * fy) / d < min_dot and d > en.radius + 0.15:
                continue
            if not has_line_of_sight(self.grid, self.px, self.py, en.x, en.y):
                continue
            cands.append((d, en))
        cands.sort(key=lambda c: c[0])
        targets = cands[:1] if heavy else cands[:2]

        names: List[str] = []
        for _, en in targets:
            en.hp -= dmg
            en.hit_flash = 0.2
            en.x, en.y = self.try_move_entity(en.x, en.y, fx * 0.35, fy * 0.35, en.radius)
            for _ in range(7):
                self.particles.append(
                    Particle(
                        en.x - fx * 0.2, en.y - fy * 0.2, 0.5,
                        self.rng.uniform(-1.5, 1.5), self.rng.uniform(-1.5, 1.5), self.rng.uniform(-0.4, 1.6),
                        (240, 40, 40), 0.35,
                    )
                )
            if en.hp <= 0:
                names.append(self._kill_enemy(en, "STABBED! " if heavy else "KNIFED! ", 1.6))

        for br in self.barrels:
            if not br.alive:
                continue
            dx, dy = br.x - self.px, br.y - self.py
            d = max(0.01, math.hypot(dx, dy))
            if d <= reach and (dx * fx + dy * fy) / d >= 0.5:
                br.hp -= dmg
                if br.hp <= 0 and br.fuse < 0.0:
                    br.fuse = 0.30

        if targets:
            self.hitmarker_timer = 0.18
            self.hitmarker_crit = heavy
        if names:
            self.set_toast(" | ".join(names[:2]), 2.0)

    def throw_grenade(self) -> None:
        if self.game_over or self.grenade_cd > 0.0:
            return
        if self.grenades <= 0:
            self.set_toast("NO GRENADES — grab Banana Ammo Crates!", 1.6)
            return
        self.grenades -= 1
        self.grenade_cd = 0.65
        cp = math.cos(self.pitch)
        dx, dy = math.cos(self.yaw), math.sin(self.yaw)
        sx, sy = self.px + dx * 0.3, self.py + dy * 0.3
        if self.grid[int(sy), int(sx)] > 0:
            sx, sy = self.px, self.py
        spd = 6.8
        self.projectiles.append(
            Projectile(
                sx, sy, 0.55, dx * spd * cp, dy * spd * cp, 2.4 + math.sin(self.pitch) * spd, 0, "proj_grenade",
                ttl=6.0, owner="player", explosive_radius=2.1, blast_dmg=135, bounce=True, fuse=1.7,
            )
        )
        self.set_toast(f"FIRE IN THE HOLE! ({self.grenades} grenades left)", 1.4)

    def explode(self, x: float, y: float, z: float, radius: float, dmg: int) -> None:
        """Area-of-effect blast: falloff damage, knockback, chain-reacts barrels, can hurt the player."""
        self.total_blasts += 1
        self.explosions.append(Explosion(x, y, max(0.18, min(0.75, z)), radius))
        self.shake = max(self.shake, 0.40)
        palette = [(255, 215, 70), (255, 140, 30), (240, 80, 25), (90, 80, 76)]
        for _ in range(26):
            self.particles.append(
                Particle(
                    x, y, max(0.1, z),
                    self.rng.uniform(-3.2, 3.2), self.rng.uniform(-3.2, 3.2), self.rng.uniform(0.2, 3.4),
                    self.rng.choice(palette), self.rng.uniform(0.35, 0.7),
                )
            )

        names: List[str] = []
        hit_any = False
        for en in self.enemies:
            if en.hp <= 0:
                continue
            dx, dy = en.x - x, en.y - y
            d = math.hypot(dx, dy)
            reach = radius + en.radius
            if d > reach or not has_line_of_sight(self.grid, x, y, en.x, en.y):
                continue
            fall = max(0.25, 1.0 - d / reach)
            en.hp -= int(dmg * fall)
            en.hit_flash = 0.22
            hit_any = True
            if d > 0.01:
                en.x, en.y = self.try_move_entity(en.x, en.y, dx / d * 0.5 * fall, dy / d * 0.5 * fall, en.radius)
            if en.hp <= 0:
                names.append(self._kill_enemy(en, "BLASTED! ", 1.25))

        for br in self.barrels:
            if br.alive and br.fuse < 0.0 and math.hypot(br.x - x, br.y - y) <= radius:
                br.hp = 0
                br.fuse = 0.12 + self.rng.random() * 0.12  # Chain reaction!

        pd = math.hypot(self.px - x, self.py - y)
        if pd < radius and has_line_of_sight(self.grid, x, y, self.px, self.py):
            self.apply_player_damage(int(dmg * 0.42 * (1.0 - pd / radius)))
            self.shake = max(self.shake, 0.65)

        if hit_any:
            self.hitmarker_timer = 0.2
            self.hitmarker_crit = True
        if names:
            bonus = " MULTI-KILL!" if len(names) >= 2 else ""
            self.set_toast(" | ".join(names[:2]) + bonus, 2.4)

    def apply_player_damage(self, dmg: int) -> None:
        if self.game_over:
            return
        if self.armor > 0:
            absorb = min(self.armor, int(dmg * 0.55))
            self.armor -= absorb
            dmg -= absorb
        self.hp = max(0, self.hp - dmg)
        self.hurt_flash = 0.55
        if self.hp <= 0:
            self.game_over = True
            self.scoped = False
            self.set_toast(f"OPERATOR DOWN on Wave {self.wave}! Final Score: {self.score} — Press [N] to Restart!", 99.0)

    def update(self, dt: float, move_fwd: float, move_str: float, sprint: bool) -> None:
        self.fire_timer = max(0.0, self.fire_timer - dt)
        self.muzzle_timer = max(0.0, self.muzzle_timer - dt)
        self.recoil = max(0.0, self.recoil - dt * 3.8)
        self.hitmarker_timer = max(0.0, self.hitmarker_timer - dt)
        self.hurt_flash = max(0.0, self.hurt_flash - dt * 1.9)
        self.bonus_flash = max(0.0, self.bonus_flash - dt * 1.6)
        self.melee_timer = max(0.0, self.melee_timer - dt)
        self.melee_cd = max(0.0, self.melee_cd - dt)
        self.inspect_timer = max(0.0, self.inspect_timer - dt)
        self.grenade_cd = max(0.0, self.grenade_cd - dt)
        self.shake = max(0.0, self.shake - dt * 1.8)

        if self.reload_timer > 0.0:
            self.reload_timer -= dt
            if self.reload_timer <= 0.0:
                self.reload_timer = 0.0
                self.finish_reload()

        # RPG auto-reloads a fresh warhead shortly after each launch
        if (
            self.wpn_idx == 5 and self.mags[5] == 0 and self.reload_timer <= 0.0
            and self.fire_timer <= 0.0 and self.reserve[5] > 0 and not self.game_over
        ):
            self.start_reload()

        if self.game_over:
            return

        # --- Player Movement with Smooth Wall-Sliding ---
        mag = math.hypot(move_fwd, move_str)
        if mag > 1e-4:
            nf, ns = move_fwd / max(1.0, mag), move_str / max(1.0, mag)
            knife_boost = 1.24 if self.wpn_idx == 4 else 1.0
            spd = (4.85 if sprint else 3.35) * (0.62 if self.scoped else 1.0) * knife_boost
            fx, fy = math.cos(self.yaw), math.sin(self.yaw)
            rx, ry = -fy, fx
            dx = (fx * nf + rx * ns) * spd * dt
            dy = (fy * nf + ry * ns) * spd * dt
            self.px, self.py = self.try_move_entity(self.px, self.py, dx, dy, 0.25)
            self.walk_phase += dt * (11.5 if sprint else 8.2)

        # --- Pickups Collection ---
        kept_pickups: List[Pickup] = []
        for pk in self.pickups:
            pk.bob_phase += dt * 3.5
            if math.hypot(pk.x - self.px, pk.y - self.py) < 0.62:
                if pk.kind == "medkit":
                    if self.hp >= self.max_hp and self.armor >= 100:
                        kept_pickups.append(pk)
                        continue
                    self.hp = min(self.max_hp, self.hp + 35)
                    self.armor = min(100, self.armor + 20)
                    self.bonus_flash = 0.40
                    self.set_toast("+35 HP & +20 Kevlar Armor!", 1.8)
                else:
                    self.reserve[1] += 45
                    self.reserve[2] += 10
                    self.reserve[3] += 5
                    self.reserve[5] += 1
                    self.grenades = min(5, self.grenades + 1)
                    self.bonus_flash = 0.40
                    self.set_toast("+Ammo, +1 RPG Rocket & +1 Grenade!", 1.8)
            else:
                kept_pickups.append(pk)
        self.pickups = kept_pickups

        # --- Enemy AI (Line-of-Sight Pursuit, Strafing, Ranged & Melee Attacks) ---
        alive_count = 0
        for en in self.enemies:
            if en.hp <= 0:
                continue
            alive_count += 1
            en.hit_flash = max(0.0, en.hit_flash - dt)
            en.muzzle_timer = max(0.0, en.muzzle_timer - dt)
            en.fire_cd -= dt
            en.strafe_timer -= dt
            if en.strafe_timer <= 0.0:
                en.strafe_dir *= -1.0
                en.strafe_timer = 0.9 + self.rng.random() * 1.1

            dx, dy = self.px - en.x, self.py - en.y
            dist = max(0.01, math.hypot(dx, dy))
            ux, uy = dx / dist, dy / dist
            los = dist < 13.0 and has_line_of_sight(self.grid, en.x, en.y, self.px, self.py)

            # Steering: advance if far or no LOS; tactical strafe when in combat range
            if los:
                push = 1.0 if dist > (2.6 if en.kind == "monkey" else 4.2) else (-0.4 if dist < 1.8 else 0.15)
                sx_v = -uy * en.strafe_dir * 0.75
                sy_v = ux * en.strafe_dir * 0.75
                mv_x = (ux * push + sx_v) * en.speed * dt
                mv_y = (uy * push + sy_v) * en.speed * dt
            else:
                # Wall-avoidance whisker steering toward player
                mv_x = ux * en.speed * dt
                mv_y = uy * en.speed * dt
                if not self.can_stand(en.x + mv_x * 2.0, en.y + mv_y * 2.0, en.radius):
                    mv_x, mv_y = -uy * en.strafe_dir * en.speed * dt, ux * en.strafe_dir * en.speed * dt

            old_x, old_y = en.x, en.y
            en.x, en.y = self.try_move_entity(en.x, en.y, mv_x, mv_y, en.radius)
            if math.hypot(en.x - old_x, en.y - old_y) > 1e-4:
                en.anim_t += dt

            # Attack when cooldown ready & clear LOS
            if los and en.fire_cd <= 0.0:
                diff_mult = DIFFICULTIES[self.diff_idx][1]
                en.muzzle_timer = 0.22
                if en.kind == "monkey":
                    en.fire_cd = max(0.55, (1.35 - self.wave * 0.05) / diff_mult)
                    p_spd = 6.2
                    self.projectiles.append(
                        Projectile(en.x, en.y, 0.48, ux * p_spd, uy * p_spd, 0.0, max(5, int(11 * diff_mult)), "proj_gold")
                    )
                elif en.kind == "trooper":
                    en.fire_cd = max(0.65, (1.55 - self.wave * 0.05) / diff_mult)
                    p_spd = 7.4
                    self.projectiles.append(
                        Projectile(en.x, en.y, 0.52, ux * p_spd, uy * p_spd, 0.0, max(6, int(14 * diff_mult)), "proj_red")
                    )
                else:  # Cyber-Ape Juggernaut Boss fires a 3-orb plasma fan!
                    en.fire_cd = max(0.80, (1.80 - self.wave * 0.05) / diff_mult)
                    base_ang = math.atan2(uy, ux)
                    for off_a in (-0.18, 0.0, 0.18):
                        ca, sa = math.cos(base_ang + off_a), math.sin(base_ang + off_a)
                        self.projectiles.append(
                            Projectile(en.x, en.y, 0.54, ca * 6.8, sa * 6.8, 0.0, max(8, int(16 * diff_mult)), "proj_red")
                        )

        # --- Projectiles (enemy shots + player rockets & bouncing grenades) ---
        kept_proj: List[Projectile] = []
        h, w = self.grid.shape

        def solid(xx: float, yy: float) -> bool:
            gx, gy = int(xx), int(yy)
            return gx < 0 or gx >= w or gy < 0 or gy >= h or self.grid[gy, gx] > 0

        for pr in self.projectiles:
            pr.ttl -= dt
            if pr.owner == "player":
                if pr.bounce:  # HE grenade: gravity, wall/floor bounces, fuse timer
                    pr.fuse -= dt
                    pr.vz -= 7.5 * dt
                    nx = pr.x + pr.vx * dt
                    if solid(nx, pr.y):
                        pr.vx = -pr.vx * 0.55
                    else:
                        pr.x = nx
                    ny = pr.y + pr.vy * dt
                    if solid(pr.x, ny):
                        pr.vy = -pr.vy * 0.55
                    else:
                        pr.y = ny
                    pr.z += pr.vz * dt
                    if pr.z < 0.06:
                        pr.z = 0.06
                        if pr.vz < 0.0:
                            pr.vz = -pr.vz * 0.42
                            pr.vx *= 0.72
                            pr.vy *= 0.72
                    elif pr.z > 0.95:
                        pr.z = 0.95
                        pr.vz = -abs(pr.vz) * 0.4
                    if pr.fuse <= 0.0 or pr.ttl <= 0.0:
                        self.explode(pr.x, pr.y, pr.z, pr.explosive_radius, pr.blast_dmg)
                        continue
                    kept_proj.append(pr)
                    continue

                # RPG rocket: sub-stepped so it can't tunnel through enemies
                n_sub = max(1, int(math.hypot(pr.vx, pr.vy) * dt / 0.15) + 1)
                detonate_at: Optional[Tuple[float, float]] = None
                for _ in range(n_sub):
                    ox, oy = pr.x, pr.y
                    pr.x += pr.vx * dt / n_sub
                    pr.y += pr.vy * dt / n_sub
                    pr.z += pr.vz * dt / n_sub
                    if solid(pr.x, pr.y):
                        detonate_at = (ox, oy)
                        break
                    if pr.z <= 0.02 or pr.z >= 0.98 or pr.ttl <= 0.0:
                        detonate_at = (pr.x, pr.y)
                        break
                    for en in self.enemies:
                        if en.hp > 0 and math.hypot(en.x - pr.x, en.y - pr.y) <= en.radius + 0.10 and -0.05 <= pr.z <= en.height + 0.08:
                            detonate_at = (pr.x, pr.y)
                            break
                    if detonate_at is None:
                        for br in self.barrels:
                            if br.alive and math.hypot(br.x - pr.x, br.y - pr.y) <= 0.32 and pr.z <= 0.68:
                                detonate_at = (pr.x, pr.y)
                                break
                    if detonate_at is not None:
                        break
                # Exhaust smoke trail
                self.particles.append(
                    Particle(
                        pr.x - pr.vx * 0.02, pr.y - pr.vy * 0.02, pr.z,
                        self.rng.uniform(-0.3, 0.3), self.rng.uniform(-0.3, 0.3), self.rng.uniform(0.1, 0.5),
                        self.rng.choice([(150, 145, 140), (110, 105, 100), (255, 170, 60)]), 0.45,
                    )
                )
                if detonate_at is not None:
                    self.explode(detonate_at[0], detonate_at[1], pr.z, pr.explosive_radius, pr.blast_dmg)
                    continue
                kept_proj.append(pr)
                continue

            if pr.ttl <= 0.0:
                continue
            pr.x += pr.vx * dt
            pr.y += pr.vy * dt
            gx, gy = int(pr.x), int(pr.y)
            if gx < 0 or gx >= w or gy < 0 or gy >= h or self.grid[gy, gx] > 0:
                for _ in range(3):
                    self.particles.append(
                        Particle(
                            pr.x - pr.vx * dt,
                            pr.y - pr.vy * dt,
                            pr.z,
                            self.rng.uniform(-1.2, 1.2),
                            self.rng.uniform(-1.2, 1.2),
                            self.rng.uniform(-0.4, 1.0),
                            (255, 180, 50),
                            0.20,
                        )
                    )
                continue
            if math.hypot(pr.x - self.px, pr.y - self.py) < 0.36:
                self.apply_player_damage(pr.damage)
                continue
            kept_proj.append(pr)
        self.projectiles = kept_proj

        # --- Update 3D World Particles ---
        kept_pt: List[Particle] = []
        for pt in self.particles:
            pt.ttl -= dt
            if pt.ttl <= 0.0:
                continue
            pt.x += pt.vx * dt
            pt.y += pt.vy * dt
            pt.z += pt.vz * dt
            pt.vz -= 4.8 * dt
            if pt.z < 0.03:
                pt.z = 0.03
            kept_pt.append(pt)
        self.particles = kept_pt

        # --- Explosive Barrels (fuse -> blast, supports chain reactions) ---
        for br in self.barrels:
            if br.alive and br.fuse >= 0.0:
                br.fuse -= dt
                if br.fuse <= 0.0:
                    br.alive = False
                    self.explode(br.x, br.y, 0.35, 2.4, 125)

        # --- Fireball animations ---
        for ex in self.explosions:
            ex.t += dt
        self.explosions = [ex for ex in self.explosions if ex.t < ex.ttl]
        if len(self.particles) > 420:
            self.particles = self.particles[-420:]

        # --- Wave Clear Check ---
        if alive_count == 0:
            self.score += 250 * self.wave
            self.hp = min(self.max_hp, self.hp + 25)
            self.armor = min(100, self.armor + 25)
            self.reserve[5] += 1
            self.grenades = min(5, self.grenades + 1)
            self.reserve[1] += 30
            self.reserve[2] += 7
            self.reserve[3] += 4
            self.bonus_flash = 0.65
            nxt = self.wave + 1
            self.load_wave(nxt)
            self.set_toast(
                f"WAVE {nxt - 1} CLEARED! (+{250 * (nxt - 1)} pts, +25 HP/Armor) -> Entering WAVE {nxt}: {self.map_name}!",
                4.2,
            )


# ---------------------------------------------------------------------------
# Floating TrueColor ANSI Menu Overlays (Title Screen, Pause Menu, Settings)
# ---------------------------------------------------------------------------
TITLE_LOGO = [
    "╔╦╗╔═╗╔╗╔╦╔═╔═╗╦ ╦  ╔═╗╔╦╗╦═╗╦╦╔═╔═╗  ╔═╗╔╦╗",
    "║║║║ ║║║║╠╩╗║╣ ╚╦╝  ╚═╗ ║ ╠╦╝║╠╩╗║╣    ╠╣ ║║",
    "╩ ╩╚═╝╝╚╝╩ ╩╚═╝ ╩   ╚═╝ ╩ ╩╚═╩╩ ╩╚═╝  ╚═╝═╩╝",
]


def build_menu_overlay(
    ui_state: str,
    sel_idx: int,
    cols: int,
    rows: int,
    game: ShooterGame,
    inp: RealTimeInput,
    hd_mgr: ConsoleHDManager,
    mode_idx: int,
    show_minimap: bool,
) -> Tuple[str, List[Tuple[int, int, int, int]]]:
    """
    Build ANSI cursor-positioned overlay string + clickable 0-based hitboxes (idx, row, c0, c1).
    Renders razor-sharp native Consolas UI boxes directly over the dimmed live 3D raycasted scene!
    """
    hitboxes: List[Tuple[int, int, int, int]] = []
    out_cmds: List[str] = []

    BG_PANEL = "\x1b[48;2;16;22;34m"
    BG_HDR = "\x1b[48;2;28;38;58m"
    BG_SEL = "\x1b[48;2;235;175;28m"
    FG_BORDER = "\x1b[38;2;90;185;235m"
    FG_GOLD = "\x1b[1;38;2;255;215;55m"
    FG_CYAN = "\x1b[1;38;2;95;235;255m"
    FG_TEXT = "\x1b[38;2;215;225;240m"
    FG_DIM = "\x1b[38;2;130;145;168m"
    FG_DARK = "\x1b[1;38;2;14;18;26m"

    def put(r0: int, c0: int, text: str) -> None:
        if 0 <= r0 < rows and c0 >= 0:
            out_cmds.append(f"\x1b[{r0 + 1};{c0 + 1}H{text}{RESET}")

    if ui_state == "TITLE":
        items = [
            "▶   P L A Y   M I S S I O N",
            "⚙   S E T T I N G S",
            "✖   Q U I T   T O   C M D",
        ]
        box_w = min(cols - 4, 48)
        box_h = 11
        show_logo = rows >= 22 and cols >= 52
        total_h = box_h + (5 if show_logo else 0)
        top_r = max(1, (rows - total_h) // 2)
        left_c = max(1, (cols - box_w) // 2)

        if show_logo:
            logo_c = max(1, (cols - 44) // 2)
            for li, lline in enumerate(TITLE_LOGO):
                put(top_r + li, logo_c, f"\x1b[1;38;2;255;{220 - li * 32};45;48;2;14;18;28m {lline} ")
            sub = "T A C T I C A L   3 D   C M D   S H O O T E R"
            put(top_r + 3, max(1, (cols - len(sub) - 2) // 2), f"{BG_PANEL}{FG_CYAN} {sub} ")
            top_r += 5

        inner = box_w - 2
        put(top_r, left_c, f"{BG_PANEL}{FG_BORDER}╔{'═' * inner}╗")
        hdr = "MAIN TERMINAL // SELECT OPERATION"
        put(top_r + 1, left_c, f"{BG_HDR}{FG_BORDER}║{FG_GOLD}{hdr.center(inner)}{FG_BORDER}║")
        put(top_r + 2, left_c, f"{BG_PANEL}{FG_BORDER}╠{'═' * inner}╣")
        put(top_r + 3, left_c, f"{BG_PANEL}{FG_BORDER}║{' ' * inner}║")

        for idx, label in enumerate(items):
            r_it = top_r + 4 + idx * 2
            is_sel = idx == sel_idx
            btn_txt = f" {label} ".center(inner - 4)
            if is_sel:
                row_s = f"{BG_PANEL}{FG_BORDER}║  {BG_SEL}{FG_DARK}{btn_txt}{BG_PANEL}{FG_BORDER}  ║"
            else:
                row_s = f"{BG_PANEL}{FG_BORDER}║  {BG_HDR}{FG_TEXT}{btn_txt}{BG_PANEL}{FG_BORDER}  ║"
            put(r_it, left_c, row_s)
            hitboxes.append((idx, r_it, left_c + 2, left_c + box_w - 3))
            if idx < len(items) - 1:
                put(r_it + 1, left_c, f"{BG_PANEL}{FG_BORDER}║{' ' * inner}║")

        hint = "[W/S or Mouse] Select   [Enter / Click] Confirm"
        put(top_r + 9, left_c, f"{BG_PANEL}{FG_BORDER}║{FG_DIM}{hint[:inner].center(inner)}{FG_BORDER}║")
        put(top_r + 10, left_c, f"{BG_PANEL}{FG_BORDER}╚{'═' * inner}╝")

    elif ui_state == "PAUSED":
        items = [
            "▶   R E S U M E   C O M B A T",
            "⚙   S E T T I N G S",
            "↻   R E S T A R T   W A V E  1",
            "⌂   T I T L E   S C R E E N",
            "✖   Q U I T   T O   C M D",
        ]
        box_w = min(cols - 4, 48)
        inner = box_w - 2
        box_h = 6 + len(items) * 2
        top_r = max(1, (rows - box_h) // 2)
        left_c = max(1, (cols - box_w) // 2)

        put(top_r, left_c, f"{BG_PANEL}{FG_BORDER}╔{'═' * inner}╗")
        hdr = f"OPERATION PAUSED  //  WAVE {game.wave}  (SCORE: {game.score})"
        put(top_r + 1, left_c, f"{BG_HDR}{FG_BORDER}║{FG_GOLD}{hdr[:inner].center(inner)}{FG_BORDER}║")
        put(top_r + 2, left_c, f"{BG_PANEL}{FG_BORDER}╠{'═' * inner}╣")
        put(top_r + 3, left_c, f"{BG_PANEL}{FG_BORDER}║{' ' * inner}║")

        for idx, label in enumerate(items):
            r_it = top_r + 4 + idx * 2
            is_sel = idx == sel_idx
            btn_txt = f" {label} ".center(inner - 4)
            if is_sel:
                row_s = f"{BG_PANEL}{FG_BORDER}║  {BG_SEL}{FG_DARK}{btn_txt}{BG_PANEL}{FG_BORDER}  ║"
            else:
                row_s = f"{BG_PANEL}{FG_BORDER}║  {BG_HDR}{FG_TEXT}{btn_txt}{BG_PANEL}{FG_BORDER}  ║"
            put(r_it, left_c, row_s)
            hitboxes.append((idx, r_it, left_c + 2, left_c + box_w - 3))
            put(r_it + 1, left_c, f"{BG_PANEL}{FG_BORDER}║{' ' * inner}║")

        hint = "[Esc / P] Resume   [W/S/Mouse] Select   [Enter/Click] OK"
        put(top_r + box_h - 2, left_c, f"{BG_PANEL}{FG_BORDER}║{FG_DIM}{hint[:inner].center(inner)}{FG_BORDER}║")
        put(top_r + box_h - 1, left_c, f"{BG_PANEL}{FG_BORDER}╚{'═' * inner}╝")

    elif ui_state == "SETTINGS":
        sens_bars = int(round((inp.sensitivity - 0.25) / 2.75 * 10))
        sens_bar_s = "█" * max(1, min(10, sens_bars)) + "░" * max(0, 10 - max(1, min(10, sens_bars)))
        rows_cfg = [
            ("Mouse Aiming", f"◄  {'ON' if inp.mouse_aim_pref else 'OFF':^5}  ►"),
            ("Mouse Sensitivity", f"◄ {sens_bar_s} {inp.sensitivity:4.2f}x ►"),
            ("Combat Difficulty", f"◄ {DIFFICULTIES[game.diff_idx][0]:^11} ►"),
            ("3D Render Mode", f"◄ {RENDER_MODES[mode_idx]:^18} ►"),
            ("CMD Pixel Font", f"◄ {hd_mgr.label:^18} ►"),
            ("Tactical Radar", f"◄  {'ON' if show_minimap else 'OFF':^5}  ►"),
            ("◄   B A C K", ""),
        ]
        box_w = min(cols - 4, 56)
        inner = box_w - 2
        box_h = 6 + len(rows_cfg) * 2
        top_r = max(1, (rows - box_h) // 2)
        left_c = max(1, (cols - box_w) // 2)

        put(top_r, left_c, f"{BG_PANEL}{FG_BORDER}╔{'═' * inner}╗")
        put(top_r + 1, left_c, f"{BG_HDR}{FG_BORDER}║{FG_GOLD}{'TACTICAL SETTINGS & GRAPHICS'.center(inner)}{FG_BORDER}║")
        put(top_r + 2, left_c, f"{BG_PANEL}{FG_BORDER}╠{'═' * inner}╣")
        put(top_r + 3, left_c, f"{BG_PANEL}{FG_BORDER}║{' ' * inner}║")

        for idx, (k_lbl, v_lbl) in enumerate(rows_cfg):
            r_it = top_r + 4 + idx * 2
            is_sel = idx == sel_idx
            if v_lbl:
                line_core = f" {k_lbl:<19} {v_lbl:>26} "
            else:
                line_core = f" {k_lbl} ".center(inner - 4)
            line_core = line_core[: inner - 4].ljust(inner - 4)
            if is_sel:
                row_s = f"{BG_PANEL}{FG_BORDER}║  {BG_SEL}{FG_DARK}{line_core}{BG_PANEL}{FG_BORDER}  ║"
            else:
                row_s = f"{BG_PANEL}{FG_BORDER}║  {BG_HDR}{FG_TEXT}{line_core}{BG_PANEL}{FG_BORDER}  ║"
            put(r_it, left_c, row_s)
            hitboxes.append((idx, r_it, left_c + 2, left_c + box_w - 3))
            put(r_it + 1, left_c, f"{BG_PANEL}{FG_BORDER}║{' ' * inner}║")

        hint = "[A/D or Left/Right or Click] Adjust   [Esc] Back"
        put(top_r + box_h - 2, left_c, f"{BG_PANEL}{FG_BORDER}║{FG_DIM}{hint[:inner].center(inner)}{FG_BORDER}║")
        put(top_r + box_h - 1, left_c, f"{BG_PANEL}{FG_BORDER}╚{'═' * inner}╝")

    return "".join(out_cmds), hitboxes


# ---------------------------------------------------------------------------
# Main Loop
# ---------------------------------------------------------------------------
def main() -> None:
    orig_in_state = setup_console()
    hd_mgr = ConsoleHDManager()

    args = {a.lower() for a in sys.argv[1:]}
    if "--extreme" in args:
        hd_mgr.set_conhost_preset(3)
    elif "--ultra" in args:
        hd_mgr.set_conhost_preset(2)
    elif "--hd" in args:
        hd_mgr.set_conhost_preset(1)

    sys.stdout.write("\x1b[?25l\x1b[2J\x1b[HBaking 3D Monkey Guerillas, Weapons, Reload Animations & Arenas...")
    sys.stdout.flush()

    wall_tex = build_wall_textures()
    sprites_db = build_enemy_sprites()
    viewmodels = build_viewmodel_sprites()
    game = ShooterGame(wall_tex, sprites_db, viewmodels)
    inp = RealTimeInput(start_mouse_look=("--no-mouse" not in args))

    mode_idx = 2 if os.environ.get("WT_SESSION") else 0
    show_minimap = True

    # UI States: "TITLE" (Title Screen), "PLAYING", "PAUSED" (Pause Menu), "SETTINGS"
    ui_state = "PLAYING" if "--play" in args else "TITLE"
    settings_return = "TITLE"
    menu_sel = 0
    menu_hitboxes: List[Tuple[int, int, int, int]] = []
    last_hover_cell: Optional[Tuple[int, int]] = None
    title_cam_t = 0.0

    inp.set_cursor_lock(ui_state == "PLAYING" and inp.mouse_aim_pref)

    if "--headless-test" in args:
        rgb = render_3d_viewport(
            game.grid,
            game.wall_tex,
            game.floor_tint,
            game.ceil_tint,
            game.px,
            game.py,
            0.52,
            game.yaw,
            game.pitch,
            0.66,
            0.0,
            160,
            72,
            2.0,
            game.enemies,
            game.pickups,
            game.projectiles,
            game.particles,
            game.sprites_db,
            game.viewmodels[game.wpn_idx][0],
            (0, 0),
            False,
            0.0,
            False,
            0.0,
            0.0,
            True,
        )
        _ = encode_dual_axis_2x2(rgb)
        _ = build_menu_overlay("TITLE", 0, 100, 34, game, inp, hd_mgr, 0, True)
        _ = build_menu_overlay("PAUSED", 0, 100, 34, game, inp, hd_mgr, 0, True)
        _ = build_menu_overlay("SETTINGS", 0, 100, 34, game, inp, hd_mgr, 0, True)
        game.fire_weapon()
        game.do_melee(heavy=True)
        game.throw_grenade()
        game.switch_weapon(5)
        game.fire_weapon()
        game.start_reload()
        game.update(0.05, 1.0, 0.5, False)
        sys.stdout.write(
            f"{RESET}\x1b[?25hHeadless 3D Shooter test OK! Weapons: {len(game.viewmodels)} | Barrels: {len(game.barrels)} | Projectiles: {len(game.projectiles)}\n"
        )
        return

    sys.stdout.write("\x1b[2J\x1b[H")
    sys.stdout.flush()

    last_size = (0, 0)
    last_time = time.perf_counter()
    fps_smooth = 45.0

    def enter_state(new_state: str) -> None:
        nonlocal ui_state, menu_sel
        ui_state = new_state
        menu_sel = 0
        inp.set_cursor_lock(ui_state == "PLAYING" and inp.mouse_aim_pref)

    def adjust_setting(idx: int, step: int) -> bool:
        """Adjust setting row `idx` by `step` (-1 or +1). Returns True if leaving Settings."""
        nonlocal mode_idx, show_minimap
        if idx == 0:
            inp.mouse_aim_pref = not inp.mouse_aim_pref
        elif idx == 1:
            inp.sensitivity = max(0.25, min(3.00, round(inp.sensitivity + 0.15 * step, 2)))
        elif idx == 2:
            game.diff_idx = (game.diff_idx + step) % len(DIFFICULTIES)
        elif idx == 3:
            mode_idx = (mode_idx + step) % len(RENDER_MODES)
            sys.stdout.write("\x1b[2J")
        elif idx == 4:
            hd_mgr.cycle()
            sys.stdout.write("\x1b[2J")
        elif idx == 5:
            show_minimap = not show_minimap
        elif idx == 6:
            enter_state(settings_return)
            return True
        return False

    try:
        while True:
            now = time.perf_counter()
            dt = min(0.08, max(0.001, now - last_time))
            last_time = now
            fps_smooth = fps_smooth * 0.88 + (1.0 / dt) * 0.12

            term = shutil.get_terminal_size((120, 38))
            cols = max(48, term.columns - 1)
            rows = max(18, term.lines - 3)

            if (cols, rows) != last_size:
                sys.stdout.write("\x1b[2J")
                last_size = (cols, rows)

            events, imp, wheel_steps = inp.drain_events()
            m_dyaw, m_dpit, lmb_down, lmb_click, rmb_click, mmb_click = inp.poll_mouse()

            # ===============================================================
            # MENU STATES: TITLE SCREEN, PAUSE MENU & SETTINGS
            # ===============================================================
            if ui_state != "PLAYING":
                inp.set_cursor_lock(False)
                n_items = 3 if ui_state == "TITLE" else (5 if ui_state == "PAUSED" else 7)

                if wheel_steps != 0:
                    menu_sel = (menu_sel + (1 if wheel_steps > 0 else -1)) % n_items

                # Mouse Hover & Left-Click Hit-Testing on Menu Buttons
                m_cell = inp.get_menu_cell(cols, rows + 3)
                hovered_box: Optional[Tuple[int, int, int, int]] = None
                if m_cell is not None:
                    mc, mr = m_cell
                    for hb in menu_hitboxes:
                        if hb[1] == mr and hb[2] <= mc <= hb[3]:
                            hovered_box = hb
                            if m_cell != last_hover_cell:
                                menu_sel = hb[0]
                            break
                    last_hover_cell = m_cell

                activate_sel = False
                if lmb_click and hovered_box is not None:
                    menu_sel = hovered_box[0]
                    if ui_state == "SETTINGS" and menu_sel < 6 and m_cell is not None:
                        mid_c = (hovered_box[2] + hovered_box[3]) // 2
                        adjust_setting(menu_sel, -1 if m_cell[0] < mid_c else 1)
                    else:
                        activate_sel = True

                for ev in events:
                    if ev == "nav_up":
                        menu_sel = (menu_sel - 1) % n_items
                    elif ev == "nav_down":
                        menu_sel = (menu_sel + 1) % n_items
                    elif ev == "nav_left" and ui_state == "SETTINGS":
                        adjust_setting(menu_sel, -1)
                    elif ev == "nav_right" and ui_state == "SETTINGS":
                        adjust_setting(menu_sel, 1)
                    elif ev == "fire_tap":
                        activate_sel = True
                    elif ev == "esc":
                        if ui_state == "SETTINGS":
                            enter_state(settings_return)
                        elif ui_state == "PAUSED":
                            enter_state("PLAYING")
                        elif ui_state == "TITLE":
                            return
                    elif ev == "p" and ui_state == "PAUSED":
                        enter_state("PLAYING")

                if activate_sel:
                    if ui_state == "TITLE":
                        if menu_sel == 0:  # PLAY
                            game.restart()
                            enter_state("PLAYING")
                        elif menu_sel == 1:  # SETTINGS
                            settings_return = "TITLE"
                            enter_state("SETTINGS")
                        elif menu_sel == 2:  # QUIT
                            return
                    elif ui_state == "PAUSED":
                        if menu_sel == 0:  # RESUME
                            enter_state("PLAYING")
                        elif menu_sel == 1:  # SETTINGS
                            settings_return = "PAUSED"
                            enter_state("SETTINGS")
                        elif menu_sel == 2:  # RESTART
                            game.restart()
                            enter_state("PLAYING")
                        elif menu_sel == 3:  # TITLE SCREEN
                            enter_state("TITLE")
                        elif menu_sel == 4:  # QUIT
                            return
                    elif ui_state == "SETTINGS":
                        adjust_setting(menu_sel, 1)

                if ui_state == "TITLE":
                    title_cam_t += dt

            # ===============================================================
            # ACTIVE GAMEPLAY STATE
            # ===============================================================
            else:
                fire_tap = False
                if wheel_steps != 0:
                    nxt_w = (game.wpn_idx + (1 if wheel_steps > 0 else -1)) % len(WEAPONS_DEF)
                    game.switch_weapon(nxt_w)

                for ev in events:
                    if ev in ("esc", "p"):
                        enter_state("PAUSED")
                        break
                    elif ev == "x":
                        return
                    elif ev == "tab":
                        on = inp.toggle_mouse_look()
                        inp.mouse_aim_pref = on
                        game.set_toast(
                            f"[Tab] Mouse Lock: {'CAPTURED (360° Aim + Click Fire)' if on else 'RELEASED (Cursor Free)'}",
                            2.8,
                        )
                    elif ev in ("[", "-"):
                        inp.sensitivity = max(0.25, round(inp.sensitivity - 0.15, 2))
                        game.set_toast(f"Mouse Sensitivity: {inp.sensitivity:.2f}x", 1.6)
                    elif ev in ("]", "=", "+"):
                        inp.sensitivity = min(3.00, round(inp.sensitivity + 0.15, 2))
                        game.set_toast(f"Mouse Sensitivity: {inp.sensitivity:.2f}x", 1.6)
                    elif ev == "fire_tap":
                        fire_tap = True
                    elif ev in ("1", "2", "3", "4", "5", "6"):
                        game.switch_weapon(int(ev) - 1)
                    elif ev == "v":
                        game.do_melee(heavy=False, quick=True)
                    elif ev == "g":
                        game.throw_grenade()
                    elif ev == "r":
                        game.start_reload()
                    elif ev == "z":
                        if game.wpn_idx == 4:
                            game.do_melee(heavy=True)
                        else:
                            game.scoped = not game.scoped
                            game.set_toast(f"[Z] Optical Zoom Scope: {'2.4x ON' if game.scoped else 'OFF'}", 1.5)
                    elif ev == "m":
                        mode_idx = (mode_idx + 1) % len(RENDER_MODES)
                        sys.stdout.write("\x1b[2J")
                        game.set_toast(f"[M] Render Mode: {RENDER_MODES[mode_idx]}", 2.2)
                    elif ev == "f":
                        msg = hd_mgr.cycle()
                        sys.stdout.write("\x1b[2J")
                        game.set_toast(msg, 3.2)
                    elif ev == "o":
                        if launch_dedicated_conhost_hd():
                            game.set_toast("[O] Launched dedicated Ultra-HD cmd.exe window!", 3.0)
                    elif ev == "b":
                        show_minimap = not show_minimap
                        game.set_toast(f"[B] Tactical Radar: {'ON' if show_minimap else 'OFF'}", 1.6)
                    elif ev == "n":
                        game.restart()

                if ui_state == "PLAYING":
                    focused = inp.is_focused()
                    move_fwd = 0.0
                    move_str = 0.0
                    turn_yaw = 0.0
                    turn_pit = 0.0
                    sprint = False
                    fire_held = False

                    if focused:
                        if inp.vk_down(ord("W")):
                            move_fwd += 1.0
                        if inp.vk_down(ord("S")):
                            move_fwd -= 1.0
                        if inp.vk_down(ord("A")):
                            move_str -= 1.0
                        if inp.vk_down(ord("D")):
                            move_str += 1.0
                        if inp.vk_down(inp.VK_LEFT) or inp.vk_down(ord("Q")) or inp.vk_down(ord("J")):
                            turn_yaw -= 1.0
                        if inp.vk_down(inp.VK_RIGHT) or inp.vk_down(ord("E")) or inp.vk_down(ord("L")):
                            turn_yaw += 1.0
                        if inp.vk_down(inp.VK_UP) or inp.vk_down(ord("I")):
                            turn_pit += 1.0
                        if inp.vk_down(inp.VK_DOWN) or inp.vk_down(ord("K")):
                            turn_pit -= 1.0
                        sprint = inp.vk_down(inp.VK_SHIFT)
                        fire_held = inp.vk_down(inp.VK_SPACE) or inp.vk_down(inp.VK_RETURN)
                    else:
                        move_fwd = imp["fwd"] * 2.5
                        move_str = imp["str"] * 2.5
                        turn_yaw = imp["yaw"] * 2.2
                        turn_pit = imp["pit"] * 1.8

                    if rmb_click:
                        if game.wpn_idx == 4:
                            game.do_melee(heavy=True)
                        elif game.wpn_idx == 5:
                            game.throw_grenade()
                        else:
                            game.scoped = not game.scoped
                            game.set_toast(f"[R-Click] Optical Scope: {'2.4x ON' if game.scoped else 'OFF'}", 1.4)
                    if mmb_click:
                        game.start_reload()

                    aim_sens = 0.45 if game.scoped else 1.0
                    game.yaw = (game.yaw + (turn_yaw * 2.25 * dt + m_dyaw) * aim_sens) % (2.0 * math.pi)
                    game.pitch = max(-0.58, min(0.58, game.pitch + (turn_pit * 1.45 * dt + m_dpit) * aim_sens))

                    wdef = WEAPONS_DEF[game.wpn_idx]
                    if wdef.auto:
                        if fire_held or lmb_down or lmb_click or fire_tap:
                            game.fire_weapon()
                    else:
                        if lmb_click or fire_tap or fire_held or lmb_down:
                            game.fire_weapon()

                    game.update(dt, move_fwd, move_str, sprint)

            # ===============================================================
            # RENDER 3D VIEWPORT + 5-STAGE RELOAD ANIMATION + UI OVERLAYS
            # ===============================================================
            if mode_idx == 0:
                sub_w, sub_h, x_aspect = cols * 2, rows * 2, 2.0
            elif mode_idx == 1:
                sub_w, sub_h, x_aspect = cols, rows * 2, 1.0
            elif mode_idx == 2:
                sub_w, sub_h, x_aspect = cols * 2, rows * 2, 2.0
            else:
                sub_w, sub_h, x_aspect = cols, rows, 2.0

            in_title_bg = ui_state == "TITLE" or (ui_state == "SETTINGS" and settings_return == "TITLE")
            if in_title_bg:
                cam_px = 2.4 + 0.65 * math.cos(title_cam_t * 0.45)
                cam_py = 2.4 + 0.55 * math.sin(title_cam_t * 0.45)
                cam_pz = 0.55 + 0.03 * math.sin(title_cam_t * 1.1)
                cam_yaw = 0.75 + 0.48 * math.sin(title_cam_t * 0.32)
                cam_pit = 0.04 * math.cos(title_cam_t * 0.5)
                vm_to_draw = None
                bob_px_x, bob_px_y = 0, 0
            else:
                cam_px, cam_py = game.px, game.py
                cam_pz = 0.52 + 0.024 * math.sin(game.walk_phase)
                cam_yaw, cam_pit = game.yaw, game.pitch
                if game.shake > 0.01:
                    cam_yaw += math.sin(now * 47.0) * 0.032 * game.shake
                    cam_pit = max(-0.62, min(0.62, cam_pit + math.cos(now * 53.0) * 0.028 * game.shake))

                vm_idle, vm_fire, vm_reloads = game.viewmodels[game.wpn_idx]
                bob_px_x = int(math.cos(game.walk_phase * 0.5) * sub_w * 0.015)
                bob_px_y = int(abs(math.sin(game.walk_phase)) * sub_h * 0.025 + game.recoil * sub_h * 0.08)

                if game.melee_timer > 0.0:
                    # Active 3D Knife Slash or Heavy Forward Stab Lunge (works for [5] Knife AND [V] Quick-Melee!)
                    _, k_slash, k_anims = game.viewmodels[4]
                    m_prog = 1.0 - (game.melee_timer / max(0.01, game.melee_dur))
                    arc = math.sin(m_prog * math.pi)
                    if game.melee_heavy:
                        vm_to_draw = k_anims[0]
                        bob_px_x -= int(arc * sub_w * 0.08)
                        bob_px_y -= int(arc * sub_h * 0.09)
                    else:
                        vm_to_draw = k_slash
                        bob_px_x -= int(m_prog * sub_w * 0.22)
                        bob_px_y += int((m_prog - 0.3) * sub_h * 0.08)
                elif game.wpn_idx == 4 and game.inspect_timer > 0.0:
                    # CS2 3D Knife Spin / Flip Inspect on [R]!
                    _, _, k_anims = game.viewmodels[4]
                    i_prog = max(0.0, min(0.999, 1.0 - game.inspect_timer / 1.6))
                    spin_frames = k_anims[1:]
                    vm_to_draw = spin_frames[min(len(spin_frames) - 1, int(i_prog * len(spin_frames)))]
                elif game.reload_timer > 0.0:
                    wdef_r = WEAPONS_DEF[game.wpn_idx]
                    r_prog = max(0.0, min(0.999, 1.0 - game.reload_timer / max(0.01, wdef_r.reload_time)))
                    n_rf = len(vm_reloads)
                    rf_idx = min(n_rf - 1, int(r_prog * n_rf))
                    loc_t = (r_prog * n_rf) - rf_idx
                    vm_to_draw = vm_reloads[rf_idx]
                    # Smooth kinematic accents synced with each 3D reload keyframe!
                    if rf_idx == 0:  # Tilt & grab mag
                        bob_px_y += int((1.0 - loc_t) * sub_h * 0.03)
                    elif rf_idx == 1:  # Pull empty mag out
                        bob_px_y += int(math.sin(loc_t * math.pi) * sub_h * 0.05)
                    elif rf_idx == 2:  # Align fresh mag
                        bob_px_y += int((1.0 - loc_t) * sub_h * 0.035)
                    elif rf_idx == 3:  # Sharp upward mag-slap jolt!
                        bob_px_y -= int(math.sin(loc_t * math.pi) * sub_h * 0.045)
                    else:  # Rack slide / bolt / pump back & snap to ready!
                        bob_px_x += int(math.sin(loc_t * math.pi) * sub_w * 0.024)
                        bob_px_y += int(math.sin(loc_t * math.pi) * sub_h * 0.028)
                else:
                    vm_to_draw = vm_fire if game.muzzle_timer > 0.0 else vm_idle

            fov_scale = 0.28 if (game.scoped and not in_title_bg) else 0.68
            blast_glow = 1.35 if any(ex.t < 0.22 for ex in game.explosions) else 0.0
            dyn_light = max(1.0 if game.muzzle_timer > 0.0 else 0.0, blast_glow) if not in_title_bg else 0.0

            rgb = render_3d_viewport(
                grid=game.grid,
                wall_tex=game.wall_tex,
                floor_tint=game.floor_tint,
                ceil_tint=game.ceil_tint,
                px=cam_px,
                py=cam_py,
                pz=cam_pz,
                yaw=cam_yaw,
                pitch=cam_pit,
                fov_scale=fov_scale,
                muzzle_light=dyn_light,
                sub_w=sub_w,
                sub_h=sub_h,
                x_aspect=x_aspect,
                enemies=game.enemies,
                pickups=game.pickups,
                projectiles=game.projectiles,
                particles=game.particles,
                sprites_db=game.sprites_db,
                viewmodel_rgba=vm_to_draw,
                vm_offset=(bob_px_x, bob_px_y),
                scoped=(game.scoped and not in_title_bg),
                hitmarker_timer=0.0 if in_title_bg else game.hitmarker_timer,
                hitmarker_crit=game.hitmarker_crit,
                hurt_flash=0.0 if in_title_bg else game.hurt_flash,
                bonus_flash=0.0 if in_title_bg else game.bonus_flash,
                show_minimap=(show_minimap and ui_state == "PLAYING"),
                barrels=game.barrels,
                explosions=game.explosions,
            )

            # Dim live 3D background smoothly when Title / Pause / Settings menu is open
            if ui_state != "PLAYING":
                rgb = ((rgb.astype(np.uint16) * 40) // 100).astype(np.uint8)

            if mode_idx == 0:
                frame_str = encode_dual_axis_2x2(rgb)
            elif mode_idx == 1:
                frame_str = encode_halfblock(rgb)
            elif mode_idx == 2:
                frame_str = encode_quadrant_2x2(rgb)
            else:
                frame_str = encode_dense_ascii(rgb)

            if ui_state == "PLAYING" and now < game.toast_until and game.toast_msg:
                banner_txt = f" >> {game.toast_msg} "
                bg_c = "120;18;18" if game.game_over else "24;32;48"
                banner_ansi = f"\x1b[1;38;2;255;230;85;48;2;{bg_c}m{banner_txt[:cols]}\x1b[0m"
                nl = frame_str.find("\n")
                if nl != -1:
                    frame_str = banner_ansi + "\x1b[K" + frame_str[nl:]

            # --- 2-Line Tactical Combat HUD ---
            wdef = WEAPONS_DEF[game.wpn_idx]
            alive_e = sum(1 for e in game.enemies if e.hp > 0)
            hp_col = "\x1b[1;38;5;46m" if game.hp > 55 else ("\x1b[1;38;5;214m" if game.hp > 25 else "\x1b[1;38;5;196m")
            hp_bars = "█" * max(0, (game.hp + 9) // 10) + "░" * max(0, 10 - (game.hp + 9) // 10)
            res_txt = "INF" if wdef.infinite_reserve else f"{game.reserve[game.wpn_idx]:3d}"
            if game.wpn_idx == 4:
                ammo_state = "\x1b[1;38;5;51mMELEE (+24% SPD)"
            elif game.reload_timer > 0.0:
                ammo_state = "\x1b[1;38;5;214mRELOADING..."
            else:
                ammo_state = f"\x1b[1;38;5;226m{game.mags[game.wpn_idx]:2d}\x1b[38;5;245m/{res_txt}"
            ml_tag = "\x1b[38;5;51m[MOUSE:LOCKED]" if inp.mouse_look else "\x1b[38;5;214m[MOUSE:FREE]"

            if ui_state == "TITLE":
                hud1 = (
                    f" \x1b[1;38;5;220mMONKEY STRIKE 3D\x1b[0m | \x1b[38;5;51m{RENDER_MODES[mode_idx]} ({sub_w}x{sub_h})\x1b[0m | "
                    f"Difficulty: \x1b[38;5;214m{DIFFICULTIES[game.diff_idx][0]}\x1b[0m | \x1b[38;5;244m{fps_smooth:2.0f} FPS\x1b[0m"
                )
                hud2 = "\x1b[38;5;245m [W/S or Up/Down or Mouse] Navigate Menu   [Enter / Space / Left-Click] Select   [Esc] Quit\x1b[0m"
            else:
                hud1 = (
                    f" {hp_col}HP {hp_bars} {game.hp:3d}\x1b[0m \x1b[38;5;75mARM:{game.armor:3d}\x1b[0m | "
                    f"\x1b[1;38;5;220m[{game.wpn_idx + 1}] {wdef.short}\x1b[0m {ammo_state}\x1b[0m | "
                    f"\x1b[1;38;5;208mHE:{game.grenades}\x1b[0m | "
                    f"\x1b[1;38;5;208mW{game.wave}\x1b[0m \x1b[38;5;196mFoes:{alive_e:2d}\x1b[0m | "
                    f"\x1b[38;5;118mSCORE:{game.score:5d}\x1b[0m | "
                    f"\x1b[38;5;244m{fps_smooth:2.0f}FPS\x1b[0m"
                )
                hud2 = (
                    f"\x1b[38;5;245m [1-6]Gun/Knife/RPG [V]Melee [G]Grenade [LMB]Fire [RMB]Scope/Stab [R]Reload "
                    f"{ml_tag}\x1b[38;5;245m [Tab]Mouse [Esc]Pause\x1b[0m"
                )

            extra_overlay = ""
            if ui_state != "PLAYING":
                extra_overlay, menu_hitboxes = build_menu_overlay(
                    ui_state, menu_sel, cols, rows, game, inp, hd_mgr, mode_idx, show_minimap
                )
            elif game.reload_timer > 0.0:
                menu_hitboxes = []
                r_prog = max(0.0, min(1.0, 1.0 - game.reload_timer / max(0.01, wdef.reload_time)))
                if game.wpn_idx == 5:
                    stg_names = ["GRABBING PG-7V", "ALIGNING WARHEAD", "SPIGOT INSERT", "SEATING ROCKET", "PRIMER LOCKED"]
                elif game.wpn_idx == 2:
                    stg_names = ["GRABBING SHELL", "LOADING GATE", "SHELL INSERT", "TUBE LOCKED", "PUMP RACKING"]
                else:
                    stg_names = ["GRABBING MAG", "MAG EJECTED", "INSERTING MAG", "MAG LOCKED", "RACKING BOLT"]
                stg_lbl = stg_names[min(4, int(r_prog * 5))]
                filled = int(round(r_prog * 12))
                bar_s = "█" * filled + "░" * (12 - filled)
                rl_txt = f" ↻ {stg_lbl} [{bar_s}] {int(r_prog * 100):2d}% "
                rl_r = min(rows - 2, rows // 2 + 3)
                rl_c = max(1, (cols - len(rl_txt)) // 2)
                extra_overlay = f"\x1b[{rl_r + 1};{rl_c + 1}H\x1b[1;38;2;255;220;65;48;2;20;26;38m{rl_txt}{RESET}"
            else:
                menu_hitboxes = []

            # Position cursor cleanly at bottom after drawing frame + HUD + any floating menu/reload overlay
            end_pos = f"\x1b[{rows + 2};1H"
            sys.stdout.write(f"\x1b[H{frame_str}\n{hud1}\x1b[K\n{hud2}\x1b[K{extra_overlay}{end_pos}")
            sys.stdout.flush()

            elapsed = time.perf_counter() - now
            sleep_for = (1.0 / 48.0) - elapsed
            if sleep_for > 0:
                time.sleep(sleep_for)

    except KeyboardInterrupt:
        pass
    finally:
        if orig_in_state is not None and os.name == "nt":
            try:
                ctypes.windll.kernel32.SetConsoleMode(orig_in_state[0], orig_in_state[1])
            except Exception:
                pass
        hd_mgr.restore()
        sys.stdout.write(f"{RESET}\x1b[?25h\x1b[2J\x1b[H")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
