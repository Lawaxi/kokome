"""文件操作仅接受库中的视频。合并与预览的中间产物不参与扫描。"""

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

EXT = {".mp4", ".ts", ".flv", ".mkv", ".mov", ".m4v", ".webm"}


def command(args):
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            *([] if "concat" in args else ["-xerror"]),
            "-y",
            *args,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    if result.returncode:
        raise ValueError(
            result.stderr.decode("utf8", "replace")[-500:] or "FFmpeg 处理失败"
        )


def inspect(path):
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,time_base,sample_rate,channels",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        timeout=60,
    )
    if r.returncode:
        raise ValueError(f"无法读取视频 {Path(path).name}，请确认录制已结束")
    data = json.loads(r.stdout)
    streams = {}
    for item in data.get("streams", []):
        if item["codec_type"] in ("audio", "video"):
            streams.setdefault(item["codec_type"], item)
    if not streams:
        raise ValueError("文件缺少音视频轨道")
    return streams, float(data.get("format", {}).get("duration") or 0)


def encode(path, out, width, height, video, audio, tracks):
    args = ["-i", path]
    vi = ai = 0
    if video and "video" not in tracks:
        vi = 1
        args += ["-f", "lavfi", "-i", f"color=black:s={width}x{height}:r=30"]
    if audio and "audio" not in tracks:
        ai = 1
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if video:
        args += [
            "-map",
            f"{vi}:v:0",
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-threads",
            "3",
        ]
    if audio:
        args += [
            "-map",
            f"{ai}:a:0",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "160k",
        ]
    if vi or ai:
        args += ["-shortest"]
    command(args + ["-movflags", "+faststart", out])


