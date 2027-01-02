import os
import enrollment as en
from zj.engine import VOICEPRINT_MEMBERS, NON_MEMBER_LABEL


def assign(row, keys, score):
    public = [k for k in keys if k not in en.LOCAL]
    row.update(
        speaker_ids=keys,
        speaker_id=keys[0] if len(keys) == 1 else None,
        member_ids=public,
        member_id=public[0] if len(public) == 1 else None,
        speaker_name="+".join(en.NAMES[k] for k in keys) or NON_MEMBER_LABEL,
        speaker_conf=float(score),
        overlap=len(keys) > 1,
    )


def apply_review(rows, decisions):
    for row, d in zip(rows, decisions, strict=True):
        if d["reason"] == "keep":
            continue
        row["before_refine"] = {
            k: row[k]
            for k in (
                "speaker_ids",
                "speaker_name",
                "speaker_conf",
                "methods",
                "score_type",
            )
        }
        row["refine"] = d
        row["methods"] = [*row["methods"], d["reason"]]
        if d["pick"]:
            assign(row, [d["pick"]], d["mean"])
            row["score_type"] = "同场相似度"


def tag(engine, wav, rows, start, refine=None):
    subs = [
        (i, max(0, r["start_sec"] - start), r["end_sec"] - start, r["content"]) for i, r in enumerate(rows)
    ]
    if not subs:
        return []
    votes = engine.identify_part_from_wav(
        wav,
        subs,
        up_name="",
        pub_date="",
        scene_type="group",
        candidates=VOICEPRINT_MEMBERS,
    )
    for i, label, confidence in votes:
        keys = [k for k in label.split("+") if k in en.NAMES]
        assign(rows[i], keys, confidence)
        if getattr(engine, "trace_windows", False):
            rows[i]["voice_windows"] = engine.windows[i]
        rows[i].update(
            methods=[engine.reasons[i]],
            engine="jxmn-dual-v1",
            score_type="分类分" if keys else "拒识分",
        )
    from zj.refine import supported, vectors, decide

    if refine is None:
        refine = os.getenv("JXMN_REFINE", "1") != "0"
    if refine and supported(rows):
        print("同场复核中，比较本分 P 的独立发言片段…", flush=True)
        times, windows = vectors(engine, wav, rows, start)
        if getattr(engine, "trace_windows", False):
            import wave

            with wave.open(str(wav), "rb") as f:
                size = f.getnframes()
            for row, centers in zip(rows, times):
                row["voice_windows"].extend(
                    ["refine", max(0, round((t - 0.75) * 16000)), min(size, round((t + 0.75) * 16000))]
                    for t in centers
                )
        apply_review(rows, decide(rows, windows))
        for row in rows:
            row["engine"] = "jxmn-dual-v2.1"
    return rows
