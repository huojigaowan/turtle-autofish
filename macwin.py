"""查找游戏窗口在屏幕上的位置（纯 Python + ctypes，调用 CoreGraphics 的 CGWindowListCopyWindowInfo）"""
import ctypes

_cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

_cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
_cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
_cf.CFArrayGetCount.restype = ctypes.c_long
_cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
_cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
_cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
_cf.CFDictionaryGetValue.restype = ctypes.c_void_p
_cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_cf.CFStringCreateWithCString.restype = ctypes.c_void_p
_cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
_cf.CFStringGetCString.restype = ctypes.c_bool
_cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
_cf.CFNumberGetValue.restype = ctypes.c_bool
_cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
_cf.CFRelease.argtypes = [ctypes.c_void_p]

_UTF8 = 0x08000100
_ON_SCREEN_ONLY = 1 << 0
_EXCLUDE_DESKTOP = 1 << 4
_kCFNumberDoubleType = 13
_kCFNumberIntType = 9


def _cfstr(s):
    return _cf.CFStringCreateWithCString(None, s.encode(), _UTF8)


_K_OWNER, _K_BOUNDS, _K_LAYER = _cfstr("kCGWindowOwnerName"), _cfstr("kCGWindowBounds"), _cfstr("kCGWindowLayer")
_K_X, _K_Y, _K_W, _K_H = _cfstr("X"), _cfstr("Y"), _cfstr("Width"), _cfstr("Height")


def _str(ref):
    if not ref:
        return ""
    buf = ctypes.create_string_buffer(512)
    return buf.value.decode("utf-8", "ignore") if _cf.CFStringGetCString(ref, buf, 512, _UTF8) else ""


def _num(ref, kind=_kCFNumberDoubleType):
    if not ref:
        return None
    v = ctypes.c_double() if kind == _kCFNumberDoubleType else ctypes.c_int()
    return v.value if _cf.CFNumberGetValue(ref, kind, ctypes.byref(v)) else None


def win_rect(owner="wine"):
    """返回 (x, y, 宽, 高)：名为 owner 的进程里最大的普通窗口；没找到返回 None"""
    arr = _cg.CGWindowListCopyWindowInfo(_ON_SCREEN_ONLY | _EXCLUDE_DESKTOP, 0)
    if not arr:
        return None
    best = None
    try:
        for i in range(_cf.CFArrayGetCount(arr)):
            d = _cf.CFArrayGetValueAtIndex(arr, i)
            if _str(_cf.CFDictionaryGetValue(d, _K_OWNER)) != owner:
                continue
            if _num(_cf.CFDictionaryGetValue(d, _K_LAYER), _kCFNumberIntType) != 0:
                continue
            b = _cf.CFDictionaryGetValue(d, _K_BOUNDS)
            r = tuple(int(_num(_cf.CFDictionaryGetValue(b, k)) or 0) for k in (_K_X, _K_Y, _K_W, _K_H))
            if best is None or r[2] * r[3] > best[2] * best[3]:
                best = r
    finally:
        _cf.CFRelease(arr)
    return best


if __name__ == "__main__":
    print(win_rect())
