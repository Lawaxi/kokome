"""From RicojrH/zhijiang-database asr_backfill.py @1675aa7. See LICENSE.zhijiang."""
from __future__ import annotations
import contextlib, wave, gc, difflib, re, math
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional, Sequence
from .cleaner import clean_subtitle_text, is_noise_line, normalize_timestamp, CleanedSubtitleItem
from .align import (_VAD_LOCK, _split_span_by_energy_valley, _CONTEXT_TERM_SPLIT_RE,
    _NON_ALNUM_CJK_RE, _HALLUCINATION_SUBSTRINGS, _is_repetition_hallucination)
DEFAULT_ZHIJIANG_QWEN3_CONTEXT = ""


def _is_whisper_hallucination(text: str) -> bool:
    for bad in _HALLUCINATION_SUBSTRINGS:
        if bad.lower() in text.lower():
            return True
    if _is_repetition_hallucination(text):
        return True
    return False


def _normalize_echo_text(text: str) -> str:
    return _NON_ALNUM_CJK_RE.sub("", str(text or "").lower())


def _is_qwen3_context_echo(text: str, context: str = "") -> bool:
    """检测 Qwen3-ASR 在静音/BGM/非中文片段下把 system context 热词或标题复读出来的幻觉."""
    raw = str(text or "").strip()
    if not raw:
        return True
    if _is_whisper_hallucination(raw):
        return True

    norm_t = _normalize_echo_text(raw)
    if len(norm_t) < 4:
        return False

    ctx_sources = [c for c in (str(context or "").strip(), DEFAULT_ZHIJIANG_QWEN3_CONTEXT) if c]
    for ctx in ctx_sources:
        norm_c = _normalize_echo_text(ctx)
        if not norm_c:
            continue

        # 1) 整段输出本身就是 context 的连续子串（>=8 有效字符，如 "小心思、嘉心糖、顶碗人、" 或标题复读）
        if len(norm_t) >= 8 and norm_t in norm_c:
            return True

        # 2) 最长连续公共子串命中（兼容首尾 1~2 字同音错字，如 "嘉人、贝拉、乃琳、向晚、心宜..."）
        match = difflib.SequenceMatcher(None, norm_t, norm_c, autojunk=False).find_longest_match(
            0, len(norm_t), 0, len(norm_c)
        )
        if match.size >= 12:
            return True
        if match.size >= 8 and (match.size / len(norm_t)) >= 0.70:
            return True

        # 3) 热词表词项密度与字符覆盖率检测（避免误伤正常口语提到多个成员/粉丝名）
        raw_terms = [t.strip() for t in _CONTEXT_TERM_SPLIT_RE.split(ctx) if t.strip()]
        seen_terms: set[str] = set()
        covered = [False] * len(norm_t)
        hit_count = 0
        for term in raw_terms:
            nt = _normalize_echo_text(term)
            if len(nt) < 2 or nt in seen_terms:
                continue
            seen_terms.add(nt)
            pos = norm_t.find(nt)
            if pos >= 0:
                hit_count += 1
                while pos >= 0:
                    for idx in range(pos, pos + len(nt)):
                        covered[idx] = True
                    pos = norm_t.find(nt, pos + 1)

        if hit_count >= 3:
            coverage = sum(covered) / len(norm_t)
            if (hit_count >= 4 and "、" in raw and coverage >= 0.70) or coverage >= 0.85:
                return True

    return False


