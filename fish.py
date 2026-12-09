#!/usr/bin/env python3
"""Turtle WoW（1.12 客户端，macOS）外部自动钓鱼脚本，配合 addon/AutoFish 插件使用。

每竿流程：
  1. 切游戏到前台，按动作条钓鱼键（默认 1 号格）抛竿，等插件报告新的一竿开始
  2. 对比抛竿前后的画面，在搜索框里找"新出现的一团变化"（排除头顶"<钓鱼>"字、鱼竿、
     上一竿旧鱼漂），把鼠标移过去，插件报告"鼠标下是鱼漂"就确认位置
  3. 鼠标挪开，高帧率盯着鱼漂周围 44x44 的画面；只在固定的咬钩时间窗里认大水花
  4. 水花后等到"沉到最低点"（默认 0.35/0.50/0.65 秒轮流试，统计钓到率），先确认鼠标下
     是鱼漂（不是小动物）再 Shift+右键收竿 —— Shift 是游戏自带的自动拾取，鱼直接进包
  5. 钓到/逃走后立刻再抛
"""
import ctypes
import json
import os
import subprocess
import time

import numpy as np

import cgsnap
import macwin

ROOT = os.path.dirname(os.path.abspath(__file__))
STOP = os.path.join(ROOT, "stop")
LOG = os.path.join(ROOT, "fish.log")
# 游戏目录（WoW.exe 所在文件夹）：环境变量 WOW_DIR，或 config.json 里的 "wow_dir"
def _wow_dir():
    d = os.environ.get("WOW_DIR")
    if not d:
        try:
            with open(os.path.join(ROOT, "config.json")) as fh:
                d = json.load(fh).get("wow_dir")
        except (OSError, ValueError):
            d = None
    return os.path.expanduser(d) if d else None


WOW_DIR = _wow_dir()
STATE = os.path.join(WOW_DIR or "", "Imports", "fishstate.txt")
HIST = os.path.join(ROOT, "bobber_history.json")

CAST_KEYCODE = int(os.environ.get('CAST_KEYCODE', '18'))  # macOS 键码：18 = 主键盘数字 1（把钓鱼技能放在动作条 1 号格）
WIN_OWNER = os.environ.get('WIN_OWNER', 'wine')            # 游戏窗口所属进程名
LAND = 1.3             # 抛竿后等鱼漂落稳
SCAN_STEP = 12         # 扫描步长（像素）
SCAN_DWELL = 0.03      # 每个点停留
LOCATE_MAX = 12.0
SETTLE = 0.5           # 开始盯之后多久才判咬钩
# 收竿时机：水花出现后至少等 SINK_MIN 秒、且画面连续平静 CALM_HOLD 秒才点，最多等 SINK_MAX 秒
SINK_MIN = float(os.environ.get('SINK_MIN', '0.6'))
SINK_MAX = float(os.environ.get('SINK_MAX', '1.6'))
CALM_HOLD = 0.15
SPLASH_RATIO = float(os.environ.get('SPLASH_RATIO', '2.3'))
PEAK_MIN = float(os.environ.get('PEAK_MIN', '5.0'))   # 水花峰值至少这么大才收竿
PEAK_RATIO = 4.0
SINK_DELAY = float(os.environ.get('SINK_DELAY', '0.45'))  # 识别到水花后多久收（沉到最低点）
CONFIRM_MAX = 0.9     # 最多等这么久确认是不是真水花
BITE_CENTERS = [float(x) for x in os.environ.get('BITE_CENTERS', '13.6,17.6,23.6,27.6').split(',')]
BITE_HALF = 1.0


def in_bite_window(t):
    return any(abs(t - c) <= BITE_HALF for c in BITE_CENTERS)


