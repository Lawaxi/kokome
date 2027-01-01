# Adapted for jxmn from RicojrH/zhijiang-database, MIT. See LICENSE.zhijiang.
"""B 站 AI 字幕（BCC JSON / SRT）解析、清洗与标准化模块."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any, Tuple

try:
    import zhconv as _zhconv
except ImportError:
    _zhconv = None

# 零宽字符与不可见控制字符
_INVISIBLE_RE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]"
)
_MULTISPACE_RE = re.compile(r"\s+")
_JAPANESE_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
# 仅含标点/空白/音乐符号等无语义噪声行
_NOISE_ONLY_RE = re.compile(
    r"^[\s\.,!?~`@#$%^&*()_\-+=\[\]{};:'\"<>/\\|，。！？、；：（）【】《》“”‘’…—·♪♫～]+$"
)
# 纯音频占位标签，如 [音乐]、(掌声)、♪ 音乐 ♪
_PURE_TAG_RE = re.compile(
    r"^(?:[\[\(（【]\s*(?:音乐|掌声|笑声|鼓掌|bgm|music)\s*[\]\)）】]|[♪♫\s]+(?:音乐|掌声|笑声|鼓掌|bgm|music)[♪♫\s]+)$",
    re.I,
)

_SRT_TIME_RE = re.compile(
    r"(?P<sh>\d{1,2}):(?P<sm>\d{2}):(?P<ss>\d{2})[,\.](?P<sms>\d{1,3})\s*-->\s*"
    r"(?P<eh>\d{1,2}):(?P<em>\d{2}):(?P<es>\d{2})[,\.](?P<ems>\d{1,3})"
)


@dataclass(frozen=True)
class CleanedSubtitleItem:
    start_sec: float
    end_sec: float
    content: str


def _is_japanese_text(text: str) -> bool:
    """判定文本是否含日语假名（日语歌词/口语），避免 zhconv 繁转简破坏日语汉字（如 愛/華/顔/僕）."""
    if not text:
        return False
    kana = len(_JAPANESE_KANA_RE.findall(text))
    if kana >= 2:
        return True
    if kana == 1:
        return len(_CJK_CHAR_RE.findall(text)) <= 6
    return False


def clean_subtitle_text(
    raw: str,
    *,
    to_simplified: bool = True,
    apply_corrections: bool = True,
    up_name: str | None = None,
    pub_date: str | None = None,
) -> str:
    """清洗单条字幕文本：繁转简（跳过日语假名句）+ 去除脏字符 + 枝江专有名词自动纠错."""
    if not raw:
        return ""
    text = html.unescape(str(raw))
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\r", " ").replace("\n", " ")
    text = _MULTISPACE_RE.sub(" ", text).strip()
    if to_simplified and text and _zhconv is not None and not _is_japanese_text(text):
        text = _zhconv.convert(text, "zh-cn")
    if apply_corrections:
        text = text.replace("见习魔女KOKOME", "见习魔女kokome")
    return text


_WAITING_BGM_GIBBERISH_RE = re.compile(
    r"(?:瓦吉尼亚|天马比奇|西撒那里|not\s+only\s+all)",
    re.IGNORECASE,
)


def is_noise_line(text: str, drop_music_tags: bool = True) -> bool:
    if not text:
        return True
    if _NOISE_ONLY_RE.match(text):
        return True
    if drop_music_tags and _PURE_TAG_RE.match(text):
        return True
    if _WAITING_BGM_GIBBERISH_RE.search(text):
        return True
    return False


def normalize_timestamp(start: Any, end: Any) -> Tuple[float, float]:
    """将起止秒数标准化为非负且 end >= start 的两位小数浮点."""
    try:
        s = float(start)
    except (TypeError, ValueError):
        s = 0.0
    try:
        e = float(end)
    except (TypeError, ValueError):
        e = s
    s = max(0.0, round(s, 2))
    e = max(s, round(e, 2))
    return s, e
