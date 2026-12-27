import ctypes
import time
from ctypes import wintypes


class Accounting(ctypes.Structure):
    _fields_ = [
        ("user", ctypes.c_longlong),
        ("kernel", ctypes.c_longlong),
        ("period_user", ctypes.c_longlong),
        ("period_kernel", ctypes.c_longlong),
        ("faults", wintypes.DWORD),
        ("total", wintypes.DWORD),
        ("active", wintypes.DWORD),
        ("terminated", wintypes.DWORD),
    ]


class Job:
    def __init__(self, process):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = wintypes.HANDLE
        create = kernel.CreateJobObjectW
        create.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        create.restype = handle
        assign = kernel.AssignProcessToJobObject
        assign.argtypes = [handle, handle]
        assign.restype = wintypes.BOOL
        self.query = kernel.QueryInformationJobObject
        self.query.argtypes = [
            handle,
            ctypes.c_int,
            ctypes.POINTER(Accounting),
            wintypes.DWORD,
            wintypes.LPDWORD,
        ]
        self.query.restype = wintypes.BOOL
        self.release = kernel.CloseHandle
        self.release.argtypes = [handle]
        self.release.restype = wintypes.BOOL
        self.handle = create(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if not assign(self.handle, int(process._handle)):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    def close(self):
        if not self.release(self.handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def finish(self):
        record = Accounting()
        deadline = time.monotonic() + 15
        while True:
            if not self.query(self.handle, 1, ctypes.byref(record), ctypes.sizeof(record), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if not record.active or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        return (record.user + record.kernel) / 10_000_000, record.total, record.active
