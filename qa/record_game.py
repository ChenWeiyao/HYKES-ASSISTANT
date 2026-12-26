"""一次性本地 4K 对局验收录像，不随浮窗自动运行。仅 Windows。"""
from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as wt
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "录像"
GAME = "league of legends.exe"
WIDTH, HEIGHT = 3840, 2160
user, gdi = c.WinDLL("user32",use_last_error=True), c.WinDLL("gdi32",use_last_error=True)


def api(mod, name, result, *args):
    f = getattr(mod, name)
    f.restype, f.argtypes = result, args
    return f


api(user,"SetThreadDpiAwarenessContext",wt.HANDLE,wt.HANDLE)(-4)
api(user,"GetForegroundWindow",wt.HWND)
api(user,"IsWindowVisible",wt.BOOL,wt.HWND)
api(user,"IsIconic",wt.BOOL,wt.HWND)
api(user,"GetWindowThreadProcessId",wt.DWORD,wt.HWND,c.POINTER(wt.DWORD))
api(user,"GetClientRect",wt.BOOL,wt.HWND,c.POINTER(wt.RECT))
api(user,"ClientToScreen",wt.BOOL,wt.HWND,c.POINTER(wt.POINT))
api(user,"GetDC",wt.HDC,wt.HWND)
api(user,"ReleaseDC",c.c_int,wt.HWND,wt.HDC)
api(gdi,"CreateCompatibleDC",wt.HDC,wt.HDC)
api(gdi,"CreateDIBSection",wt.HBITMAP,wt.HDC,wt.LPVOID,wt.UINT,c.POINTER(wt.LPVOID),wt.HANDLE,wt.DWORD)
api(gdi,"SelectObject",wt.HANDLE,wt.HDC,wt.HANDLE)
api(gdi,"DeleteObject",wt.BOOL,wt.HANDLE)
api(gdi,"DeleteDC",wt.BOOL,wt.HDC)
api(gdi,"BitBlt",wt.BOOL,wt.HDC,c.c_int,c.c_int,c.c_int,c.c_int,wt.HDC,c.c_int,c.c_int,wt.DWORD)
api(gdi,"GdiFlush",wt.BOOL)


def locate_game():
    # 只查前台窗口，待命时不轮询整张系统进程表。
    h=user.GetForegroundWindow()
    pid=wt.DWORD()
    if not h or not user.GetWindowThreadProcessId(h,c.byref(pid)) or not pid.value:
        return None
    try:
        p=psutil.Process(pid.value)
        if p.name().lower()==GAME and target(p)==h:
            return p
    except psutil.Error:
        pass
    return None


def target(p):
    h=user.GetForegroundWindow()
    pid=wt.DWORD()
    if not h or not user.GetWindowThreadProcessId(h,c.byref(pid)) or pid.value!=p.pid:
        return None
    rect,pt=wt.RECT(),wt.POINT()
    if (not user.IsWindowVisible(h) or user.IsIconic(h) or not user.GetClientRect(h,c.byref(rect))
            or not user.ClientToScreen(h,c.byref(pt))):
        return None
    if (pt.x,pt.y,rect.right,rect.bottom)!=(0,0,WIDTH,HEIGHT):
        return None
    return h


class Capture:
    """从前台游戏的屏幕矩形取得合成帧，包含可穿透的助手。"""
    def __init__(self):
        self.dc=user.GetDC(None)
        self.mem=gdi.CreateCompatibleDC(self.dc)
        self.buf=wt.LPVOID()
        import struct
        hdr=c.create_string_buffer(struct.pack("<IiiHHIIiiII",40,WIDTH,-HEIGHT,1,32,0,0,0,0,0,0))
        self.bitmap=gdi.CreateDIBSection(self.dc,hdr,0,c.byref(self.buf),None,0)
        if not self.bitmap or not self.mem or not self.buf.value:
            raise c.WinError(c.get_last_error())
        self.original=gdi.SelectObject(self.mem,self.bitmap)
        self.bytes=memoryview((c.c_ubyte*(WIDTH*HEIGHT*4)).from_address(self.buf.value)).cast('B')

    def frame(self,p):
        hwnd=target(p)
        if not hwnd:
            return None
        if not gdi.BitBlt(self.mem,0,0,WIDTH,HEIGHT,self.dc,0,0,0x40CC0020):
            return None
        gdi.GdiFlush()
        if target(p)!=hwnd:
            return None
        return self.bytes

    def close(self):
        gdi.SelectObject(self.mem,self.original)
        gdi.DeleteObject(self.bitmap)
        gdi.DeleteDC(self.mem)
        user.ReleaseDC(None,self.dc)


def begin(path,log):
    args=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-n",
          "-use_wallclock_as_timestamps","1","-f","rawvideo","-pixel_format","bgra",
          "-video_size",f"{WIDTH}x{HEIGHT}","-framerate","60","-i","pipe:0",
          "-an","-fps_mode","vfr","-c:v","h264_nvenc","-preset","p3","-rc","vbr",
          "-cq","20","-b:v","14M","-maxrate","28M","-bufsize","48M","-g","50",
          "-bf","0","-flush_packets","1",str(path)]
    return subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,
                            stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)


