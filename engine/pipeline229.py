"""One pipeline for F8, batch and export. No dependency on N review data."""

import gzip
import json
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import archive as a
import full_scene as scene
import bank230
import k221 as k
import k221_rules as rules
import k228
import speed225 as speed
from setup_dual import digest
from video_admin import IDS

import exchange231 as exchange

VERSION = "2.31"
PUBLIC = ("ahua", "dengdeng", "moli", "qianqian", "xueji")
# Keep valid 2.29 caches. The model digest and roster already distinguish six from seven.
STAMP = dict(version="2.29", asr="fast227", voice="Hybrid228")


def bank_for(allowed):
    return bank230.seven() if "摄像头" in allowed else k.BANK


def attribute(lane, allowed, guest):
    """Rebuild all rule inputs from raw k219 features, without labels or BV-specific rules."""
    labels = list(k.LABELS) + (["摄像头"] if "摄像头" in allowed else [])
    if any(r["cos"] and len(r["cos"]) != len(labels) for r in lane["rows"]):
        raise ValueError("声纹特征与当前名单维数不符")
    raw = [
        dict((key, r[key]) for key in ("start", "end", "top", "cos", "tracks", "overlap", "pred"))
        for r in lane["rows"]
    ]
    data = dict(rows=raw, evidence=lane["evidence"])
    previous = speed.predict(data, allowed, labels)
    pool = defaultdict(list)
    for w in data["evidence"]:
        pool[w["who"]].append(w)
    for i, r in enumerate(raw):
        r["local"] = rules.features(raw, i, pool, labels)["local"]
        r["guard224"] = previous[i]["Guard"]
    decisions, _ = k228.infer(data, labels, allowed, guest)
    mode = "On" if guest else "Off"
    out = []
    for r, old, new in zip(lane["rows"], previous, decisions, strict=True):
        name = new["Hybrid"]
        if not rules.members(name) <= set(allowed) | {rules.OTHER}:
            raise ValueError("检测到名单外标签 " + name)
        scores = dict(zip(labels, r["cos"]))
        reason = new["local_reason"] if guest else "guard224"
        if name == old[mode]:
            reason = old[mode + "_reason"]
        reason = {
            "guard224": "自动访客判断与主讲保护",
            "host_guard": "单主讲保护",
            "recover_local": "局部声纹恢复主讲",
            "recover_dominant": "优势声轨恢复主讲",
            "recover_pair": "声轨与声纹支持双人",
            "two_tracks": "两条声轨支持换人",
            "replace_secondary": "修正第二人",
            "retain": "沿用上一步",
            "insufficient": "证据不足，沿用原判",
            "continuous_main": "主讲连续",
            "local_main": "局部支持主讲",
            "separate_windows": "分时声纹",
            "repair_pair": "修正双人姓名",
            "handoff": "发言交接",
            "overlap": "重叠发言",
            "no_track": "无有效轨迹",
            "crowded": "多轨混杂",
            "ambiguous": "声纹不明确",
            "contradiction": "声轨与声纹冲突",
            "host_and_guest": "主讲与其他",
        }.get(reason, reason)
        out.append(
            dict(
                start_sec=r["start"],
                end_sec=r["end"],
                content=r["text"],
                speaker_name=name,
                speaker_ids=[IDS[n] for n in name.split("+") if n in labels],
                speaker_conf={n: scores.get(n) for n in name.split("+")},
                score_type="cosine",
                baseline=r["pred"]["B"],
                legacy=r.get("legacy") or dict(name=r["pred"]["C"], score=None),
                previous=old[mode],
                reason=reason,
                source="asr_qwen3",
            )
        )
    return out


def context(e, meta):
    live = e["live"]
    return dict(
        bvid=e["bvid"],
        bilibili=dict(title=e["bilibili"]["title"]),
        live=dict(
            title=meta["title"],
            date=meta["date"],
            type=live.get("type"),
            host=live.get("host"),
            special_events=live.get("special_events", []),
        ),
    )


def signature(event, p, bank):
    from migration import CONTEXT, AUDIO_FILTER
    from zj.terms28 import context, DEFAULT_RULES_PATH

    return k.fingerprint(
        [
            STAMP,
            event,
            p,
            bank,
            context(event, p, CONTEXT),
            AUDIO_FILTER,
            digest(DEFAULT_RULES_PATH) if DEFAULT_RULES_PATH.exists() else None,
            bool(a.cfg.get("aligner_cpu")),
        ]
    )


