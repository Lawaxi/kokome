"""C extends the upstream vote with a whole-line check. No textual or roster priors."""

from collections import Counter
import numpy as np
from zj.engine import (
    VoiceprintEngine,
    WavSliceReader,
    _snap_audio_bounds,
    _SOLO_BUCKET_SAMPLES,
    NON_MEMBER_LABEL,
)
from enrollment import NAMES

REVERSE = {v: k for k, v in NAMES.items()}


class EvidenceEngine(VoiceprintEngine):
    """Remember actual inputs of the unmodified classifier. One job per process."""

    def extract_spans_batch(self, fetch, spans, sr, **opts):
        result = super().extract_spans_batch(fetch, spans, sr, **opts)
        self.captured.update(zip(spans, result, strict=True))
        return result


def observe(eng, pair, mode, start, end):
    window = dict(mode=mode, l=int(start), h=int(end), counts=[], ranking=[], label="无有效特征")
    if pair is None or pair[1] is None:
        return window
    vc, vj = pair
    if not np.isfinite(vc).all() or not np.isfinite(vj).all():
        return window
    _, ids, overlap, cs, prob = eng.score_window(vc, vj, eng.members)
    window["label"] = "+".join(NAMES[k] for k in ids) or NON_MEMBER_LABEL
    if mode == "multi" and (overlap or (prob >= 0.72 and cs >= 0.42)):
        window["counts"] = [NAMES[k] for k in ids]
    lg = (vj @ eng.W + eng.b).astype(np.float64)
    p = np.exp(lg - lg.max())
    p /= p.sum()
    for i in np.argsort(-p, kind="stable"):
        sims = eng._camp_by_cls[i] @ vc
        k = min(5, len(sims))
        cos = np.partition(sims, -k)[-k:].mean()
        window["ranking"].append([NAMES[eng.members[i]], round(float(cos), 5), round(float(p[i]), 5)])
    return window


def decide(label, method, windows):
    """All inputs are model outputs. Names are treated symmetrically."""
    names = label.split("+")
    if method != "vote" or len(set(names)) != 2 or not all(n in REVERSE for n in names):
        return label, "unchanged"
    solo = {w["counts"][0] for w in windows if w["mode"] == "multi" and len(w["counts"]) == 1}
    if not solo:
        return label, "overlap_only"
    if len(solo) != 1:
        return label, "distinct_solo"
    winner = next(iter(solo))
    probe = next((w for w in windows if w["mode"] == "probe"), None)
    if not probe or not probe["ranking"]:
        return label, "missing_probe"
    if winner not in names or probe["label"] != winner or probe["ranking"][0][0] != winner:
        return label, "conflict"
    return winner, "whole_agrees"


def summarize(windows, label, start):
    """One entry per original candidate. Never assign the leader's score to the runner-up."""
    result = {}
    for name in label.split("+"):
        if name not in REVERSE:
            continue
        evidence = []
        for w in windows:
            if w["mode"] == "probe":
                continue
            point = next((v for v in w["ranking"] if v[0] == name), None)
            if point:
                vote = "solo" if w["counts"] == [name] else "shared" if name in w["counts"] else None
                evidence.append(
                    dict(
                        begin=round(start + w["l"] / 16000, 5),
                        end=round(start + w["h"] / 16000, 5),
                        cosine=point[1],
                        probability=point[2],
                        vote=vote,
                    )
                )
        counts = Counter(v["vote"] for v in evidence)
        result[name] = dict(solo=counts["solo"], shared=counts["shared"], observations=evidence)
    return result


def apply_decision(row, windows, start, assign, debug):
    old = row["speaker_name"]
    method = row["methods"][0]
    selected, reason = decide(old, method, windows)
    row["engine"] = "jxmn-2.8-C"
    row["decision"] = reason
    probe = next((x for x in windows if x["mode"] == "probe"), None)
    if debug or row["overlap"]:
        row["speaker_evidence"] = summarize(windows, old, start)
    if probe:
        row["whole"] = probe["label"] if probe["ranking"] else None
        row["whole_evidence"] = probe
    if selected != old:
        row["before_check"] = {
            k: row[k] for k in ("speaker_ids", "speaker_name", "speaker_conf", "score_type", "methods")
        }
        _, cos, prob = probe["ranking"][0]
        assign(row, [REVERSE[selected]], round(min(0.99, max(0, (cos + prob) / 2)), 3))
        row["methods"] = [method, reason]
        row["score_type"] = "分类分"
    if debug:
        row["windows"] = windows
        if probe:
            row["voice_windows"].append(["probe", probe["l"], probe["h"]])
    else:
        row.pop("voice_windows", None)


def tag_c(eng, wav, rows, start, debug, tag, assign):
    eng.captured = {}
    eng.trace_windows = True
    tagged = tag(eng, wav, rows, start, refine=False)
    saved = eng.captured
    eng.captured = {}
    probes = {}
    # Same sample bounds and device-dependent snap as the original phase-2 fallback.
    with WavSliceReader(wav) as reader:
        sr = reader.sr
        if sr != 16000:
            raise ValueError("C 版需要 16 kHz PCM")
        for i, row in enumerate(tagged):
            if row["methods"][0] != "vote" or not row["overlap"]:
                continue
            s, e = max(0.0, row["start_sec"] - start), row["end_sec"] - start
            probes[i] = (
                _snap_audio_bounds(s, e, reader.total_samples, sr, bucket_samples=_SOLO_BUCKET_SAMPLES)
                if eng.device == "cuda"
                else (int(s * sr), min(reader.total_samples, int(e * sr)))
            )
        if probes:
            eng.extract_spans_batch(
                reader.read_float32,
                list(probes.values()),
                sr,
                need_wesp=True,
                batch_int16_fetcher=reader.read_int16_batch if reader.supports_int16_batch else None,
            )
    for i, row in enumerate(tagged):
        windows = []
        if debug or row["overlap"]:
            windows = [observe(eng, saved[l, h], kind, l, h) for kind, l, h in row["voice_windows"]]
        if i in probes:
            l, h = probes[i]
            windows.append(observe(eng, eng.captured[l, h], "probe", l, h))
        apply_decision(row, windows, start, assign, debug)
    eng.captured.clear()
    print(
        "C 版整句复核",
        len(probes),
        "句，双人改为单人",
        sum("before_check" in r for r in tagged),
        "句",
        flush=True,
    )
    return tagged
