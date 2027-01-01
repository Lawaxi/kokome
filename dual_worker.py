"""Runs in its own process after ASR so the two GPU stacks do not coexist."""

import sys
import os
from pathlib import Path
from setup_dual import RUNTIME, MODELS, digest

if __name__ == "__main__":
    sys.path.insert(0, str(RUNTIME))
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"

import hashlib
import json
import numpy as np
import archive as a
import enrollment as en
# The extra identity is confined to isolated build and inference subprocesses.
SEVEN = os.environ.get("JXMN_CAMERA_WORKER") == "1"
if SEVEN:
    import bank230
    en.NAMES = dict(en.NAMES, camera="摄像头")
    en.LOCAL = set(en.LOCAL) | {"camera"}
from zj.engine import (
    VoiceprintEngine,
    VOICEPRINT_MEMBERS,
    fit_calibrated_classifier,
    _l2_norm,
    load_wav_float32,
    NON_MEMBER_LABEL,
)

BANK = bank230.seven() if SEVEN else en.HOME / "jxmn_dual.npz"


def inputs():
    doc, labels = en.load()
    picked = []
    for group in doc["groups"]:
        for row in group["rows"]:
            who = labels.get(row["clip"])
            if who not in VOICEPRINT_MEMBERS or who=="camera":
                continue
            path = en.HOME / "clips" / row["clip"]
            if (
                path.parent.resolve() != (en.HOME / "clips").resolve()
                or not path.is_file()
            ):
                raise ValueError(
                    f"缺少已确认的样本 {path}。请恢复原采样目录，勿运行 5。"
                )
            picked.append((who, row["bvid"], path, digest(path)))
    if SEVEN:
        picked.extend(bank230.camera_inputs())
    counts = {k: sum(item[0] == k for item in picked) for k in VOICEPRINT_MEMBERS}
    print("使用已确认片段", {en.NAMES[k]: n for k, n in counts.items()}, flush=True)
    if min(counts.values()) < 3:
        raise ValueError("每人需要至少 3 条已确认片段。摄像头请使用 I，其他人使用 6。")
    signature = hashlib.sha256(
        json.dumps([(k, b, h) for k, b, _, h in picked]).encode()
    ).hexdigest()
    return picked, signature


def validate(engine, c, w, y, blocks):
    # Hold out complete time blocks. For short staff recordings, one BV is one block.
    # All speakers from one recording are held out together.
    split = np.asarray(blocks)
    report = {k: dict(samples=int(np.sum(y == idx)), tested=0, correct=0, other=0, multi=0, wrong=0, confused_with={}) for idx,k in enumerate(VOICEPRINT_MEMBERS)}
    joint = _l2_norm(np.hstack([0.75 * c, 0.25 * w]))
    for fold in sorted(set(split)):
        tr = split != fold
        if np.bincount(y[tr], minlength=len(report)).min() < 2:
            continue
        weights, bias = fit_calibrated_classifier(c[tr], w[tr], y[tr])
        engine.set_classifier(c[tr], y[tr], weights, bias)
        for i in np.where(~tr)[0]:
            truth = VOICEPRINT_MEMBERS[y[i]]
            item = report[truth]
            label = engine.score_window(c[i], joint[i], VOICEPRINT_MEMBERS)[0]
            item["tested"] += 1
            item["confused_with"][label] = item["confused_with"].get(label, 0) + 1
            item[
                "correct"
                if label == truth
                else "other"
                if label == NON_MEMBER_LABEL
                else "multi"
                if "+" in label
                else "wrong"
            ] += 1
    print("按整场 BV 留出；缺少跨场训练素材的折跳过。仅反映人工确认片段。")
    for k, r in report.items():
        r["accuracy"] = r["correct"] / r["tested"] if r["tested"] else None
        print(
            en.NAMES[k],
            f"{r['correct']}/{r['tested']} 正确",
            "错认",
            r["wrong"],
            "双人",
            r["multi"],
            "其他",
            r["other"],
        )
    return report