PREMOVE = 0.25        # 收竿前提前这么久把鼠标挪到鱼漂上做确认（确认一般要 0.1~0.2 秒）
EARLY_RECAST = os.environ.get('EARLY_RECAST', '1') == '1'
# 收竿时机实验：几个延时轮流用，统计各自钓到率；每个都试够 MIN_TRIALS 次后，八成时间用最好的那个
DELAYS = [float(x) for x in os.environ.get('SINK_DELAYS', '0.35,0.50,0.65').split(',')]
MIN_TRIALS = 15
DELAY_F = os.path.join(ROOT, "delay_stats.json")


def _load_delay_stats():
    try:
        with open(DELAY_F) as fh:
            d = json.load(fh)
        return {float(k): v for k, v in d.items()}
    except Exception:
        return {}


_dstats = _load_delay_stats()
_rr = [0]


def pick_delay():
    for d in DELAYS:
        _dstats.setdefault(d, [0, 0])
    if os.environ.get('SINK_DELAY'):
        return SINK_DELAY
    if all(_dstats[d][0] + _dstats[d][1] >= MIN_TRIALS for d in DELAYS):
        import random
        if random.random() < 0.8:
            return max(DELAYS, key=lambda d: _dstats[d][0] / max(1, sum(_dstats[d])))
        return random.choice(DELAYS)
    _rr[0] += 1
    return DELAYS[_rr[0] % len(DELAYS)]


def record_delay(d, got, reply):
    """只统计真咬钩：钓到 / 鱼逃走了（"没有鱼上钩"是误判，不算）"""
    if got:
        _dstats.setdefault(d, [0, 0])[0] += 1
    elif reply and "逃走" in reply:
        _dstats.setdefault(d, [0, 0])[1] += 1
    else:
        return
    try:
        with open(DELAY_F, "w") as fh:
            json.dump({str(k): v for k, v in _dstats.items()}, fh)
    except Exception:
        pass


def delay_report():
    parts = []
    for d in sorted(_dstats):
        c, e = _dstats[d]
        if c + e:
            parts.append(f"{d:.2f}s：{c}/{c + e}={100 * c // (c + e)}%")
    return "收竿时机统计（钓到/真咬钩）  " + "  ".join(parts) if parts else ""
CLICK_EXTRA = float(os.environ.get('CLICK_EXTRA', '0'))

# ---------------------------------------------------------------- 输入
_cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


class _Pt(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


_cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
_cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, _Pt, ctypes.c_uint32]
_cg.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
_cg.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
_cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
_cf.CFRelease.argtypes = [ctypes.c_void_p]


def _post(ev):
    _cg.CGEventPost(0, ev)
    _cf.CFRelease(ev)


def move(x, y):
    _post(_cg.CGEventCreateMouseEvent(None, 5, _Pt(float(x), float(y)), 0))


_cg.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
SHIFT_FLAG = 0x20000          # kCGEventFlagMaskShift
SHIFT_KEY = 56                # 左 Shift 键码


def right_click(x, y, shift=False, premoved=False):
    """shift=True：按住 Shift 右键 = 游戏自带的自动拾取（东西直接进背包）
    premoved=True：鼠标已经停在目标上，不再挪动/等待（收竿要掐准时间）"""
    if not premoved:
        move(x, y)
        time.sleep(0.03)
    if shift:
        ev = _cg.CGEventCreateKeyboardEvent(None, SHIFT_KEY, True)
        _cg.CGEventSetFlags(ev, SHIFT_FLAG)
        _post(ev)
        time.sleep(0.015)
    for typ in (3, 4):        # 右键按下 / 抬起
        ev = _cg.CGEventCreateMouseEvent(None, typ, _Pt(float(x), float(y)), 1)
        if shift:
            _cg.CGEventSetFlags(ev, SHIFT_FLAG)
        _post(ev)
        time.sleep(0.04)
    if shift:
        ev = _cg.CGEventCreateKeyboardEvent(None, SHIFT_KEY, False)
        _cg.CGEventSetFlags(ev, 0)
        _post(ev)