def atomic_cache(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        with gzip.open(tmp, "wt", encoding="utf8", compresslevel=3) as out:
            json.dump(obj, out, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load_cache(path, sig, audio):
    if not path.is_file():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf8") as f:
            v = json.load(f)
        if v["signature"] == sig and v["audio"] == audio:
            return v["result"]
    except (OSError, EOFError, ValueError, KeyError, TypeError) as ex:
        print("缓存损坏，将重算", path.name, ex)
    return None


def process(e, p, meta, allowed, guest, bank, refresh, previous=None, cache_home=None):
    event = context(e, meta)
    bv = e["bvid"]
    key = a.key(e, p)
    home = cache_home or a.D / "private" / "pipeline229"
    home.mkdir(parents=True, exist_ok=True)
    sig = signature(event, p, bank)
    cache = home / (key + ".json.gz")
    audio = scene.media(bv, p, scene.FAST)
    stat = audio.stat()
    stamp = [stat.st_size, stat.st_mtime_ns]
    if not refresh and previous and previous.get("audio_stamp") == stamp and previous.get("signature") == sig:
        print(key, "已完成，跳过", flush=True)
        return previous
    data = None if refresh else load_cache(cache, sig, stamp)
    reused = data is not None
    if reused:
        print(key, "复用转写、分离和声纹特征，按本次名单重算姓名", flush=True)
    else:
        with tempfile.TemporaryDirectory(dir=home, prefix="part_") as tmp:
            data = scene.run_part(
                bv,
                e["bilibili"],
                p,
                allowed,
                guest,
                bank,
                fast=True,
                release_dir=Path(tmp),
                release_event=event,
                release_audio=audio,
            )
        end_stat = audio.stat()
        if stamp != [end_stat.st_size, end_stat.st_mtime_ns] or sig != signature(event, p, bank):
            raise ValueError("运行期间音频或识别配置有变化")
    start = time.perf_counter()
    rows = attribute(data["lane"], allowed, guest)
    if not rows:
        raise ValueError("没有可用的声纹结果")
    prev = -1
    for row, asr in zip(rows, data["asr_rows"], strict=True):
        s, h = row["start_sec"], row["end_sec"]
        if not (
            0 <= s < h <= data["duration"] + 0.01
            and s >= prev
            and row["content"].strip()
            and abs(s - asr["start_sec"]) < 0.001
            and abs(h - asr["end_sec"]) < 0.001
            and row["content"] == asr["content"]
        ):
            raise ValueError("字幕与声纹时间或正文不匹配")
        prev = s
        if asr.get("raw_content"):
            row["raw_content"] = asr["raw_content"]
        exchange.normalize(row)
    timing = dict(data["timing"], rules=time.perf_counter() - start)
    timing["total"] = sum(timing[n] for n in speed.STAGES)
    timing["recognition"] = sum(timing[n] for n in ("nemotron", "voice", "rules"))
    if not reused:
        atomic_cache(cache, dict(signature=sig, audio=stamp, result=data))
    return dict(
        **p,
        rows=rows,
        duration=data["duration"],
        timing=timing,
        asr_detail=data["asr_detail"],
        pcm_check=data.get("pcm_check"),
        bands=speed.scores(rows),
        pcm_hash=data["pcm_hash"],
        signature=sig,
        reused=reused,
        audio_stamp=stamp,
    )


def current(doc, e, meta, allowed, guest, bank):
    if not doc or doc.get("pipeline") != STAMP or doc.get("bvid") != e["bvid"]:
        return False
    if doc["bank"] != bank or doc["metadata"] != meta or doc["allowed"] != allowed or doc["guest"] != guest:
        return False
    parts = doc["parts"]
    return len(parts) == len(e["parts"]) and all(
        x["rows"] and a.key(e, x) == a.key(e, p) and x["signature"] == signature(context(e, meta), p, bank)
        for p, x in zip(e["parts"], parts)
    )


def compose(e, results, meta, allowed, guest, bank, started):
    bv = e["bvid"]
    timing = {n: sum(x["timing"][n] for x in results) for n in results[0]["timing"]}
    doc = dict(
        bvid=bv,
        title=e["bilibili"]["title"],
        metadata=meta,
        allowed=allowed,
        guest=guest,
        mode="Hybrid · " + ("有访客" if guest else "常规"),
        algorithm=VERSION,
        pipeline=STAMP,
        bank=bank,
        voice_roster=7 if "摄像头" in allowed else 6,
        parts=results,
        duration=sum(x["duration"] for x in results),
        timing=timing,
        wall_seconds=time.perf_counter() - started,
    )
    if not current(doc, e, meta, allowed, guest, bank):
        raise ValueError("分 P 或识别配置已变化，整场未提交")
    return exchange.stamp(doc)
