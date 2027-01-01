from archive import *
from migration import run as run
from tokenizer import tokenize_for_fts
import sqlite3, copy
from enrollment import NAMES, LOCAL


def word_match(s, end, turns):
    hits = [
        (min(end, r["end"]) - max(s, r["start"]), r)
        for r in turns
        if r["start"] < end and r["end"] > s
    ]
    if hits:
        duration, r = max(hits, key=lambda item: item[0])
        if any(row["overlap"] for _, row in hits):
            return {"overlap": True, "method": "overlap"}
        if (
            any(
                row.get("speaker_id") != r.get("speaker_id")
                or row.get("label") != r.get("label")
                for _, row in hits
            )
            and duration < (end - s) * 0.75
        ):
            return {"method": "change"}
        if duration < (end - s) * 0.25:
            return {"method": "gap"}
        return r
    # A very short timestamp gap bounded by the same directly matched voice.
    before = max(
        (r for r in turns if r["end"] <= s), key=lambda r: r["end"], default=None
    )
    after = min(
        (r for r in turns if r["start"] >= end), key=lambda r: r["start"], default=None
    )
    if (
        before
        and after
        and after["start"] - before["end"] <= 0.35
        and before.get("method") == after.get("method") == "direct"
        and before.get("speaker_id")
        and before["speaker_id"] == after["speaker_id"]
        and before.get("label") == after.get("label")
    ):
        return dict(before, method="bridge", score=min(before["score"], after["score"]))
    return {"method": "gap"}


def coverage(rows):
    from collections import Counter

    counts = Counter()
    for line in rows:
        speaker = line.get("speaker_id")
        if speaker in LOCAL:
            counts["staff"] += 1
        elif speaker:
            counts["member"] += 1
        elif line["overlap"]:
            counts["overlap"] += 1
        else:
            counts["pending"] += 1
        if speaker and any(
            m in ("cluster_match", "cluster_short", "bridge")
            for m in line.get("methods", [])
        ):
            counts["assisted"] += 1
    print(
        f"共 {len(rows)} 条 · 成员 {counts['member']} · 本地工作人员 {counts['staff']} · 重叠 {counts['overlap']} · 其余待确认 {counts['pending']}"
    )
    print(
        f"其中 {counts['assisted']} 条含辅助判断，请优先试听。以上为标注统计，准确性需对照录音。"
    )
    return counts


def sentences(raw, turns):
    lines = []
    for seg in raw:
        line = None
        for s, end, text in seg["words"]:
            r = word_match(s, end, turns)
            overlap = bool(r.get("overlap"))
            method = r.get("method", "direct" if r.get("speaker_id") else "uncertain")
            k = None if overlap else r.get("speaker_id")
            score = r["score"] if k else 0
            if line and (
                line["speaker_id"] != k
                or line["overlap"] != overlap
                or line["cluster"] != r.get("label")
                or s - line["end_sec"] > 0.65
                or end - line["start_sec"] > 9
                or len(line["content"]) >= 36
                or re.search(r"[。！？!?]\s*$", line["content"])
            ):
                line = None
            if not line:
                line = dict(
                    start_sec=round(s, 3),
                    end_sec=end,
                    speaker_id=k,
                    member_id=k if k in members and k not in LOCAL else None,
                    cluster=r.get("label"),
                    overlap=overlap,
                    content="",
                    speaker_name=NAMES.get(k, "未知"),
                    speaker_conf=score,
                    methods=[],
                )
                lines.append(line)
            if method not in line["methods"]:
                line["methods"].append(method)
            line["content"] += text
            line["end_sec"] = round(end, 3)
            line["speaker_conf"] = min(line["speaker_conf"], score)
    return [r for r in lines if r["content"].strip() and r["end_sec"] > r["start_sec"]]


