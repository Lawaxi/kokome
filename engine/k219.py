"""正式识别使用完整声纹库。"""

import sys, os, time, itertools
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OTHER = "其他/原声"


def names(x):
    return set(x.split("+")) if x else set()


def union(xs):
    from multi_lab import union as u

    return u(xs)


def duration(xs):
    return sum(e - s for s, e in union(xs))


def activity(rows, s, e):
    tracks = {
        k: union(
            [
                (max(s, r["start"]), min(e, r["end"]))
                for r in rows
                if r["speaker"] == k and r["start"] < e and r["end"] > s
            ]
        )
        for k in {r["speaker"] for r in rows}
    }
    tracks = {k: v for k, v in tracks.items() if v}
    lengths = {k: duration(v) for k, v in tracks.items()}
    overlap = duration(
        [
            (max(a, c), min(b, d))
            for x, y in itertools.combinations(tracks.values(), 2)
            for a, b in x
            for c, d in y
            if max(a, c) < min(b, d)
        ]
    )
    return tracks, lengths, overlap


def worker(task):
    from setup_dual import RUNTIME, digest

    sys.path.insert(0, str(RUNTIME))
    import numpy as np
    import archive as a, speaker215 as sp
    from lab216 import combine, shifted, LABELS
    from zj import engine as core
    from multi_lab import exclusive
    from voicebank import load
    from setup_dual import MODELS

    job = a.read(task)
    bank, c, w, y, W, b, sources = load(os.getenv("JXMN_CAMERA_WORKER") == "1")
    stamp = digest(bank)
    eng = sp.ReuseEngine(
        cache_dir=MODELS, device="auto", bank_path=bank, batch_size=32, num_threads=2, use_fp16=False
    )
    output = []
    for doc in job:
        wav = Path(doc["wav"])
        ref = doc["ref"]
        rows = doc["raw"]["segments"]
        start = ref["start"]
        audio, sr = core.load_wav_float32(wav)
        limit = len(audio) / sr
        times = [(r["start_sec"], r["end_sec"]) for r in ref["rows"]]
        eng.begin(task.parent / "unused.npz")
        # Each exclusive interval is split into <=3s windows, never padded with another speaker.
        clips = []
        keys = []
        for who in sorted({r["speaker"] for r in rows}):
            for s, e in exclusive(rows, who):
                s = max(0, s)
                e = min(limit, e)
                while e - s >= 0.65:
                    h = min(e, s + 3)
                    keys.append((who, s, h))
                    clips.append(audio[round(s * sr) : round(h * sr)])
                    s = h
        t = time.perf_counter()
        pairs = eng.extract_pairs_batch(clips, sr) if clips else []
        extract = time.perf_counter() - t
        block = dict(
            key=ref["key"], nemotron_seconds=doc["raw"].get("seconds"), exclusive_seconds=extract, lanes={}
        )
        for lane, mask in [("full", y >= 0)]:
            cc, ww, yy = c[mask], w[mask], y[mask]
            if min(np.bincount(yy, minlength=len(LABELS))) < 3:
                raise ValueError("声纹样本不足")
            weights, bias = W, b
            eng.set_classifier(cc, yy, weights, bias)
            scorer = sp.Scorer(eng, cc, ww, yy, sources[mask])
            t = time.perf_counter()
            base = sp.infer(eng, scorer, wav, times, start)
            baseline_seconds = time.perf_counter() - t
            t = time.perf_counter()
            for delta in (-0.16, 0.16):
                moved, valid = shifted(times, start, start + limit, delta)
                for r, p, ok in zip(base, sp.infer(eng, scorer, wav, moved, start), valid):
                    if ok:
                        r.setdefault("jitter", []).append(p["pred"])
            jitter_seconds = time.perf_counter() - t
            evidence = []
            for (who, s, e), pair in zip(keys, pairs):
                if pair is None or pair[1] is None:
                    continue
                v, j = pair
                z = j[192:]
                z = z / max(np.linalg.norm(z), 1e-9)
                cs = cc @ v
                ws = ww @ z
                scores = [
                    float(np.mean(np.sort((0.75 * cs + 0.25 * ws)[yy == i])[-5:])) for i in range(len(LABELS))
                ]
                evidence.append(dict(who=who, start=s, end=e, scores=scores))
            result = []
            for r, p in zip(ref["rows"], base):
                s, e = r["start_sec"] - start, r["end_sec"] - start
                tr, ls, ov = activity(rows, s, e)
                pred = combine(p["pred"], p["reason"], p.get("jitter"), True)["pred"]
                ev = p.get("evidence") or {}
                top = ev.get("top")
                result.append(
                    dict(
                        start=s,
                        end=e,
                        truth=r.get("truth"),
                        text=r.get("content", r.get("text", "")),
                        pred=pred,
                        top=top,
                        cos=ev.get("scores", [[], []])[1],
                        tracks=ls,
                        overlap=ov,
                        **(
                            {"legacy": dict(name=p["pred"]["C"], score=p["Cscore"])}
                            if doc.get("full_only")
                            else {}
                        ),
                    )
                )
            block["lanes"][lane] = dict(
                rows=result,
                evidence=evidence,
                baseline_seconds=baseline_seconds,
                jitter_seconds=jitter_seconds,
            )
        output.append(block)
    if digest(bank) != stamp:
        raise RuntimeError("bank changed")
    a.save(task.with_suffix(".out"), dict(labels=LABELS, bank=stamp, bank_size=len(y), sources=output))


if __name__ == "__main__":
    worker(Path(sys.argv[2]))
