"""Second opinion from other clear turns in this recording. No bank updates."""

import re
from collections import Counter
import numpy as np
from .engine import WavSliceReader, _l2_norm


def analysis_windows(rows, offset, length):
    times = []
    for row in rows:
        a, b = row["start_sec"] - offset, row["end_sec"] - offset
        n = 1 + max(0, int(np.ceil((min(b - a, 12) - 1.5) / 0.65)))
        mid = (a + b) / 2
        r = max(0, (b - a - 1.5) / 2)
        times.append(
            np.clip(np.linspace(mid - r, mid + r, n), 0.75, max(0.75, length - 0.75))
        )
    return times


def vectors(engine, wav, rows, offset):
    with WavSliceReader(wav) as reader:
        times = analysis_windows(rows, offset, reader.total_samples / reader.sr)
        spans = [
            (
                max(0, round((t - 0.75) * reader.sr)),
                min(reader.total_samples, round((t + 0.75) * reader.sr)),
            )
            for tt in times
            for t in tt
        ]
        pairs = engine.extract_spans_batch(
            reader.read_float32,
            spans,
            reader.sr,
            need_wesp=True,
            batch_int16_fetcher=reader.read_int16_batch
            if reader.supports_int16_batch
            else None,
        )
    mat = np.array(
        [p[1] if p is not None and p[1] is not None else np.zeros(448) for p in pairs],
        dtype=np.float32,
    )
    return times, np.split(mat, np.cumsum([len(t) for t in times])[:-1])


def references(rows):
    return [
        r["speaker_ids"][0]
        if len(r["speaker_ids"]) == 1
        and r["speaker_conf"] >= 0.56
        and r["end_sec"] - r["start_sec"] >= 1.35
        and "smooth" not in r.get("methods", [])
        else ""
        for r in rows
    ]


def supported(rows):
    return sum(n >= 2 for k, n in Counter(references(rows)).items() if k) >= 2


def decide(rows, windows):
    # The initial classifier is frozen. A reassigned line can never become a reference.
    if not rows:
        return []
    centers = _l2_norm(np.stack([w.mean(0) for w in windows]))
    t = np.array([r["start_sec"] for r in rows])
    labels = np.array(references(rows))
    eligible = np.where(labels != "")[0]
    results = []
    for i, r in enumerate(rows):
        choices = r["speaker_ids"]
        out = dict(pick=None, reason="keep")
        results.append(out)

        nearby = eligible[
            (abs(t[eligible] - t[i]) >= 4)
            & (abs(eligible - i) > 1)
            & (abs(t[eligible] - t[i]) < 360)
        ]
        # Do not use any clip that touches the target's acoustic context.
        idx = np.array(
            [
                j
                for j in nearby
                if rows[j]["end_sec"] + 0.8 <= t[i] or r["end_sec"] + 0.8 <= t[j]
            ],
            dtype=int,
        )
        if len(idx) < 4:
            continue
        score = centers[idx] @ centers[i]
        competitors = []
        keys = labels[idx]
        for k in set(keys):
            matches = score[keys == k]
            if len(matches) >= 2:
                best = sorted(matches, reverse=True)[:3]
                competitors.append(
                    (float(np.mean(best)), str(k), float(best[0]), float(best[1]))
                )
        if len(competitors) < 2:
            continue
        competitors.sort(reverse=True)
        avg, k, best, second = competitors[0]
        margin = avg - competitors[1][0]
        out.update(
            candidate=k,
            mean=round(avg, 4),
            gap=round(margin, 4),
            best=round(best, 4),
            second=round(second, 4),
        )
        content = r.get("content", "")
        words = "".join(c for c in content if c.isalnum())
        if not words.strip("哈啊嗯哦哎嘿呵嘻呃"):
            continue
        neighbors = {
            rows[j]["speaker_id"]
            if "speaker_id" in rows[j]
            else rows[j]["speaker_ids"][0]
            for j in (i - 1, i + 1)
            if 0 <= j < len(rows)
            and len(rows[j]["speaker_ids"]) == 1
            and abs(t[j] - t[i]) < 10
        }
        # Short questions followed by an answer often belong to two people.
        if not choices and re.search(r"[？。！?!]\s*\w", content):
            out["reason"] = "possible_change"
            continue
        if len(windows[i]) > 1:
            parts = windows[i] @ centers[idx].T
            local = np.array(
                [
                    np.sort(parts[:, keys == x[1]], axis=1)[:, -2:].mean(axis=1)
                    for x in competitors
                ]
            )
            lead = local.argmax(axis=0)
            ranked = np.sort(local, axis=0)
            clear = (ranked[-1] >= 0.53) & ((ranked[-1] - ranked[-2]) >= 0.05)
            endpoints = [competitors[lead[q]][1] for q in (0, -1)]
            if (
                len(lead) >= 3
                and clear[0]
                and clear[-1]
                and lead[0] != lead[-1]
                and (not choices or set(endpoints).intersection(choices))
                and neighbors.intersection(endpoints)
            ):
                out.update(reason="possible_change", ends=endpoints)
                continue
            if (len(choices) != 1 or choices[0] != k) and np.any(
                (local[1:].max(axis=0) > 0.50)
                & (local[1:].max(axis=0) > local[0] + 0.06)
            ):
                out["reason"] = "possible_change"
                continue
        if len(choices) > 1:
            if k in choices and avg >= 0.52 and margin >= 0.065 and second >= 0.50:
                out.update(pick=k, reason="consensus")
        elif not choices:
            if (
                len(words) >= 3
                and avg >= 0.48
                and margin >= 0.07
                and best >= 0.50
                and second >= 0.46
            ):
                out.update(pick=k, reason="recovered")
        elif (
            k != choices[0]
            and r["speaker_conf"] < 0.55
            and len(words) >= 4
            and any(c[1] == choices[0] for c in competitors)
        ):
            strong = avg >= 0.59 and margin >= 0.10 and second >= 0.57
            supported_neighbor = (
                k in neighbors
                and best >= 0.70
                and avg >= 0.52
                and second >= 0.42
                and margin >= 0.07
            )
            if strong or supported_neighbor:
                out.update(pick=k, reason="reassigned")
    return results
