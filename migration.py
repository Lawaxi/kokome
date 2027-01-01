"""Local part processing: Qwen+official subtitle fusion, then dual-model attribution."""

from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlparse
import hashlib
import os
import subprocess as sp
import sys
import tempfile
import wave
import numpy as np
import archive as a
from enrollment import NAMES
from zj.align import (
    _align_text_with_qwen_timestamps,
    _is_repetition_hallucination,
    segment_audio_for_qwen3,
)
from zj.cleaner import clean_subtitle_text, is_noise_line
from zj.fusion import fuse_qwen3_and_official_subtitles
from zj.wbi import extract_wbi_keys, sign_wbi_params

CONTEXT = (
    "见习魔女、kokome、千千、茉莉、阿花、等等、血姬、云犬、臣在、"
    "排练、路演、个播、排练、舞蹈、MC、开开、花开、超人小弟、小d、谢榜、谢个榜、感谢、"
    "月神下的祈祷、魔王大人、女王大人、大眼、音符、特典、小偶像、地下偶像。"
)
AUDIO_FILTER = "dynaudnorm=f=150:g=11:p=0.9:m=6:t=0.015"
WORKER = a.ROOT / "dual_worker.py"


def prepare():
    from setup_dual import prepare as install
    from dual_worker import inputs

    inputs()
    install()


def build():
    prepare()
    sp.run([sys.executable, str(WORKER), "build"], check=True)


def official(e, p):
    """Cache successful Chinese tracks only. Do not copy cookies to the CDN."""
    import requests

    cache = a.D / "official" / (a.key(e, p) + ".json")
    if cache.is_file():
        return a.read(cache)
    if not (a.ROOT / "cookies.txt").is_file():
        print("未找到 cookies.txt，使用 Qwen 主轨。已缓存的官方轨仍可用。")
        return []
    try:
        keys = extract_wbi_keys(a.get("web-interface/nav"))
        query = sign_wbi_params({"bvid": e["bvid"], "cid": p["cid"]}, *keys)
        player = a.get("player/wbi/v2", **query)
        tracks = (player.get("subtitle") or {}).get("subtitles") or []
        preferred = ("ai-zh", "zh-CN", "zh-Hans", "zh-Hant", "zh-HK", "zh-TW", "zh")
        url = next(
            (
                t["subtitle_url"]
                for lan in preferred
                for t in tracks
                if t.get("lan") == lan and t.get("subtitle_url")
            ),
            None,
        )
        if not url:
            print("该分 P 未返回可用中文字幕，使用 Qwen 主轨。")
            return []
        if url.startswith("//"):
            url = "https:" + url
        parts = urlparse(url)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(
            (".hdslb.com", ".bilivideo.com", ".bilivideo.cn", ".bilibili.com")
        ):
            raise ValueError("非预期字幕地址")
        response = requests.get(
            url,
            timeout=30,
            headers={"Referer": "https://www.bilibili.com/"},
            allow_redirects=False,
        )
        response.raise_for_status()
        body = response.json()["body"]
        rows = [
            dict(
                start_sec=float(item["from"]),
                end_sec=float(item["to"]),
                content=str(item["content"]).strip(),
            )
            for item in body
            if item.get("content") and float(item["to"]) > float(item["from"])
        ]
        if rows:
            a.save(cache, rows)
        return rows
    except (
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        OSError,
        requests.RequestException,
    ) as exc:
        print("未能取得官方轨，继续使用 Qwen。可稍后补跑。", type(exc).__name__)
        return []


def clip_rows(rows, start, end):
    return [
        dict(
            row,
            start_sec=max(start, row["start_sec"]),
            end_sec=min(end, row["end_sec"]),
        )
        for row in rows
        if max(start, row["start_sec"]) < min(end, row["end_sec"])
    ]


def get_model():
    import torch
    from qwen_asr import Qwen3ASRModel

    if not torch.cuda.is_available():
        raise RuntimeError("jxmn 环境未检测到 CUDA")
    cpu = a.cfg.get("aligner_cpu")
    return Qwen3ASRModel.from_pretrained(
        os.environ.get("JXMN_SMALL_0",str(a.M / "Qwen3-ASR-1.7B")),
        dtype=torch.bfloat16,
        device_map="cuda:0",
        max_inference_batch_size=1,
        max_new_tokens=512,
        forced_aligner=os.environ.get("JXMN_SMALL_1",str(a.M / "Qwen3-ForcedAligner-0.6B")),
        forced_aligner_kwargs=dict(
            dtype=torch.float32 if cpu else torch.bfloat16,
            device_map="cpu" if cpu else "cuda:0",
        ),
    )


def infer(model, audio, s, e):
    res = model.transcribe(
        audio=(audio, 16000),
        language="Chinese",
        context=CONTEXT,
        return_time_stamps=True,
    )[0]
    text = res.text.strip()
    if not text or _is_repetition_hallucination(text) or CONTEXT.strip("。") in text:
        return []
    ts = getattr(res, "time_stamps", None)
    parts = _align_text_with_qwen_timestamps(text, ts, chunk_start=s, chunk_end=e)
    return [
        dict(
            start_sec=round(start, 3),
            end_sec=round(end, 3),
            content=clean_subtitle_text(piece),
        )
        for start, end, piece in parts
        if not is_noise_line(piece) and end > start
    ]