def key(code):
    _post(_cg.CGEventCreateKeyboardEvent(None, code, True))
    time.sleep(0.04)
    _post(_cg.CGEventCreateKeyboardEvent(None, code, False))


def frontmost():
    r = subprocess.run(["osascript", "-e",
                        'tell application "System Events" to get name of first process whose frontmost is true'],
                       capture_output=True, text=True)
    return r.stdout.strip()


def focus():
    if frontmost() == WIN_OWNER:
        return True
    for _ in range(3):
        subprocess.run(["osascript", "-e",
                        f'tell application "System Events" to set frontmost of process "{WIN_OWNER}" to true'],
                       capture_output=True)
        time.sleep(0.25)
        if frontmost() == WIN_OWNER:
            return True
    return False


# ---------------------------------------------------------------- 工具
def log(m):
    line = f"[{time.strftime('%H:%M:%S')}] {m}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def stopped():
    if os.path.exists(STOP):
        try:
            os.remove(STOP)
        except OSError:
            pass
        log("收到停止信号")
        return True
    return False


DBG = os.path.join(WOW_DIR or "", "Imports", "fishdbg.txt")


def dbg_lines():
    try:
        with open(DBG, encoding="utf-8", errors="ignore") as fh:
            return fh.read().splitlines()
    except OSError:
        return []


def server_reply(before):
    """收竿后游戏给的提示（没有鱼上钩 / 鱼跑掉了 …）"""
    old = set(before)
    for ln in dbg_lines():
        # 只认钓鱼相关的提示（区域拾取插件的"你距离太远！"之类不算）
        if ln not in old and ("UI_INFO_MESSAGE" in ln or "UI_ERROR_MESSAGE" in ln) and ("鱼" in ln or "fish" in ln.lower()):
            parts = ln.split(" ", 3)
            return parts[3].replace(" nil", "").strip() if len(parts) > 3 else ln
    return ""


def state():
    try:
        with open(STATE, encoding="utf-8", errors="ignore") as f:
            p = f.read().split()
        return {"ch": p[0] == "1", "bob": p[1] == "1", "loots": int(p[2]), "casts": int(p[3])}
    except (OSError, IndexError, ValueError):
        return None


def wait_for(pred, timeout, step=0.01):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = state()
        if s and pred(s):
            return s
        time.sleep(step)
    return None


def load_hist():
    try:
        return json.load(open(HIST))
    except Exception:
        return []


def save_hist(h):
    json.dump(h[-30:], open(HIST, "w"))


def spiral(cx, cy, step, n):
    pts = [(cx, cy)]
    x, y, dx, dy, seg = cx, cy, step, 0, 1
    while len(pts) < n:
        for _ in range(2):
            for _ in range(seg):
                x, y = x + dx, y + dy
                pts.append((x, y))
            dx, dy = -dy, dx
        seg += 1
    return pts[:n]


# ---------------------------------------------------------------- 找鱼漂
BOX_MARGIN = 60
DEFAULT_BOX = (0.38, 0.66, 0.15, 0.48)   # 窗口比例：x0, x1, y0, y1（角色正前方的落点范围）


def search_box(rect, hist):
    """鱼漂搜索框（窗口内坐标）：默认的角色正前方大范围，并上最近确认过的落点（留余量）。
    历史落点少的时候框不会太窄，漏掉落在边上的鱼漂。"""
    w, h = rect[2], rect[3]
    b = DEFAULT_BOX
    x0, x1, y0, y1 = int(w * b[0]), int(w * b[1]), int(h * b[2]), int(h * b[3])
    recent = hist[-30:]
    if len(recent) >= 3:
        xs = [p[0] for p in recent]
        ys = [p[1] for p in recent]
        x0, x1 = min(x0, min(xs) - BOX_MARGIN), max(x1, max(xs) + BOX_MARGIN)
        y0, y1 = min(y0, min(ys) - BOX_MARGIN), max(y1, max(ys) + BOX_MARGIN)
    # 防止异常点把框撑太大
    x0, x1 = max(x0, int(w * 0.25)), min(x1, int(w * 0.75))
    y0, y1 = max(y0, int(h * 0.13)), min(y1, int(h * 0.55))
    return x0, x1, y0, y1


