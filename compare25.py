"""Local reference path and reproducible comparison. No test labels in inference."""
import gc
import hashlib
import os
import subprocess as sp
import sys
import tempfile
import wave
from dataclasses import asdict
from pathlib import Path

import archive as a
import migration as m
import vad25
from zj import reference as ref
from zj.align import _extract_qwen_align_items, _align_text_with_qwen_timestamps
from zj.cleaner import clean_subtitle_text, is_noise_line, normalize_timestamp

REV = "1675aa79029d1b1239cf17165001ebd7308f19ce"


def decode(model, audio, begin, end, context=None):
    context=context or m.CONTEXT
    limit = ref._estimate_qwen3_max_new_tokens(end - begin)
    change = hasattr(model, "max_new_tokens")
    prev = getattr(model, "max_new_tokens", None)
    try:
        if change:
            model.max_new_tokens = limit
        res = model.transcribe(audio=[(audio, 16000)], language=["Chinese"],
                               context=[context], return_time_stamps=True)[0]
    finally:
        if change:
            model.max_new_tokens = prev
    text, ts = ((res.get("text"), res.get("time_stamps")) if isinstance(res, dict)
                else (res.text, getattr(res, "time_stamps", None)))
    text = str(text or "")
    kwargs = dict(chunk_start=begin, chunk_end=end)
    tokens = _extract_qwen_align_items(ts, **kwargs)
    rows = []
    if text.strip() and not ref._is_qwen3_context_echo(text, context):
        for left, right, piece in _align_text_with_qwen_timestamps(text, ts, **kwargs):
            line = clean_subtitle_text(piece)
            if (is_noise_line(line, drop_music_tags=True)
                    or ref._is_whisper_hallucination(line)
                    or ref._is_qwen3_context_echo(line, context)):
                continue
            s, e = normalize_timestamp(left, right)
            if e > s:
                rows.append(dict(start_sec=s, end_sec=e, content=line))
    return dict(begin=begin, end=end, text=text, tokens=tokens, rows=rows, limit=limit)


def reference_asr(wav, cache, offset, context=None):
    spans_path = cache / "spans.json"
    if not spans_path.exists():
        a.save(spans_path, vad25.spans(wav))
    spans = a.read(spans_path)
    chunks, unique = [], {}
    model = None
    try:
        for i, (left, right) in enumerate(spans, 1):
            path = cache / f"{round(left*16000)}_{round(right*16000)}.json"
            print(f"{'C' if context else 'B'}  {i}/{len(spans)}  {left+offset:.2f}–{right+offset:.2f}s",
                  "缓存" if path.exists() else "", flush=True)
            if path.exists():
                item = a.read(path)
            else:
                if model is None:
                    model = m.get_model()
                import torch
                [(s, e, audio)] = ref._read_wav_span_chunks_as_float32(wav, [(left, right)])
                with torch.inference_mode():
                    item = decode(model, audio, offset+s, offset+e, context)
                a.save(path, item)
            chunks.append(item)
            for row in item["rows"]:
                unique[row["start_sec"], row["end_sec"], row["content"]] = row
    finally:
        if model is not None:
            del model
            gc.collect()
            sys.modules["torch"].cuda.empty_cache()
    return [unique[k] for k in sorted(unique)], chunks


def attribute(wav, rows, start, profile, debug, readonly=False):
    if not rows:
        return []
    job = wav.parent / ("task_" + profile + ".json")
    a.save(job, dict(wav=str(wav), start=start, rows=rows, debug=debug, profile=profile, readonly=readonly))
    cmd = [sys.executable, str(m.WORKER), "tag", str(job)]
    env = dict(os.environ, JXMN_REFINE="1" if profile == "A" else "0")
    proc = sp.run(cmd, env=env)
    if proc.returncode:
        if env.get("JXMN_VP_DEVICE") == "cpu" or proc.returncode in (-2, 130, -1073741510, 3221225786):
            proc.check_returncode()
        print("声纹进程退出，改用 CPU 重试，不重跑 Qwen。", flush=True)
        sp.run(cmd, env=dict(env, JXMN_VP_DEVICE="cpu"), check=True)
    result = a.read(job)
    if not isinstance(result, list) or len(result) != len(rows):
        raise RuntimeError("声纹结果行数异常")
    return result