def asr(wav, cache_dir, offset):
    import gc

    model = None
    rows = []
    with wave.open(str(wav), "rb") as f:
        n = f.getnframes()
        for pos in range(0, n, 300 * 16000):
            size = min(n - pos, 300 * 16000)
            cache = cache_dir / f"{pos}_{size}.json"
            audio = (
                np.frombuffer(f.readframes(size), dtype="<i2").astype(np.float32)
                / 32768
            )
            print(
                f"Qwen  {pos / 16000:.1f} / {n / 16000:.1f} s",
                "缓存" if cache.is_file() else "",
                flush=True,
            )
            if cache.is_file():
                rows.extend(a.read(cache))
                continue
            block = []
            for begin, end, x in segment_audio_for_qwen3(audio, max_chunk_sec=26):
                if model is None:
                    model = get_model()
                base = offset + pos / 16000
                block.extend(infer(model, x, base + begin, base + end))
            a.save(cache, block)
            rows.extend(block)
    if model is not None:
        del model
        gc.collect()
        if "torch" in sys.modules:
            sys.modules["torch"].cuda.empty_cache()
    return rows


def convert(src, wav, start, duration):
    sp.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            str(start),
            "-i",
            str(src),
            "-t",
            str(duration),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-af",
            AUDIO_FILTER,
            "-c:a",
            "pcm_s16le",
            str(wav),
        ],
        check=True,
    )
    with wave.open(str(wav), "rb") as f:
        if f.getnframes() == 0:
            raise ValueError("音轨为空")


def signature(src, start, length):
    st = src.stat()
    return hashlib.sha256(
        str(
            (
                st.st_size,
                st.st_mtime_ns,
                start,
                length,
                AUDIO_FILTER,
                CONTEXT,
                "dual-v1",
            )
        ).encode()
    ).hexdigest()[:20]


def recognize_part(e, p, start, duration):
    src = a.audio(e, p)
    k = a.key(e, p)
    root = a.D / "private" / "dual_jobs"
    root.mkdir(parents=True, exist_ok=True)
    cache = a.D / "raw_asr_dual" / k / signature(src, start, duration)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        wav = Path(tmp) / "input.wav"
        convert(src, wav, start, duration)
        end = start + duration
        qwen = clip_rows(asr(wav, cache, start), start, end)
        other = clip_rows(official(e, p), start, end)
        rows, stats = fuse_qwen3_and_official_subtitles(qwen, other)
        rows = clip_rows(rows, start, end)
        print(
            "Qwen",
            len(qwen),
            "官方轨",
            len(other),
            "合并后",
            len(rows),
            "条",
            flush=True,
        )
        a.save(cache / "fusion.json", dict(stats=asdict(stats), rows=rows))
        if not rows:
            return []
        request = Path(tmp) / "task.json"
        a.save(request, dict(wav=str(wav), start=start, rows=rows))
        command = [sys.executable, str(WORKER), "tag", str(request)]
        proc = sp.run(command)
        if proc.returncode:
            import os

            if os.environ.get("JXMN_VP_DEVICE") == "cpu" or proc.returncode in (
                -2,
                130,
                -1073741510,
                3221225786,
            ):
                proc.check_returncode()
            print("声纹进程退出，改用 CPU 重试。不重跑 Qwen。", flush=True)
            sp.run(command, env=dict(os.environ, JXMN_VP_DEVICE="cpu"), check=True)
        return a.read(request)


def summary(rows):
    print(
        "同场改判",
        sum(bool(x.get("refine", {}).get("pick")) for x in rows),
        "疑似换人或冲突",
        sum("possible_change" in x.get("methods", []) for x in rows),
    )
    print(
        "每人涉及台词数（双人分别计入）",
        {v: sum(k in r["speaker_ids"] for r in rows) for k, v in NAMES.items()},
    )
    print(
        "总行数",
        len(rows),
        "双人",
        sum(r["overlap"] for r in rows),
        "含公开成员",
        sum(bool(r["member_ids"]) for r in rows),
        "仅工作人员",
        sum(bool(r["speaker_ids"]) and not r["member_ids"] for r in rows),
        "其他/原声",
        sum(not r["speaker_ids"] for r in rows),
    )


def run(items, test=False, start=0, length=90):
    prepare()
    for e, p in items:
        duration = (
            min(length, p["duration_sec"] - start)
            if test
            else p["duration_sec"] - start
        )
        if duration <= 0:
            raise ValueError("测试起点超过分 P 时长")
        a.download(e, p)
        if test:
            result = recognize_part(e, p, start, duration)
        else:
            from compare25 import process
            result = process(e, p, start, duration, "C", debug=False)["C"]["rows"]
        stem = a.key(e, p)
        if test:
            stem += f"_{start}_{start + duration}_dual21"
        out = a.D / ("tests" if test else "lines")
        path = out / (stem + ".json")
        if not test and not result and path.exists():
            raise ValueError("没有有效字幕，旧结果保留")
        if not test and path.is_file():
            import shutil
            previous = a.D / "private" / "previous_lines" / stem
            previous.mkdir(parents=True,exist_ok=True)
            with path.open("rb") as old:
                dest=previous/(hashlib.file_digest(old, "sha256").hexdigest()+".json")
            if not dest.exists():
                temp=dest.with_suffix(".json.tmp")
                shutil.copy2(path,temp)
                temp.replace(dest)
        a.save(path, result)
        if test:
            from playback import page

            page(
                out,
                stem,
                a.audio(e, p),
                start,
                duration,
                result,
                e["bilibili"]["title"] + " · P" + str(p["page"]),
            )
            for row in result:
                print(
                    "%.2f" % row["start_sec"],
                    row["speaker_name"],
                    row.get("score_type", "分类分"),
                    row["speaker_conf"],
                    "待核 " if "possible_change" in row.get("methods", []) else "",
                    row["content"],
                )
        summary(result)
