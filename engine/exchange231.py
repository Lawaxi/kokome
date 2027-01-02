"""Local interchange. Reading and packing existing results requires no GPU or site."""

import datetime as dt
import hashlib
import json
import math
import re
import time
import uuid
from collections import Counter, defaultdict

import archive as a
import video_admin as admin

VIDEOS = "jxmn.videos.v1"
SUBS = "jxmn.subtitles.v2"
TERMS = "jxmn-terms-231"
PUBLIC = ("ahua", "dengdeng", "moli", "qianqian", "xueji")
PRIORITY = ("见习魔女kokome", "见习魔女", "kokome", "血姬", "血姬哥")


def prompt(base):
    words = [w.strip() for w in base.strip().rstrip("。").split("、") if w.strip()]
    return "、".join(dict.fromkeys([*PRIORITY, *words])) + "。"


def normalize(row):
    text = row["content"]
    s = re.sub(r"见\s*习\s*魔\s*女", "见习魔女", text)
    s = re.sub(r"(?<![a-zA-Z])(?:k\s*o\s*k\s*o\s*m\s*e|果酷妹)(?![a-zA-Z])", "kokome", s, flags=re.I)
    s = re.sub(r"见习魔女\s*kokome", "见习魔女kokome", s)
    s = re.sub(r"[雪血]\s*姬", "血姬", s)
    if s != text:
        row["raw_content"] = row.get("raw_content") or text
        row["content"] = s
        row["term_fix"] = TERMS
    return row


def clock(value):
    if value in ("", None):
        return None
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(value))
    if not match:
        raise ValueError("具体时间请填 HH:MM 或 HH:MM:SS")
    return dt.time(*map(int, match.groups("0"))).isoformat()


def check_bv(bv):
    if not isinstance(bv, str) or not re.fullmatch(a.BV, bv):
        raise ValueError("BV 格式无效")
    return bv


def validate(v, task=False):
    bv = check_bv(v["bvid"])
    if v.get("date") is not None:
        if dt.date.fromisoformat(v["date"]).isoformat() != v["date"]:
            raise ValueError(bv + " 日期请填 YYYY-MM-DD")
    if v.get("mc_topic") is not None and not isinstance(v["mc_topic"], str):
        raise ValueError(bv + " MC 话题应为文字或 null")
    clock(v.get("start_time"))
    cat = v["category"]
    if not isinstance(cat, str) or not cat.strip() or cat in a.C:
        raise ValueError(bv + " 请填写独立分类")
    people = v["participants"]
    if (
        not isinstance(people, list)
        or any(i not in admin.IDS.values() for i in people)
        or len(set(people)) != len(people)
    ):
        raise ValueError(bv + " 参演人员 ID 无效或重复")
    if type(v["has_other"]) is not bool and v["has_other"] is not None:
        raise ValueError(bv + " 陌生人标志须为 true/false/null")
    if task and (not people or type(v["has_other"]) is not bool):
        raise ValueError(bv + " 请先确认参演人员及是否有陌生人")
    if not isinstance(v["parts"], list) or not v["parts"]:
        raise ValueError(bv + " 缺少分 P")
    seen = set()
    for p in v["parts"]:
        i = p["page"]
        if type(i) is not int or i < 1 or i in seen or not isinstance(p["part_title"], str):
            raise ValueError(bv + " 分 P 序号或标题无效")
        seen.add(i)
    topics = v.get("special_topics", [])
    if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
        raise ValueError(bv + " 特殊主题须为字符串数组")
    return v


def issue(code, message, severity="warning", **more):
    return dict(code=code, severity=severity, message=message, **more)


