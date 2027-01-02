"""Local reference path and reproducible comparison. No test labels in inference."""

import migration as m
from zj import reference as ref
from zj.align import _extract_qwen_align_items, _align_text_with_qwen_timestamps
from zj.cleaner import clean_subtitle_text, is_noise_line, normalize_timestamp

REV = "1675aa79029d1b1239cf17165001ebd7308f19ce"


def decode(model, audio, begin, end, context=None):
    context = context or m.CONTEXT
    limit = ref._estimate_qwen3_max_new_tokens(end - begin)
    change = hasattr(model, "max_new_tokens")
    prev = getattr(model, "max_new_tokens", None)
    try:
        if change:
            model.max_new_tokens = limit
        res = model.transcribe(
            audio=[(audio, 16000)], language=["Chinese"], context=[context], return_time_stamps=True
        )[0]
    finally:
        if change:
            model.max_new_tokens = prev
    text, ts = (
        (res.get("text"), res.get("time_stamps"))
        if isinstance(res, dict)
        else (res.text, getattr(res, "time_stamps", None))
    )
    text = str(text or "")
    kwargs = dict(chunk_start=begin, chunk_end=end)
    tokens = _extract_qwen_align_items(ts, **kwargs)
    rows = []
    if text.strip() and not ref._is_qwen3_context_echo(text, context):
        for left, right, piece in _align_text_with_qwen_timestamps(text, ts, **kwargs):
            line = clean_subtitle_text(piece)
            if (
                is_noise_line(line, drop_music_tags=True)
                or ref._is_whisper_hallucination(line)
                or ref._is_qwen3_context_echo(line, context)
            ):
                continue
            s, e = normalize_timestamp(left, right)
            if e > s:
                rows.append(dict(start_sec=s, end_sec=e, content=line))
    return dict(begin=begin, end=end, text=text, tokens=tokens, rows=rows, limit=limit)
