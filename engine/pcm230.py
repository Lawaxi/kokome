"""Check a decoded track against media timestamps without rescaling speech."""

import math
import subprocess
import tempfile
import json
from pathlib import Path
import archive as a
from k221 import wav_info


def timeline(audio):
    # Only needed on mismatched parts. Stream packet timestamps even for long recordings.
    meta = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(audio)]
        )
    )
    container = float(meta["format"]["duration"])
    if not math.isfinite(container) or container <= 0:
        raise ValueError("容器时长无效")
    first = last = None
    holes = 0.0
    step = None
    previous = None
    args = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_packets",
        "-show_entries",
        "packet=pts_time,duration_time",
        "-of",
        "csv=p=0",
        str(audio),
    ]
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, text=True, encoding="utf8", errors="replace"
    ) as child:
        for line in child.stdout:
            try:
                t, d = map(float, line.strip().split(",")[:2])
            except ValueError:
                continue
            if not math.isfinite(t + d) or d <= 0:
                continue
            if first is None:
                first = t
            # MP4 may express a gap by extending the duration of the previous AAC packet.
            if previous is not None:
                diff = t - previous
                if diff > 0.10 and step is not None and diff - step > 0.08:
                    holes += diff - step
                elif last is not None and t - last > 0.08:
                    holes += t - last
            if 0 < d <= 0.08:
                step = d
            previous = t
            last = t + d
        if child.wait() or first is None:
            raise ValueError("无法读取音频包时间戳")
    return container, first, last, holes


def decode(audio, wav, p, bv, convert, inspect=wav_info):
    import migration as m

    expected = p["duration_sec"]
    convert(audio, wav, 0, expected)
    dur, h = inspect(wav)
    if abs(dur - expected) <= 2:
        return dur, h, None
    key = a.key(dict(bvid=bv), p)
    info = dict(key=key, expected=expected, decoded=dur)
    path = a.D / "private" / "pcm230" / (key + ".json")

    def record(msg, ok=False):
        info.update(message=msg, ok=ok)
        a.save(path, info)
        print(key, msg, flush=True)

    try:
        container, start, tail, holes = timeline(audio)
        info.update(container=container, first=start, last=tail, gaps=holes)
        desc = (
            f"分P {expected:.3f}s，容器 {container:.3f}s，PCM {dur:.3f}s，"
            f"首包 {start:.3f}s，末包结束 {tail:.3f}s，时间戳空隙 {holes:.3f}s"
        )
        print(key, desc, flush=True)
        if (
            abs(container - tail) > 2
            or abs(start) > max(2, container * 0.01) + 0.10
            or abs(tail - expected) > max(2, container * 0.01) + 0.10
        ):
            raise ValueError("音轨可能截断或与分P不匹配，保留原文件和上次成功结果")
        # Decode strictly so an unreadable packet is not treated as a benign short tail.
        # async=1 fills real timestamp holes with silence, without stretching the whole P.
        with tempfile.TemporaryDirectory(dir=wav.parent) as folder:
            aligned = Path(folder) / "aligned.wav"
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-y",
                "-copyts",
                "-i",
                str(audio),
                "-map",
                "0:a:0",
                "-vn",
                "-t",
                str(expected),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-af",
                "aresample=16000:async=1:first_pts=0:min_hard_comp=0.08," + m.AUDIO_FILTER,
                "-c:a",
                "pcm_s16le",
                str(aligned),
            ]
            subprocess.run(cmd, check=True)
            fixed, pcm = inspect(aligned)
            info["aligned"] = fixed
            if (
                abs(fixed - min(expected, tail)) > 1
                or abs(fixed - expected) > max(2, container * 0.01) + 0.10
            ):
                raise ValueError(f"严格解码后 {fixed:.3f}s 仍与时间轴不符")
            aligned.replace(wav)
        record(f"按音频时间戳重新解码，采用 {fixed:.3f}s，片尾比标称短 {max(0, expected - fixed):.3f}s", True)
        return fixed, pcm, info
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        msg = f"PCM 时长检查失败，分P {expected:.3f}s，PCM {dur:.3f}s，{exc}"
        record(msg)
        raise ValueError(f"{key} {msg}，诊断文件 {path}") from exc
