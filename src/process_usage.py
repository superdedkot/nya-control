"""CPU time of foreground PID, normalized to total logical CPU capacity."""
import ctypes as C
import time
from .native import bind


class ProcessUsage:
    def __init__(self):
        k = C.WinDLL('kernel32', use_last_error=True)
        self.open = bind(k, 'OpenProcess', C.c_void_p, C.c_uint32, C.c_int, C.c_uint32)
        self.close = bind(k, 'CloseHandle', C.c_int, C.c_void_p)
        self.times = bind(k, 'GetProcessTimes', C.c_int, C.c_void_p, *([C.POINTER(C.c_uint64)]*4))
        self.previous = None

    def read(self, pid, logical_count):
        result = dict(pid=pid, cpu=None, status='Ожидание двух замеров процесса')
        handle = self.open(0x1000, False, pid) if pid else None
        if not handle:
            self.previous = None
            result['status'] = 'Нет процесса или доступа к его времени CPU'
            return result
        try:
            start, end, kernel, user = (C.c_uint64() for _ in range(4))
            if not self.times(handle, *(C.byref(t) for t in (start, end, kernel, user))):
                self.previous = None
                result['status'] = 'Не удалось прочитать время CPU процесса'
                return result
            now, ticks = time.monotonic(), kernel.value+user.value
            old = self.previous
            if old and old[:2] == (pid, start.value) and now > old[2] and logical_count:
                result.update(cpu=min(100, max(0, (ticks-old[3])/1e7/(now-old[2])/logical_count*100)), status='')
            self.previous = (pid, start.value, now, ticks)
            return result
        finally:
            self.close(handle)