def diagnose(doc):
    out = []
    staff = doc["metadata"]["participants"]
    if "camera" in staff and "摄像头" not in doc["allowed"]:
        out.append(issue("camera_unavailable", "勾选了摄像头，但本次未启用七人库", member_id="camera"))
    hits = defaultdict(list)
    counts = Counter()
    total = other = 0
    for p in doc["parts"]:
        page = p["page"]
        pcm = p.get("pcm_check") or {}
        if pcm.get("ok"):
            out.append(issue("pcm_recovered", pcm["message"], "info", page=page))
        detail = p.get("asr_detail") or {}
        if detail.get("oom") or detail.get("oom_events"):
            out.append(issue("batch_reduced", "显存不足，已降低批量重试", "info", page=page))
        retries = [
            {key: r.get(key) for key in ("start", "end", "remaining")}
            for r in detail.get("retries", [])
            if r.get("remaining")
        ]
        if retries:
            out.append(
                issue(
                    "asr_filtered",
                    "复查后仍有过滤或未解决的音频块，可能含音乐或静音",
                    "info",
                    page=page,
                    count=len(retries),
                    windows=retries,
                )
            )
        for r in p["rows"]:
            total += 1
            if not r["speaker_ids"]:
                other += 1
            counts.update(r["speaker_ids"])
            old = r.get("legacy") or {}
            n = old.get("name")
            if n in admin.IDS and admin.IDS[n] not in staff and (old.get("score") or 0) >= 0.60:
                hits[(n, page)].append(r)
    for (n, page), rows in hits.items():
        start = 0
        best = []
        for i, r in enumerate(rows):
            while r["start_sec"] - rows[start]["start_sec"] > 90:
                start += 1
            if i - start + 1 > len(best):
                best = rows[start : i + 1]
        if len(best) >= 3:
            out.append(
                issue(
                    "possible_missing_participant",
                    f"原判多次识别到名单外的{n}单独发言，请核对名单",
                    page=page,
                    member_id=admin.IDS[n],
                    count=len(rows),
                    window_count=len(best),
                    start_sec=best[0]["start_sec"],
                    end_sec=best[-1]["end_sec"],
                )
            )
    if total >= 100:
        for n in doc["allowed"]:
            if not counts[admin.IDS[n]]:
                out.append(
                    issue(
                        "participant_unheard",
                        n + "在名单中但没有署名台词，可能未发言",
                        member_id=admin.IDS[n],
                    )
                )
        if not doc["metadata"]["has_other"] and other / total >= 0.25:
            out.append(
                issue(
                    "check_other", "未勾选陌生人，但未署名台词较多，也可能是环境音", count=other, total=total
                )
            )
    return out


def algorithm(doc):
    pipeline = doc["pipeline"]
    return dict(
        id="jxmn/" + pipeline["asr"] + "/" + pipeline["voice"],
        version=doc["algorithm"],
        asr="Qwen3-ASR-1.7B",
        aligner="Qwen3-ForcedAligner-0.6B",
        diarization="Nemotron-3-Diarization",
        voice_models=["CAM++", "WeSpeaker ResNet34"],
        profile=pipeline["asr"],
        rules=pipeline["voice"],
        bank_sha256=doc.get("bank"),
        voice_roster=doc.get("voice_roster", 6),
    )


def stamp(doc):
    doc.update(
        set_id=str(uuid.uuid4()),
        created_at=dt.datetime.now(dt.timezone.utc).isoformat(),
        algorithm_info=algorithm(doc),
        issues=diagnose(doc),
    )
    return doc


