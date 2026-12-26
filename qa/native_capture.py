"""Target-only PrintWindow capture. No mouse, focus, resizing or desktop pixels."""
import argparse
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parents[1] / 'previews' / 'desktop-native'
u = C.WinDLL("user32", use_last_error=True)
dwm = C.WinDLL("dwmapi")
gdi = C.WinDLL("gdi32")
P = C.c_void_p
R = W.RECT
I = C.c_int
U = C.c_uint
L = C.c_ssize_t
CB = C.WINFUNCTYPE(I, P, L)


def api(lib, name, result, *types):
    f = getattr(lib, name)
    f.argtypes, f.restype = types, result
    return f


enum = api(u, "EnumWindows", I, CB, L)
getpid = api(u, "GetWindowThreadProcessId", U, P, P)
visible = api(u, "IsWindowVisible", I, P)
minimized = api(u, "IsIconic", I, P)
title = api(u, "GetWindowTextW", I, P, W.LPWSTR, I)
classname = api(u, "GetClassNameW", I, P, W.LPWSTR, I)
getstyle = api(u, "GetWindowLongW", I, P, I)
dpi = api(u, "GetDpiForWindow", U, P)
permonitor = api(u, "SetThreadDpiAwarenessContext", P, P)
winrect = api(u, "GetWindowRect", I, P, P)
clientrect = api(u, "GetClientRect", I, P, P)
toscreen = api(u, "ClientToScreen", I, P, P)
attr = api(dwm, "DwmGetWindowAttribute", I, P, U, P, U)
send = api(u, "SendMessageTimeoutW", L, P, U, P, L, U, U, P)
printwindow = api(u, "PrintWindow", I, P, P, U)
getdc = api(u, "GetWindowDC", P, P)
releasedc = api(u, "ReleaseDC", I, P, P)
memdc = api(gdi, "CreateCompatibleDC", P, P)
deletedc = api(gdi, "DeleteDC", I, P)
delete = api(gdi, "DeleteObject", I, P)
select = api(gdi, "SelectObject", P, P, P)
dib = api(gdi, "CreateDIBSection", P, P, P, U, P, P, U)


class TitleInfo(C.Structure):
    _fields_ = [("size", U), ("title", R), ("states", U*6), ("rects", R*6)]


def rect(r):
    return [r.left, r.top, r.right, r.bottom]


def info(h):
    p = U()
    getpid(h, C.byref(p))
    name, cls = C.create_unicode_buffer(256), C.create_unicode_buffer(128)
    title(h, name, 256)
    classname(h, cls, 128)
    return p.value, name.value, cls.value


def find(pid, name):
    result = []
    @CB
    def visit(h, _):
        p = U()
        getpid(h, C.byref(p))
        if p.value == pid and visible(h) and not minimized(h) and info(h)[1] == name:
            result.append(h)
        return 1
    enum(visit, 0)
    if len(result) != 1:
        raise RuntimeError(f"Expected one visible, restored {name!r} for PID {pid}. Found {len(result)}.")
    return result[0]


def read(h, key, typ=U):
    x = typ()
    if attr(h, key, C.byref(x), C.sizeof(x)):
        return None
    return rect(x) if typ == R else x.value


def msg(h, m, param=0):
    result = L()
    if not send(h, m, None, param, 2, 750, C.byref(result)):
        return None
    return result.value


def pixels(h, w, ht):
    if not 0 < w*ht <= 64_000_000:
        raise RuntimeError("Unexpected dimensions")
    src = getdc(h)
    if not src:
        raise C.WinError(C.get_last_error())
    dc = bmp = prev = None
    try:
        dc = memdc(src)
        header = (I*10)(40, w, -ht, 32*65536+1, 0, 0, 0, 0, 0, 0)
        ptr = P()
        bmp = dib(src, C.byref(header), 0, C.byref(ptr), None, 0)
        if not dc or not bmp:
            raise C.WinError(C.get_last_error())
        prev = select(dc, bmp)
        if not printwindow(h, dc, 2):
            raise RuntimeError("PrintWindow failed; no desktop fallback")
        gdi.GdiFlush()
        return Image.frombytes("RGB", (w, ht), C.string_at(ptr, 4*w*ht), "raw", "BGRX")
    finally:
        if prev:
            select(dc, prev)
        if bmp:
            delete(bmp)
        if dc:
            deletedc(dc)
        releasedc(h, src)


