"""Independent model process; no project voiceprint imports."""

import json, os, sys, time, wave
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
ROOT = Path(__file__).resolve().parent

DIRS = {"nemotron": "Nemotron-3-Diarization"}


def run(kind, wav, out):
    import torch
    import numpy as np

    model_path = str(ROOT.parent / "models" / DIRS[kind])
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    t = time.perf_counter()
    if kind == "nemotron":
        from transformers import AutoProcessor, AutoModelForAudioFrameClassification

        p = AutoProcessor.from_pretrained(model_path, local_files_only=True)
        m = (
            AutoModelForAudioFrameClassification.from_pretrained(model_path, local_files_only=True)
            .to(device)
            .eval()
        )
        with wave.open(wav, "rb") as f:
            audio = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
        inputs = p(audio, sampling_rate=16000).to(m.device, dtype=m.dtype)
        with torch.inference_mode():
            logits = m(**inputs).logits
        raw = p.extract_speaker_dict(logits, inputs.attention_mask)[0]
        rows = [
            dict(start=float(r["Start"]), end=float(r["End"]), speaker=str(r["Speaker"]), text="")
            for r in raw
        ]

    if not rows:
        raise RuntimeError("模型没有返回可解析的发言区间")
    Path(out).write_text(
        json.dumps(
            dict(
                segments=rows,
                raw=raw,
                device=device,
                seconds=time.perf_counter() - t,
                peak_allocated_bytes=(torch.cuda.max_memory_allocated() if device == "cuda" else None),
            ),
            ensure_ascii=False,
            default=lambda x: x.item(),
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    run(*sys.argv[1:])
