"""Small native GDI overlay; shares the collector and never activates on click."""
import ctypes as C
from ctypes import wintypes as W
import math
import time
from threading import Event, Lock, Thread
import uuid

from .native import bind
from .summary import overlay_lines
from .overlay_settings import OverlaySettings, validate_options


def fps_text(value):
    return f'{value:.1f} FPS' if isinstance(value, (int, float)) and math.isfinite(value) else '— FPS'


def permission_lines(data, options):
    if options.get('fps') and (data.get('fps') or {}).get('permissionDenied'):
        return ['FPS: нужны права администратора.',
                'Полностью закройте Astra, включая трей,',
                'и запустите от имени администратора.']
    return []


class Rect(C.Structure):
    _fields_ = [(name, W.LONG) for name in ('left', 'top', 'right', 'bottom')]


class Paint(C.Structure):
    _fields_ = [('dc', W.HDC), ('erase', W.BOOL), ('rect', Rect),
                ('restore', W.BOOL), ('update', W.BOOL), ('reserved', C.c_byte * 32)]


class Overlay:
    WIDTH, HEIGHT = 180, 64

    def __init__(self, snapshot, settings=None):
        self.snapshot = snapshot
        self.lock = Lock()
        self.ready = Event()
        self.stop = Event()
        self.enabled = False
        self.error = ''
        self.hwnd = None
        self.text = '— FPS'
        self.lines = []
        self.settings = settings or OverlaySettings()
        self.options = self.settings.load()
        self.palette = dict(surface=0x00241F1C, text=0x00FFFFFF, muted=0x00D0D0D0,
                            accent=0x00E5B89B, glass=False)
        self.thread = Thread(target=self.run, daemon=True, name='nya-overlay')
        self.thread.start()

    def state(self):
        with self.lock:
            return dict(enabled=self.enabled, ready=self.ready.is_set(), error=self.error,
                        options=dict(self.options))

    def configure(self, options):
        options = validate_options(options)
        with self.lock:
            self.settings.save(options)
            self.options = options
        return self.state()

    def set_palette(self, palette):
        if not isinstance(palette, dict) or set(palette) != set(self.palette) or any(
                (key != 'glass' and (type(value) is not int or not 0 <= value <= 0xFFFFFF)) or
                (key == 'glass' and type(value) is not bool)
                for key, value in palette.items()):
            raise ValueError('Некорректные цвета виджета')
        with self.lock:
            self.palette = dict(palette)
        return self.state()

    def set_enabled(self, enabled):
        with self.lock:
            self.enabled = enabled
        return self.state()

    def run(self):
        user = C.WinDLL('user32', use_last_error=True)
        gdi = C.WinDLL('gdi32', use_last_error=True)
        kernel = C.WinDLL('kernel32', use_last_error=True)
        result_type = C.c_ssize_t
        proc_type = C.WINFUNCTYPE(result_type, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

        class WindowClass(C.Structure):
            _fields_ = [('style', W.UINT), ('proc', proc_type), ('classExtra', C.c_int),
                        ('windowExtra', C.c_int), ('instance', W.HINSTANCE), ('icon', W.HICON),
                        ('cursor', W.HANDLE), ('background', W.HBRUSH),
                        ('menuName', W.LPCWSTR), ('className', W.LPCWSTR)]

        default = bind(user, 'DefWindowProcW', result_type, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        create = bind(user, 'CreateWindowExW', W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                      C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p)
        register = bind(user, 'RegisterClassW', W.ATOM, C.POINTER(WindowClass))
        unregister = bind(user, 'UnregisterClassW', W.BOOL, W.LPCWSTR, W.HINSTANCE)
        show = bind(user, 'ShowWindow', W.BOOL, W.HWND, C.c_int)
        position = bind(user, 'SetWindowPos', W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
        previous_window = bind(user, 'GetWindow', W.HWND, W.HWND, W.UINT)
        window_visible = bind(user, 'IsWindowVisible', W.BOOL, W.HWND)
        get_style = bind(user, 'GetWindowLongW', W.LONG, W.HWND, C.c_int)
        set_style = bind(user, 'SetWindowLongW', W.LONG, W.HWND, C.c_int, W.LONG)
        alpha = bind(user, 'SetLayeredWindowAttributes', W.BOOL, W.HWND, W.DWORD, C.c_byte, W.DWORD)
        dwm = C.WinDLL('dwmapi', use_last_error=True)
        set_dwm = bind(dwm, 'DwmSetWindowAttribute', C.c_long, W.HWND, W.DWORD,
                       C.c_void_p, W.DWORD)
        invalidate = bind(user, 'InvalidateRect', W.BOOL, W.HWND, C.POINTER(Rect), W.BOOL)
        begin = bind(user, 'BeginPaint', W.HDC, W.HWND, C.POINTER(Paint))
        end = bind(user, 'EndPaint', W.BOOL, W.HWND, C.POINTER(Paint))
        fill = bind(user, 'FillRect', C.c_int, W.HDC, C.POINTER(Rect), W.HBRUSH)
        draw = bind(user, 'DrawTextW', C.c_int, W.HDC, W.LPCWSTR, C.c_int, C.POINTER(Rect), W.UINT)
        color = bind(gdi, 'SetTextColor', W.DWORD, W.HDC, W.DWORD)
        background = bind(gdi, 'SetBkMode', C.c_int, W.HDC, C.c_int)
        select = bind(gdi, 'SelectObject', W.HANDLE, W.HDC, W.HANDLE)
        brush = bind(gdi, 'CreateSolidBrush', W.HBRUSH, W.DWORD)
        delete = bind(gdi, 'DeleteObject', W.BOOL, W.HANDLE)
        measure = bind(gdi, 'GetTextExtentPoint32W', W.BOOL, W.HDC, W.LPCWSTR, C.c_int, C.POINTER(W.SIZE))
        get_dc = bind(user, 'GetDC', W.HDC, W.HWND)
        release_dc = bind(user, 'ReleaseDC', C.c_int, W.HWND, W.HDC)
        region = bind(gdi, 'CreateRoundRectRgn', W.HANDLE, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)
        set_region = bind(user, 'SetWindowRgn', C.c_int, W.HWND, W.HANDLE, W.BOOL)
        font = bind(gdi, 'CreateFontW', W.HFONT, *([C.c_int]*5), *([W.DWORD]*8), W.LPCWSTR)
        timer = bind(user, 'SetTimer', C.c_size_t, W.HWND, C.c_size_t, W.UINT, C.c_void_p)
        kill_timer = bind(user, 'KillTimer', W.BOOL, W.HWND, C.c_size_t)
        destroy = bind(user, 'DestroyWindow', W.BOOL, W.HWND)
        get_message = bind(user, 'GetMessageW', C.c_int, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
        translate = bind(user, 'TranslateMessage', W.BOOL, C.POINTER(W.MSG))
        dispatch = bind(user, 'DispatchMessageW', result_type, C.POINTER(W.MSG))
        quit_message = bind(user, 'PostQuitMessage', None, C.c_int)
        module = bind(kernel, 'GetModuleHandleW', W.HMODULE, W.LPCWSTR)(None)
        solid = large = small = None
        visible = False
        applied_palette = None
        applied_opacity = None
        last_topmost_check = 0
        applied_locked = None

        def paint(hwnd):
            ps = Paint()
            dc = begin(hwnd, C.byref(ps))
            try:
                bounds = Rect(0, 0, self.WIDTH, self.HEIGHT)
                fill(dc, C.byref(bounds), solid)
                background(dc, 1)
                color(dc, applied_palette['accent'])
                old = select(dc, large)
                area = Rect(12, 5, self.WIDTH-12, 48)
                if self.text:
                    draw(dc, self.text, -1, C.byref(area), 0x20 | 0x4 | 0x800)
                select(dc, small)
                color(dc, applied_palette['text'])
                top = 50 if self.text else 12
                for index, line in enumerate(self.lines):
                    area = Rect(12, top+index*22, self.WIDTH-12, top+22+index*22)
                    draw(dc, line, -1, C.byref(area), 0x20 | 0x800)
                select(dc, old)
            finally:
                end(hwnd, C.byref(ps))

        @proc_type
        def procedure(hwnd, message, wparam, lparam):
            nonlocal visible, solid, applied_palette, applied_opacity, last_topmost_check, applied_locked
            try:
                if message == 0x21:  # WM_MOUSEACTIVATE
                    return 3  # MA_NOACTIVATE: dragging does not steal game focus
                if message == 0x84:  # WM_NCHITTEST
                    with self.lock:
                        if self.options['locked']:
                            return -1  # HTTRANSPARENT; layered style handles cross-process clicks
                    return 2  # HTCAPTION: Windows handles dragging
                if message == 0x14:  # WM_ERASEBKGND: paint fills everything
                    return 1
                if message == 0xF:
                    paint(hwnd)
                    return 0
                if message == 0x113:
                    if self.stop.is_set():
                        destroy(hwnd)
                        return 0
                    with self.lock:
                        enabled = self.enabled
                        options = dict(self.options)
                        palette = dict(self.palette)
                    if options['locked'] != applied_locked:
                        style = get_style(hwnd, -20)
                        style = style | 0x20 if options['locked'] else style & ~0x20
                        C.set_last_error(0)
                        if not set_style(hwnd, -20, style) and C.get_last_error():
                            raise C.WinError(C.get_last_error())
                        position(hwnd, None, 0, 0, 0, 0, 0x1 | 0x2 | 0x4 | 0x10 | 0x20)
                        applied_locked = options['locked']
                    if enabled != visible:
                        if enabled:
                            position(hwnd, W.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
                        else:
                            show(hwnd, 0)
                        visible = enabled
                    if visible:
                        now = time.monotonic()
                        if now - last_topmost_check >= 1:
                            last_topmost_check = now
                            # TOPMOST is a band, not an immutable z-order. A game
                            # may put its own window above us after activation.
                            obscured = not (get_style(hwnd, -20) & 0x8)
                            other = previous_window(hwnd, 3)  # GW_HWNDPREV
                            for _ in range(64):
                                if not other:
                                    break
                                if window_visible(other):
                                    obscured = True
                                    break
                                other = previous_window(other, 3)
                            if obscured and not position(hwnd, W.HWND(-1), 0, 0, 0, 0,
                                                         0x1 | 0x2 | 0x10):
                                raise C.WinError(C.get_last_error())
                        changed = False
                        if palette != applied_palette:
                            replacement = brush(palette['surface'])
                            if not replacement:
                                raise C.WinError(C.get_last_error())
                            delete(solid)
                            solid = replacement
                            applied_palette = palette
                            # DWM backdrop is an enhancement only. Some Windows builds
                            # reject the attribute for layered popup windows; never let
                            # that hide the otherwise working FPS overlay.
                            try:
                                backdrop = C.c_int(3 if palette['glass'] else 0)
                                set_dwm(hwnd, 38, C.byref(backdrop), C.sizeof(backdrop))
                            except (OSError, AttributeError):
                                pass
                            changed = True
                        if options['opacity'] != applied_opacity:
                            alpha(hwnd, 0, round(options['opacity']*255/100), 2)
                            applied_opacity = options['opacity']
                        data = self.snapshot()
                        text = fps_text(data.get('value')) if options['fps'] else ''
                        lines = overlay_lines(data, options)
                        lines = permission_lines(data, options) + lines
                        height = (50 if text else 12) + len(lines)*22 + 12
                        dc = get_dc(hwnd)
                        try:
                            size = W.SIZE()
                            old = select(dc, large)
                            measure(dc, text, len(text), C.byref(size))
                            width = max(150, size.cx+28)
                            select(dc, small)
                            for line in lines:
                                measure(dc, line, len(line), C.byref(size))
                                width = max(width, size.cx+28)
                            select(dc, old)
                        finally:
                            release_dc(hwnd, dc)
                        if (width, height) != (self.WIDTH, self.HEIGHT):
                            self.WIDTH, self.HEIGHT = width, height
                            position(hwnd, None, 0, 0, width, height, 0x2 | 0x4 | 0x10)
                            rounded = region(0, 0, width+1, height+1, 20, 20)
                            if rounded and not set_region(hwnd, rounded, True):
                                delete(rounded)
                            changed = True
                        if changed or text != self.text or lines != self.lines:
                            self.text = text
                            self.lines = lines
                            invalidate(hwnd, None, False)
                    return 0
                if message == 0x10:  # system close hides, allows reopening
                    self.set_enabled(False)
                    return 0
                if message == 2:
                    kill_timer(hwnd, 1)
                    quit_message(0)
                    return 0
            except Exception as exc:
                with self.lock:
                    self.error = str(exc)
            return default(hwnd, message, wparam, lparam)

        class_name = 'NyaFpsOverlay-' + uuid.uuid4().hex
        registered = False
        try:
            solid = brush(0x00241F1C)
            applied_palette = dict(self.palette)
            large = font(-32, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 5, 0, 'Segoe UI')
            small = font(-13, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, 'Segoe UI')
            if not all((solid, large, small)):
                raise C.WinError(C.get_last_error())
            wc = WindowClass()
            wc.proc, wc.instance, wc.className = procedure, module, class_name
            if not register(C.byref(wc)):
                raise C.WinError(C.get_last_error())
            registered = True
            # WS_EX_TOPMOST | TOOLWINDOW | LAYERED | NOACTIVATE, WS_POPUP
            self.hwnd = create(0x08080088, class_name, 'Nya Control FPS', 0x80000000,
                               40, 80, self.WIDTH, self.HEIGHT, None, None, module, None)
            if not self.hwnd or not alpha(self.hwnd, 0, 210, 2):
                raise C.WinError(C.get_last_error())
            if not timer(self.hwnd, 1, 200, None):
                raise C.WinError(C.get_last_error())
            self.ready.set()
            message = W.MSG()
            while True:
                result = get_message(C.byref(message), None, 0, 0)
                if result == 0:
                    break
                if result == -1:
                    raise C.WinError(C.get_last_error())
                translate(C.byref(message))
                dispatch(C.byref(message))
        except Exception as exc:
            with self.lock:
                self.error = str(exc)
                self.enabled = False
            self.ready.set()
        finally:
            if self.hwnd:
                destroy(self.hwnd)
                self.hwnd = None
            if registered:
                unregister(class_name, module)
            for resource in (solid, large, small):
                if resource:
                    delete(resource)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=3)