# Adapted for jxmn from RicojrH/zhijiang-database, MIT. See LICENSE.zhijiang.
from __future__ import annotations

import math
import re
import threading
from typing import Any, List, Optional, Sequence, Tuple

_LEADING_WEAK_PUNCT_RE = re.compile(r"^[，,、；;：:]+")

_HALLUCINATION_SUBSTRINGS = (
    "以下是B站虚拟偶像",
    "以下为B站虚拟偶像",
    "请不吝点赞 订阅 转发",
    "感谢收看本期视频",
    "字幕由",
    "Amara.org",
    "当前主播：",
    "枝江、枝江娱乐",
    "小心思、嘉心糖、顶碗人",
    "贝极星、奶淇琳、小海诺",
    "心球仪、小作文、二创",
)

_NON_ALNUM_CJK_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
_CONTEXT_TERM_SPLIT_RE = re.compile(r"[、，,;；:：\s]+")

_REPEAT_CHAR_RE = re.compile(r"(.)\1{13,}")
_REPEAT_PHRASE_RE = re.compile(r"(.{2,6}?)\1{7,}")
_EXTREME_REPEAT_CHAR_RE = re.compile(r"(.)\1{23,}")
_EXTREME_REPEAT_PHRASE_RE = re.compile(r"(.{2,6}?)\1{13,}")
_HARD_PUNCT_END = ("。", "！", "？", "!", "?")
_SOFT_PUNCT_END = ("，", ",", "、", "；", ";", "：", ":", "…")
_CLOSING_PUNCT_CHARS = frozenset("”’）》」』】])")
_PUNCT_OR_SPACE_RE = re.compile(
    r"^[\s\.,!?;:'\"`~@#$%^&*()_\-+=\[\]{}<>/\\|，。！？、；：（）【】《》“”‘’…—·♪♫～]+$"
)

_CUDA_DLLS_REGISTERED = False
_CUDA_REG_LOCK = threading.Lock()
_VAD_LOCK = threading.Lock()
_QWEN3_PATCH_LOCK = threading.Lock()
_OPENING_PUNCT_CHARS = frozenset("《（(“‘「『【[")


def _is_repetition_hallucination(text: str) -> bool:
    """判定是否为 ASR 解码器陷入死循环的复读幻觉，避免误杀直播口语正常叠词（如“别别别别别别”“讨厌讨厌讨厌讨厌讨厌”）."""
    raw = str(text or "")
    if not raw:
        return False
    if _EXTREME_REPEAT_CHAR_RE.search(raw) or _EXTREME_REPEAT_PHRASE_RE.search(raw):
        return True
    norm_t = _NON_ALNUM_CJK_RE.sub("", raw.lower())
    if not norm_t:
        return False
    total_len = len(norm_t)
    for pat in (_REPEAT_CHAR_RE, _REPEAT_PHRASE_RE):
        for m in pat.finditer(norm_t):
            if (m.end() - m.start()) / total_len >= 0.60:
                return True
    return False


_COMPAT_PUNCT_TABLE = str.maketrans(
    {
        "\ufffd": "",
        "﹔": "；",
        "﹖": "？",
        "﹗": "！",
        "﹐": "，",
        "﹒": "。",
        "｡": "。",
        "﹑": "、",
        "､": "、",
        "﹕": "：",
        "﹞": "）",
        "﹝": "（",
        "﹘": "—",
        "﹍": "",
        "﹎": "",
        "ﹴ": "",
        "﹧": "",
    }
)
_CLAUSE_HINT_RE = re.compile(
    r"(?=(?:就是|然后|但是|因为|所以|不过|其实|而且|如果|哈哈+|呜呜+|啊啊+|嗯嗯+|对对对|"
    r"不是|这个|那个|你们|我们|大家|感觉|觉得|好像|真的|可以|怎么|什么|为什么))"
)


