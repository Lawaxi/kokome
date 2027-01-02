# Adapted for jxmn from RicojrH/zhijiang-database, MIT. See LICENSE.zhijiang.
"""Qwen3-ASR 与 B 站官方 AI 字幕（ai-zh）互补融合模块.

融合策略（面向直播回放语料）：
  1. 以 Qwen3-ASR v2 作为口语主轨（带自然中文标点、专有名词更准、免疫纯英文/BGM 幻觉）；
  2. 自动识别官方字幕中的 `♪` 音乐簇：
     - 丢弃低中文占比的 BGM / 外语乱码幻觉簇（如 `♪ Green green dp... ♪`）；
     - 保留高中文占比的真实中文演唱簇（如《只对你有感觉》/ 结尾曲），在官方歌词覆盖明显更完整时优先采用官方演唱轨；
  3. 针对 Qwen3 因口语重复词（如“别别别别别别”“讨厌讨厌讨厌”）或 VAD 造成的漏段，
     从官方非音乐口语轨中按时间重叠 + 文本去重精准回填缺失句子，并保留原始声纹发言人标注；
  4. 写入 `subtitle_lan='fused-qwen3-ai-zh'`（非 `asr-` 前缀），避免后续 `check-official-subtitles` 再次盲目覆盖。
"""

from __future__ import annotations

import bisect
import difflib
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .cleaner import clean_subtitle_text, is_noise_line, normalize_timestamp

MANUAL_SUBTITLE_SOURCES: Tuple[str, ...] = (
    "manual_edited",
    "manual_verified",
    "manual_srt_verified",
)


def is_manual_subtitle_source(source: Any) -> bool:
    return str(source or "").strip().lower() in MANUAL_SUBTITLE_SOURCES


FUSED_SUBTITLE_LAN = "fused-qwen3-ai-zh"
FUSED_SUBTITLE_SOURCE = "fused_qwen3_official"

# B站官方 ai-zh 补漏/演唱轨专用的脏话与严重怪话幻觉防火墙：
# 官方 ai-zh 在尖叫、多人叠音、日文拟声词或强伴奏片段极易产生无中生有的粗口/低俗空耳
# （如“我他妈从热门滑的呀”“天尼玛”“让汗水进来干屁眼”“卧槽”“嘻嘻妈的”“打死给的”“我你吗”等）。
# 注意：融合阶段会先执行 clean_subtitle_text（让「秋冬妈的->ちょっと待って」「打死给的->たすけて」等可修复规则先纠偏），
# 仅拦截纠错后仍残留粗口/低俗幻觉且未被 Qwen3 佐证的官方补漏行，绝不误伤 Qwen3 正常口语及日常词（如他妈妈/叫做爱情/几把剑）。
_OFFICIAL_PROFANITY_HALLUCINATION_RE = re.compile(
    "|".join(
        (
            r"傻[逼屄比笔]|煞笔|沙比|妈[逼批]|马逼|二逼|狗逼|装逼|撕逼|逼死",
            r"草泥马|草拟[吗妈]|草你妈|操你|操他|操她|操妈|肏",
            r"我操|卧槽|我草|我槽|沃草|窝草|握草",
            r"(?<![爸我他她老阿干])妈的(?!话|眼|手|爱|味|菜|饭|房|包|衣|照|声|消|微|大|心)",
            r"(?:他|她)妈(?!妈|咪|呀|耶|的?(?:话|眼|手|爱|味|菜|饭|房|包|衣|照|声|消|微|大|心))",
            r"尼玛|你玛",
            r"鸡巴|寄吧|(?<![这那一两三四五六七八九十几多])几把(?!剑|枪|刀|椅|伞|扇|刷|锁|钥|尺|壶|锤|斧|剪|菜|葱|蒜|草|土|米|沙|火)",
            r"傻[吊屌]|怕屌|屌丝|死妈|死全家|干死|日你|日狗|狗日",
            r"婊子|贱人|骚货|狗屎|吃屎|拉屎|屁眼|奶子|强奸|嫖娼|畜生|杂种",
            r"(?<!叫)做爱(?!情|心|豆)|性交",
            r"(?<![A-Za-z])(?:fuck(?:ing|ed|er)?|shit(?:ty)?|bitch(?:es)?|cunt|whore|slut|motherfucker|dickhead|asshole|nmsl|cnm|wcnm|tmd|rnm)(?![A-Za-z])",
            r"(?:打死|大死|塔死)给[的得德]|(?:我死|卧死)可以|我你吗|我爸在打我",
        )
    ),
    re.IGNORECASE,
)