CHG_T = 12             # 抛竿前后亮度差超过这个算"变了"
LOC_TRIES = [0]
STATIC_F = os.path.join(ROOT, "static_masks.npz")
_static = {"masks": None}


def _dilate(m, r):
    from numpy.lib.stride_tricks import sliding_window_view
    return sliding_window_view(np.pad(m, r), (2 * r + 1, 2 * r + 1)).any(axis=(2, 3))


def static_mask(shape):
    """每次抛竿都会变的地方（头顶"<钓鱼>"字、鱼竿、角色动作）——不可能是鱼漂"""
    ms = _static["masks"]
    if ms is None:
        try:
            ms = list(np.load(STATIC_F)["masks"])
        except Exception:
            ms = []
        _static["masks"] = ms
    ms = [m for m in ms if m.shape == shape]
    _static["masks"] = ms
    if len(ms) < 2:
        return np.zeros(shape, bool)
    need = max(2, (len(ms) + 1) // 2)
    return _dilate(np.sum(ms, axis=0) >= need, 4)


def push_static(chg):
    ms = (_static["masks"] or []) + [chg]
    _static["masks"] = ms[-6:]
    try:
        np.savez_compressed(STATIC_F, masks=np.array(_static["masks"]))
    except Exception:
        pass


def change_blobs(mask, win=12, min_cnt=10, k=3, sep=26):
    """mask 里最密的几团（12x12 窗口内至少 min_cnt 个点），返回各团的质心（mask 坐标）"""
    H, W = mask.shape
    if H < win or W < win:
        return []
    m = mask.astype(np.int32)
    S = np.pad(m.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    dens = (S[win:, win:] - S[:-win, win:] - S[win:, :-win] + S[:-win, :-win]).astype(np.float32)
    out = []
    for _ in range(k):
        i = int(np.argmax(dens))
        yy, xx = divmod(i, dens.shape[1])
        if dens[yy, xx] < min_cnt:
            break
        cy0, cy1 = max(0, yy - 6), min(H, yy + win + 6)
        cx0, cx1 = max(0, xx - 6), min(W, xx + win + 6)
        ys, xs = np.nonzero(mask[cy0:cy1, cx0:cx1])
        out.append((cx0 + int(xs.mean()), cy0 + int(ys.mean())))
        dens[max(0, yy - sep):yy + sep, max(0, xx - sep):xx + sep] = -1
    return out


def locate(rect, hist, cands=None):
    w, h = rect[2], rect[3]
    # 先把鼠标挪到角色脚下，等残留的提示框消失
    move(rect[0] + w // 2, rect[1] + int(h * 0.75))
    wait_for(lambda s: not s["bob"], 1.5)
    bx0, bx1, by0, by1 = search_box(rect, hist)
    cx, cy = (bx0 + bx1) // 2, (by0 + by1) // 2
    t0 = time.time()
    pts = []
    # 每个候选点周围先小范围细扫（5x5、步长 8），再在第一候选周围扩大，最后才全框螺旋
    for (qx, qy) in (cands or [])[:3]:
        pts += spiral(qx, qy, 8, 25)
    if cands:
        pts += spiral(cands[0][0], cands[0][1], 10, 81)
    if len(hist) >= 3:
        cx = int(np.median([p[0] for p in hist[-15:]]))
        cy = int(np.median([p[1] for p in hist[-15:]]))
    pts += spiral(cx, cy, SCAN_STEP, 900)
    LOC_TRIES[0] = 0
    for (x, y) in pts:
        if time.time() - t0 > LOCATE_MAX:
            break
        if not (bx0 - 20 <= x <= bx1 + 20 and by0 - 20 <= y <= by1 + 20):
            continue
        LOC_TRIES[0] += 1
        move(rect[0] + x, rect[1] + y)
        time.sleep(SCAN_DWELL)
        s = state()
        if s is None:
            continue
        if not s["ch"]:
            return None
        if s["bob"]:
            return (x, y)
    return None


# ---------------------------------------------------------------- 一竿
def one_cast(rect, idx, hist):
    if not focus():
        log(f"#{idx} 无法把游戏切到前台（当前前台：{frontmost()}），10 秒后再试")
        return "nofocus"
    s0 = state() or {"loots": 0}
    bx0, by0 = int(rect[2] * 0.08), int(rect[3] * 0.12)
    bw, bh = int(rect[2] * 0.84), int(rect[3] * 0.46)
    # 鼠标先挪到角色脚下，免得光标出现在抛竿前后的画面里被当成鱼漂
    move(rect[0] + rect[2] // 2, rect[1] + int(rect[3] * 0.75))
    time.sleep(0.05)
    pre = cgsnap.gray(rect[0] + bx0, rect[1] + by0, bw, bh)
    key(CAST_KEYCODE)
    c0 = s0.get("casts", 0)
    if not wait_for(lambda s: s["casts"] > c0, 2.5):
        log(f"#{idx} 抛竿失败：插件没报告钓鱼中（战斗中？没蓝？1 号格不是钓鱼？）")
        return "retry"
    t_cast = time.time()
    time.sleep(LAND)

    cands = []
    post = cgsnap.gray(rect[0] + bx0, rect[1] + by0, bw, bh)
    n_dark = 0
    if pre is not None and post is not None and pre.shape == post.shape:
        diff = post.astype(np.int16) - pre.astype(np.int16)
        x0, x1, y0, y1 = search_box(rect, hist)
        rx0, rx1 = max(0, x0 - bx0), min(bw, x1 - bx0)
        ry0, ry1 = max(0, y0 - by0), min(bh, y1 - by0)
        # 抛竿后"变了"的地方，去掉每竿都会变的（头顶字/鱼竿/角色），剩下最密的一团就是鱼漂
        chg = np.abs(diff) > CHG_T
        m = chg & ~static_mask(chg.shape)
        push_static(chg)
        for (px, py) in change_blobs(m[ry0:ry1, rx0:rx1]):
            cands.append((bx0 + rx0 + px, by0 + ry0 + py))
        # 上一竿的鱼漂在抛竿前的截图里还没消失，它"消失"也算变化 → 这种候选放到最后
        if hist:
            lx, ly = hist[-1]
            near = [c for c in cands if abs(c[0] - lx) <= 22 and abs(c[1] - ly) <= 22]
            cands = [c for c in cands if c not in near] + near
        n_dark = len(cands)
        try:
            np.savez_compressed(os.path.join(ROOT, "traces", f"loc{idx % 10}.npz"),
                                pre=pre.astype(np.uint8), post=post.astype(np.uint8),
                                box=np.array([bx0, by0, x0, x1, y0, y1]), cands=np.array(cands))
        except Exception:
            pass
    hov = locate(rect, hist, cands)
    if not hov:
        log(f"#{idx} 没找到鱼漂（{time.time() - t_cast:.1f}s，候选{n_dark}个）")
        return "no_bob"
    hist.append(hov)
    save_hist(hist)
    log(f"#{idx} 鱼漂 {hov} 用时 {time.time() - t_cast:.1f}s 试了{LOC_TRIES[0]}个点（候选{n_dark}个）")
    locate_done = time.time()

    # 鼠标挪到角色脚下，避免遮挡鱼漂
    move(rect[0] + rect[2] // 2, rect[1] + int(rect[3] * 0.75))
    # 等鱼漂落稳（抛竿后至少 2.2 秒）再取参考
    time.sleep(max(0.0, 2.2 - (time.time() - t_cast)))

    # 盯的框对准鱼漂本体：提示点附近、离提示点最近的一团变化（排除每竿都变的地方和上一竿鱼漂的位置）
    cx, cy = hov[0], hov[1] + 6
    cur = cgsnap.gray(rect[0] + bx0, rect[1] + by0, bw, bh)
    if pre is not None and cur is not None and pre.shape == cur.shape:
        chg2 = (np.abs(cur.astype(np.int16) - pre.astype(np.int16)) > CHG_T) & ~static_mask(cur.shape)
        if len(hist) >= 2:
            px_, py_ = hist[-2]
            if not (abs(px_ - hov[0]) <= 22 and abs(py_ - hov[1]) <= 22):
                chg2[max(0, py_ - 24 - by0):max(0, py_ + 24 - by0), max(0, px_ - 24 - bx0):max(0, px_ + 24 - bx0)] = False
        lx0, ly0 = max(0, hov[0] - 55 - bx0), max(0, hov[1] - 45 - by0)
        lx1, ly1 = min(bw, hov[0] + 55 - bx0), min(bh, hov[1] + 45 - by0)
        bl = change_blobs(chg2[ly0:ly1, lx0:lx1], win=10, min_cnt=8)
        if bl:
            bx_, by_ = min(bl, key=lambda q: (q[0] + lx0 + bx0 - hov[0]) ** 2 + (q[1] + ly0 + by0 - hov[1]) ** 2)
            cx, cy = bx0 + lx0 + bx_, by0 + ly0 + by_
    REC = bool(os.environ.get('RECORD_ONLY'))
    P = 34 if REC else 22                  # 盯的区域：鱼漂本体周围 44x44（录像模式 68x68）
    gx, gy = rect[0] + cx - P, rect[1] + cy - P
    hist_f, motions, frames, trace = [], [], [], []
    baseline_frame = None
    vys = []
    hot = 0
    t0 = time.time()
    result = None
    while True:
        if stopped():
            result = "stop"
            break
        st = state()
        if st and not st["ch"]:
            dur = time.time() - t_cast
            early = dur < 29.0
            log(f"#{idx}   本竿结束、没看到咬钩 持续{dur:.1f}s"
                + (f"  ← 漏掉了咬钩（咬钩约在 {dur - 5.0:.1f}s）" if early else ""))
            result = "missed_bite" if early else "no_bite"
            break
        g = cgsnap.gray(gx, gy, 2 * P, 2 * P)
        if g is None:
            continue
        g = g.astype(np.float32)
        hist_f.append(g)
        if len(hist_f) > 4:
            hist_f.pop(0)
        if len(hist_f) < 4:
            continue
        m = float(np.abs(g - hist_f[0]).mean())     # 与 3 帧前相比的变化量
        tc = time.time() - t_cast
        trace.append((round(tc, 3), round(m, 3)))
        frames.append(g.astype(np.uint8))
        if len(frames) > 300 and not REC:
            frames.pop(0)
        # 鱼漂上下位置：与参考帧中心 24x24 做匹配
        vy = None
        if baseline_frame is not None:
            tm0 = baseline_frame[P - 12:P + 12, P - 12:P + 12]
            best = None
            for ddy in range(-6, 7):
                for ddx in range(-3, 4):
                    e = float(np.abs(g[P - 12 + ddy:P + 12 + ddy, P - 12 + ddx:P + 12 + ddx] - tm0).mean())
                    if best is None or e < best[0]:
                        best = (e, ddy)
            vy = best[1]
            vys.append(vy)
        if time.time() - t0 > SETTLE and len(motions) >= 40:
            base = float(np.median(motions[-150:]))
            # 只认大水花：真咬钩时变化量是平时的 3~4 倍，鱼漂平时晃动只有 1~1.5 倍
            # （之前用"鱼漂上下跳"判断太敏感，游戏回"没有鱼上钩"）
            thr = max(1.8, base * SPLASH_RATIO, float(np.percentile(motions[-200:], 97)) * 1.4)
            # 咬钩只会发生在抛竿后固定的几个时刻（实测 ≈13.6/17.6/23.6/27.6 秒），窗口外的动静（青蛙爬过、
            # 名字牌飘进来、鱼漂待机晃动）一律不理
            spike = m > thr and in_bite_window(tc)
            if spike:
                hot += 1
            else:
                hot = 0
            if hot >= 2 and not os.environ.get('RECORD_ONLY'):
                # 录像实测（72 帧/秒）：水花起 → 0.08s 先往下点一下又弹回 → 慢慢沉，约 0.5s 沉到最低
                # → 约 0.8s 开始往回浮。按玩家经验在"沉到最低、正要往回弹"那一下收：
                # 识别到水花后 SINK_DELAY 秒点（识别本身比水花起点晚约 0.05s）。
                # 同时确认这是真水花：峰值要够大，小波动不点、继续盯。
                tj = time.time()
                buf = list(hist_f)
                peak = m
                need = max(PEAK_MIN, base * PEAK_RATIO)
                delay = pick_delay()
                while True:
                    el = time.time() - tj
                    if el >= delay - PREMOVE and peak >= need:
                        break                       # 快到最低点了，而且确认是真水花
                    if el >= CONFIRM_MAX:
                        break                       # 等到这时候峰值还不够 → 假警报
                    g2 = cgsnap.gray(gx, gy, 2 * P, 2 * P)
                    if g2 is None:
                        continue
                    g2 = g2.astype(np.float32)
                    buf.append(g2)
                    buf.pop(0)
                    m2 = float(np.abs(g2 - buf[0]).mean())
                    trace.append((round(time.time() - t_cast, 3), round(m2, 3)))
                    frames.append(g2.astype(np.uint8))
                    peak = max(peak, m2)
                if peak < need:
                    log(f"#{idx}   忽略小波动 t={tc:.2f}s 峰{peak:.2f}（平时{base:.2f}）")
                    hot = 0
                    hist_f = buf[-4:]
                    continue
                # 先把鼠标停到鱼漂上，确认插件报告"鼠标下是鱼漂、不是怪"才点：
                # 防止小动物经过时被当成咬钩、右键点到它身上变成攻击
                ok_pt = None
                for (ox, oy) in ((0, 0), (0, 5), (0, -5), (5, 0), (-5, 0)):
                    move(rect[0] + hov[0] + ox, rect[1] + hov[1] + oy)
                    if wait_for(lambda s: s["bob"], 0.07, 0.005):
                        ok_pt = (hov[0] + ox, hov[1] + oy)
                        break
                if not ok_pt:
                    log(f"#{idx}   ⚠ 鼠标下不是鱼漂（可能有小动物挡着），这下不点 t={tc:.2f}s 峰{peak:.2f}")
                    move(rect[0] + rect[2] // 2, rect[1] + int(rect[3] * 0.75))
                    hot = 0
                    hist_f = []
                    continue
                dbg_before = dbg_lines()
                rest = delay - 0.015 - (time.time() - tj)   # 0.015 = Shift 提前量，让右键按下正好落在设定时刻
                if rest > 0:
                    time.sleep(rest)
                t_down = time.time() + 0.015
                right_click(rect[0] + ok_pt[0], rect[1] + ok_pt[1], shift=True, premoved=True)
                t_c = time.time()
                log(f"#{idx}   收竿 水花t={tc:.2f}s 变化{m:.2f}→峰{peak:.2f}（平时{base:.2f}） 水花后 {t_down - tj:.2f}s 按下（设定{delay:.2f}）")
                # 结果：拾取 / 游戏提示 / 钓鱼结束，哪个先到就往下走（不再傻等）
                got, reply = False, ""
                while time.time() - t_c < 2.5:
                    s = state()
                    if s and s["loots"] > s0["loots"]:
                        got = True
                        break
                    reply = server_reply(dbg_before)
                    if reply or (s and not s["ch"]):
                        break
                    time.sleep(0.02)
                if not reply:
                    reply = server_reply(dbg_before)
                if reply:
                    log(f"#{idx}   游戏提示：{reply}")
                if got:
                    # 确认进包（Shift 自动拾取一般 0.2 秒内就进包）
                    t_l = time.time()
                    bag = ""
                    while time.time() - t_l < 1.5 and not bag:
                        for ln in dbg_lines():
                            if ln not in dbg_before and "CHAT_MSG_LOOT" in ln:
                                bag = ln.split("CHAT_MSG_LOOT", 1)[1].replace(" nil", "").strip()
                                break
                        if not bag:
                            time.sleep(0.03)
                    log(f"#{idx}   " + (f"进包：{bag}" if bag else "⚠ 拾取了但没看到进包提示"))
                record_delay(delay, got, reply)
                if got or not reply or not EARLY_RECAST:
                    # 等这一竿的引导结束再抛（钓到时很快就结束）
                    wait_for(lambda s: not s["ch"], 1.6)
                # 鱼逃走/没上钩：游戏要再过约 1 秒才结束引导，不等了，直接再抛（抛竿会打断旧的引导）
                log(f"#{idx}   收竿到可再抛 {time.time() - t_c:.2f}s")
                result = "loot" if got else "miss"
                break
            if hot == 0 and len(trace) % 30 == 0:
                baseline_frame = g.copy()
        motions.append(m)
    # 保存本竿记录供分析
    try:
        os.makedirs(os.path.join(ROOT, "traces"), exist_ok=True)
        np.savez_compressed(os.path.join(ROOT, "traces", f"c{idx % 30}_{result}.npz"),
                            trace=np.array(trace), frames=np.array(frames))
    except Exception as e:
        log(f"保存记录失败 {e}")
    return result


def main():
    open(LOG, "w").close()
    if not WOW_DIR or not os.path.isdir(WOW_DIR):
        log("没设置游戏目录：export WOW_DIR=/path/to/TurtleWoW 或在 config.json 里写 {\"wow_dir\": \"...\"}")
        return
    rect = macwin.win_rect(WIN_OWNER)
    if not rect:
        log("没找到游戏窗口")
        return
    if state() is None:
        log("读不到插件状态文件，确认 AutoFish 已加载")
        return
    log(f"开始 窗口={rect}")
    hist = load_hist()
    cnt = {}
    fails = 0
    n = 0
    t_start = time.time()
    max_casts = int(os.environ.get('MAX_CASTS', '0'))
    while not stopped():
        if max_casts and n >= max_casts:
            break
        n += 1
        rect = macwin.win_rect(WIN_OWNER) or rect
        r = one_cast(rect, n, hist)
        if r == "stop":
            break
        if r == "nofocus":
            # 有别的窗口在前台（比如你在用电脑）：等一会再试，不算失败
            n -= 1
            time.sleep(10)
            continue
        cnt[r] = cnt.get(r, 0) + 1
        if r == "loot":
            log(f"   ✓ 钓到！累计 {cnt['loot']} 条 / {n} 竿")
        elif r == "miss":
            log("   ✗ 收竿但没拾取（误判或点晚）")
        fails = fails + 1 if r == "retry" else 0
        if fails >= 8:
            log("连续 8 次抛竿失败，停止")
            break
        if n % 20 == 0:
            mins = (time.time() - t_start) / 60
            log(f"== {n} 竿 {mins:.0f} 分钟 统计 {cnt}")
            if delay_report():
                log(delay_report())
        time.sleep(0.05 if r in ("loot", "miss") else 0.2)
    log(f"结束 {n} 竿：{cnt}")
    if delay_report():
        log(delay_report())


if __name__ == "__main__":
    main()