def legacy_id(doc):
    payload = json.dumps(doc, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return str(
        uuid.uuid5(uuid.NAMESPACE_URL, "jxmn:lines229:" + hashlib.sha256(payload.encode()).hexdigest())
    )


# Only the admin upload format changes. Existing local review and E still use
# the old row shape, so re-exporting never invalidates recognition caches.
PARAM_FIELDS = (
    "score_type",
    "speaker_conf",
    "baseline",
    "legacy",
    "previous",
    "reason",
    "source",
    "term_fix",
)
ID_NAMES = {i: n for n, i in admin.IDS.items()}


def recognition(row):
    """A front-end scalar and private model-specific details, never a probability."""
    if "recognition" in row:
        block = row["recognition"]
        if (
            not isinstance(block, dict)
            or "similarity" not in block
            or not isinstance(block.get("params", {}), dict)
        ):
            raise ValueError("每行 recognition 需要 similarity 和可选的 params 对象")
        value = block["similarity"]
        if value is not None and (type(value) not in (float, int) or not 0 <= value <= 1):
            raise ValueError("similarity 应为 0 到 1 或 null")
        return dict(similarity=value, params=block.get("params", {}))
    params = {k: row[k] for k in PARAM_FIELDS if k in row}
    scores = params.get("speaker_conf") or {}
    if params.get("score_type") != "cosine" or not isinstance(scores, dict):
        raise ValueError("其他算法应自行提供 recognition.similarity")
    values = [scores.get(ID_NAMES.get(i)) for i in row["speaker_ids"]]
    # Only assigned identities count. Guest tokens have no enrolled voiceprint.
    # If a known identity lacks evidence, do not silently use the other score.
    value = None
    if values and all(type(v) in (float, int) and math.isfinite(v) for v in values):
        value = max(0.0, min(1.0, min(values)))
    params["aggregation"] = "min_assigned_cosine"
    return dict(similarity=value, params=params)


def upload_row(src):
    r = normalize(dict(src))
    result = {
        k: r[k]
        for k in ("start_sec", "end_sec", "content", "raw_content", "speaker_name", "speaker_ids")
        if k in r
    }
    result["public_member_ids"] = [i for i in r["speaker_ids"] if i in PUBLIC]
    result["recognition"] = recognition(r)
    return result


def package(doc):
    bv = check_bv(doc["bvid"])
    meta = doc["metadata"]
    parts = []
    if not doc["parts"]:
        raise ValueError(bv + " 缺少分 P")
    for p in doc["parts"]:
        detail = p.get("asr_detail") or {}
        rows = []
        last = -1.0
        for src in p["rows"]:
            s, t = src["start_sec"], src["end_sec"]
            if not (
                last <= s < t <= p["duration"] + 0.01
                and s >= 0
                and math.isfinite(t)
                and src["content"].strip()
            ):
                raise ValueError(bv + " 字幕时间或内容异常")
            last = s
            rows.append(upload_row(src))
        if not rows or any(x["page"] == p["page"] for x in parts):
            raise ValueError(bv + " 空分 P 或分 P 重复")
        parts.append(
            dict(
                page=p["page"],
                cid=p["cid"],
                duration_sec=p["duration"],
                rows=rows,
                asr_terms=detail.get("asr_terms", "legacy"),
                timing=p.get("timing"),
                term_fixes=sum(bool(r["recognition"]["params"].get("term_fix")) for r in rows),
            )
        )
    return dict(
        set_id=doc.get("set_id") or legacy_id(doc),
        bvid=bv,
        created_at=doc.get("created_at"),
        status="complete",
        algorithm=doc.get("algorithm_info") or algorithm(doc),
        normalization=TERMS,
        input=dict(
            participants=meta["participants"],
            has_other=meta["has_other"],
            allowed=doc["allowed"],
            guest_mode=doc["guest"],
        ),
        issues=doc["issues"] if "issues" in doc else diagnose(doc),
        wall_seconds=doc.get("wall_seconds"),
        parts=parts,
    )


def recognize(v, refresh=False):
    import pipeline229 as prod
    from full_scene import metadata, parts

    bv = v["bvid"]
    started = time.perf_counter()
    meta, allowed, guest = metadata(
        bv,
        formal=True,
        provided=dict(
            date=v.get("date"),
            title=v.get("title") or "",
            participants=v["participants"],
            has_other=v["has_other"],
            reviewed=True,
        ),
    )
    model = prod.bank_for(allowed)
    if not model.is_file():
        raise FileNotFoundError("请迁入声纹库")
    bank = prod.digest(model)
    view, source = parts(bv, v["parts"])
    lookup = {p["page"]: p for p in source}
    chosen = []
    for part in sorted(v["parts"], key=lambda x: x["page"]):
        p = lookup.get(part["page"])
        # Use the original identity even when the site edits the display label.
        if not p:
            raise ValueError("找不到分 P")
        if part.get("cid") is not None:
            if str(p["cid"]) != str(part["cid"]):
                raise ValueError("分 P 的 CID 不符，请先核对换源情况")
        elif p["part_title"] not in (part["part_title"], part.get("source_part_title")):
            raise ValueError("分 P 序号或原始标题与本地/B站不一致，请核对视频资料")
        chosen.append(dict(p, part_title=part["part_title"]))
    if len(chosen) != len(source):
        raise ValueError("分 P 不完整，请下载整场视频资料")
    kind = v["category"]
    host = None
    if kind in ("solo_qianqian", "solo_moli", "solo_ahua", "solo_dengdeng"):
        host = kind[5:]
        kind = "solo"
    event = dict(
        bvid=bv,
        bilibili=dict(title=view["title"]),
        parts=chosen,
        live=dict(type=kind, host=host, special_events=v.get("special_topics", [])),
    )
    results = []
    for p in chosen:
        try:
            results.append(
                prod.process(event, p, meta, allowed, guest, bank, refresh, cache_home=a.D / "cache")
            )
        except Exception as exc:
            exc.jxmn_page = p["page"]
            raise
    if prod.digest(model) != bank:
        raise ValueError("声纹库已变化")
    return package(prod.compose(event, results, meta, allowed, guest, bank, started))
