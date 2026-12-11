"""Windows only: Performance Data Helper (pdh.dll) through ctypes, for wildcard counters.

    query = Query([r"\\GPU Engine(*)\\Utilization Percentage"])
    query.collect()                  # first collection: rate counters have no value yet
    values = query.collect()         # {counter path: {instance name: value}}

English counter names are used (PdhAddEnglishCounterW), so it works on Windows in any language.
Wildcard instances are expanded on every collection, so processes started later show up too.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_pdh = ctypes.WinDLL("pdh")

PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_NOCAP100 = 0x00008000
PDH_MORE_DATA = 0x800007D2
_VALID = (0, 1)  # PDH_CSTATUS_VALID_DATA, PDH_CSTATUS_NEW_DATA


class _Value(ctypes.Union):
    _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double),
                ("largeValue", ctypes.c_longlong), ("AnsiStringValue", ctypes.c_char_p),
                ("WideStringValue", ctypes.c_wchar_p)]


class _CounterValue(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("value", _Value)]


class _Item(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _CounterValue)]


_pdh.PdhOpenQueryW.restype = ctypes.c_long
_pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
_pdh.PdhAddEnglishCounterW.restype = ctypes.c_long
_pdh.PdhAddEnglishCounterW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t,
                                       ctypes.POINTER(wintypes.HANDLE)]
_pdh.PdhCollectQueryData.restype = ctypes.c_long
_pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
_pdh.PdhGetFormattedCounterArrayW.restype = ctypes.c_long
_pdh.PdhGetFormattedCounterArrayW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                              ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
_pdh.PdhCloseQuery.restype = ctypes.c_long
_pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]


class PdhError(OSError):
    pass


class Query:
    def __init__(self, paths: list[str]) -> None:
        self._handle = wintypes.HANDLE()
        status = _pdh.PdhOpenQueryW(None, 0, ctypes.byref(self._handle))
        if status != 0:
            raise PdhError(f"PdhOpenQuery failed: 0x{status & 0xFFFFFFFF:08x}")
        self._counters: dict[str, wintypes.HANDLE] = {}
        for path in paths:
            counter = wintypes.HANDLE()
            if _pdh.PdhAddEnglishCounterW(self._handle, path, 0, ctypes.byref(counter)) == 0:
                self._counters[path] = counter
        if not self._counters:
            self.close()
            raise PdhError("no counters available")

    def collect(self) -> dict[str, dict[str, float]]:
        if _pdh.PdhCollectQueryData(self._handle) != 0:
            return {}
        return {path: self._read(counter) for path, counter in self._counters.items()}

    @staticmethod
    def _read(counter: wintypes.HANDLE) -> dict[str, float]:
        fmt = PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        status = _pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if (status & 0xFFFFFFFF) != PDH_MORE_DATA or not size.value:
            return {}
        buffer = ctypes.create_string_buffer(size.value)
        status = _pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), buffer)
        if status != 0:
            return {}
        items = ctypes.cast(buffer, ctypes.POINTER(_Item))
        result: dict[str, float] = {}
        for index in range(count.value):
            item = items[index]
            if item.FmtValue.CStatus in _VALID and item.szName:
                result[item.szName] = result.get(item.szName, 0.0) + item.FmtValue.value.doubleValue
        return result

    def close(self) -> None:
        if self._handle:
            _pdh.PdhCloseQuery(self._handle)
            self._handle = wintypes.HANDLE()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