def combine(paths, output, report, normalize=False):
    """默认复制流；仅显式选择时统一编码，不覆盖已存在的文件。"""
    with TemporaryDirectory(dir=output.parent, prefix=".merge-") as tmp:
        tmp = Path(tmp)
        report("检查轨道", 3)
        info = [inspect(p) for p in paths]
        video = next((s["video"] for s, d in info if "video" in s), None)
        audio = any("audio" in s for s, d in info)
        w, h = (video["width"] // 2 * 2, video["height"] // 2 * 2) if video else (0, 0)
        expected = sum(d for s, d in info)
        target = tmp / "result.mp4"
        parts = [tmp / f"part{i}.mp4" for i in range(len(paths))]
        manifest = tmp / "order.txt"
        manifest.write_text("".join(f"file {p.name}\n" for p in parts))
        for i, (p, (s, _)) in enumerate(zip(paths, info)):
            report(
                ("无损转封装" if not normalize else "统一编码")
                + f" {i + 1}/{len(paths)}",
                5 + int(80 * i / len(paths)),
            )
            if not normalize:
                command(
                    [
                        "-i",
                        p,
                        "-map",
                        "0:v:0?",
                        "-map",
                        "0:a:0?",
                        "-c",
                        "copy",
                        parts[i],
                    ]
                )
            else:
                encode(p, parts[i], w, h, video, audio, s)
        report("合并并检查成片", 90)
        command(
            [
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                manifest,
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                target,
            ]
        )
        streams, dur = inspect(target)
        if (
            ("video" in streams) != bool(video)
            or ("audio" in streams) != audio
            or dur <= 0
        ):
            raise ValueError("合并后的媒体轨道不完整")
        if all(d > 0 for s, d in info) and abs(dur - expected) > max(
            2, len(paths) * 0.3, expected * 0.02
        ):
            raise ValueError("合并后时长不符，请确认源文件已录制完成")
        os.link(target, output)


def clip_time(value, default):
    import math

    if value is None or value == "":
        return default
    if not isinstance(value, str):
        raise ValueError("时间格式无效")
    value = value.strip()
    if not value:
        return default
    if not re.fullmatch(r"(?:\d+:){0,2}\d+(?:\.\d+)?", value):
        raise ValueError("请输入秒数、MM:SS 或 HH:MM:SS")
    parts = [float(x) for x in value.split(":")]
    if len(parts) > 1 and any(x >= 60 for x in parts[1:]):
        raise ValueError("分秒必须小于 60")
    seconds = sum(x * 60**i for i, x in enumerate(reversed(parts)))
    if not math.isfinite(seconds):
        raise ValueError("时间无效")
    return seconds


def clip(path, output, start, end, exact=False):
    import math

    tracks, duration = inspect(path)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("无法确定视频时长，请确认录制已结束")
    a, b = clip_time(start, 0), clip_time(end, duration)
    if not 0 <= a < b <= duration + 0.001:
        raise ValueError(f"切片时间必须在 0 至 {duration:.3f} 秒之间，且结束晚于开始")
    b = min(b, duration)
    with TemporaryDirectory(dir=output.parent, prefix=".clip-") as tmp:
        target = Path(tmp) / "result.mp4"
        args = ["-ss", str(a), "-i", path, "-t", str(b - a)]
        if not exact:
            args += [
                "-map",
                "0:v:0?",
                "-map",
                "0:a:0?",
                "-c",
                "copy",
                "-avoid_negative_ts",
                "make_zero",
            ]
        if exact and "video" in tracks:
            args += [
                "-map",
                "0:v:0",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-vf",
                "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p",
                "-threads",
                "3",
            ]
        if exact and "audio" in tracks:
            args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"]
        command(args + ["-movflags", "+faststart", target])
        actual, length = inspect(target)
        if (
            set(actual) != set(tracks)
            or length <= 0
            or (exact and abs(length - (b - a)) > max(0.5, (b - a) * 0.01))
        ):
            raise ValueError("切片轨道或时长异常")
        os.link(target, output)


def preview_file(path, cache, force=False):
    import hashlib
    stat = path.stat()
    identity = f"{path}:{stat.st_mtime_ns}:{stat.st_size}:{force}"
    return cache / (hashlib.sha256(identity.encode()).hexdigest() + ".mp4")


def build_preview(path, dest, force, guard):
    with guard:
        try:
            for old in dest.parent.glob("*.mp4"):
                if old.stat().st_mtime < time.time() - 7200:
                    old.unlink(missing_ok=True)
            with TemporaryDirectory(dir=dest.parent) as folder:
                out = Path(folder) / "view.mp4"
                tracks, _ = inspect(path)
                v = tracks.get("video", {})
                audio = tracks.get("audio", {})
                if not v and not audio:
                    raise ValueError("没有音视频轨道")
                args = ["-i", path, "-map", "0:v:0?", "-map", "0:a:0?"]
                if v and (force or v.get("codec_name") != "h264" or v.get("pix_fmt") not in ("yuv420p", "yuvj420p")):
                    args += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
                             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-threads", "3"]
                else:
                    args += ["-c:v", "copy"]
                if audio and (force or audio.get("codec_name") != "aac"):
                    args += ["-c:a", "aac", "-ac", "2", "-b:a", "160k"]
                else:
                    args += ["-c:a", "copy"]
                command(args + ["-movflags", "+faststart", out])
                if preview_file(path, dest.parent, force) != dest:
                    raise ValueError("录播文件仍在变化，请停录后重试")
                out.replace(dest)
        except Exception as exc:
            msg = "无法生成预览，请检查 FFmpeg 和录播文件"
            if isinstance(exc, ValueError) and str(exc).startswith(("录播文件仍", "无法读取视频")):
                msg = str(exc)
            dest.with_suffix(".error").write_text(msg, encoding="utf8")


def prepare_preview(path, cache, force, start):
    import fcntl
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = preview_file(path, cache, force)
    if dest.is_file():
        os.utime(dest, None)
        return "ready"
    error = dest.with_suffix(".error")
    guard = (cache / "preview.lock").open("a")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        guard.close()
        return "working"
    try:
        if dest.is_file():
            return "ready"
        if not start:
            if error.is_file():
                raise ValueError(error.read_text(encoding="utf8"))
            return "idle"
        error.unlink(missing_ok=True)
        threading.Thread(target=build_preview, args=(path, dest, force, guard), daemon=True).start()
        guard = None
        return "working"
    finally:
        if guard is not None:
            guard.close()