def finish(encoder,mkv,log):
    try:
        encoder.stdin.close()
    except BrokenPipeError:
        pass
    if encoder.wait(timeout=60):
        raise RuntimeError("编码失败，查看同名日志")
    final=mkv.with_suffix(".mp4")
    subprocess.run(["ffmpeg","-nostdin","-loglevel","error","-n","-i",str(mkv),"-map","0:v",
                    "-an","-c:v","copy","-movflags","+faststart",str(final)],check=True,
                    stderr=log,creationflags=subprocess.CREATE_NO_WINDOW,timeout=180)
    probe=subprocess.check_output(["ffprobe","-loglevel","error","-show_entries",
           "stream=codec_type,codec_name,width,height,avg_frame_rate,pix_fmt,nb_frames:format=duration,size",
           "-of","json",str(final)],creationflags=subprocess.CREATE_NO_WINDOW)
    info=json.loads(probe)
    streams=info["streams"]
    if len(streams)!=1 or (streams[0].get("width"),streams[0].get("height"))!=(WIDTH,HEIGHT):
        raise RuntimeError("封装验证失败")
    mkv.unlink()
    return info


def run(opts):
    folder=ROOT/"scratch" if opts.self_test else OUT
    folder.mkdir(exist_ok=True)
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    stem=folder/(("encoder-test-" if opts.self_test else "海克斯-4K-")+stamp)
    mkv=stem.with_suffix(".mkv")
    def event(status,**meta):
        row={"time":datetime.now().astimezone().isoformat(timespec="milliseconds"),"status":status,**meta}
        with stem.with_suffix(".jsonl").open("a",encoding="utf-8") as out:
            out.write(json.dumps(row,ensure_ascii=False)+"\n")
    if not all(shutil.which(c) for c in ("ffmpeg","ffprobe")):
        raise RuntimeError("需要 FFmpeg 和 ffprobe")
    if not opts.self_test and (user.GetSystemMetrics(0),user.GetSystemMetrics(1))!=(WIDTH,HEIGHT):
        raise RuntimeError("当前主屏不是 3840×2160")
    event("armed",seconds=opts.wait)
    capture=enc=None
    count=0
    start=last=next_at=0
    reason="finished"
    if opts.self_test:
        pixels=bytearray(b"\x23\x19\x0b\xff")*(WIDTH*HEIGHT)
    else:
        until=time.monotonic()+opts.wait
        p=locate_game()
        while not p and time.monotonic()<until and not stem.with_suffix(".stop").exists():
            time.sleep(.5)
            p=locate_game()
        if not p:
            event("no_game")
            return
        event("game_detected")
    active=False
    deadline=time.monotonic()+(3 if opts.self_test else 4200)
    with stem.with_suffix(".log").open("xb") as log:
        try:
            while time.monotonic()<deadline:
                now=time.monotonic()
                if now<next_at:
                    time.sleep(next_at-now)
                next_at=max(next_at+1/24,time.monotonic())
                if stem.with_suffix(".stop").exists():
                    reason="stopped"
                    break
                if opts.self_test:
                    offset=(count%HEIGHT)*WIDTH*4
                    pixels[offset:offset+WIDTH*4]=b"\x77\xce\xfa\xff"*WIDTH
                    frame=pixels
                else:
                    if not p.is_running() or p.name().lower()!=GAME:
                        reason="game_exit"
                        break
                    if not target(p):
                        if active:
                            event("paused",frames=count)
                            active=False
                        if capture:
                            capture.close()
                            capture=None
                        time.sleep(.15)
                        continue
                    if capture is None:
                        capture=Capture()
                    frame=capture.frame(p)
                    if frame is None:
                        continue
                if not enc:
                    enc=begin(mkv,log)
                    start=last=time.monotonic()
                if not active:
                    active=True
                    event("recording",frames=count)
                if time.monotonic()-last>=10:
                    if shutil.disk_usage(folder).free<5*1024**3:
                        reason="disk_low"
                        break
                    event("sample",frames=count,elapsed=round(time.monotonic()-start,2))
                    last=time.monotonic()
                enc.stdin.write(frame)
                count+=1
        except (KeyboardInterrupt,psutil.NoSuchProcess):
            reason="interrupted"
        finally:
            if capture:
                capture.close()
            if enc:
                info=finish(enc,mkv,log)
                event("saved",reason=reason,frames=count,media=info)
                print(stem.with_suffix(".mp4"),json.dumps(info),flush=True)
            else:
                event("no_foreground_4k",reason=reason)
    if stem.with_suffix(".log").stat().st_size==0:
        stem.with_suffix(".log").unlink()


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--self-test",action="store_true")
    args.add_argument("--wait",type=int,default=600)
    opts=args.parse_args()
    if opts.self_test:
        run(opts)
    else:
        from PyQt5.QtCore import QLockFile
        OUT.mkdir(exist_ok=True)
        lock=QLockFile(str(OUT/"recording.lock"))
        if lock.tryLock(0):
            try:
                run(opts)
            finally:
                lock.unlock()
