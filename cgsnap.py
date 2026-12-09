#!/usr/bin/env python3
"""进程内截屏（CoreGraphics），用于高帧率盯鱼漂。

screencapture 每帧要起一个进程（~200ms）；这里直接调 CGDisplayCreateImageForRect。
"""
import ctypes
import ctypes.util

import numpy as np

_cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


_cg.CGMainDisplayID.restype = ctypes.c_uint32
_cg.CGDisplayCreateImageForRect.restype = ctypes.c_void_p
_cg.CGDisplayCreateImageForRect.argtypes = [ctypes.c_uint32, CGRect]
_cg.CGImageGetWidth.restype = ctypes.c_size_t
_cg.CGImageGetWidth.argtypes = [ctypes.c_void_p]
_cg.CGImageGetHeight.restype = ctypes.c_size_t
_cg.CGImageGetHeight.argtypes = [ctypes.c_void_p]
_cg.CGImageGetBytesPerRow.restype = ctypes.c_size_t
_cg.CGImageGetBytesPerRow.argtypes = [ctypes.c_void_p]
_cg.CGImageGetDataProvider.restype = ctypes.c_void_p
_cg.CGImageGetDataProvider.argtypes = [ctypes.c_void_p]
_cg.CGImageRelease.argtypes = [ctypes.c_void_p]
_cg.CGDataProviderCopyData.restype = ctypes.c_void_p
_cg.CGDataProviderCopyData.argtypes = [ctypes.c_void_p]
_cf.CFDataGetBytePtr.restype = ctypes.c_void_p
_cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
_cf.CFDataGetLength.restype = ctypes.c_long
_cf.CFDataGetLength.argtypes = [ctypes.c_void_p]
_cf.CFRelease.argtypes = [ctypes.c_void_p]

_DISPLAY = _cg.CGMainDisplayID()


def grab(x, y, w, h):
    """返回 HxWx4 uint8（BGRA 顺序需自行确认）。"""
    rect = CGRect(CGPoint(float(x), float(y)), CGSize(float(w), float(h)))
    img = _cg.CGDisplayCreateImageForRect(_DISPLAY, rect)
    if not img:
        return None
    try:
        iw = _cg.CGImageGetWidth(img)
        ih = _cg.CGImageGetHeight(img)
        bpr = _cg.CGImageGetBytesPerRow(img)
        prov = _cg.CGImageGetDataProvider(img)
        data = _cg.CGDataProviderCopyData(prov)
        if not data:
            return None
        try:
            n = _cf.CFDataGetLength(data)
            ptr = _cf.CFDataGetBytePtr(data)
            buf = ctypes.string_at(ptr, n)
        finally:
            _cf.CFRelease(data)
        a = np.frombuffer(buf, dtype=np.uint8)
        if len(a) < bpr * ih:
            return None
        a = a[:bpr * ih].reshape(ih, bpr)
        return a[:, :iw * 4].reshape(ih, iw, 4)
    finally:
        _cg.CGImageRelease(img)


def rgb(x, y, w, h):
    """返回 HxWx3 int16（RGB 顺序），找不到返回 None。"""
    a = grab(x, y, w, h)
    if a is None:
        return None
    return a[:, :, [2, 1, 0]].astype(np.int16)


def gray(x, y, w, h):
    a = grab(x, y, w, h)
    if a is None:
        return None
    # BGRA -> 亮度
    b = a[:, :, 0].astype(np.float32)
    g = a[:, :, 1].astype(np.float32)
    r = a[:, :, 2].astype(np.float32)
    return 0.114 * b + 0.587 * g + 0.299 * r


if __name__ == "__main__":
    import time
    t0 = time.time()
    n = 0
    last = None
    while time.time() - t0 < 2.0:
        last = gray(900, 300, 96, 96)
        n += 1
    dt = (time.time() - t0) / n
    print(f"frames={n} fps={n/2.0:.1f} per_frame={dt*1000:.1f}ms shape={None if last is None else last.shape}")