def build(engine, picked, signature):
    waves = []
    for _, _, path, _ in picked:
        x, sr = load_wav_float32(path)
        if sr != 16000:
            raise ValueError(f"{path} 需要 16kHz")
        waves.append(x)
    pairs = []
    for pos in range(0, len(waves), 32):
        pairs.extend(engine.extract_pairs_batch(waves[pos:pos+32], 16000))
    usable = [
        i
        for i, p in enumerate(pairs)
        if p is not None and p[1] is not None and np.isfinite(p[1]).all()
    ]
    if len(usable) != len(picked):
        print("跳过无法提取双模型特征的片段", len(picked) - len(usable))
    y = np.array(
        [VOICEPRINT_MEMBERS.index(picked[i][0]) for i in usable], dtype=np.int64
    )
    if np.bincount(y, minlength=len(VOICEPRINT_MEMBERS)).min() < 3:
        raise ValueError("有效样本不足，保留旧库")
    c = _l2_norm(np.stack([pairs[i][0] for i in usable]))
    w = _l2_norm(np.stack([pairs[i][1][192:] for i in usable]))
    if c.shape[1] != 192 or w.shape[1] != 256:
        raise ValueError("声纹维度不匹配")
    report = validate(engine, c, w, y, [picked[i][1] for i in usable])
    weights, bias = fit_calibrated_classifier(c, w, y)
    engine.set_classifier(c, y, weights, bias)
    BANK.parent.mkdir(parents=True,exist_ok=True)
    tmp = BANK.with_suffix(".tmp.npz")
    np.savez(
        tmp,
        members=np.asarray(VOICEPRINT_MEMBERS),
        X_camp=c,
        X_wesp=w,
        y=y,
        W=weights,
        b=bias,
        w_camp=0.75,
        w_wesp=0.25,
        signature=signature,
    )
    tmp.replace(BANK)
    a.save(BANK.parent / "dual_validation.json", dict(signature=signature, report=report))
    print("已建立 448 维七人库" if SEVEN else "已建立 448 维六人库", BANK, flush=True)


def get_engine(force=False, device="auto", cls=VoiceprintEngine, readonly=False):
    samples, sig = inputs()
    reuse = False
    if not force and BANK.exists():
        with np.load(BANK, allow_pickle=False) as z:
            reuse = str(z["signature"]) == sig and list(z["members"]) == list(
                VOICEPRINT_MEMBERS
            )
    if readonly and not reuse:
        raise ValueError("声纹库与当前标注不一致，本次只读验证已停止。请核对 6 和 I 的标注后运行 8 建库。")
    engine = cls(
        cache_dir=MODELS,
        device=device,
        bank_path=BANK if reuse else None,
        batch_size=32,
        num_threads=2,
        use_fp16=False,
    )
    print(
        engine.backend,
        "· 复用双模型库" if reuse else "· 重新提取双模型特征",
        flush=True,
    )
    if not reuse:
        build(engine, samples, sig)
    return engine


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
        (i, max(0, r["start_sec"] - start), r["end_sec"] - start, r["content"])
        for i, r in enumerate(rows)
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
        refine=os.getenv("JXMN_REFINE", "1") != "0"
    if refine and supported(rows):
        print("同场复核中，比较本分 P 的独立发言片段…", flush=True)
        times, windows = vectors(engine, wav, rows, start)
        if getattr(engine, "trace_windows", False):
            import wave
            with wave.open(str(wav), "rb") as f:
                size = f.getnframes()
            for row, centers in zip(rows, times):
                row["voice_windows"].extend(
                    ["refine", max(0, round((t-.75)*16000)), min(size, round((t+.75)*16000))]
                    for t in centers
                )
        apply_review(rows, decide(rows, windows))
        for row in rows:
            row["engine"] = "jxmn-dual-v2.1"
    return rows


def main():
    device=os.getenv("JXMN_VP_DEVICE","auto")
    if sys.argv[1]=="tag" and a.read(Path(sys.argv[2])).get("profile")=="C":
        from speaker28 import EvidenceEngine,tag_c
        path=Path(sys.argv[2])
        job=a.read(path)
        engine=get_engine(False,device,EvidenceEngine,readonly=job.get("readonly",False))
        result=tag_c(engine,Path(job["wav"]),job["rows"],job["start"],job["debug"],tag,assign)
        a.save(path,result)
        return
    engine = get_engine(sys.argv[1] == "build", device)
    if sys.argv[1] == "tag":
        path = Path(sys.argv[2])
        job = a.read(path)
        engine.trace_windows = job.get("debug", False)
        result = tag(engine, Path(job["wav"]), job["rows"], job["start"])
        a.save(path, result)


if __name__ == "__main__":
    main()
