"""Windows PDH/DXGI collectors adapted from the local Mousetrap project."""
import ctypes as C
import uuid

def bind(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f


class CounterValue(C.Structure):
    _fields_ = [('status', C.c_uint32), ('value', C.c_double)]


class CounterItem(C.Structure):
    _fields_ = [('name', C.c_wchar_p), ('counter', CounterValue)]


class GpuCounters:
    def __init__(self, path=r'\GPU Engine(*)\Utilization Percentage'):
        pdh = C.WinDLL('pdh')
        handle, dword, ptr = C.c_void_p, C.c_uint32, C.POINTER
        self.query, self.counter = handle(), handle()
        self.close_query = bind(pdh, 'PdhCloseQuery', dword, handle)
        self.collect = bind(pdh, 'PdhCollectQueryData', dword, handle)
        self.array = bind(pdh, 'PdhGetFormattedCounterArrayW', dword, handle, dword, ptr(dword), ptr(dword), handle)
        open_query = bind(pdh, 'PdhOpenQueryW', dword, C.c_wchar_p, C.c_size_t, ptr(handle))
        add = bind(pdh, 'PdhAddEnglishCounterW', dword, handle, C.c_wchar_p, C.c_size_t, ptr(handle))
        self.check(open_query(None, 0, C.byref(self.query)), 'PdhOpenQuery')
        try:
            self.check(add(self.query, path, 0, C.byref(self.counter)), 'PdhAddEnglishCounter')
        except Exception:
            self.close()
            raise
        self.primed = False
        self.buffer = None

    @staticmethod
    def check(code, step):
        if code:
            raise RuntimeError(f'{step}: PDH 0x{code:08X}')

    def close(self):
        if self.query:
            self.close_query(self.query)
            self.query = C.c_void_p()

    def read(self):
        self.check(self.collect(self.query), 'PdhCollectQueryData')
        if not self.primed:
            self.primed = True
            return [], 'Инициализация счётчиков'
        size = C.c_uint32(C.sizeof(self.buffer) if self.buffer is not None else 0)
        count = C.c_uint32()
        for _ in range(3):
            code = self.array(self.counter, 0x200, C.byref(size), C.byref(count), self.buffer)
            if code != 0x800007D2:  # PDH_MORE_DATA
                self.check(code, 'PdhGetFormattedCounterArray')
                if not count.value:
                    return [], None
                items = (CounterItem * count.value).from_buffer(self.buffer)
                return [dict(Name=item.name, UtilizationPercentage=item.counter.value)
                        for item in items if item.name and item.counter.status in (0, 1)
                        and 0 <= item.counter.value < float('inf')], None
            if not 0 < size.value <= 16 * 1024 * 1024:
                break
            self.buffer = C.create_string_buffer(size.value + 4096)
            size.value = C.sizeof(self.buffer)
        raise RuntimeError('Не удалось выделить буфер счётчиков GPU')


def adapters(details=False):
    """DXGI adapter LUIDs, matching the IDs in Windows GPU Engine counters."""
    class Desc(C.Structure):
        _fields_ = [('description', C.c_wchar * 128),
                    *[(n, C.c_uint32) for n in ('vendor', 'device', 'subsystem', 'revision')],
                    *[(n, C.c_size_t) for n in ('video', 'system', 'shared')],
                    ('low', C.c_uint32), ('high', C.c_uint32), ('flags', C.c_uint32)]

    def method(obj, index, result, *args):
        table = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p))).contents
        return C.WINFUNCTYPE(result, C.c_void_p, *args)(table[index])

    factory = C.c_void_p()
    iid = (C.c_ubyte * 16).from_buffer_copy(uuid.UUID('770aae78-f26f-4dba-a829-253c83d1b387').bytes_le)
    create = C.WinDLL('dxgi').CreateDXGIFactory1
    create.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
    create.restype = C.c_long
    if create(iid, C.byref(factory)) != 0:
        raise RuntimeError('DXGI CreateDXGIFactory1 failed')
    found = {}
    try:
        enum = method(factory, 12, C.c_long, C.c_uint, C.POINTER(C.c_void_p))
        for index in range(64):
            adapter = C.c_void_p()
            if enum(factory, index, C.byref(adapter)) != 0:
                break
            try:
                d = Desc()
                if method(adapter, 10, C.c_long, C.POINTER(Desc))(adapter, C.byref(d)) == 0:
                    found[(d.high, d.low)] = (dict(name=d.description, dedicatedTotal=d.video,
                                                 sharedLimit=d.shared, software=bool(d.flags & 2))
                                             if details else d.description)
            finally:
                method(adapter, 2, C.c_ulong)(adapter)
    finally:
        method(factory, 2, C.c_ulong)(factory)
    return found
