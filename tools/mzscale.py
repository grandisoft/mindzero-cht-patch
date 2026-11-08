#!/usr/bin/env python
"""Mind Zero - automatic integer upscaler.

Architecture borrowed from Wurielle/auto-lossless-scaling:
  * a process watcher emits creation / deletion events
  * per-process profiles are applied right after the game window appears
  * an automation hook chain (before_scale / on_scale / after_scale) drives it
  * everything is torn down and restored when the game exits

Unlike auto-lossless-scaling this does NOT require the paid Lossless Scaling
app.  The scaling stage is implemented locally:

  MIND.exe renders natively at 960x544 into a small borderless window
      -> Windows Graphics Capture grabs that window by HWND
      -> GDI StretchBlt with COLORONCOLOR (nearest neighbour) blows it up
         by an exact integer factor onto a fullscreen borderless window

The 16:9 part of the source is 960x540, so screens that are exact multiples
(1920x1080 -> 2x, 3840x2160 -> 4x, 7680x4320 -> 8x) fill perfectly after
cropping just 4 source rows (2 top + 2 bottom): strict NxN pixel mapping,
no interpolation, no blur, no aspect distortion, no letterboxing.

Other resolutions have NO integer factor that both fills the screen and keeps
the whole picture (2560x1440 is 4/3 of 1080p).  'fit' mode (default) steps the
factor down and centres the intact frame with black bars; 'fill' mode keeps
the larger factor and fills the screen by cropping the source instead.  See
fit_mode / max_crop_ratio in mzscale.json.

Usage:
  python mzscale.py run      watch for MIND.exe and scale automatically
  python mzscale.py once     scale an already running game once
  python mzscale.py test     launch the game, scale, quit after 15s
  python mzscale.py config   show the computed scaling plan
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import queue
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.abspath(os.path.join(HERE, '..'))
GAME = os.path.abspath(os.path.join(WORK, '..'))
CONFIG_PATH = os.path.join(HERE, 'mzscale.json')
LOG_PATH = os.path.join(WORK, 'mzscale.log')

# ---------------------------------------------------------------- Win32 ----
u32 = ctypes.windll.user32
gdi = ctypes.windll.gdi32
ker = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    u32.SetProcessDPIAware()

HWND = wt.HWND
HDC = wt.HDC
HBITMAP = wt.HBITMAP
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, ctypes.c_uint, WPARAM, LPARAM)

GWL_STYLE = -16
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_LAYERED = 0x00080000
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
PM_REMOVE = 0x0001
SRCCOPY = 0x00CC0020
COLORONCOLOR = 3
DIB_RGB_COLORS = 0
BI_RGB = 0

WM_DESTROY = 0x0002
WM_ERASEBKGND = 0x0014
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_RBUTTONDBLCLK = 0x0206
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MBUTTONDBLCLK = 0x0209
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020D
MOUSE_MESSAGES = {
    WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK,
    WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK,
    WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MBUTTONDBLCLK,
    WM_MOUSEWHEEL, WM_XBUTTONDOWN, WM_XBUTTONUP,
}


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ('biSize', wt.DWORD), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
        ('biPlanes', wt.WORD), ('biBitCount', wt.WORD), ('biCompression', wt.DWORD),
        ('biSizeImage', wt.DWORD), ('biXPelsPerMeter', ctypes.c_long),
        ('biYPelsPerMeter', ctypes.c_long), ('biClrUsed', wt.DWORD),
        ('biClrImportant', wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [('bmiHeader', BITMAPINFOHEADER), ('bmiColors', wt.DWORD * 3)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ('style', ctypes.c_uint), ('lpfnWndProc', WNDPROC),
        ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int),
        ('hInstance', wt.HINSTANCE), ('hIcon', wt.HICON), ('hCursor', wt.HICON),
        ('hbrBackground', wt.HBRUSH), ('lpszMenuName', wt.LPCWSTR),
        ('lpszClassName', wt.LPCWSTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ('hwnd', HWND), ('message', ctypes.c_uint), ('wParam', WPARAM),
        ('lParam', LPARAM), ('time', wt.DWORD), ('pt', wt.POINT),
        ('lPrivate', wt.DWORD),
    ]


class RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


# Full argtypes are essential: without them ctypes truncates 64-bit HWNDs
# to 32-bit ints and the whole thing crashes on x64.
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
u32.CreateWindowExW.restype = HWND
u32.DefWindowProcW.argtypes = [HWND, ctypes.c_uint, WPARAM, LPARAM]
u32.DefWindowProcW.restype = LRESULT
u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
u32.RegisterClassW.restype = wt.ATOM
u32.GetWindowLongW.argtypes = [HWND, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_long
u32.SetWindowLongW.argtypes = [HWND, ctypes.c_int, ctypes.c_long]
u32.SetWindowLongW.restype = ctypes.c_long
u32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, ctypes.c_uint]
u32.SetWindowPos.restype = ctypes.c_bool
u32.PostMessageW.argtypes = [HWND, ctypes.c_uint, WPARAM, LPARAM]
u32.IsWindowVisible.argtypes = [HWND]
u32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wt.DWORD)]
u32.GetClassNameW.argtypes = [HWND, wt.LPWSTR, ctypes.c_int]
u32.GetWindowTextW.argtypes = [HWND, wt.LPWSTR, ctypes.c_int]
u32.GetWindowTextLengthW.argtypes = [HWND]
u32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(RECT)]
u32.SetForegroundWindow.argtypes = [HWND]
u32.DestroyWindow.argtypes = [HWND]
u32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), HWND, ctypes.c_uint,
                             ctypes.c_uint, ctypes.c_uint]
u32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
u32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
u32.PostQuitMessage.argtypes = [ctypes.c_int]
u32.GetForegroundWindow.restype = HWND
u32.ShowWindow.argtypes = [HWND, ctypes.c_int]
u32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
u32.mouse_event.argtypes = [wt.DWORD, ctypes.c_int, ctypes.c_int, wt.DWORD, ctypes.c_size_t]
u32.EnumWindows.restype = ctypes.c_bool
ker.GetModuleHandleW.argtypes = [wt.LPCWSTR]
ker.GetModuleHandleW.restype = wt.HINSTANCE
gdi.CreateCompatibleDC.argtypes = [HDC]
gdi.CreateCompatibleDC.restype = HDC
gdi.CreateDIBSection.argtypes = [HDC, ctypes.POINTER(BITMAPINFO), ctypes.c_uint,
                                 ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi.CreateDIBSection.restype = HBITMAP
gdi.SelectObject.argtypes = [HDC, wt.HGDIOBJ]
gdi.SelectObject.restype = wt.HGDIOBJ
gdi.StretchBlt.argtypes = [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wt.DWORD]
gdi.StretchBlt.restype = ctypes.c_bool
gdi.SetStretchBltMode.argtypes = [HDC, ctypes.c_int]
gdi.DeleteDC.argtypes = [HDC]
gdi.DeleteObject.argtypes = [wt.HGDIOBJ]
u32.GetDC.argtypes = [HWND]
u32.GetDC.restype = HDC
u32.ReleaseDC.argtypes = [HWND, HDC]

EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, HWND, LPARAM)
u32.EnumWindows.argtypes = [EnumWindowsProc, LPARAM]


# --------------------------------------------------------------- helpers ---
def log(msg):
    line = '[%s] %s' % (time.strftime('%H:%M:%S'), msg)
    print(line, flush=True)
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write('[%s] %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))
    except Exception:
        pass


def load_config():
    with open(CONFIG_PATH, encoding='utf-8') as f:
        return json.load(f)


def enum_game_windows(pid, class_name, title):
    found = []

    def cb(hwnd, _):
        wpid = wt.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value != pid or not u32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(hwnd, buf, 256)
        if class_name and buf.value != class_name:
            return True
        n = u32.GetWindowTextLengthW(hwnd)
        tbuf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, tbuf, n + 1)
        if title and title not in tbuf.value:
            return True
        found.append(hwnd)
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    return found


def window_rect(hwnd):
    r = RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def set_window(hwnd, x, y, w, h, borderless=True):
    if borderless:
        style = u32.GetWindowLongW(hwnd, GWL_STYLE)
        u32.SetWindowLongW(hwnd, GWL_STYLE,
                           (style & ~(WS_CAPTION | WS_THICKFRAME)) | WS_POPUP)
    flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW
    if borderless:
        flags |= SWP_FRAMECHANGED
    u32.SetWindowPos(hwnd, None, x, y, w, h, flags)


def display_size(monitor_index=0):
    """Return (left, top, width, height) of the requested monitor."""
    # SM_XVIRTUALSCREEN / SM_CXVIRTUALSCREEN for the virtual desktop fallback
    if monitor_index == 0:
        return (0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1))
    # Additional monitors via EnumDisplayMonitors is overkill here; use the
    # virtual desktop offset as a sensible default for secondary displays.
    vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
    vw, vh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
    return (vx + vw - u32.GetSystemMetrics(0), vy, u32.GetSystemMetrics(0),
            u32.GetSystemMetrics(1))


def _geometry(sw, sh, dw, dh, scale):
    """Integer-scale geometry plus the fraction of source pixels it cuts."""
    vis_w = max(1, min(dw // scale, sw))
    vis_h = max(1, min(dh // scale, sh))
    crop = ((sw - vis_w) // 2, (sh - vis_h) // 2)
    dst = (vis_w * scale, vis_h * scale)
    offset = ((dw - dst[0]) // 2, (dh - dst[1]) // 2)
    loss = max((sw - vis_w) / sw, (sh - vis_h) / sh)
    return (vis_w, vis_h, crop, dst, offset), loss


def compute_plan(cfg):
    sw, sh = cfg['source_width'], cfg['source_height']
    mx, my, dw, dh = display_size(cfg.get('monitor', 0))
    manual = int(cfg.get('scale') or 0)
    fit_mode = cfg.get('fit_mode', 'fit')
    max_crop = float(cfg.get('max_crop_ratio', 0.02))
    if manual:
        scale = manual
    else:
        # Smallest integer factor whose full frame covers the screen.
        scale = max(1, math.ceil(max(dw / sw, dh / sh)))
        if fit_mode == 'fit':
            # Only screens that are exact multiples of 960x540 (1080p, 4K, 8K)
            # can be filled losslessly.  On 1440p / 720p / ultrawide, step the
            # factor down until the crop stays within max_crop_ratio, then
            # centre the intact frame with black bars instead of cutting HUD.
            while scale > 1:
                _, loss = _geometry(sw, sh, dw, dh, scale)
                if loss <= max_crop:
                    break
                scale -= 1
    (vis_w, vis_h, crop, dst, offset), loss = _geometry(sw, sh, dw, dh, scale)
    return dict(source=(sw, sh), scale=scale, monitor=(mx, my, dw, dh),
                crop=crop, visible=(vis_w, vis_h), dest=dst, offset=offset,
                full=(sw * scale, sh * scale),
                overscan=(sw * scale - dw, sh * scale - dh),
                crop_ratio=loss, fit_mode=fit_mode, max_crop_ratio=max_crop)


# ---------------------------------------------------------- output window ---
STATE = {
    'game_hwnd': None, 'plan': None, 'cfg': None,
    'stop': False, 'wndproc': None,
}


def wnd_proc(hwnd, msg, wparam, lparam):
    if msg == WM_DESTROY:
        # Deliberately no PostQuitMessage here: the scaler is a long-running
        # watcher and must keep serving later game launches.  A stray WM_QUIT
        # would poison the next session's message pump.
        return 0
    if msg == WM_ERASEBKGND:
        return 1
    if msg in MOUSE_MESSAGES and STATE['cfg'] and STATE['cfg'].get('forward_mouse', True):
        gh = STATE['game_hwnd']
        plan = STATE['plan']
        if gh and plan:
            scale = plan['scale']
            cx, cy = plan['crop']
            ox, oy = plan['offset']
            x = ctypes.c_int16(lparam & 0xFFFF).value
            y = ctypes.c_int16((lparam >> 16) & 0xFFFF).value
            gx = cx + (x - ox) // scale
            gy = cy + (y - oy) // scale
            gx = max(0, min(plan['source'][0] - 1, gx))
            gy = max(0, min(plan['source'][1] - 1, gy))
            mode = STATE['cfg'].get('mouse_forward_mode', 'postmessage')
            if mode == 'sendinput':
                # Some games read the cursor through RawInput/DirectInput and
                # ignore posted WM_* messages.  Move the real cursor instead.
                mx, my, _, _ = plan['monitor']
                u32.SetCursorPos(mx + gx, my + gy)
                buttons = {
                    WM_LBUTTONDOWN: 0x0002, WM_LBUTTONUP: 0x0004,
                    WM_RBUTTONDOWN: 0x0008, WM_RBUTTONUP: 0x0010,
                    WM_MBUTTONDOWN: 0x0020, WM_MBUTTONUP: 0x0040,
                }
                flag = buttons.get(msg)
                if flag:
                    u32.mouse_event(flag, 0, 0, 0, 0)
            else:
                new_lparam = ((gy & 0xFFFF) << 16) | (gx & 0xFFFF)
                u32.PostMessageW(gh, msg, wparam, new_lparam)
            return 0
    return u32.DefWindowProcW(hwnd, msg, wparam, lparam)


class OutputWindow:
    """Fullscreen borderless window that displays the nearest-neighbour frame."""

    CLASS = 'MZScaleOutput'

    def __init__(self, plan, cfg):
        self.plan = plan
        self.cfg = cfg
        self.hwnd = None
        self.memdc = None
        self.bitmap = None
        self.bits = None
        self.old = None
        self._registered = False
        STATE['game_hwnd'] = cfg.get('_game_hwnd')
        STATE['plan'] = plan
        STATE['cfg'] = cfg
        STATE['wndproc'] = WNDPROC(wnd_proc)  # keep alive

    def create(self):
        hinst = ker.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = STATE['wndproc']
        wc.hInstance = hinst
        wc.lpszClassName = self.CLASS
        wc.hCursor = None
        wc.hbrBackground = None
        if not u32.RegisterClassW(ctypes.byref(wc)):
            # already registered (multiple game launches in one process)
            pass
        self._registered = True
        mx, my, dw, dh = self.plan['monitor']
        ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.hwnd = u32.CreateWindowExW(ex, self.CLASS, 'Mind Zero - Integer Scale',
                                        WS_POPUP | WS_VISIBLE,
                                        mx, my, dw, dh, None, None, hinst, None)
        if not self.hwnd:
            raise RuntimeError('CreateWindowExW failed (%d)' % ctypes.get_last_error())
        # WS_EX_TOPMOST is already set at creation time; no need to re-assert it.

        sw, sh = self.plan['source']
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = sw
        bmi.bmiHeader.biHeight = -sh          # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        screen_dc = u32.GetDC(None)
        self.memdc = gdi.CreateCompatibleDC(screen_dc)
        self.bitmap = gdi.CreateDIBSection(screen_dc, ctypes.byref(bmi),
                                           DIB_RGB_COLORS, ctypes.byref(bits),
                                           None, 0)
        u32.ReleaseDC(None, screen_dc)
        if not self.bitmap or not bits.value:
            raise RuntimeError('CreateDIBSection failed')
        self.bits = bits.value
        self.old = gdi.SelectObject(self.memdc, self.bitmap)
        self.clear()
        log('输出窗口 %dx%d @(%d,%d) 已创建' % (dw, dh, mx, my))

    def clear(self):
        mx, my, dw, dh = self.plan['monitor']
        hdc = u32.GetDC(self.hwnd)
        gdi.SetStretchBltMode(hdc, COLORONCOLOR)
        # fill with black via a 1x1 stretch from a black pixel
        base = ctypes.c_void_p(self.bits)
        ctypes.memset(base, 0, self.plan['source'][0] * self.plan['source'][1] * 4)
        gdi.StretchBlt(hdc, 0, 0, dw, dh, self.memdc, 0, 0, 1, 1, SRCCOPY)
        u32.ReleaseDC(self.hwnd, hdc)

    def blit(self, arr):
        sw, sh = self.plan['source']
        n = sw * sh * 4
        base = ctypes.c_void_p(self.bits)
        if arr.nbytes != n:
            # WGC may pad rows; copy row by row
            for y in range(sh):
                ctypes.memmove(ctypes.c_void_p(self.bits + y * sw * 4),
                               ctypes.c_void_p(arr.ctypes.data + y * arr.strides[0]),
                               sw * 4)
        else:
            ctypes.memmove(base, ctypes.c_void_p(arr.ctypes.data), n)
        cx, cy = self.plan['crop']
        vw, vh = self.plan['visible']
        dstw, dsth = self.plan['dest']
        ox, oy = self.plan['offset']
        mx, my, dw, dh = self.plan['monitor']
        hdc = u32.GetDC(self.hwnd)
        gdi.SetStretchBltMode(hdc, COLORONCOLOR)
        if ox or oy:
            # letterbox bars
            gdi.StretchBlt(hdc, 0, 0, dw, dh, self.memdc, 0, 0, 1, 1, SRCCOPY)
        gdi.StretchBlt(hdc, ox, oy, dstw, dsth,
                       self.memdc, cx, cy, vw, vh, SRCCOPY)
        u32.ReleaseDC(self.hwnd, hdc)

    def pump(self):
        m = MSG()
        while u32.PeekMessageW(ctypes.byref(m), None, 0, 0, PM_REMOVE):
            if m.message == 0x0012:  # WM_QUIT
                STATE['stop'] = True
                return
            u32.TranslateMessage(ctypes.byref(m))
            u32.DispatchMessageW(ctypes.byref(m))

    def destroy(self):
        if self.hwnd:
            u32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.memdc:
            if self.old:
                gdi.SelectObject(self.memdc, self.old)
            gdi.DeleteDC(self.memdc)
            self.memdc = None
        if self.bitmap:
            gdi.DeleteObject(self.bitmap)
            self.bitmap = None
        log('输出窗口已关闭')


# ------------------------------------------------------------- WGC source ---
class FrameSource:
    def __init__(self, hwnd, cfg):
        self.hwnd = int(hwnd)
        self.cfg = cfg
        self.q = queue.Queue(maxsize=1)
        self.control = None
        self.count = 0
        self.stopped = False

    def start(self):
        import numpy as np
        from windows_capture import WindowsCapture, Frame, InternalCaptureControl

        cap = WindowsCapture(
            cursor_capture=bool(self.cfg.get('cursor_capture', False)),
            draw_border=False,
            minimum_update_interval=int(self.cfg.get('minimum_update_interval_ms', 16)),
            window_hwnd=self.hwnd,
        )
        self._cap = cap  # keep alive
        outer = self

        @cap.event
        def on_frame_arrived(frame: Frame, control: InternalCaptureControl):
            if outer.stopped:
                control.stop()
                return
            try:
                arr = np.ascontiguousarray(frame.frame_buffer).copy()
            except Exception:
                return
            if outer.q.full():
                try:
                    outer.q.get_nowait()
                except queue.Empty:
                    pass
            try:
                outer.q.put_nowait(arr)
            except queue.Full:
                pass
            outer.count += 1

        @cap.event
        def on_closed():
            outer.stopped = True

        self.control = cap.start_free_threaded()
        log('窗口捕获已启动 (HWND=%d)' % self.hwnd)

    def stop(self):
        self.stopped = True
        if self.control:
            try:
                self.control.stop()
            except Exception:
                pass
        log('窗口捕获已停止，共 %d 帧' % self.count)


# ------------------------------------------------------------ automation ----
class Automation:
    """Hook chain mirroring auto-lossless-scaling's automation hooks."""

    def __init__(self, cfg, pid, hwnd):
        self.cfg, self.pid, self.hwnd = cfg, pid, hwnd
        self.plan = compute_plan(cfg)
        self.win = None
        self.src = None
        self.original = None
        self.running = False

    def before_scale(self):
        self.original = (u32.GetWindowLongW(self.hwnd, GWL_STYLE),
                         window_rect(self.hwnd))
        sw, sh = self.plan['source']
        mx, my, _, _ = self.plan['monitor']
        set_window(self.hwnd, mx, my, sw, sh, borderless=True)
        delay = self.cfg.get('scale_delay_ms', 1800) / 1000.0
        if delay:
            time.sleep(delay)
        if self.cfg.get('keep_game_focus', True):
            u32.SetForegroundWindow(self.hwnd)
        log('游戏窗口已设为原生 %dx%d @(%d,%d)' % (sw, sh, mx, my))

    def on_scale(self):
        cfg = dict(self.cfg)
        cfg['_game_hwnd'] = self.hwnd
        self.win = OutputWindow(self.plan, cfg)
        self.win.create()
        self.src = FrameSource(self.hwnd, cfg)
        self.src.start()
        self.running = True
        s = self.plan
        log('缩放: %dx%d ×%d -> %dx%d (裁掉源 %d 行/列, 溢出 %s)' %
            (s['source'][0], s['source'][1], s['scale'],
             s['dest'][0], s['dest'][1], s['source'][1] - s['visible'][1],
             s['overscan']))

    def loop(self, alive):
        import psutil
        last_check = 0.0
        last_report = time.time()
        hide_on_blur = self.cfg.get('hide_when_unfocused', True)
        visible = True
        blur_count = 0
        while not STATE['stop']:
            self.win.pump()
            got = False
            try:
                arr = self.src.q.get_nowait()
                got = True
            except queue.Empty:
                pass
            if got and visible:
                try:
                    self.win.blit(arr)
                except Exception as ex:
                    log('绘制失败: %s' % ex)
                    break
            now = time.time()
            if now - last_check > 0.3:
                last_check = now
                if not alive():
                    log('游戏进程已退出')
                    break
                if hide_on_blur and self.win.hwnd:
                    focused = (u32.GetForegroundWindow() == self.hwnd)
                    blur_count = 0 if focused else blur_count + 1
                    # tolerate transient focus loss from overlays / notifications
                    want = focused or blur_count < 4
                    if want != visible:
                        u32.ShowWindow(self.win.hwnd, 5 if want else 0)
                        visible = want
                        log('输出窗口已%s' % ('显示' if want else '隐藏（游戏失焦）'))
            if self.cfg.get('verbose') and now - last_report > 10:
                last_report = now
                log('捕获 %d 帧' % self.src.count)
            if not got:
                time.sleep(0.002)

    def after_scale(self):
        self.running = False
        if self.src:
            self.src.stop()
        if self.win:
            self.win.destroy()
        if self.cfg.get('restore_on_exit', True) and self.original:
            style, rect = self.original
            x, y, w, h = rect
            u32.SetWindowLongW(self.hwnd, GWL_STYLE, style)
            u32.SetWindowPos(self.hwnd, None, x, y, w, h,
                             SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
            log('游戏窗口已恢复为 %dx%d' % (w, h))


class Window2xAutomation:
    """Lightweight mode: let the game itself upscale into a src*scale window."""

    def __init__(self, cfg, hwnd):
        self.cfg, self.hwnd = cfg, hwnd
        # This mode stretches the game window itself; always use the
        # screen-filling factor, independent of fit_mode.
        fill_cfg = dict(cfg)
        fill_cfg['fit_mode'] = 'fill'
        self.plan = compute_plan(fill_cfg)
        self.original = None

    def run(self, alive):
        self.original = (u32.GetWindowLongW(self.hwnd, GWL_STYLE),
                         window_rect(self.hwnd))
        fw, fh = self.plan['full']
        mx, my, dw, dh = self.plan['monitor']
        x = mx - (fw - dw) // 2
        y = my - (fh - dh) // 2
        set_window(self.hwnd, x, y, fw, fh, borderless=True)
        u32.SetForegroundWindow(self.hwnd)
        log('窗口模式: 游戏窗口设为 %dx%d @(%d,%d)，由游戏自身完成 %d 倍缩放' %
            (fw, fh, x, y, self.plan['scale']))
        time.sleep(self.cfg.get('scale_delay_ms', 1800) / 1000.0)
        while not STATE['stop']:
            time.sleep(0.4)
            if not alive():
                break
        if self.cfg.get('restore_on_exit', True):
            style, rect = self.original
            u32.SetWindowLongW(self.hwnd, GWL_STYLE, style)
            u32.SetWindowPos(self.hwnd, None, rect[0], rect[1], rect[2], rect[3],
                             SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)


# ------------------------------------------------------- process watcher ---
def find_game(cfg):
    import psutil
    for p in psutil.process_iter(['pid', 'name']):
        try:
            if (p.info['name'] or '').lower() == cfg['process'].lower():
                w = enum_game_windows(p.info['pid'], cfg['window_class'],
                                      cfg['window_title'])
                if w:
                    return p.info['pid'], w[0]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def wait_for_game(cfg, timeout=60):
    import psutil
    deadline = time.time() + timeout
    while time.time() < deadline and not STATE['stop']:
        r = find_game(cfg)
        if r:
            return r
        time.sleep(0.5)
    return None


def is_alive(pid):
    import psutil
    try:
        return psutil.pid_exists(pid) and psutil.Process(pid).is_running()
    except Exception:
        return False


def run_session(cfg):
    plan = compute_plan(cfg)
    r = wait_for_game(cfg)
    if not r:
        log('未检测到游戏窗口，退出')
        return False
    pid, hwnd = r
    log('检测到 %s pid=%d hwnd=%d，当前窗口 %s' %
        (cfg['process'], pid, hwnd, window_rect(hwnd)))
    if cfg.get('mode', 'integer') == 'window2x':
        Window2xAutomation(cfg, hwnd).run(lambda: is_alive(pid))
        return True
    auto = Automation(cfg, pid, hwnd)
    try:
        auto.before_scale()
        auto.on_scale()
        auto.loop(lambda: is_alive(pid))
    except KeyboardInterrupt:
        log('收到中断，停止监听')
        STATE['stop'] = True
    except Exception as ex:
        log('运行错误: %s: %s' % (type(ex).__name__, ex))
    finally:
        auto.after_scale()
    return True


# ------------------------------------------------------------------- CLI ---
def show_config():
    cfg = load_config()
    p = compute_plan(cfg)
    print(json.dumps(cfg, ensure_ascii=False, indent=2))
    print('\n缩放方案 (mode=%s):' % cfg.get('mode'))
    print('  游戏原生渲染      : %dx%d' % p['source'])
    print('  整数倍            : %d' % p['scale'])
    print('  放大后完整画面    : %dx%d' % p['full'])
    mx, my, dw, dh = p['monitor']
    print('  屏幕              : %dx%d @(%d,%d)' % (dw, dh, mx, my))
    print('  溢出(需裁掉)      : 水平 %d px, 垂直 %d px' % p['overscan'])
    print('  源裁切起点        : (%d,%d)，取 %dx%d' %
          (p['crop'][0], p['crop'][1], p['visible'][0], p['visible'][1]))
    print('  实际绘制          : %dx%d @ 屏幕偏移 (%d,%d)' %
          (p['dest'][0], p['dest'][1], p['offset'][0], p['offset'][1]))
    print('  像素映射          : 严格 %dx%d，最近邻，无插值' %
          (p['scale'], p['scale']))
    print('  填充策略          : %s（自动裁切上限 %.1f%%）' %
          (p['fit_mode'], p['max_crop_ratio'] * 100))
    print('  源画面裁切        : 水平 %d px / 垂直 %d px（%.2f%%）' %
          (p['source'][0] - p['visible'][0],
           p['source'][1] - p['visible'][1], p['crop_ratio'] * 100))
    print('  黑边              : 左右各 %d px / 上下各 %d px' %
          ((dw - p['dest'][0]) // 2, (dh - p['dest'][1]) // 2))
    if p['crop_ratio'] > p['max_crop_ratio']:
        print('  注意              : 屏幕小于原生画面或已到 1x，无法避免裁切')


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'run'
    cfg = load_config()
    if cmd == 'config':
        show_config()
        return 0
    if cmd in ('run', 'once', 'test'):
        proc = None
        if cmd == 'test' or (cmd == 'run' and cfg.get('auto_launch')):
            exe = os.path.join(GAME, cfg['process'])
            if os.path.exists(exe):
                proc = subprocess.Popen([exe] + cfg.get('launch_args', []), cwd=GAME)
                log('已启动 %s' % exe)
        if cmd == 'test':
            import threading
            threading.Timer(15, lambda: STATE.update(stop=True)).start()
        log('模式=%s，等待游戏窗口…' % cfg.get('mode'))
        try:
            while not STATE['stop']:
                ok = run_session(cfg)
                if cmd == 'once' or cmd == 'test' or not ok:
                    break
                log('等待下一次启动…')
                time.sleep(1.0)
        finally:
            if cmd == 'test' and proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
                log('测试结束，已关闭游戏')
        return 0
    print(__doc__)
    return 1


if __name__ == '__main__':
    sys.exit(main())