def probe(h, pid, stem, name="海斗助手", theme=None):
    context = permonitor(-4)
    try:
        actual, text, cls = info(h)
        if (actual, text) != (pid, name) or not visible(h) or minimized(h):
            raise RuntimeError("This HWND is hidden/minimized or does not match the requested PID and title")
        wr, cr, origin = R(), R(), W.POINT()
        if not (winrect(h, C.byref(wr)) and clientrect(h, C.byref(cr)) and toscreen(h, C.byref(origin))):
            raise C.WinError(C.get_last_error())
        outer = read(h, 9, R) or rect(wr)
        style = getstyle(h, -16) & 0xffffffff
        bits = dict(caption=0xc00000, system_menu=0x80000, resize=0x40000, minimize=0x20000, maximize=0x10000)
        flags = {k: (style & v) == v for k,v in bits.items()}
        t = TitleInfo(C.sizeof(TitleInfo))
        msg(h, 0x033f, C.addressof(t))
        def hit(x,y):
            return msg(h, 0x84, (x & 65535) | ((y & 65535)<<16))
        buttons = {}
        for k,i in (("minimize",2),("maximize",3),("close",5)):
            a,b,c,d = rect(t.rects[i])
            # Windows can return HTCAPTION for an inactive window's caption
            # buttons. Prefer the native titlebar accessibility state here.
            buttons[k] = dict(state=t.states[i],rect=[a,b,c,d],
                              enabled_visible=c>a and d>b and not (t.states[i] & 0x18001),
                              hit=hit((a+c)//2,(b+d)//2) if c>a and d>b else None)
        def rgb(v):
            return "#" + v.to_bytes(4, "little")[:3].hex() if v is not None and v < 0x1000000 else None
        x1,y1,x2,y2 = outer
        center_hit = hit((x1+x2)//2, (y1+origin.y)//2)
        if msg(h,0) is None:
            raise RuntimeError("Unresponsive window")
        im = pixels(h, wr.right-wr.left, wr.bottom-wr.top)
        if info(h)[:2] != (pid,name):
            raise RuntimeError("Window changed before capture completed")
        im = im.crop((x1-wr.left,y1-wr.top,x2-wr.left,y2-wr.top))
        y = (origin.y-y1)//2
        if not 3 < y < 180:
            raise RuntimeError("No caption area")
        strip = im.crop((im.width//3, y-3, im.width*2//3, y+4))
        color = max(strip.getcolors(strip.width*strip.height))[1]
        mode = "dark" if sum(color)<384 else "light"
        report = dict(pid=pid,hwnd=h,title=text,window_class=cls,dpi=dpi(h),scale=dpi(h)/96,
                      frame=outer,client=[origin.x,origin.y,cr.right,cr.bottom],style=hex(style),flags=flags,
                      buttons=buttons,caption_drag_hit=center_hit,caption_button_bounds=read(h,5,R),
                      dwm_dark=read(h,20),dwm_caption=rgb(read(h,35)),dwm_text=rgb(read(h,36)),
                      caption_sample="#%02x%02x%02x"%color,caption_theme=mode,
                      method="PrintWindow(PW_RENDERFULLCONTENT)",native_ok=all(flags.values()) and center_hit==2)
        report['buttons_ok'] = all(b["enabled_visible"] for b in buttons.values())
        report['passed'] = report['native_ok'] and report['buttons_ok'] and (not theme or mode==theme) and any(color)
        stem = Path(stem)
        stem.parent.mkdir(parents=True,exist_ok=True)
        im.save(str(stem)+".png")
        Path(str(stem)+".json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        return report
    finally:
        if context:
            permonitor(context)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument('--pid',type=int,required=True)
    p.add_argument('--title',default="海斗助手")
    p.add_argument('--hwnd',type=lambda s:int(s,0))
    p.add_argument('--stem',default=str(HERE/'installed'))
    p.add_argument('--theme',choices=['dark','light'])
    args=p.parse_args()
    h=args.hwnd or find(args.pid,args.title)
    report=probe(h,args.pid,args.stem,args.title,args.theme)
    print(json.dumps(report,ensure_ascii=False))
    raise SystemExit(0 if report['passed'] else 1)