def _sanitize_asr_text(text: str) -> str:
    cleaned = str(text or "").translate(_COMPAT_PUNCT_TABLE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _weighted_text_len(text: str) -> float:
    """按视觉/语速加权计长：中日韩及全角字符计 1.0，ASCII 字符计 0.45，避免英文短句被过早截断."""
    w = 0.0
    for ch in text:
        w += 0.45 if ord(ch) < 128 else 1.0
    return w


def _partition_clauses_balanced(clauses: List[str], max_weight: float) -> List[str]:
    """将按弱标点拆开的短子句均衡合并，避免贪心切出「23字 + 3字」残尾巴."""
    if not clauses:
        return []
    weights = [_weighted_text_len(c) for c in clauses]
    total_w = sum(weights)
    if total_w <= max_weight:
        return ["".join(clauses)]

    k = max(2, int(math.ceil(total_w / max_weight)))
    out: List[str] = []
    idx = 0
    n = len(clauses)
    rem_w = total_w
    rem_k = k

    while idx < n:
        if rem_k <= 1 or rem_w <= max_weight:
            out.append("".join(clauses[idx:]))
            break

        target = rem_w / rem_k
        acc_w = 0.0
        best_end = idx + 1
        best_diff = float("inf")
        j = idx
        while j < n:
            next_w = acc_w + weights[j]
            if j > idx and next_w > max_weight:
                break
            acc_w = next_w
            diff = abs(acc_w - target)
            if diff <= best_diff:
                best_diff = diff
                best_end = j + 1
            if acc_w >= target and (j + 1) < n:
                break
            j += 1

        out.append("".join(clauses[idx:best_end]))
        rem_w -= sum(weights[idx:best_end])
        rem_k = max(1, rem_k - 1)
        idx = best_end

    return out


def _destretch_token_span(
    spans: Sequence[Tuple[float, float]],
    *,
    max_single_sec: float = 1.2,
    cluster_gap_sec: float = 0.85,
) -> Tuple[float, float]:
    """修剪 ForcedAligner 在大片背景音/静音下将短句首尾字异常拉伸到数秒的时间戳."""
    cleaned: List[Tuple[float, float]] = []
    k = len(spans)
    for i, (s, e) in enumerate(spans):
        if e < s:
            e = s
        if (e - s) > max_single_sec:
            if k == 1:
                mid = 0.5 * (s + e)
                s, e = max(s, mid - 0.6), min(e, mid + 0.6)
            elif i == 0:
                s = max(s, e - 0.55)
            elif i == k - 1:
                e = min(e, s + 0.55)
            else:
                mid = 0.5 * (s + e)
                s, e = max(s, mid - 0.45), min(e, mid + 0.45)
        cleaned.append((s, e))

    raw_s = cleaned[0][0]
    raw_e = cleaned[-1][1]
    max_reasonable_dur = max(3.0, k * 0.75)
    if (raw_e - raw_s) <= max_reasonable_dur:
        return raw_s, raw_e

    clusters: List[List[Tuple[float, float]]] = [[cleaned[0]]]
    for item in cleaned[1:]:
        if (item[0] - clusters[-1][-1][1]) <= cluster_gap_sec:
            clusters[-1].append(item)
        else:
            clusters.append([item])

    if len(clusters) > 1:
        best_cluster = max(
            clusters,
            key=lambda cl: (len(cl), -(cl[-1][1] - cl[0][0])),
        )
        raw_s = best_cluster[0][0]
        raw_e = best_cluster[-1][1]

    hard_cap = max(3.8, k * 1.0)
    if (raw_e - raw_s) > hard_cap:
        mid = 0.5 * (raw_s + raw_e)
        raw_s = max(raw_s, mid - 0.5 * hard_cap)
        raw_e = min(raw_e, mid + 0.5 * hard_cap)
    return raw_s, max(raw_e, raw_s + 0.25)


def _split_long_unpunctuated(piece: str, max_chars: int = 22) -> List[str]:
    """对缺乏标点的中文口语长串按视觉权重与自然语意词边界做均衡软断句，不截断英文单词."""
    s = _LEADING_WEAK_PUNCT_RE.sub("", piece.strip()).strip()
    max_w = float(max_chars)
    if _weighted_text_len(s) <= max_w:
        return [s] if s else []

    out: List[str] = []
    while _weighted_text_len(s) > max_w:
        total_w = _weighted_text_len(s)
        target_half = total_w / max(2, int(math.ceil(total_w / max_w)))

        # 1) 优先找最接近均衡中点且在 [6.0, max_w] 区间内的口语连接词起点
        cut = -1
        best_diff = float("inf")
        for m in _CLAUSE_HINT_RE.finditer(s):
            pos = m.start()
            hw = _weighted_text_len(s[:pos])
            if 6.0 <= hw <= max_w:
                diff = abs(hw - target_half)
                if diff < best_diff:
                    best_diff = diff
                    cut = pos
            elif hw > max_w:
                break

        # 2) 次选：找最接近均衡中点且在 [6.0, max_w] 内的空格
        if cut < 0:
            best_sp_diff = float("inf")
            for idx_sp, ch in enumerate(s):
                if ch == " ":
                    hw = _weighted_text_len(s[:idx_sp])
                    if 6.0 <= hw <= max_w:
                        d = abs(hw - target_half)
                        if d < best_sp_diff:
                            best_sp_diff = d
                            cut = idx_sp

        # 3) 兜底：按权重推进到均衡切点，并避免截断连续英文/数字单词
        if cut < 0:
            acc_w = 0.0
            lim_w = min(max_w, max(10.0, target_half + 2.0))
            cut = len(s)
            for idx_c, ch in enumerate(s):
                acc_w += 0.45 if ord(ch) < 128 else 1.0
                if acc_w >= lim_w:
                    cut = idx_c + 1
                    break
            while (
                cut < len(s)
                and _weighted_text_len(s[:cut]) < max_w + 4.0
                and s[cut - 1].isascii()
                and s[cut - 1].isalnum()
                and s[cut].isascii()
                and s[cut].isalnum()
            ):
                cut += 1

        head = _LEADING_WEAK_PUNCT_RE.sub("", s[:cut].strip()).strip()
        if head:
            out.append(head)
        s = _LEADING_WEAK_PUNCT_RE.sub("", s[cut:].strip()).strip()
    if s:
        out.append(s)
    return out


def _split_text_proportionally(
    start_sec: float,
    end_sec: float,
    text: str,
    *,
    max_chars: int = 22,
) -> List[Tuple[float, float, str]]:
    """多级智能均衡断句：强标点 -> 弱标点均衡分块 -> 空格 -> 口语软边界，并按权重占比分配时间戳."""
    cleaned = _sanitize_asr_text(text)
    if not cleaned:
        return []
    max_w = float(max_chars)
    if _weighted_text_len(cleaned) <= max_w and (end_sec - start_sec) <= 6.5:
        return [(start_sec, end_sec, cleaned)]

    # 第 1 级：按句末强标点切分
    stage1 = [p.strip() for p in re.split(r"(?<=[。！？!?])", cleaned) if p.strip()]

    # 第 2 级：对仍超长的句子按弱标点均衡分块（避免贪心切出「23字 + 3字」残尾巴）
    stage2: List[str] = []
    for p in stage1:
        if _weighted_text_len(p) <= max_w:
            stage2.append(p)
        else:
            subs = [x.strip() for x in re.split(r"(?<=[，,、；;：:…])", p) if x.strip()]
            if len(subs) > 1:
                stage2.extend(_partition_clauses_balanced(subs, max_w))
            else:
                stage2.append(p)

    # 第 3 级：对仍超长的句子按多词空格切分（保留连续英文短语，不把纯英文按单词拆碎）
    stage3: List[str] = []
    for p in stage2:
        if _weighted_text_len(p) <= max_w:
            stage3.append(p)
        elif " " in p:
            tokens = [x.strip() for x in p.split(" ") if x.strip()]
            buf = ""
            for tok in tokens:
                sep = " " if (buf and buf[-1].isascii() and tok[0].isascii()) else ""
                cand = f"{buf}{sep}{tok}" if buf else tok
                if buf and _weighted_text_len(cand) > max_w:
                    stage3.append(buf)
                    buf = tok
                else:
                    buf = cand
            if buf:
                stage3.append(buf)
        else:
            stage3.append(p)

    # 第 4 级：对无标点超长口语串做加权均衡软断句
    stage4: List[str] = []
    for p in stage3:
        if _weighted_text_len(p) <= max_w + 4.0:
            stage4.append(p)
        else:
            stage4.extend(_split_long_unpunctuated(p, max_chars=max_chars))

    # 合并过短碎片（加权长度 < 4）到相邻短句（合并后不超过 max_w + 6）
    merged: List[str] = []
    for p in stage4:
        p = _LEADING_WEAK_PUNCT_RE.sub("", p.strip()).strip()
        if not p:
            continue
        if (
            merged
            and _weighted_text_len(p) < 4.0
            and (_weighted_text_len(merged[-1]) + _weighted_text_len(p))
            <= (max_w + 6.0)
        ):
            merged[-1] += p
        elif (
            merged
            and _weighted_text_len(merged[-1]) < 4.0
            and (_weighted_text_len(merged[-1]) + _weighted_text_len(p))
            <= (max_w + 6.0)
        ):
            merged[-1] += p
        else:
            merged.append(p)

    if len(merged) <= 1:
        return [(start_sec, end_sec, merged[0] if merged else cleaned)]

    total_w = sum(_weighted_text_len(x) for x in merged) or 1.0
    dur = max(0.0, end_sec - start_sec)
    out: List[Tuple[float, float, str]] = []
    cursor = start_sec
    for idx, piece in enumerate(merged):
        if idx == len(merged) - 1:
            seg_end = end_sec
        else:
            seg_end = cursor + dur * (_weighted_text_len(piece) / total_w)
        out.append((cursor, seg_end, piece))
        cursor = seg_end
    return out


def _extract_qwen_align_items(
    raw_timestamps: Any,
    *,
    chunk_start: float,
    chunk_end: float,
) -> List[Tuple[str, float, float]]:
    """兼容不同版本 qwen-asr 的 ForcedAlignResult / 列表结构，提取绝对时间戳条目."""
    if raw_timestamps is None:
        return []

    raw_items: Any = getattr(raw_timestamps, "items", raw_timestamps)
    if callable(raw_items):
        raw_items = raw_timestamps

    if not isinstance(raw_items, (list, tuple)):
        try:
            raw_items = list(raw_items)
        except TypeError:
            return []

    # 某些版本会返回单元素嵌套列表 [[ForcedAlignItem, ...]]
    if len(raw_items) == 1 and isinstance(raw_items[0], (list, tuple)):
        raw_items = raw_items[0]

    extracted: List[Tuple[str, float, float]] = []
    for it in raw_items:
        if isinstance(it, dict):
            tok = str(it.get("text", "") or "")
            s_val = it.get("start_time", it.get("start", 0.0))
            e_val = it.get("end_time", it.get("end", s_val))
        else:
            tok = str(getattr(it, "text", "") or "")
            s_val = getattr(it, "start_time", getattr(it, "start", 0.0))
            e_val = getattr(it, "end_time", getattr(it, "end", s_val))
        tok = tok.strip()
        if not tok:
            continue
        try:
            s_abs = max(chunk_start, min(chunk_end, chunk_start + float(s_val)))
            e_abs = max(s_abs, min(chunk_end, chunk_start + float(e_val)))
        except (TypeError, ValueError):
            continue
        extracted.append((tok, s_abs, e_abs))
    return extracted


def _is_punct_or_space_char(ch: str) -> bool:
    return bool(_PUNCT_OR_SPACE_RE.match(ch))


def _token_content_weight(toks: Sequence[Tuple[float, float, str]]) -> float:
    """计算 token 序列中有效文字（不含纯标点/空格）的加权长度."""
    w = 0.0
    for _, _, t in toks:
        for ch in t:
            if not _is_punct_or_space_char(ch):
                w += 0.45 if ord(ch) < 128 else 1.0
    return w


def _token_ends_with_punct(text: str, puncts: Tuple[str, ...]) -> bool:
    s = text.rstrip()
    while s and s[-1] in _CLOSING_PUNCT_CHARS:
        s = s[:-1].rstrip()
    return bool(s) and s.endswith(puncts)


def _split_clause_tokens_balanced(
    toks: List[Tuple[float, float, str]],
    *,
    max_w: float,
    min_side_w: float = 4.0,
) -> List[List[Tuple[float, float, str]]]:
    """对无内部标点的超长 token 串做均衡切分（优先较大停顿/口语连接词/空格，严禁切出 1~3 字残尾）."""
    total_w = _token_content_weight(toks)
    if total_w <= max_w + 4.0 or len(toks) <= 2:
        return [toks]

    k = max(2, int(math.ceil(total_w / max_w)))
    out: List[List[Tuple[float, float, str]]] = []
    cur = toks
    rem_k = k

    while cur:
        rem_w = _token_content_weight(cur)
        if rem_k <= 1 or rem_w <= max_w + 4.0 or len(cur) <= 2:
            out.append(cur)
            break

        target = rem_w / rem_k
        # 计算前缀权重与字符位置，寻找最接近 target 且左右均 >= min_side_w 的切点
        prefix_w: List[float] = [0.0]
        for _, _, t in cur:
            w_tok = sum(
                0.45 if ord(c) < 128 else 1.0
                for c in t
                if not _is_punct_or_space_char(c)
            )
            prefix_w.append(prefix_w[-1] + w_tok)

        valid_cuts = [
            idx
            for idx in range(1, len(cur))
            if prefix_w[idx] >= min_side_w and (rem_w - prefix_w[idx]) >= min_side_w
        ]
        if not valid_cuts:
            out.append(cur)
            break

        # 评分：基础偏离 |prefix_w - target|，若有自然停顿 / 口语连接词 / 空格给予奖励
        best_cut = valid_cuts[0]
        best_score = float("inf")
        for idx in valid_cuts:
            lw = prefix_w[idx]
            if lw > max_w + 3.0 and any(prefix_w[c] <= max_w + 1.0 for c in valid_cuts):
                continue
            score = abs(lw - target)
            gap = cur[idx][0] - cur[idx - 1][1]
            if gap >= 0.25:
                score -= min(4.0, gap * 5.0)
            if cur[idx - 1][2].endswith(" ") or cur[idx][2].startswith(" "):
                score -= 1.8
            next_pair = "".join(t for _, _, t in cur[idx : idx + 3])
            if _CLAUSE_HINT_RE.match(next_pair):
                score -= 2.2
            if score < best_score:
                best_score = score
                best_cut = idx

        out.append(cur[:best_cut])
        cur = cur[best_cut:]
        rem_k = max(1, rem_k - 1)

    return out


def _segment_qwen_aligned_tokens(
    tokens: Sequence[Tuple[float, float, str]],
    *,
    fallback_start: float,
    fallback_end: float,
    fallback_text: str,
    max_chars: int = 22,
    max_dur_sec: float = 6.5,
    weak_pause_sec: float = 0.50,
    unpunct_pause_sec: float = 0.60,
    min_side_w: float = 4.0,
) -> List[Tuple[float, float, str]]:
    """标点优先的 Qwen3 + ForcedAligner 断句融合：严禁在无标点词中或句末 1~3 字处强行断开."""
    if not tokens:
        return _split_text_proportionally(
            fallback_start, fallback_end, fallback_text, max_chars=max_chars
        )

    max_w = float(max_chars)
    tok_list = list(tokens)

    # 1) 第 1 级：严格按句末强标点（。！？!?）切出完整句子
    sentences: List[List[Tuple[float, float, str]]] = []
    cur_sent: List[Tuple[float, float, str]] = []
    for tok in tok_list:
        cur_sent.append(tok)
        if _token_ends_with_punct(tok[2], _HARD_PUNCT_END):
            sentences.append(cur_sent)
            cur_sent = []
    if cur_sent:
        sentences.append(cur_sent)

    # 2) 第 2 级：句子内部仅在弱标点（，、；：…）处按真实停顿或超长均衡分块
    line_token_groups: List[List[Tuple[float, float, str]]] = []
    for sent in sentences:
        # 切出弱标点子句列表
        clauses: List[List[Tuple[float, float, str]]] = []
        cur_cl: List[Tuple[float, float, str]] = []
        for tok in sent:
            cur_cl.append(tok)
            if _token_ends_with_punct(tok[2], _SOFT_PUNCT_END):
                clauses.append(cur_cl)
                cur_cl = []
        if cur_cl:
            clauses.append(cur_cl)

        # 按弱标点处的显著停顿（>= weak_pause_sec 且两侧均 >= min_side_w）先拆出自然停顿组
        clause_groups: List[List[List[Tuple[float, float, str]]]] = []
        if len(clauses) > 1:
            cl_weights = [_token_content_weight(c) for c in clauses]
            cur_grp: List[List[Tuple[float, float, str]]] = [clauses[0]]
            left_w = cl_weights[0]
            rem_w = sum(cl_weights[1:])
            for idx_c in range(1, len(clauses)):
                gap = clauses[idx_c][0][0] - cur_grp[-1][-1][1]
                if (
                    gap >= weak_pause_sec
                    and left_w >= min_side_w
                    and rem_w >= min_side_w
                ):
                    clause_groups.append(cur_grp)
                    cur_grp = [clauses[idx_c]]
                    left_w = cl_weights[idx_c]
                else:
                    cur_grp.append(clauses[idx_c])
                    left_w += cl_weights[idx_c]
                rem_w -= cl_weights[idx_c]
            clause_groups.append(cur_grp)
        else:
            clause_groups = [clauses]

        # 对仍超长（> max_w + 4）或超长时（> max_dur_sec 且 >= 12 字）的弱标点组做均衡分块
        for grp in clause_groups:
            flat_grp = [t for cl in grp for t in cl]
            grp_w = _token_content_weight(flat_grp)
            grp_dur = max(0.0, flat_grp[-1][1] - flat_grp[0][0]) if flat_grp else 0.0
            if len(grp) > 1 and (
                grp_w > max_w + 4.0 or (grp_dur > max_dur_sec and grp_w >= 12.0)
            ):
                cl_w = [_token_content_weight(c) for c in grp]
                total_gw = sum(cl_w)
                k = max(2, int(math.ceil(total_gw / max_w)))
                idx_g = 0
                n_g = len(grp)
                rem_gw = total_gw
                rem_gk = k
                while idx_g < n_g:
                    if rem_gk <= 1 or rem_gw <= max_w + 4.0:
                        line_token_groups.append([t for cl in grp[idx_g:] for t in cl])
                        break
                    target = rem_gw / rem_gk
                    acc = 0.0
                    best_end = idx_g + 1
                    best_diff = float("inf")
                    j = idx_g
                    while j < n_g:
                        nxt = acc + cl_w[j]
                        if j > idx_g and nxt > max_w + 2.0:
                            break
                        acc = nxt
                        diff = abs(acc - target)
                        # 避免最后一块只剩 < min_side_w 的残尾巴
                        tail_after = rem_gw - acc
                        if tail_after > 0 and tail_after < min_side_w and (j + 1) < n_g:
                            j += 1
                            continue
                        if diff <= best_diff:
                            best_diff = diff
                            best_end = j + 1
                        if acc >= target and (j + 1) < n_g:
                            break
                        j += 1
                    line_token_groups.append(
                        [t for cl in grp[idx_g:best_end] for t in cl]
                    )
                    rem_gw -= sum(cl_w[idx_g:best_end])
                    rem_gk = max(1, rem_gk - 1)
                    idx_g = best_end
            else:
                line_token_groups.append(flat_grp)

    # 3) 第 3 级：处理无内部标点的长片段（仅在距离前后标点均 >= min_side_w 且停顿 >= unpunct_pause_sec 时才允许词间切分）
    refined_groups: List[List[Tuple[float, float, str]]] = []
    for grp in line_token_groups:
        if not grp:
            continue
        sub_parts: List[List[Tuple[float, float, str]]] = []
        tok_w = [
            sum(
                0.45 if ord(c) < 128 else 1.0
                for c in t
                if not _is_punct_or_space_char(c)
            )
            for _, _, t in grp
        ]
        # 预计算每个位置距离上一个标点（或段首）与下一个标点（或段尾）的有效字重，
        # 彻底杜绝在逗号/句号前 1~3 字（如 “我看不下去 | 了，救命啊！” / “下水道老 | 鼠啊！”）处被强行断开
        n_tok = len(grp)
        dist_from_punct = [0.0] * (n_tok + 1)
        acc_p = 0.0
        for i in range(n_tok):
            dist_from_punct[i] = acc_p
            acc_p += tok_w[i]
            if _token_ends_with_punct(
                grp[i][2], _SOFT_PUNCT_END
            ) or _token_ends_with_punct(grp[i][2], _HARD_PUNCT_END):
                acc_p = 0.0
        dist_from_punct[n_tok] = acc_p

        dist_to_punct = [0.0] * (n_tok + 1)
        acc_r = 0.0
        for i in range(n_tok - 1, -1, -1):
            if _token_ends_with_punct(
                grp[i][2], _SOFT_PUNCT_END
            ) or _token_ends_with_punct(grp[i][2], _HARD_PUNCT_END):
                acc_r = tok_w[i]
            else:
                acc_r += tok_w[i]
            dist_to_punct[i] = acc_r

        seg_start_idx = 0
        left_acc = 0.0
        rem_acc = sum(tok_w)
        for i in range(n_tok):
            if i > seg_start_idx:
                gap = grp[i][0] - grp[i - 1][1]
                prev_is_punct = _token_ends_with_punct(
                    grp[i - 1][2], _SOFT_PUNCT_END
                ) or _token_ends_with_punct(grp[i - 1][2], _HARD_PUNCT_END)
                clause_left_ok = prev_is_punct or dist_from_punct[i] >= min_side_w
                clause_right_ok = dist_to_punct[i] >= min_side_w
                if (
                    gap >= unpunct_pause_sec
                    and left_acc >= min_side_w
                    and rem_acc >= min_side_w
                    and clause_left_ok
                    and clause_right_ok
                ):
                    sub_parts.append(grp[seg_start_idx:i])
                    seg_start_idx = i
                    left_acc = 0.0
            left_acc += tok_w[i]
            rem_acc -= tok_w[i]
        sub_parts.append(grp[seg_start_idx:])

        for sp in sub_parts:
            refined_groups.extend(
                _split_clause_tokens_balanced(sp, max_w=max_w, min_side_w=min_side_w)
            )

    # 4) 第 4 级：由每组对齐 token 计算去拉伸时间戳并生成文本行
    raw_lines: List[Tuple[float, float, str, float]] = []
    for grp in refined_groups:
        joined = _LEADING_WEAK_PUNCT_RE.sub(
            "", _sanitize_asr_text("".join(t for _, _, t in grp))
        ).strip()
        if not joined:
            continue
        spans = [(s, max(s, e)) for s, e, t in grp if not _PUNCT_OR_SPACE_RE.match(t)]
        if spans:
            ls, le = _destretch_token_span(spans)
        else:
            ls, le = grp[0][0], max(grp[0][0], grp[-1][1])
        cw = _token_content_weight(grp)
        raw_lines.append((ls, le, joined, cw))

    # 5) 第 5 级：吸附紧邻的 1~2 字孤立尾片（如 "这。" / "了。" / "上。"），彻底消除单字独立成行
    merged_lines: List[Tuple[float, float, str, float]] = []
    for ls, le, txt, cw in raw_lines:
        if (
            merged_lines
            and cw <= 2.5
            and (ls - merged_lines[-1][1]) <= 0.55
            and (merged_lines[-1][3] + cw) <= (max_w + 4.0)
            and (le - merged_lines[-1][0]) <= (max_dur_sec + 1.5)
        ):
            ps, pe, ptxt, pcw = merged_lines[-1]
            sep = " " if (ptxt and ptxt[-1].isascii() and txt[0].isascii()) else ""
            merged_lines[-1] = (ps, max(pe, le), f"{ptxt}{sep}{txt}", pcw + cw)
        elif (
            merged_lines
            and merged_lines[-1][3] <= 2.0
            and (ls - merged_lines[-1][1]) <= 0.45
            and (merged_lines[-1][3] + cw) <= (max_w + 4.0)
            and (le - merged_lines[-1][0]) <= (max_dur_sec + 1.5)
        ):
            ps, pe, ptxt, pcw = merged_lines[-1]
            sep = " " if (ptxt and ptxt[-1].isascii() and txt[0].isascii()) else ""
            merged_lines[-1] = (ps, max(pe, le), f"{ptxt}{sep}{txt}", pcw + cw)
        else:
            merged_lines.append((ls, le, txt, cw))

    out = [(ls, le, txt) for ls, le, txt, _ in merged_lines]
    return out or _split_text_proportionally(
        fallback_start, fallback_end, fallback_text, max_chars=max_chars
    )


def _align_text_with_qwen_timestamps(
    raw_text: str,
    raw_timestamps: Any,
    *,
    chunk_start: float,
    chunk_end: float,
    max_chars: int = 22,
) -> List[Tuple[float, float, str]]:
    """将 Qwen3-ASR 带标点输出文本与 ForcedAligner 字/词级时间戳融合，生成自然断句字幕."""
    cleaned = _sanitize_asr_text(raw_text)
    if not cleaned:
        return []

    aligned_items = _extract_qwen_align_items(
        raw_timestamps,
        chunk_start=chunk_start,
        chunk_end=chunk_end,
    )
    if not aligned_items:
        return _split_text_proportionally(
            chunk_start, chunk_end, cleaned, max_chars=max_chars
        )

    # 展开 ForcedAligner 的非标点字符流及其起止时间，用于把标点无损挂回精准时间轴
    align_chars: List[Tuple[str, float, float]] = []
    for tok, s_abs, e_abs in aligned_items:
        norm_chars = [c.lower() for c in tok if not _is_punct_or_space_char(c)]
        if not norm_chars:
            continue
        n = len(norm_chars)
        dur = max(0.0, e_abs - s_abs)
        for i, ch in enumerate(norm_chars):
            cs = s_abs + dur * (i / n)
            ce = s_abs + dur * ((i + 1) / n)
            align_chars.append((ch, cs, ce))

    if not align_chars:
        return _split_text_proportionally(
            chunk_start, chunk_end, cleaned, max_chars=max_chars
        )

    # 扫描带标点原文，按字/连续英文单词生成 timed tokens
    tokens: List[Tuple[float, float, str]] = []
    a_idx = 0
    a_len = len(align_chars)
    last_time = align_chars[0][1]
    matched_chars = 0
    total_content_chars = 0

    # 将原文切分成：连续 ASCII 字母数字单词（含英文缩写如 don't / I'm）| 单个中文字符 | 单个标点/空格
    units = re.findall(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*|.", cleaned)
    pending_prefix = ""
    for unit in units:
        if all(_is_punct_or_space_char(c) for c in unit):
            if unit in _OPENING_PUNCT_CHARS:
                pending_prefix += unit
            elif tokens:
                ps, pe, pt = tokens[-1]
                tokens[-1] = (ps, pe, pt + unit)
            else:
                pending_prefix += unit
            continue

        unit_norm = [c.lower() for c in unit if not _is_punct_or_space_char(c)]
        total_content_chars += len(unit_norm)
        u_start: Optional[float] = None
        u_end: Optional[float] = None

        for ch in unit_norm:
            found = -1
            look_end = min(a_len, a_idx + 10)
            for j in range(a_idx, look_end):
                if align_chars[j][0] == ch:
                    found = j
                    break
            if found >= 0:
                _, cs, ce = align_chars[found]
                if u_start is None:
                    u_start = cs
                u_end = ce
                last_time = ce
                a_idx = found + 1
                matched_chars += 1

        if u_start is None:
            # 偶发数字/同音规整差异（如 "2" vs "二"），用当前游标时间线性插值
            if a_idx < a_len:
                u_start = align_chars[a_idx][1]
                u_end = align_chars[a_idx][2]
                last_time = u_end
            else:
                u_start = last_time
                u_end = min(chunk_end, last_time + 0.12)
                last_time = u_end
        assert u_end is not None
        out_unit = f"{pending_prefix}{unit}" if pending_prefix else unit
        pending_prefix = ""
        tokens.append((u_start, max(u_start, u_end), out_unit))

    if pending_prefix:
        if tokens:
            ps, pe, pt = tokens[-1]
            tokens[-1] = (ps, pe, pt + pending_prefix)
        else:
            tokens.append((last_time, last_time, pending_prefix))

    # 若文本与对齐项匹配率过低（<40%），安全退回按字符占比分配，绝不产出错乱时间轴
    if total_content_chars > 0 and (matched_chars / total_content_chars) < 0.40:
        return _split_text_proportionally(
            chunk_start, chunk_end, cleaned, max_chars=max_chars
        )

    return _segment_qwen_aligned_tokens(
        tokens,
        fallback_start=chunk_start,
        fallback_end=chunk_end,
        fallback_text=cleaned,
        max_chars=max_chars,
    )


def _split_span_by_energy_valley(
    audio: Any,
    start_sample: int,
    end_sample: int,
    sample_rate: int,
    max_chunk_sec: float,
) -> List[Tuple[int, int]]:
    """对超出 max_chunk_sec 的连续音频片段，在目标长度附近寻找能量最低谷处切分，避免截断字词."""
    import numpy as np

    max_samples = int(max_chunk_sec * sample_rate)
    if (end_sample - start_sample) <= max_samples:
        return [(start_sample, end_sample)]

    spans: List[Tuple[int, int]] = []
    cur = start_sample
    win = max(160, int(0.05 * sample_rate))  # 50ms 能量窗
    search_back = int(min(8.0, max_chunk_sec * 0.35) * sample_rate)

    while (end_sample - cur) > max_samples:
        ideal = cur + max_samples
        lo = max(cur + int(max_samples * 0.55), ideal - search_back)
        hi = min(end_sample - win, ideal)
        if hi <= lo:
            cut = ideal
        else:
            seg = audio[lo:hi]
            n_frames = len(seg) // win
            if n_frames <= 1:
                cut = ideal
            else:
                frames = seg[: n_frames * win].reshape(n_frames, win)
                rms = np.sqrt(np.mean(frames * frames, axis=1))
                best_frame = int(np.argmin(rms))
                cut = lo + best_frame * win + win // 2
        spans.append((cur, cut))
        cur = cut

    if end_sample > cur:
        spans.append((cur, end_sample))
    return spans


def segment_audio_for_qwen3(
    audio: Any,
    *,
    sample_rate: int = 16000,
    max_chunk_sec: float = 30.0,
    max_gap_merge_sec: float = 1.5,
    pad_sec: float = 0.50,
    vad_threshold: float = 0.20,
    vad_neg_threshold: float = 0.12,
    min_silence_duration_ms: int = 550,
    use_silero_vad: bool = True,
) -> List[Tuple[float, float, Any]]:
    """将长直播音频按自然停顿切分为 <= max_chunk_sec 的语音块（优先温和 Silero VAD，缺省退化为能量 VAD）.

    说明：
      1. Qwen3-ForcedAligner-0.6B 单次对齐上限为 300s，控制在 20~30s 兼顾上下文语境与 12GB 显存安全；
      2. 直播音频普遍带游戏/电影 BGM 与轻声句尾，Silero VAD 阈值放宽至 0.20/0.12 + 500ms 前后留白，
         避免默认 0.50 阈值将句首/句尾音节截断或漏检整段轻声对话。
    """
    import numpy as np

    total_samples = int(len(audio))
    if total_samples <= 0:
        return []

    eff_max_sec = max(8.0, min(240.0, float(max_chunk_sec)))
    pad_samples = int(pad_sec * sample_rate)
    raw_spans: List[Tuple[int, int]] = []

    if use_silero_vad:
        try:
            from silero_vad import load_silero_vad, get_speech_timestamps
            import torch

            if not hasattr(segment_audio_for_qwen3, "vad"):
                segment_audio_for_qwen3.vad = load_silero_vad()
            ts_list = get_speech_timestamps(
                torch.from_numpy(audio),
                segment_audio_for_qwen3.vad,
                threshold=vad_threshold,
                neg_threshold=vad_neg_threshold,
                min_silence_duration_ms=min_silence_duration_ms,
                speech_pad_ms=int(pad_sec * 1000),
                max_speech_duration_s=eff_max_sec,
                sampling_rate=sample_rate,
            )
            for t in ts_list:
                s = max(0, int(t["start"]))
                e = min(total_samples, int(t["end"]))
                if e > s:
                    raw_spans.append((s, e))
        except Exception as exc:
            print("Silero VAD 不可用，切换到能量分段", exc)
            raw_spans = []

    # 兜底：无 faster-whisper 时使用纯 NumPy 自适应能量 VAD 检测语音区间
    if not raw_spans:
        frame_len = int(0.05 * sample_rate)  # 50ms
        n_frames = total_samples // frame_len
        if n_frames <= 0:
            return [(0.0, total_samples / sample_rate, audio)]
        frames = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
        rms = np.sqrt(np.mean(frames * frames, axis=1))
        noise_floor = float(np.percentile(rms, 10))
        peak = float(np.percentile(rms, 95))
        if peak < 1e-4:
            return []
        if noise_floor >= peak * 0.5:
            # 持续高能量音频（连续说话或强 BGM 无大片静默）：整段送入能量谷值切分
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

    if not raw_spans:
        return []

    # 合并间隔 <= max_gap_merge_sec 且总长 <= eff_max_sec 的相邻语音段，保持对话上下文连贯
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

    # 对仍超过 eff_max_sec 的超长连续段按能量谷值切分
    final_chunks: List[Tuple[float, float, Any]] = []
    min_samples = int(0.18 * sample_rate)
    for s, e in merged:
        for cs, ce in _split_span_by_energy_valley(
            audio, s, e, sample_rate, eff_max_sec
        ):
            if (ce - cs) < min_samples and len(merged) > 1:
                continue
            final_chunks.append((cs / sample_rate, ce / sample_rate, audio[cs:ce]))

    return final_chunks