def process(e, p, start, duration, profile, debug):
    if start < 0 or duration <= 0 or profile not in ("A", "B", "AB", "C"):
        raise ValueError("请核对起始秒、时长和测试模式")
    src = a.audio(e, p)
    key = a.key(e, p)
    root = a.D / "private" / "dual_jobs"
    root.mkdir(parents=True, exist_ok=True)
    sig = m.signature(src, start, duration)
    output = {}
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        wav = Path(tmp) / "input.wav"
        m.convert(src, wav, start, duration)
        with wave.open(str(wav), "rb") as f:
            end = min(start+duration, start+f.getnframes()/16000)
        with wav.open("rb") as f:
            fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
        other = m.clip_rows(m.official(e, p), start, end)
        if debug:
            from dual_worker import inputs
            bank_sig = inputs()[1]
        for lane in profile:
            print("A · 2.4 原流程" if lane == "A" else "B · 枝江适配" if lane=="B" else "C · 双人整句复核", flush=True)
            if lane == "A":
                cache = a.D / "raw_asr_dual" / key / sig
                rows, chunks = m.asr(wav, cache, start), []
                official = other
            else:
                tag = f"{REV[:7]}-{fingerprint[:16]}-{int(bool(a.cfg.get('aligner_cpu')))}"
                cache = a.D / "raw_asr_ref" / key / sig / tag
                if lane=="C":
                    from zj.terms28 import context, correct_rows
                    prompt=context(e,p,m.CONTEXT)
                    if prompt!=m.CONTEXT:
                        cache=cache/("prompt_"+hashlib.sha256(prompt.encode()).hexdigest()[:16])
                    print("本场 Qwen 热词",prompt)
                    rows,chunks=reference_asr(wav,cache,start,prompt)
                else:
                    rows,chunks=reference_asr(wav,cache,start)
                official = [asdict(x) for x in ref.clean_bcc_payload(other)]
            qwen = m.clip_rows(rows, start, end)
            fused, stats = m.fuse_qwen3_and_official_subtitles(qwen, official)
            fused = m.clip_rows(fused, start, end)
            print(f"Qwen {len(qwen)} 条，官方轨 {len(official)} 条，融合后 {len(fused)} 条")
            if lane == "C":
                fused=correct_rows(fused,e)
                a.save(cache/"fusion_C.json",dict(stats=asdict(stats),context=prompt,rows=fused))
            if lane == "B":
                a.save(cache / "fusion.json", dict(stats=asdict(stats), rows=fused))
            tagged = attribute(wav, fused, start, lane, debug)
            output[lane] = dict(rows=tagged)
            if debug:
                if bank_sig != inputs()[1]:
                    raise RuntimeError("测试期间已确认样本发生变化，请重新运行对照。")
                m.summary(tagged)
                output[lane].update(qwen=qwen, official=official, chunks=chunks, stats=asdict(stats))
        if debug:
            from report25 import report
            doc = dict(key=key, title=e["bilibili"]["title"], page=p["page"], start=start,
                       end=end, sample_rate=16000, wav_sha256=fingerprint, bank_signature=bank_sig,
                       reference=REV, lanes=output)
            target = a.D / "tests" / f"{key}_{start}_{start+duration}_ref25_{profile}"
            if profile=="C":
                from report28 import fresh_report
                fresh_report(a.D/"tests"/f"{key}_{start}_{start+duration}_ref28_C",doc,wav,prompt)
            else:
                report(target, doc, wav)
    return output


def test_part(e, p, start, seconds, profile):
    duration = min(seconds, p["duration_sec"]-start)
    if start < 0 or duration <= 0:
        raise ValueError("测试区间超出分 P")
    m.prepare()
    a.download(e, p)
    return process(e, p, start, duration, profile, debug=True)
