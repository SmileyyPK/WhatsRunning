"""macOS only: just enough IOKit and CoreFoundation through ctypes to read the GPU registry entries.

    props = registry_properties("IOAccelerator")      # one dict per GPU, plain Python values
    children = child_properties(entry)                 # user clients of a GPU (per-process GPU time)

CoreFoundation objects are turned into Python values (dict, list, str, int, float, bool, bytes) and released.
Nothing here needs administrator rights: Activity Monitor and `ioreg` read the same public registry.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from typing import Any, Iterator

_iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

_CFRef = ctypes.c_void_p
_io_object = ctypes.c_uint32
_UTF8 = 0x08000100
_kCFNumberSInt64Type = 4
_kCFNumberFloat64Type = 6

_cf.CFGetTypeID.restype = ctypes.c_ulong
_cf.CFGetTypeID.argtypes = [_CFRef]
for _name in ("CFDictionaryGetTypeID", "CFArrayGetTypeID", "CFStringGetTypeID", "CFNumberGetTypeID",
              "CFBooleanGetTypeID", "CFDataGetTypeID"):
    getattr(_cf, _name).restype = ctypes.c_ulong
_cf.CFRelease.argtypes = [_CFRef]
_cf.CFDictionaryGetCount.restype = ctypes.c_long
_cf.CFDictionaryGetCount.argtypes = [_CFRef]
_cf.CFDictionaryGetKeysAndValues.argtypes = [_CFRef, ctypes.POINTER(_CFRef), ctypes.POINTER(_CFRef)]
_cf.CFArrayGetCount.restype = ctypes.c_long
_cf.CFArrayGetCount.argtypes = [_CFRef]
_cf.CFArrayGetValueAtIndex.restype = _CFRef
_cf.CFArrayGetValueAtIndex.argtypes = [_CFRef, ctypes.c_long]
_cf.CFStringGetLength.restype = ctypes.c_long
_cf.CFStringGetLength.argtypes = [_CFRef]
_cf.CFStringGetCString.restype = ctypes.c_bool
_cf.CFStringGetCString.argtypes = [_CFRef, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
_cf.CFNumberIsFloatType.restype = ctypes.c_bool
_cf.CFNumberIsFloatType.argtypes = [_CFRef]
_cf.CFNumberGetValue.restype = ctypes.c_bool
_cf.CFNumberGetValue.argtypes = [_CFRef, ctypes.c_int, ctypes.c_void_p]
_cf.CFBooleanGetValue.restype = ctypes.c_bool
_cf.CFBooleanGetValue.argtypes = [_CFRef]
_cf.CFDataGetLength.restype = ctypes.c_long
_cf.CFDataGetLength.argtypes = [_CFRef]
_cf.CFDataGetBytePtr.restype = ctypes.c_void_p
_cf.CFDataGetBytePtr.argtypes = [_CFRef]

_iokit.IOServiceMatching.restype = _CFRef
_iokit.IOServiceMatching.argtypes = [ctypes.c_char_p]
_iokit.IOServiceGetMatchingServices.restype = ctypes.c_int
_iokit.IOServiceGetMatchingServices.argtypes = [ctypes.c_uint32, _CFRef, ctypes.POINTER(_io_object)]
_iokit.IOIteratorNext.restype = _io_object
_iokit.IOIteratorNext.argtypes = [_io_object]
_iokit.IOObjectRelease.argtypes = [_io_object]
_iokit.IORegistryEntryCreateCFProperties.restype = ctypes.c_int
_iokit.IORegistryEntryCreateCFProperties.argtypes = [_io_object, ctypes.POINTER(_CFRef), _CFRef, ctypes.c_uint32]
_iokit.IORegistryEntryGetChildIterator.restype = ctypes.c_int
_iokit.IORegistryEntryGetChildIterator.argtypes = [_io_object, ctypes.c_char_p, ctypes.POINTER(_io_object)]

_TYPES = {
    "dict": _cf.CFDictionaryGetTypeID(), "array": _cf.CFArrayGetTypeID(), "string": _cf.CFStringGetTypeID(),
    "number": _cf.CFNumberGetTypeID(), "bool": _cf.CFBooleanGetTypeID(), "data": _cf.CFDataGetTypeID(),
}


def to_python(ref: int, depth: int = 0) -> Any:
    """A CoreFoundation value as a Python value (not released here)."""
    if not ref or depth > 12:
        return None
    kind = _cf.CFGetTypeID(ref)
    if kind == _TYPES["string"]:
        length = _cf.CFStringGetLength(ref) * 4 + 1
        buffer = ctypes.create_string_buffer(length)
        return buffer.value.decode("utf-8", "replace") if _cf.CFStringGetCString(ref, buffer, length, _UTF8) else ""
    if kind == _TYPES["number"]:
        if _cf.CFNumberIsFloatType(ref):
            value = ctypes.c_double()
            _cf.CFNumberGetValue(ref, _kCFNumberFloat64Type, ctypes.byref(value))
        else:
            value = ctypes.c_int64()
            _cf.CFNumberGetValue(ref, _kCFNumberSInt64Type, ctypes.byref(value))
        return value.value
    if kind == _TYPES["bool"]:
        return bool(_cf.CFBooleanGetValue(ref))
    if kind == _TYPES["dict"]:
        count = _cf.CFDictionaryGetCount(ref)
        keys, values = (_CFRef * count)(), (_CFRef * count)()
        _cf.CFDictionaryGetKeysAndValues(ref, keys, values)
        return {str(to_python(keys[i], depth + 1)): to_python(values[i], depth + 1) for i in range(count)}
    if kind == _TYPES["array"]:
        return [to_python(_cf.CFArrayGetValueAtIndex(ref, i), depth + 1) for i in range(_cf.CFArrayGetCount(ref))]
    if kind == _TYPES["data"]:
        length = _cf.CFDataGetLength(ref)
        return ctypes.string_at(_cf.CFDataGetBytePtr(ref), min(length, 4096)) if length else b""
    return None


def _properties(entry: int) -> dict:
    ref = _CFRef()
    if _iokit.IORegistryEntryCreateCFProperties(entry, ctypes.byref(ref), None, 0) != 0 or not ref.value:
        return {}
    try:
        value = to_python(ref.value)
        return value if isinstance(value, dict) else {}
    finally:
        _cf.CFRelease(ref.value)


def _iterate(iterator: int) -> Iterator[int]:
    try:
        while True:
            entry = _iokit.IOIteratorNext(iterator)
            if not entry:
                return
            yield entry
    finally:
        _iokit.IOObjectRelease(iterator)


def services(class_name: str) -> list[tuple[dict, list[dict]]]:
    """Every registry entry of this class: (its properties, the properties of its direct children)."""
    matching = _iokit.IOServiceMatching(class_name.encode())
    iterator = _io_object()
    # IOServiceGetMatchingServices takes ownership of `matching`; 0 = kIOMainPortDefault.
    if not matching or _iokit.IOServiceGetMatchingServices(0, matching, ctypes.byref(iterator)) != 0:
        return []
    result = []
    for entry in _iterate(iterator.value):
        try:
            children = []
            child_iterator = _io_object()
            if _iokit.IORegistryEntryGetChildIterator(entry, b"IOService", ctypes.byref(child_iterator)) == 0:
                for child in _iterate(child_iterator.value):
                    try:
                        children.append(_properties(child))
                    finally:
                        _iokit.IOObjectRelease(child)
            result.append((_properties(entry), children))
        finally:
            _iokit.IOObjectRelease(entry)
    return result
