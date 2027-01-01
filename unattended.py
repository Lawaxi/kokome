"""Windows unattended audio acquisition. No ML imports."""

import contextlib
import datetime
import os
import shutil
import subprocess
import time
import re
from pathlib import Path
import archive as a


@contextlib.contextmanager
def awake():
    reset = None
    if os.name == "nt":
        import ctypes

        fn = ctypes.windll.kernel32.SetThreadExecutionState
        fn.argtypes = [ctypes.c_uint]
        fn.restype = ctypes.c_uint
        if fn(0x80000001):
            reset = fn
            print("下载期间已请求 Windows 保持系统唤醒，可关闭显示器。")
        else:
            print("未能请求系统保持唤醒，请检查电源选项。")
    try:
        yield
    finally:
        if reset:
            reset(0x80000000)


def short_error(ex):
    # Avoid storing signed media URLs.
    return re.sub(r"https?://\S+", "[URL]", str(ex)).strip()[:500] or type(ex).__name__


def trial():
    existing = a.catalog()
    if not existing:
        print("尚无本地目录，尝试读取一条排练录播。")
        existing = [a.register("BV1apoVBPEec", "8454333")]
    options = [(e, p) for e in existing for p in e["parts"] if p["duration_sec"] > 0]
    if not options:
        raise ValueError("目录中未找到有效分P")
    e, p = min(
        options, key=lambda pair: (a.audio(*pair).exists(), pair[1]["duration_sec"])
    )
    f = a.audio(e, p)
    if f.exists():
        # All files are cached. Test an actual new transfer separately.
        f = a.D / "trial" / f.name
        if f.exists():
            f = f.with_name(f"{time.time_ns()}_{f.name}")
    print(
        "单P联网试下载",
        e["bilibili"]["title"],
        p["url"],
        p["duration_sec"],
        "秒",
        flush=True,
    )
    a.download(e, p, destination=f)
    dur = a.validate_audio(f, p)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(f),
            "-map",
            "0:a:0",
            "-t",
            "5",
            "-f",
            "null",
            "-",
        ],
        timeout=40,
        check=True,
    )
    print(
        f"试下载成功，独立音轨 {dur:.1f} 秒，{f.stat().st_size / 1048576:.2f} MiB，开头解码通过。\n{f}\n可直接选 3 开始挂机。",
        flush=True,
    )


def auto():
    a.D.mkdir(parents=True, exist_ok=True)
    report = a.D / "auto_status.json"
    log = a.D / "auto.log"
    scan_errors = {}
    failed = {}
    stats = dict(
        started=datetime.datetime.now().isoformat(timespec="seconds"),
        state="扫描中",
        downloaded=0,
        cached=0,
        total=0,
        scan_errors=scan_errors,
        download_errors=failed,
    )

    def say(line):
        print(line, flush=True)
        with log.open("a", encoding="utf8") as out:
            print(datetime.datetime.now().isoformat(timespec="seconds"), line, file=out)

    def update():
        stats["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
        a.save(report, stats)

    def scan(c):
        say(f"扫描 {a.C[c][0]}  {c}")
        n = 0
        try:
            for b in a.listing(c):
                try:
                    a.register(b, c)
                    scan_errors.pop(c + "/" + b, None)
                    n += 1
                    if n % 20 == 0:
                        print("已读取", n, "场", flush=True)
                except Exception as ex:
                    scan_errors[c + "/" + b] = short_error(ex)
                    say(f"{b} 读取失败 {short_error(ex)}")
                    if any(
                        code in str(ex) for code in ["-352", "-412", "429 Too Many"]
                    ):
                        raise
            scan_errors.pop(c, None)
        except Exception as ex:
            scan_errors[c] = short_error(ex)
            say(f"{c} 扫描未完成，保留可用缓存 {short_error(ex)}")
        say(f"{a.C[c][0]} 本轮读到 {n} 场")
        update()

    say("开始自动扫描与下载。中断后可重新选 3。")
    update()
    try:
        for c in a.C:
            scan(c)
        if scan_errors:
            say("15 秒后补扫失败合集一次")
            time.sleep(15)
            for c in dict.fromkeys(k.split("/")[0] for k in list(scan_errors)):
                scan(c)
        events = a.catalog()
        items = [
            (e, p)
            for c in a.C
            for e in events
            if e["collections"][0] == c
            for p in e["parts"]
        ]
        if not items:
            raise RuntimeError("没有可下载的分P，请检查扫描记录")
        stats["total"] = len(items)
        say(
            f"待核验或下载 {len(items)} P，当前可用空间 {shutil.disk_usage(a.D).free / 2**30:.1f} GiB"
        )
        queue = items
        for attempt in (1, 2):
            stats["state"] = "下载中" if attempt == 1 else "重试中"
            retry = []
            if attempt == 2:
                say(f"30 秒后重试 {len(queue)} 个失败分P")
                time.sleep(30)
            for i, (e, p) in enumerate(queue, 1):
                k = a.key(e, p)
                stats["current"] = k
                update()
                f = a.audio(e, p)
                label = f"[{i}/{len(queue)}] {f.parent.name} {k}"
                if not f.exists():
                    if shutil.disk_usage(a.D).free < 1024**3 + int(
                        p["duration_sec"] * 40000
                    ):
                        raise RuntimeError(
                            "磁盘剩余空间不足，预留约 1 GiB。腾出空间后重跑菜单 3。"
                        )
                    time.sleep(2)
                say(f"{label} {e['bilibili']['title']}")
                try:
                    result = a.download(e, p)
                except Exception as ex:
                    failed[k] = short_error(ex)
                    retry.append((e, p))
                    say(f"{label} 失败 {failed[k]}")
                    if any(x in str(ex) for x in ("-352", "-412", "429 Too Many")):
                        say("平台限制，暂停 60 秒后继续。")
                        time.sleep(60)
                else:
                    failed.pop(k, None)
                    stats[result] += 1
                    say(
                        f"{label} "
                        + ("已验证并跳过" if result == "cached" else "下载成功")
                    )
                update()
            if not retry:
                break
            queue = retry
        stats["state"] = "有失败项" if failed or scan_errors else "完成"
        stats.pop("current", None)
        say(
            f"{stats['state']}，新增 {stats['downloaded']} P，跳过 {stats['cached']} P，失败 {len(failed)} P，扫描异常 {len(scan_errors)} 项。"
        )
    except BaseException as ex:
        stats["state"] = "中断"
        stats["reason"] = short_error(ex)
        raise
    finally:
        update()
        print("进度及失败项", report)
    return not (failed or scan_errors)


def main(mode):
    try:
        for name in ("ffprobe", "ffmpeg"):
            if not shutil.which(name):
                raise RuntimeError(f"未找到 {name}")
        import yt_dlp, requests

        print("yt-dlp", yt_dlp.version.__version__, flush=True)
        with awake():
            if mode == "trial":
                trial()
            elif not auto():
                raise SystemExit(1)
    except KeyboardInterrupt:
        raise SystemExit("已中止，保留已下载文件。")
    except Exception as ex:
        raise SystemExit(
            "试下载失败：" + short_error(ex)
            if mode == "trial"
            else "挂机中断：" + short_error(ex)
        )
