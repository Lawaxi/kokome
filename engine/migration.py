"""Local part processing: Qwen+official subtitle fusion, then dual-model attribution."""

from zj.fusion import fuse_qwen3_and_official_subtitles as fuse_qwen3_and_official_subtitles

import os
import subprocess as sp
import wave
import archive as a


CONTEXT = (
    "见习魔女、kokome、千千、茉莉、阿花、等等、血姬、云犬、臣在、"
    "排练、路演、个播、排练、舞蹈、MC、开开、花开、超人小弟、小d、谢榜、谢个榜、感谢、"
    "月神下的祈祷、魔王大人、女王大人、大眼、音符、特典、小偶像、地下偶像。"
)
AUDIO_FILTER = "dynaudnorm=f=150:g=11:p=0.9:m=6:t=0.015"
WORKER = a.ROOT / "dual_worker.py"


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
        os.environ.get("JXMN_SMALL_0", str(a.M / "Qwen3-ASR-1.7B")),
        dtype=torch.bfloat16,
        device_map="cuda:0",
        max_inference_batch_size=1,
        max_new_tokens=512,
        forced_aligner=os.environ.get("JXMN_SMALL_1", str(a.M / "Qwen3-ForcedAligner-0.6B")),
        forced_aligner_kwargs=dict(
            dtype=torch.float32 if cpu else torch.bfloat16,
            device_map="cpu" if cpu else "cuda:0",
        ),
    )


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
