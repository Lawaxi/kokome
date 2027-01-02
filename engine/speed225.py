"""正式转写及说话人规则入口。"""

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from time import perf_counter as clock
import sys

import archive as a
import k221 as k
import k223
import k224


STAGES = ("prepare", "asr", "nemotron", "voice", "rules")
TITLES = ("准备", "Qwen 含对齐", "Nemotron", "声纹", "规则")


def scores(rows):
    bands = Counter()
    for r in rows:
        y = r["speaker_name"]
        if "+" in y:
            bands["dual"] += 1
        elif y == k.OTHER:
            bands["other"] += 1
        else:
            s = r.get("speaker_conf", {}).get(y)
            band = (
                "missing"
                if s is None
                else ("lt_040" if s < 0.4 else "040_049" if s < 0.5 else "050_059" if s < 0.6 else "ge_060")
            )
            bands[band] += 1
    return dict(bands)


def predict(lane, allowed, labels=None):
    labels = k.LABELS if labels is None else labels
    for r in lane["rows"]:
        r["base"] = r["pred"]
    results, stats = k223.infer(lane, labels, allowed)
    lane["track_stats223"] = stats
    for r, item in zip(lane["rows"], results, strict=True):
        r["experiment223"] = item
    for item, guard in zip(results, k224.infer(lane, labels, allowed), strict=True):
        item["Guard"] = guard
    return results


def batch_decode(model, items, prompt):
    """Reuse the exact single-block filtering, timestamp alignment and text cleanup."""
    import compare25 as c

    if len(items) == 1:
        s, e, x = items[0]
        return [c.decode(model, x, s, e, prompt)]
    prev = model.max_new_tokens
    try:
        limit = c.ref._estimate_qwen3_max_new_tokens(max(e - s for s, e, x in items))
        model.max_new_tokens = limit
        results = model.transcribe(
            audio=[(x, 16000) for s, e, x in items],
            language=["Chinese"] * len(items),
            context=[prompt] * len(items),
            return_time_stamps=True,
        )
    finally:
        model.max_new_tokens = prev
    if len(results) != len(items):
        raise RuntimeError("Qwen 返回数量不符")

    class Decoded:
        def __init__(self, value):
            self.value = value

        def transcribe(self, **kwargs):
            return [self.value]

    out = []
    for result, (s, e, x) in zip(results, items, strict=True):
        block = c.decode(Decoded(result), x, s, e, prompt)
        block["limit"] = limit
        out.append(block)
    return out


def asr_worker(job_path):
    import torch
    import migration as m
    import vad25
    from zj import reference as ref
    from zj.terms28 import correct_rows

    job = a.read(job_path)
    wav = Path(job["wav"])
    started = clock()
    spans = vad25.spans(wav)
    vad = clock() - started
    if not spans:
        raise ValueError("未检出有效语音")
    model = m.get_model()
    size = job["batch"]
    oom = False
    rows = {}
    pos = 0
    target = job_path.parent / "chunks"
    k.save(target / "spans.json", spans)
    fast_stats = {}

    def store(item):
        for r in item["rows"]:
            rows[r["start_sec"], r["end_sec"], r["content"]] = r
        k.save(target / f"{round(item['begin'] * 16000)}_{round(item['end'] * 16000)}.json", item)

    with torch.inference_mode():
        from fast227 import stream

        for item in stream(model, wav, spans, job["prompt"], torch, fast_stats, size):
            store(item)
        oom = bool(fast_stats["oom_events"])
    end = job["ref"]["end"]
    q = m.clip_rows([rows[key] for key in sorted(rows)], 0, end)
    off = m.clip_rows(job.get("official", []), 0, end)
    clean = [asdict(x) for x in ref.clean_bcc_payload(off)]
    fused, stats = m.fuse_qwen3_and_official_subtitles(q, clean)
    final = correct_rows(m.clip_rows(fused, 0, end), job["event"])
    if not final:
        raise ValueError("没有可用字幕")
    detail = dict(
        chunks=len(spans),
        vad_sec=vad,
        batch_requested=job["batch"],
        oom=oom,
        official_requested=job["official_requested"],
        fusion=asdict(stats),
        corrected=sum("raw_content" in r for r in final),
    )
    if fast_stats:
        detail.update(fast_stats, profile="fast227", aligner_cpu=bool(a.cfg.get("aligner_cpu")))
        print(
            "各批量执行组数",
            fast_stats["batches"],
            "显存降档",
            len(fast_stats["oom_events"]),
            "单块复查",
            len(fast_stats["retries"]),
            "峰值分配",
            fast_stats["peak_allocated_mib"],
            "MiB",
            flush=True,
        )
    else:
        print("字幕统计", detail, flush=True)
    k.save(job_path.with_suffix(".out"), dict(rows=final, detail=detail, seconds=clock() - started))


if __name__ == "__main__":
    from qwen_memory import worker

    worker(lambda: asr_worker(Path(sys.argv[1])))