def _detect_speech_spans_in_block(
    block_arr: Any,
    *,
    sample_rate: int = 16000,
    max_chunk_sec: float = 30.0,
    pad_sec: float = 0.50,
    vad_threshold: float = 0.20,
    vad_neg_threshold: float = 0.12,
    min_silence_duration_ms: int = 550,
    use_silero_vad: bool = True,
) -> List[Tuple[int, int]]:
    """对单个 5 分钟以内的音频块执行 Silero VAD（缺失时回退自适应能量 VAD），返回块内样本区间."""
    import numpy as np

    total_samples = int(len(block_arr))
    if total_samples <= 0:
        return []

    eff_max_sec = max(8.0, min(240.0, float(max_chunk_sec)))
    pad_samples = int(pad_sec * sample_rate)
    raw_spans: List[Tuple[int, int]] = []

    if use_silero_vad:
        try:
            from faster_whisper.vad import VadOptions, get_speech_timestamps

            vad_opts = VadOptions(
                threshold=float(vad_threshold),
                neg_threshold=float(vad_neg_threshold),
                min_silence_duration_ms=int(min_silence_duration_ms),
                speech_pad_ms=int(pad_sec * 1000),
                max_speech_duration_s=eff_max_sec,
            )
            ts_list = get_speech_timestamps(block_arr, vad_options=vad_opts, sampling_rate=sample_rate)
            for t in ts_list:
                s = max(0, int(t["start"]))
                e = min(total_samples, int(t["end"]))
                if e > s:
                    raw_spans.append((s, e))
        except Exception as exc:
            # Do not compare runs with a broken runtime. Normal empty VAD still uses energy.
            raise RuntimeError("Silero VAD 运行失败，已停止本次对照") from exc

    if not raw_spans:
        frame_len = int(0.05 * sample_rate)
        n_frames = total_samples // frame_len
        if n_frames <= 0:
            return [(0, total_samples)]
        frames = block_arr[: n_frames * frame_len].reshape(n_frames, frame_len)
        rms = np.sqrt(np.mean(frames * frames, axis=1))
        noise_floor = float(np.percentile(rms, 10))
        peak = float(np.percentile(rms, 95))
        if peak < 1e-4:
            return []
        if noise_floor >= peak * 0.5:
            raw_spans.append((0, total_samples))
        else:
            threshold = min(peak * 0.35, max(noise_floor * 2.0, peak * 0.06, 0.003))
            active = rms >= threshold
            in_seg = False
            seg_s = 0
            min_sil_frames = max(1, int(0.45 / 0.05))
            sil_run = 0
            for idx, is_act in enumerate(active):
                if is_act:
                    if not in_seg:
                        seg_s = idx
                        in_seg = True
                    sil_run = 0
                elif in_seg:
                    sil_run += 1
                    if sil_run >= min_sil_frames:
                        seg_e = idx - sil_run + 1
                        s_smp = max(0, seg_s * frame_len - pad_samples)
                        e_smp = min(total_samples, seg_e * frame_len + pad_samples)
                        if e_smp > s_smp:
                            raw_spans.append((s_smp, e_smp))
                        in_seg = False
                        sil_run = 0
            if in_seg:
                s_smp = max(0, seg_s * frame_len - pad_samples)
                e_smp = min(total_samples, n_frames * frame_len + pad_samples)
                if e_smp > s_smp:
                    raw_spans.append((s_smp, e_smp))
    return raw_spans


