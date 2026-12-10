"""Exercise the real native window lifecycle, without starting PresentMon."""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import sys
import time
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.overlay import Overlay
from src.overlay_settings import OverlaySettings, DEFAULTS, METRICS

calls = []
def sample():
    calls.append(time.monotonic())
    return dict(value=60.5, at=time.time(), cpu=dict(usage=50, peak=100),
                threads=[dict(core=c, thread=t, usage=50) for c in range(8) for t in range(2)],
                ram=dict(used=16*2**30, total=32*2**30), sensors=dict(cpu=[]),
                cards=[dict(name='Test GPU', usage=75, temperature=65, engines=[{}],
                            memory=dict(dedicatedUsed=4*2**30, dedicatedTotal=8*2**30))])

temporary = tempfile.TemporaryDirectory()
widget = Overlay(sample, OverlaySettings(Path(temporary.name)/'overlay.json'))
report = {}
try:
    assert widget.ready.wait(5), 'Window startup timed out'
    assert not widget.state()['error'], widget.state()
    report['startup'] = widget.state()
    get_foreground = C.windll.user32.GetForegroundWindow
    get_foreground.restype = W.HWND
    is_visible = C.windll.user32.IsWindowVisible
    is_visible.argtypes = [W.HWND]
    before = get_foreground()
    widget.set_enabled(True)
    time.sleep(1.1)
    assert is_visible(widget.hwnd), 'Window did not become visible'
    assert get_foreground() == before, 'Window stole focus'
    assert widget.text == '60.5 FPS', widget.text
    assert widget.lines == [], widget.lines
    assert widget.WIDTH < 240 and widget.HEIGHT < 80, (widget.WIDTH, widget.HEIGHT)
    position = C.windll.user32.SetWindowPos
    position.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT]
    style = C.windll.user32.GetWindowLongW
    style.argtypes = [W.HWND, C.c_int]
    # Simulate loss of topmost status after game activation.
    assert position(widget.hwnd, W.HWND(-2), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
    time.sleep(1.3)
    assert style(widget.hwnd, -20) & 0x8, 'Topmost status did not recover'
    assert get_foreground() == before, 'Topmost recovery stole focus'
    report['topmostRecoveryPassed'] = True
    report['compactPassed'] = True
    widget.configure(dict(DEFAULTS, locked=True))
    time.sleep(.4)
    assert style(widget.hwnd, -20) & 0x20, 'Locked overlay is not mouse-transparent'
    send = C.windll.user32.SendMessageW
    send.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    send.restype = C.c_ssize_t
    assert send(widget.hwnd, 0x84, 0, 0) == -1, 'Locked overlay still exposes drag hit target'
    widget.configure(dict(DEFAULTS, locked=False))
    time.sleep(.4)
    assert not (style(widget.hwnd, -20) & 0x20), 'Unlock did not restore mouse input'
    assert send(widget.hwnd, 0x84, 0, 0) == 2, 'Unlocked overlay cannot be dragged'
    assert get_foreground() == before, 'Lock/unlock stole focus'
    report['lockUnlockPassed'] = True
    widget.configure(dict(DEFAULTS, **{key: True for key in METRICS}))
    time.sleep(.5)
    assert any('Ядро 8' in line for line in widget.lines), widget.lines
    assert any('VRAM' in line for line in widget.lines), widget.lines
    widget.configure(dict(DEFAULTS, fps=False, ram=True))
    time.sleep(.5)
    assert widget.text == '' and len(widget.lines) == 1 and 'RAM' in widget.lines[0]
    widget.set_palette(dict(surface=0x00202020, text=0x00FFFFFF, muted=0x00CCCCCC, accent=0x00FFBB88))
    time.sleep(.3)
    assert not widget.state()['error'], widget.state()
    report['configurationPassed'] = True
    widget.set_enabled(False)
    time.sleep(.4)
    assert not is_visible(widget.hwnd), 'Window did not hide'
    count = len(calls)
    time.sleep(.5)
    assert len(calls) == count, 'Hidden window still samples FPS'
    report.update(visiblePassed=True, focusPreserved=True, hiddenPassed=True, samples=count)
except Exception as exc:
    report['error'] = str(exc)
finally:
    widget.close()
    temporary.cleanup()
    report['threadStopped'] = not widget.thread.is_alive()
    (ROOT/'overlay-probe.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')