def tables(e):
    b = e["bilibili"]
    live = e["live"]
    stamp = b["pub_ts"]
    date = (
        dt.datetime.fromtimestamp(stamp, dt.timezone(dt.timedelta(hours=8)))
        .date()
        .isoformat()
    )
    count = len(live["participants"] or [])
    scene = (
        "special"
        if live["type"] == "street_performance"
        else ["unknown", "solo", "duo", "group"][min(count, 3)]
    )
    for p in e["parts"]:
        common = dict(
            bvid=e["bvid"],
            page=p["page"],
            up_name=b["owner"]["name"],
            pub_date=date,
            scene_type=scene,
        )
        rows = []
        for s in p["subtitles"]:
            rows.append(
                dict(
                    **common,
                    start_sec=s["start_sec"],
                    end_sec=s["end_sec"],
                    content=s["content"],
                    content_fts=tokenize_for_fts(s["content"]),
                    speaker_name=s["speaker_name"],
                    speaker_conf=s["speaker_conf"],
                    source=s.get("source", "local_import"),
                )
            )
        yield (
            "videos",
            dict(
                **common,
                cid=p["cid"],
                up_uid=b["owner"]["mid"],
                raw_up_name=b["owner"]["name"],
                title=b["title"],
                part_title=p["part_title"],
                duration_sec=p["duration_sec"],
                pub_ts=stamp,
                subtitle_lan=(
                    "fused-qwen3-ai-zh"
                    if any(row["source"] == "fused_qwen3_official" for row in rows)
                    else "ai-zh"
                    if rows and all(row["source"] == "bilibili_ai" for row in rows)
                    else "qwen3-asr-1.7b"
                ),
                subtitle_status="ok" if rows else "no_subtitle",
                line_count=len(rows),
                voiceprint_status="ok",
                extra_meta=json.dumps(
                    dict(live=live, collections=e["collections"], bilibili=b),
                    ensure_ascii=False,
                ),
            ),
        )
        for r in rows:
            yield "subtitles", r


def public_line(s):
    if "speaker_ids" in s:
        ids = list(
            dict.fromkeys(
                k
                for k in s["speaker_ids"]
                if k in NAMES and k in members and k not in LOCAL
            )
        )
        return dict(
            start_sec=s["start_sec"],
            end_sec=s["end_sec"],
            content=s["content"],
            member_ids=ids,
            member_id=ids[0] if len(ids) == 1 else None,
            speaker_name="+".join(members[k][0] for k in ids) or "其他/原声",
            overlap=len(ids) > 1,
            speaker_conf=s.get("speaker_conf", 0) if ids else 0,
            source=s.get("source", "local_import"),
        )

    k = s.get("speaker_id", s.get("member_id"))
    if not k and "speaker_id" not in s and "member_id" not in s:
        k = next((v for v, n in NAMES.items() if n == s.get("speaker_name")), None)
    if k not in NAMES or k in LOCAL or k not in members or s.get("overlap"):
        k = None
    # Export only the public schema, never raw cluster labels or staff IDs.
    return dict(
        start_sec=s["start_sec"],
        end_sec=s["end_sec"],
        content=s["content"],
        overlap=bool(s.get("overlap")),
        member_id=k,
        speaker_name=members[k][0] if k else "未知",
        speaker_conf=s.get("speaker_conf", 0) if k else 0,
    )


def export(events):
    root = D / "export" / dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    root.mkdir(parents=True)
    save(root / "members.json", {k: v for k, v in members.items() if k not in LOCAL})
    db = sqlite3.connect(root / "jxmn.sqlite")
    db.executescript((ROOT / "schema.sql").read_text("utf8"))
    total = 0
    for e in copy.deepcopy(events):
        live = e["live"]
        live["participants"] = [
            k for k in live.get("participants") or [] if k in members and k not in LOCAL
        ] or None
        if live.get("host") in LOCAL:
            live["host"] = None
        for p in e["parts"]:
            p["subtitles"] = read(D / "lines" / (key(e, p) + ".json"))
        if any(p["subtitles"] is None for p in e["parts"]):
            print("跳过未完成场次", e["bvid"])
            continue
        for part in e["parts"]:
            part["subtitles"] = [public_line(s) for s in part["subtitles"]]
        e["schema_version"] = "jxmn.1"
        for table, row in tables(e):
            db.execute(
                f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                tuple(row.values()),
            )
        save(root / "events" / (e["bvid"] + ".json"), e)
        total += 1
    db.commit()
    db.close()
    print("导出", total, "场", root)
    return root