def is_official_profanity_hallucination(text: str) -> bool:
    """判定经词表纠错后的官方 ai-zh 补漏/演唱行是否仍含高危粗口或低俗空耳幻觉."""
    if not text:
        return False
    return bool(_OFFICIAL_PROFANITY_HALLUCINATION_RE.search(text))


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_NORM_RE = re.compile(r"[^\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af0-9a-zA-Z]+")

_DOMAIN_HOTWORDS = (
    "见习魔女",
    "kokome",
    "阿花",
    "千千",
    "茉莉",
    "等等",
    "血姬",
    "云犬",
    "路演",
    "个播",
    "排练",
)
_DOMAIN_HOTWORD_RE = re.compile("|".join(map(re.escape, _DOMAIN_HOTWORDS)), re.I)
# Comparison only. Do not rewrite homophones in displayed text.
_DEDUP_HOMOPHONE_MAP = (
    ("见习魔女", "见习魔女"),
    ("见习魔妮", "见习魔女"),
    ("剪习魔女", "见习魔女"),
    ("血姫", "血姬"),
    ("茉丽", "茉莉"),
)
_DEDUP_HOMOPHONE_LOOKUP = dict(_DEDUP_HOMOPHONE_MAP)
_DEDUP_HOMOPHONE_RE = re.compile(
    "|".join(re.escape(k) for k, _ in _DEDUP_HOMOPHONE_MAP),
    re.IGNORECASE,
)


def _count_domain_hotwords(text: str) -> int:
    if not text:
        return 0
    return len(_DOMAIN_HOTWORD_RE.findall(text))


def _homophone_dedup_key(text: str) -> str:
    norm = _norm_text(text)
    if not norm:
        return ""
    return _DEDUP_HOMOPHONE_RE.sub(
        lambda m: _DEDUP_HOMOPHONE_LOOKUP.get(m.group(0).lower(), m.group(0)),
        norm,
    )


@dataclass
class FusionStats:
    qwen_input: int = 0
    official_input: int = 0
    qwen_kept: int = 0
    official_gap_filled: int = 0
    official_singing_kept: int = 0
    official_music_dropped: int = 0
    official_foreign_music_dropped: int = 0
    official_profanity_dropped: int = 0
    singing_regions: int = 0
    speakers_inherited: int = 0
    speakers_unlabeled: int = 0
    speakers_ambiguous: int = 0
    qwen_hotword_protected: int = 0
    official_homophone_deduped: int = 0
    output_total: int = 0


def _cjk_lat_counts(text: str) -> Tuple[int, int]:
    return len(_CJK_RE.findall(text or "")), len(_LATIN_RE.findall(text or ""))


def _foreign_script_counts(text: str) -> Tuple[int, int]:
    """统计日语假名与韩语谚文字符数，用于识别外语演唱并拦截 B 站 ai-zh 的纯汉字空耳乱码."""
    s = text or ""
    return len(_KANA_RE.findall(s)), len(_HANGUL_RE.findall(s))


def _is_foreign_singing_line(text: str) -> bool:
    """判定单条 Qwen3 字幕是否为日/韩外语演唱句（不把中文流行歌里的英文词如 Honey/Happy 误判为外语歌）."""
    s = text or ""
    kana, hangul = _foreign_script_counts(s)
    if kana >= 2 or hangul >= 2:
        return True
    cjk, _ = _cjk_lat_counts(s)
    if kana == 1 and cjk <= 8:
        return True
    return False


def _cjk_char_overlap_ratio(text_a: str, text_b: str) -> float:
    """衡量两段中文文本的汉字多重集重合率（用于判断 Qwen3 与官方歌词是否确实在唱同一段中文歌词）."""
    chars_a = _CJK_RE.findall(text_a or "")
    chars_b = _CJK_RE.findall(text_b or "")
    if not chars_a or not chars_b:
        return 0.0
    counts_b: Dict[str, int] = {}
    for ch in chars_b:
        counts_b[ch] = counts_b.get(ch, 0) + 1
    matched = 0
    for ch in chars_a:
        rem = counts_b.get(ch, 0)
        if rem > 0:
            matched += 1
            counts_b[ch] = rem - 1
    return matched / min(len(chars_a), len(chars_b))


def _norm_text(text: str) -> str:
    return _NORM_RE.sub("", (text or "").lower())


def _interval_overlap(a_s: float, a_e: float, b_s: float, b_e: float) -> float:
    return max(0.0, min(a_e, b_e) - max(a_s, b_s))