def segment_wav_spans_for_qwen3(
    wav_path: Path,
    *,
    sample_rate: int = 16000,
    max_chunk_sec: float = 30.0,
    max_gap_merge_sec: float = 1.5,
    pad_sec: float = 0.50,
    vad_threshold: float = 0.20,
    vad_neg_threshold: float = 0.12,
    min_silence_duration_ms: int = 550,
    use_silero_vad: bool = True,
    block_sec: float = 300.0,
) -> List[Tuple[float, float]]:
    """按 5 分钟窗口流式执行 Silero VAD 并仅返回 (start_sec, end_sec) 区间列表.

    相比一次性把 2~4 小时 WAV 读成 float32（峰值 ~1.6GB 易触发 Windows 虚拟内存 MemoryError），
    流式分块每块仅占用 ~20MB 内存，彻底杜绝超长录播预取阶段的内存峰值飙升。
    """
    import numpy as np

    eff_max_sec = max(8.0, min(240.0, float(max_chunk_sec)))
    block_frames = max(sample_rate * 30, int(float(block_sec) * sample_rate))
    raw_spans: List[Tuple[int, int]] = []

    with wave.open(str(wav_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getframerate() != sample_rate or wf.getsampwidth() != 2:
            raise RuntimeError(
                f"WAV 格式不符合 {sample_rate}Hz/mono/16bit: ch={wf.getnchannels()} sr={wf.getframerate()} sw={wf.getsampwidth()}"
            )
        total_samples = wf.getnframes()
        if total_samples <= 0:
            return []

        offset = 0
        # 按整文件粒度串行持有 Silero VAD 锁，避免多路预取线程按 5 分钟块轮转交错导致首批 3 场同时拖延 ~3 倍才喂给 GPU
        vad_ctx = _VAD_LOCK if use_silero_vad else contextlib.nullcontext()
        with vad_ctx:
            while offset < total_samples:
                read_n = min(block_frames, total_samples - offset)
                raw_bytes = wf.readframes(read_n)
                if not raw_bytes:
                    break
                block_arr = np.frombuffer(raw_bytes, dtype="<i2").astype(np.float32)
                del raw_bytes
                block_arr *= np.float32(1.0 / 32768.0)
                actual_n = int(len(block_arr))
                local_spans = _detect_speech_spans_in_block(
                    block_arr,
                    sample_rate=sample_rate,
                    max_chunk_sec=eff_max_sec,
                    pad_sec=pad_sec,
                    vad_threshold=vad_threshold,
                    vad_neg_threshold=vad_neg_threshold,
                    min_silence_duration_ms=min_silence_duration_ms,
                    use_silero_vad=use_silero_vad,
                )
                for ls, le in local_spans:
                    raw_spans.append((offset + ls, min(total_samples, offset + le)))
                del block_arr
                offset += actual_n

        if not raw_spans:
            return []

        max_samples = int(eff_max_sec * sample_rate)
        max_gap_samples = int(max_gap_merge_sec * sample_rate)
        merged: List[Tuple[int, int]] = []
        for s, e in raw_spans:
            if not merged:
                merged.append((s, e))
                continue
            ps, pe = merged[-1]
            if (s - pe) <= max_gap_samples and (e - ps) <= max_samples:
                merged[-1] = (ps, max(pe, e))
            else:
                merged.append((s, e))

        min_samples = int(0.18 * sample_rate)
        final_spans: List[Tuple[float, float]] = []
        for s, e in merged:
            if (e - s) <= max_samples:
                sub_spans = [(s, e)]
            else:
                wf.setpos(s)
                seg_raw = wf.readframes(e - s)
                seg_arr = np.frombuffer(seg_raw, dtype="<i2").astype(np.float32)
                del seg_raw
                seg_arr *= np.float32(1.0 / 32768.0)
                sub_spans = [
                    (s + cs, s + ce)
                    for cs, ce in _split_span_by_energy_valley(
                        seg_arr, 0, len(seg_arr), sample_rate, eff_max_sec
                    )
                ]
                del seg_arr
            for cs, ce in sub_spans:
                if (ce - cs) < min_samples and len(merged) > 1:
                    continue
                final_spans.append((cs / sample_rate, ce / sample_rate))

    gc.collect()
    return final_spans


def _read_wav_span_chunks_as_float32(
    wav_path: Path,
    spans: Sequence[Tuple[float, float]],
    *,
    sample_rate: int = 16000,
) -> List[Tuple[float, float, Any]]:
    """按给定 (start_sec, end_sec) 区间流式读取当前批次的 float32 语音块，避免整场常驻内存."""
    import numpy as np

    out: List[Tuple[float, float, Any]] = []
    with wave.open(str(wav_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getframerate() != sample_rate or wf.getsampwidth() != 2:
            raise RuntimeError(
                f"WAV 格式不符合 {sample_rate}Hz/mono/16bit: ch={wf.getnchannels()} sr={wf.getframerate()} sw={wf.getsampwidth()}"
            )
        total_frames = wf.getnframes()
        for cs, ce in spans:
            s0 = max(0, min(total_frames, int(round(float(cs) * sample_rate))))
            e0 = max(s0, min(total_frames, int(round(float(ce) * sample_rate))))
            n_frames = e0 - s0
            if n_frames <= 0:
                continue
            wf.setpos(s0)
            raw = wf.readframes(n_frames)
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            out.append((float(cs), float(ce), arr))
    return out


def _estimate_qwen3_max_new_tokens(max_chunk_dur_sec: float, *, ceiling: int = 512) -> int:
    """按当前 batch 最长音频时长动态计算 max_new_tokens，防止单条静音/BGM 幻觉拖死整批跑满 512 步."""
    cap = max(64, int(ceiling))
    dur = max(0.0, float(max_chunk_dur_sec))
    # 中文高速口语约 6~8 token/s，按 9 token/s + 40 冗余留足余量，30s 块约 310 tokens
    est = int(dur * 9.0) + 40
    return min(cap, max(64, est))


def clean_bcc_payload(
    payload: Dict[str, Any] | Sequence[Dict[str, Any]],
    *,
    drop_music_tags: bool = True,
    up_name: str | None = None,
    pub_date: str | None = None,
) -> List[CleanedSubtitleItem]:
    """清洗 B 站 BCC JSON 字幕结构.

    兼容格式:
      - 标准 BCC: {"body": [{"from": 1.2, "to": 3.4, "content": "..."}, ...]}
      - 直接列表: [{"from": ..., "to": ..., "content": ...}, ...]
      - 扩展字段名: start / start_sec / end / end_sec / text
    """
    body = payload.get("body", []) if isinstance(payload, dict) else list(payload)
    cleaned: List[CleanedSubtitleItem] = []
    seen: set[Tuple[float, float, str]] = set()

    for item in body:
        if not isinstance(item, dict):
            continue
        raw_text = item.get("content") if "content" in item else item.get("text", "")
        text = clean_subtitle_text(str(raw_text or ""), up_name=up_name, pub_date=pub_date)
        if is_noise_line(text, drop_music_tags=drop_music_tags):
            continue
        raw_start = item.get("from", item.get("start_sec", item.get("start", 0.0)))
        raw_end = item.get("to", item.get("end_sec", item.get("end", raw_start)))
        start_sec, end_sec = normalize_timestamp(raw_start, raw_end)

        dedup_key = (start_sec, end_sec, text)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        cleaned.append(
            CleanedSubtitleItem(
                start_sec=start_sec,
                end_sec=end_sec,
                content=text,
            )
        )

    cleaned.sort(key=lambda x: (x.start_sec, x.end_sec))
    return cleaned