def fuse_qwen3_and_official_subtitles(
    qwen_subs: Sequence[Dict[str, Any]],
    official_subs: Sequence[Dict[str, Any]],
    *,
    up_name: Optional[str] = None,
    pub_date: Optional[str] = None,
    scene_type: Optional[str] = None,
    speaker_donors: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], FusionStats]:
    """将同一分 P 的 Qwen3 字幕与 B 站官方字幕融合为单条高质量时间轴."""
    stats = FusionStats(qwen_input=len(qwen_subs), official_input=len(official_subs))

    q_list = sorted(
        [dict(x) for x in qwen_subs if str(x.get("content") or "").strip()],
        key=lambda x: (float(x["start_sec"]), float(x["end_sec"])),
    )
    o_list = sorted(
        [dict(x) for x in official_subs if str(x.get("content") or "").strip()],
        key=lambda x: (float(x["start_sec"]), float(x["end_sec"])),
    )

    if not q_list and not o_list:
        return [], stats
    if not q_list:
        out = [dict(x, source="bilibili_ai") for x in o_list]
        stats.official_gap_filled = len(out)
        stats.output_total = len(out)
        return out, stats
    if not o_list:
        out = [
            dict(
                x,
                source=str(x.get("source"))
                if is_manual_subtitle_source(x.get("source"))
                else "asr_qwen3",
            )
            for x in q_list
        ]
        stats.qwen_kept = len(out)
        stats.output_total = len(out)
        return out, stats

    # 1. 对官方字幕中的 ♪ 音乐行按 <= 8s 且中间无连续口语插话聚类，区分“真实中文演唱”与“BGM 乱码幻觉”
    music_idxs = [i for i, s in enumerate(o_list) if "♪" in str(s.get("content") or "")]
    m_clusters: List[List[int]] = []
    for i in music_idxs:
        if m_clusters:
            prev_i = m_clusters[-1][-1]
            gap_sec = float(o_list[i]["start_sec"]) - float(o_list[prev_i]["end_sec"])
            # 若两条 ♪ 之间存在 >= 2 条非音乐口语插话且总时长 >= 5s，或间隔 > 8s，拆开避免吞掉歌间聊天
            interlude_lines = [
                o_list[k]
                for k in range(prev_i + 1, i)
                if "♪" not in str(o_list[k].get("content") or "")
            ]
            interlude_dur = sum(
                max(0.0, float(x["end_sec"]) - float(x["start_sec"]))
                for x in interlude_lines
            )
            if gap_sec <= 8.0 and not (
                len(interlude_lines) >= 2 and interlude_dur >= 5.0
            ):
                m_clusters[-1].append(i)
                continue
        m_clusters.append([i])

    valid_music_idx: set[int] = set()
    singing_regions: List[Tuple[float, float]] = []

    # 1.1 先统计每个 ♪ 簇的字符分布及重叠 Qwen3 语种特征，识别“外语演唱（日/韩/英）”簇，
    #     防止 B 站官方中文单语 ai-zh 把整首日语/韩语歌唱成纯汉字空耳乱码后反向覆盖 Qwen3 主轨。
    cluster_infos: List[Dict[str, Any]] = []
    for cl in m_clusters:
        txt = " ".join(str(o_list[i]["content"]).replace("♪", "").strip() for i in cl)
        cjk, lat = _cjk_lat_counts(txt)
        o_kana, o_hangul = _foreign_script_counts(txt)
        total = cjk + lat
        cjk_ratio = (cjk / total) if total > 0 else 0.0
        s0 = float(o_list[cl[0]]["start_sec"])
        e0 = float(o_list[cl[-1]]["end_sec"])

        q_in = [
            q for q in q_list if float(q["end_sec"]) > s0 and float(q["start_sec"]) < e0
        ]
        q_near = [
            q
            for q in q_list
            if float(q["end_sec"]) > (s0 - 3.0) and float(q["start_sec"]) < (e0 + 3.0)
        ]
        q_cjk = sum(_cjk_lat_counts(str(q["content"]))[0] for q in q_in)
        q_kana = sum(_foreign_script_counts(str(q["content"]))[0] for q in q_near)
        q_hangul = sum(_foreign_script_counts(str(q["content"]))[1] for q in q_near)
        q_foreign_lines = sum(
            1 for q in q_near if _is_foreign_singing_line(str(q["content"]))
        )
        q_effective = q_cjk + sum(
            sum(_foreign_script_counts(str(q["content"]))) for q in q_in
        )

        q_in_txt = " ".join(str(q["content"]) for q in q_in)
        zh_consensus = (
            q_kana == 0
            and q_hangul == 0
            and q_cjk >= 12
            and _cjk_char_overlap_ratio(q_in_txt, txt) >= 0.30
        )
        direct_foreign = (
            (q_kana >= 3 or q_hangul >= 3)
            or q_foreign_lines >= 2
            or (q_kana >= 1 and (q_kana + q_hangul) >= 2 and q_cjk < 25)
            or (o_kana + o_hangul >= 2)
        )
        cluster_infos.append(
            {
                "cl": cl,
                "s0": s0,
                "e0": e0,
                "cjk": cjk,
                "lat": lat,
                "cjk_ratio": cjk_ratio,
                "q_in": q_in,
                "q_cjk": q_cjk,
                "q_kana": q_kana,
                "q_hangul": q_hangul,
                "q_foreign_lines": q_foreign_lines,
                "q_effective": q_effective,
                "zh_consensus": zh_consensus,
                "is_foreign": bool(direct_foreign and not zh_consensus),
            }
        )

    # 1.2 同一首歌的多个 ♪ 簇（中间仅隔 <=45s 纯伴奏间奏、无连续中文口语聊天）联动判定：
    #     若其中任意段落已确认属于日/韩/外语演唱，则将同曲其余无中文共识的间奏前后簇一并判为外语空耳并拦截。
    song_groups: List[List[int]] = []
    for c_idx, info in enumerate(cluster_infos):
        if song_groups:
            prev_info = cluster_infos[song_groups[-1][-1]]
            gap_s = info["s0"] - prev_info["e0"]
            if gap_s <= 45.0:
                mid_spoken_o = [
                    o
                    for o in o_list
                    if "♪" not in str(o.get("content") or "")
                    and float(o["start_sec"]) >= prev_info["e0"]
                    and float(o["end_sec"]) <= info["s0"]
                ]
                mid_spoken_q = [
                    q
                    for q in q_list
                    if not _is_foreign_singing_line(str(q.get("content") or ""))
                    and float(q["start_sec"]) >= prev_info["e0"]
                    and float(q["end_sec"]) <= info["s0"]
                ]
                mid_zh_chars = max(
                    sum(_cjk_lat_counts(str(x["content"]))[0] for x in mid_spoken_o),
                    sum(_cjk_lat_counts(str(x["content"]))[0] for x in mid_spoken_q),
                )
                mid_zh_lines = max(len(mid_spoken_o), len(mid_spoken_q))
                if mid_zh_chars < 20 and mid_zh_lines <= 2:
                    song_groups[-1].append(c_idx)
                    continue
        song_groups.append([c_idx])

    for grp in song_groups:
        grp_s0 = cluster_infos[grp[0]]["s0"]
        grp_e0 = cluster_infos[grp[-1]]["e0"]
        # 联合检查整首歌跨度 [grp_s0 - 1.5s, grp_e0 + 1.5s] 内的 Qwen3 字幕（含落在两个 ♪ 簇间奏缝隙中的日语/韩语行，
        # 同时控制边界仅 ±1.5s，避免歌前/歌后随口说的“ありがとう”误伤紧邻中文歌）
        grp_q = [
            q
            for q in q_list
            if float(q["end_sec"]) > (grp_s0 - 1.5)
            and float(q["start_sec"]) < (grp_e0 + 1.5)
        ]
        grp_kana = sum(_foreign_script_counts(str(q["content"]))[0] for q in grp_q)
        grp_hangul = sum(_foreign_script_counts(str(q["content"]))[1] for q in grp_q)
        grp_foreign_lines = sum(
            1 for q in grp_q if _is_foreign_singing_line(str(q["content"]))
        )
        grp_foreign = any(cluster_infos[k]["is_foreign"] for k in grp) or (
            (grp_kana >= 3 or grp_hangul >= 3) or grp_foreign_lines >= 2
        )
        if grp_foreign and (
            (grp_kana + grp_hangul) >= 3
            or grp_foreign_lines >= 2
            or any(cluster_infos[k]["is_foreign"] for k in grp)
        ):
            for k in grp:
                if not cluster_infos[k]["zh_consensus"]:
                    cluster_infos[k]["is_foreign"] = True

    # 1.3 逐簇决定是否采纳官方中文演唱轨，并剔除簇内单字残片与间奏边缘短幻觉（如 `♪ 声东 ♪`）
    for info in cluster_infos:
        cl = info["cl"]
        cjk = info["cjk"]
        cjk_ratio = info["cjk_ratio"]
        s0, e0 = info["s0"], info["e0"]
        q_in = info["q_in"]
        q_effective = info["q_effective"]

        if info["is_foreign"]:
            stats.official_music_dropped += len(cl)
            stats.official_foreign_music_dropped += len(cl)
            continue

        # 按词等价权重折算英文拉丁字母（1 个英文词 ≈ 3.6 字母 ≈ 1 个中文词单元），
        # 避免《困就不起来》等中英混唱原创曲因英文副歌字母数偏高被误判为纯英文 BGM 而整首丢弃
        lat = info["lat"]
        eff_total = cjk + lat * 0.28
        eff_cjk_ratio = (cjk / eff_total) if eff_total > 0 else 0.0
        is_valid_zh_music = (
            (cjk >= 6 and eff_cjk_ratio >= 0.72)
            or (len(cl) >= 2 and cjk >= 10 and eff_cjk_ratio >= 0.65)
            or (len(cl) >= 4 and cjk >= 35 and eff_cjk_ratio >= 0.55)
        )
        is_bilingual_zh_song = bool(is_valid_zh_music and len(cl) >= 4 and cjk >= 35)
        # 仅当官方演唱歌词覆盖明显优于 Qwen3 时才由官方接管该演唱区，避免歌回里 Qwen3 识别更全反被降级
        override_q = (
            is_valid_zh_music
            and len(cl) >= 3
            and cjk >= 25
            and (cjk >= q_effective * 1.15 or (q_effective < 40 and cjk >= 60))
        )

        if is_valid_zh_music:
            for pos, i in enumerate(cl):
                os_i = float(o_list[i]["start_sec"])
                oe_i = float(o_list[i]["end_sec"])
                lc, ll = _cjk_lat_counts(str(o_list[i]["content"]))
                gaps_neighbor: List[float] = []
                if pos > 0:
                    gaps_neighbor.append(
                        max(0.0, os_i - float(o_list[cl[pos - 1]]["end_sec"]))
                    )
                if pos + 1 < len(cl):
                    gaps_neighbor.append(
                        max(0.0, float(o_list[cl[pos + 1]]["start_sec"]) - oe_i)
                    )
                min_gap = min(gaps_neighbor) if gaps_neighbor else float("inf")

                # 中英混唱中文曲（如《困就不起来》）内部合法的英文副歌句予以保留
                if is_bilingual_zh_song and lc == 0 and ll >= 4 and min_gap <= 6.0:
                    valid_music_idx.add(i)
                    continue

                # 拦截间奏边缘孤立的 1~2 字幻觉行（如贝斯 Solo 中的 `♪ 声东 ♪`）及孤立单字残片（如 `♪ 为 ♪`）
                if lc <= 1 and (ll > 0 or min_gap > 0.5):
                    stats.official_music_dropped += 1
                    continue
                if lc <= 2 and min_gap >= 5.0:
                    has_q_ov = any(
                        float(q["end_sec"]) > os_i and float(q["start_sec"]) < oe_i
                        for q in q_in
                    )
                    if not has_q_ov:
                        stats.official_music_dropped += 1
                        continue
                if lc >= 2 or (lc >= 1 and ll == 0):
                    cleaned_m = clean_subtitle_text(
                        str(o_list[i].get("content") or ""),
                        up_name=up_name,
                        pub_date=pub_date,
                    )
                    if is_noise_line(cleaned_m) or is_official_profanity_hallucination(
                        cleaned_m
                    ):
                        stats.official_music_dropped += 1
                        if is_official_profanity_hallucination(cleaned_m):
                            stats.official_profanity_dropped += 1
                        continue
                    valid_music_idx.add(i)
                else:
                    stats.official_music_dropped += 1
        else:
            stats.official_music_dropped += len(cl)

        if override_q:
            singing_regions.append((s0, e0))

    stats.singing_regions = len(singing_regions)

    def _in_singing_region(s: float, e: float) -> bool:
        mid = 0.5 * (s + e)
        dur = max(0.01, e - s)
        for rs, re_ in singing_regions:
            if rs <= mid <= re_:
                return True
            if _interval_overlap(s, e, rs, re_) / dur >= 0.5:
                return True
        return False

    # 2. 主轨：保留所有常规口语 Qwen3 字幕；
    #    即使落在官方中文演唱覆盖区内，也做逐句精判：
    #      - 若该句实际未被官方有效 ♪ 行覆盖（歌间短插话），保留 Qwen3；
    #      - 若 Qwen3 识别出的枝江专有名词热词数严格多于重叠官方 ♪ 行（防官方错词覆盖 Qwen3 正确结果），保留 Qwen3！
    valid_singing_music: List[Tuple[float, float, int]] = []
    for i in sorted(valid_music_idx):
        os_i, oe_i = float(o_list[i]["start_sec"]), float(o_list[i]["end_sec"])
        if _in_singing_region(os_i, oe_i):
            cleaned_o = clean_subtitle_text(
                str(o_list[i].get("content") or ""),
                up_name=up_name,
                pub_date=pub_date,
            )
            valid_singing_music.append((os_i, oe_i, _count_domain_hotwords(cleaned_o)))

    kept_q: List[Dict[str, Any]] = []
    for q in q_list:
        qs, qe = float(q["start_sec"]), float(q["end_sec"])
        q_is_manual = is_manual_subtitle_source(q.get("source"))
        if not q_is_manual and _in_singing_region(qs, qe):
            q_dur = max(0.05, qe - qs)
            ov_music = [
                (ms, me, m_hot)
                for ms, me, m_hot in valid_singing_music
                if me > qs and ms < qe
            ]
            music_ov = sum(_interval_overlap(qs, qe, ms, me) for ms, me, _ in ov_music)
            if (music_ov / q_dur) < 0.25:
                # 歌间插话未被官方 ♪ 行覆盖：保留 Qwen3 更高精度口语
                pass
            else:
                q_raw_content = str(q.get("content") or "")
                if _is_foreign_singing_line(q_raw_content):
                    # Qwen3 识别出真实日/韩/英文外语歌词：绝不被官方中文音译 ♪ 行覆盖
                    pass
                else:
                    q_cleaned = clean_subtitle_text(
                        q_raw_content,
                        up_name=up_name,
                        pub_date=pub_date,
                    )
                    q_hot = _count_domain_hotwords(q_cleaned)
                    m_hot_total = sum(m_hot for _, _, m_hot in ov_music)
                    if q_hot > m_hot_total:
                        # Qwen3 命中了官方未识出的专有名词热词：绝不被官方错词覆盖
                        stats.qwen_hotword_protected += 1
                    else:
                        continue
        item = dict(q)
        item["source"] = str(q.get("source")) if q_is_manual else FUSED_SUBTITLE_SOURCE
        item["_origin"] = "manual" if q_is_manual else "qwen3"
        item["_is_manual"] = q_is_manual
        kept_q.append(item)
    stats.qwen_kept = len(kept_q)

    # 预建 Qwen3 索引（bisect 加速），确保 4~6 小时超长团播也能毫秒级完成融合
    q_starts = [float(q["start_sec"]) for q in kept_q]
    q_max_dur = max(
        (max(0.0, float(q["end_sec"]) - float(q["start_sec"])) for q in kept_q),
        default=0.0,
    )

    def _query_q_window(win_s: float, win_e: float) -> List[Dict[str, Any]]:
        if not kept_q:
            return []
        lo = bisect.bisect_left(q_starts, win_s - q_max_dur)
        hi = bisect.bisect_right(q_starts, win_e)
        return [
            kept_q[k]
            for k in range(lo, hi)
            if float(kept_q[k]["end_sec"]) >= win_s
            and float(kept_q[k]["start_sec"]) <= win_e
        ]

    def _overlaps_manual_edit(
        os_: float, oe: float, nearby: Sequence[Dict[str, Any]]
    ) -> bool:
        """若官方字幕落在人工精校行的时间保护带内，直接跳过以防偏移的官方误识行与人工稿并存."""
        dur = max(0.05, oe - os_)
        o_mid = 0.5 * (os_ + oe)
        for q in nearby:
            if not q.get("_is_manual"):
                continue
            qs, qe = float(q["start_sec"]), float(q["end_sec"])
            ov = _interval_overlap(os_, oe, qs, qe)
            if ov >= 0.25 or (ov / dur) >= 0.20 or (qs - 0.45 <= o_mid <= qe + 0.45):
                return True
        return False

    # 3. 补齐层：
    #    - 在官方中文演唱覆盖区内：采用官方有效演唱/歌词行（但不覆盖已被热词/插话/人工精校护栏保留的 Qwen3 行）；
    #    - 非音乐行（含歌间插话与普通口语区）：统一做时间重叠 + 文本/同音去重 + 粗口幻觉拦截，严防官方错词重复污染 Qwen3 主轨。
    rescued_o: List[Dict[str, Any]] = []
    for idx, o in enumerate(o_list):
        os_, oe = float(o["start_sec"]), float(o["end_sec"])
        content = str(o.get("content") or "")
        is_music = "♪" in content

        if is_music:
            if idx not in valid_music_idx:
                continue
            ov_q = _query_q_window(os_ - 0.5, oe + 0.5)
            if _overlaps_manual_edit(os_, oe, ov_q):
                continue
            ov = sum(
                _interval_overlap(os_, oe, float(q["start_sec"]), float(q["end_sec"]))
                for q in ov_q
            )
            dur = max(0.05, oe - os_)
            if _in_singing_region(os_, oe):
                # 若该时间段已被受保护的 Qwen3 正确热词/插话行覆盖，则跳过劣质官方 ♪ 行
                if (ov / dur) >= 0.30 or ov >= 0.65:
                    continue
                item = dict(o)
                item["source"] = FUSED_SUBTITLE_SOURCE
                item["_origin"] = "official_singing"
                rescued_o.append(item)
                stats.official_singing_kept += 1
                continue
            # 演唱覆盖区之外的零星有效中文 ♪ 行：仅在 Qwen3 完全无覆盖时补入
            if ov / dur < 0.15:
                item = dict(o)
                item["source"] = FUSED_SUBTITLE_SOURCE
                item["_origin"] = "official_singing"
                rescued_o.append(item)
                stats.official_singing_kept += 1
            continue

        # 非音乐口语行（无论是否在演唱区内，均严格尊重已保留的 Qwen3 主轨，绝不覆盖 Qwen3 口语）
        dur = max(0.05, oe - os_)
        nearby_q = _query_q_window(os_ - 2.5, oe + 2.5)
        if _overlaps_manual_edit(os_, oe, nearby_q):
            continue
        ov = sum(
            _interval_overlap(os_, oe, float(q["start_sec"]), float(q["end_sec"]))
            for q in nearby_q
        )
        if (ov / dur) >= 0.30 or ov >= 0.65:
            continue

        # 先按词表纠错再检查粗口/怪话幻觉防火墙：可修复的空耳（如 打死给的->たすけて）照常纠偏，
        # 无法修复的官方粗口/低俗幻觉（如 我他妈从热门滑的呀 / 天尼玛 / 卧槽 / 干屁眼 / 我你吗）直接拦截不污染融合稿
        o_cleaned = clean_subtitle_text(content, up_name=up_name, pub_date=pub_date)
        if is_noise_line(o_cleaned):
            continue
        if is_official_profanity_hallucination(o_cleaned):
            stats.official_profanity_dropped += 1
            continue

        o_norm = _norm_text(content)
        if not o_norm:
            continue
        o_canon = _homophone_dedup_key(content)

        is_dup = False
        is_homophone_dup = False
        if nearby_q:
            combined_q_norm = "".join(_norm_text(str(q["content"])) for q in nearby_q)
            combined_q_canon = "".join(
                _homophone_dedup_key(str(q["content"])) for q in nearby_q
            )
            if len(o_norm) >= 3 and o_norm in combined_q_norm:
                is_dup = True
            elif len(o_canon) >= 3 and o_canon in combined_q_canon:
                is_dup = True
                is_homophone_dup = True
            else:
                for q in nearby_q:
                    qn = _norm_text(str(q["content"]))
                    if not qn:
                        continue
                    # 子串包含或高相似度视为重复句
                    if len(o_norm) >= 4 and (o_norm in qn or qn in o_norm):
                        is_dup = True
                        break
                    if difflib.SequenceMatcher(None, o_norm, qn).ratio() >= 0.58:
                        is_dup = True
                        break
                    # 同音热词折叠后去重（防“家人跑了”与“嘉然跑了”、“假心它能飞”与“嘉心糖能飞”因时间略偏而并存）
                    qc = _homophone_dedup_key(str(q["content"]))
                    if qc and (
                        (len(o_canon) >= 4 and (o_canon in qc or qc in o_canon))
                        or difflib.SequenceMatcher(None, o_canon, qc).ratio() >= 0.65
                    ):
                        is_dup = True
                        is_homophone_dup = True
                        break
        if is_dup:
            if is_homophone_dup:
                stats.official_homophone_deduped += 1
            continue

        # 轻微裁剪边界，防止与紧邻 Qwen3 行重叠
        adj_s, adj_e = os_, oe
        for q in nearby_q:
            qs, qe = float(q["start_sec"]), float(q["end_sec"])
            if qs <= adj_s < qe:
                adj_s = qe
            if qs < adj_e <= qe:
                adj_e = qs
        if adj_e < adj_s:
            adj_s, adj_e = os_, oe

        item = dict(o)
        item["start_sec"] = adj_s
        item["end_sec"] = adj_e
        item["source"] = FUSED_SUBTITLE_SOURCE
        item["_origin"] = (
            "official_singing" if _in_singing_region(os_, oe) else "official_gap"
        )
        rescued_o.append(item)
        if _in_singing_region(os_, oe):
            stats.official_singing_kept += 1
        else:
            stats.official_gap_filled += 1

    # 4. 合并清洗、标准化与去重
    merged = kept_q + rescued_o
    merged.sort(key=lambda x: (float(x["start_sec"]), float(x["end_sec"])))

    # 5. 从已有声纹标注的源轨按时间重叠投影继承 speaker_name / speaker_conf，避免单播场次重复跑声纹
    donors = sorted(
        [
            (
                float(d["start_sec"]),
                float(d["end_sec"]),
                str(d.get("speaker_name") or "").strip(),
                float(d.get("speaker_conf") or 0.0),
            )
            for d in (*q_list, *o_list, *(speaker_donors or ()))
            if str(d.get("speaker_name") or "").strip()
        ],
        key=lambda x: (x[0], x[1]),
    )
    d_starts = [d[0] for d in donors]
    d_max_dur = max((max(0.0, d[1] - d[0]) for d in donors), default=0.0)
    solo_members = set()
    eff_scene = str(scene_type or "").strip().lower()
    solo_fallback_spk = (
        str(up_name or "").strip()
        if (eff_scene == "solo" and str(up_name or "").strip() in solo_members)
        else ""
    )

    final_rows: List[Dict[str, Any]] = []
    seen: set[Tuple[float, float, str]] = set()
    for item in merged:
        item_is_manual = bool(item.get("_is_manual"))
        if item_is_manual:
            text = str(item.get("content") or "").strip()
        else:
            text = clean_subtitle_text(
                str(item.get("content") or ""),
                up_name=up_name,
                pub_date=pub_date,
            )
        if not text or (not item_is_manual and is_noise_line(text)):
            continue
        s_sec, e_sec = normalize_timestamp(
            item.get("start_sec", 0.0), item.get("end_sec", 0.0)
        )
        if e_sec <= s_sec:
            e_sec = round(s_sec + max(0.3, min(2.0, len(text) * 0.2)), 2)
        key = (s_sec, e_sec, text)
        if key in seen:
            continue
        seen.add(key)

        spk = str(item.get("speaker_name") or "").strip()
        conf = float(item.get("speaker_conf") or 0.0)
        if not spk and donors:
            lo = bisect.bisect_left(d_starts, s_sec - d_max_dur - 1.5)
            hi = bisect.bisect_right(d_starts, e_sec + 1.5)
            ov_by_spk: Dict[str, Tuple[float, float]] = {}
            nearest_spk = ""
            nearest_conf = 0.0
            nearest_dist = 1.51
            for k in range(lo, hi):
                ds, de, dspk, dconf = donors[k]
                ov = _interval_overlap(s_sec, e_sec, ds, de)
                if ov > 0.0:
                    prev_ov, prev_c = ov_by_spk.get(dspk, (0.0, 0.0))
                    ov_by_spk[dspk] = (prev_ov + ov, max(prev_c, dconf))
                else:
                    dist = min(abs(s_sec - de), abs(ds - e_sec))
                    if dist < nearest_dist:
                        nearest_dist = dist
                        nearest_spk = dspk
                        nearest_conf = dconf
            if ov_by_spk:
                if len(ov_by_spk) >= 2:
                    stats.speakers_ambiguous += 1
                best_spk, (_, best_c) = max(
                    ov_by_spk.items(), key=lambda kv: (kv[1][0], kv[1][1])
                )
                spk = best_spk
                conf = round(best_c, 4)
                stats.speakers_inherited += 1
            elif nearest_spk:
                spk = nearest_spk
                conf = round(nearest_conf * 0.9, 4)
                stats.speakers_inherited += 1
            elif solo_fallback_spk:
                spk = solo_fallback_spk
                conf = 0.65
                stats.speakers_inherited += 1

        if not spk:
            stats.speakers_unlabeled += 1

        final_rows.append(
            {
                "start_sec": s_sec,
                "end_sec": e_sec,
                "content": text,
                "speaker_name": spk,
                "speaker_conf": conf,
                "source": str(item.get("source"))
                if item_is_manual
                else FUSED_SUBTITLE_SOURCE,
            }
        )

    stats.output_total = len(final_rows)
    return final_rows, stats
