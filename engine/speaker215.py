"""Offline speaker experiments. No catalog, transcript, review, or ground truth inputs."""

from collections import Counter
import numpy as np
import zipfile
from enrollment import NAMES
from zj.engine import (
    VoiceprintEngine,
    WavSliceReader,
    _l2_norm,
    _snap_audio_bounds,
    fit_calibrated_classifier,
    NON_MEMBER_LABEL as OTHER,
)
from speaker28 import EvidenceEngine, tag_c
import dual_worker as dw

LABELS = tuple(NAMES.values())
MODES = {
    "B": "枝江适配基线",
    "C": "当前整句复核",
    "D1": "分时证据",
    "D2": "整句与滑窗",
    "D3": "双模型分开判",
    "D4": "跨来源近邻",
    "D5": "相邻句支持",
    "D6": "同场清晰声音",
    "S": "保守组合",
    "M": "均衡组合",
    "R": "双人召回实验",
}


def parts(label):
    return set(label.split("+")) if label != OTHER else set()


def weak(label, score):
    return label == OTHER or score < 0.60


class ReuseEngine(EvidenceEngine):
    """Exact span keys per PCM. Reuse even when replaying with different classifiers."""

    def extract_spans_batch(self, fetch, spans, sr, **opts):
        if sr != 16000 or not opts.get("need_wesp", True):
            raise ValueError("实验需要 16 kHz 双模型特征")
        todo = list(dict.fromkeys(span for span in spans if span not in self.pool))
        if todo:
            values = VoiceprintEngine.extract_spans_batch(self, fetch, todo, sr, **opts)
            self.pool.update(zip(todo, values, strict=True))
            self.fresh += len(todo)
        out = [self.pool[s] for s in spans]
        self.captured.update(zip(spans, out, strict=True))
        return out

    def begin(self, path):
        self.pool, self.captured, self.fresh = {}, {}, 0
        if not path.is_file():
            return
        try:
            with np.load(path, allow_pickle=False) as data:
                spans, x, ok = data["spans"], data["pairs"], data["ok"]
                if (
                    spans.shape != (len(x), 2)
                    or x.shape != (len(x), 640)
                    or ok.shape != (len(x),)
                    or not np.isfinite(x).all()
                ):
                    raise ValueError("缓存格式异常")
                self.pool = {
                    tuple(map(int, s)): (v[:192], v[192:]) if valid else None
                    for s, v, valid in zip(spans, x, ok, strict=True)
                }
        except (OSError, KeyError, ValueError, EOFError, zipfile.BadZipFile):
            print("忽略损坏的窗口缓存，重新提取")

    def commit(self, path):
        if not self.fresh:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        valid = [p is not None and p[1] is not None for p in self.pool.values()]
        pairs = np.stack(
            [
                np.concatenate(pair) if ok else np.zeros(640, np.float32)
                for pair, ok in zip(self.pool.values(), valid, strict=True)
            ]
        )
        if np.isfinite(pairs).all():
            np.savez(tmp, spans=np.array(list(self.pool)), pairs=pairs, ok=valid)
            tmp.replace(path)


def softmax(x):
    e = np.exp(x - x.max())
    return e / e.sum()


def rank(v):
    order = np.argsort(-v, kind="stable")
    i, j = order[:2]
    return int(i), float(v[i] - v[j])


def separate(c, w, y):
    # Same calibration function, but one active input at a time.
    a, b = fit_calibrated_classifier(c, w, y, w_camp=1.0, w_wesp=0.0)
    g, h = fit_calibrated_classifier(c, w, y, w_camp=0.0, w_wesp=1.0)
    return a[:192], b, g[192:], h


class Scorer:
    def __init__(self, eng, c, w, y, sources):
        self.eng = eng
        self.a, self.b, self.g, self.h = separate(c, w, y)
        self.c, self.w = c, w
        self.groups = [
            [np.flatnonzero((y == i) & (sources == bv)) for bv in sorted(set(sources[y == i]))]
            for i in range(len(LABELS))
        ]
        self.memo = {}

    def view(self, span):
        if span in self.memo:
            return self.memo[span]
        pair = self.eng.pool.get(span)
        if pair is None or pair[1] is None or not np.isfinite(pair[1]).all():
            return None
        c, j = pair
        w = _l2_norm(j[192:])
        # D4: take one mean of up to two nearest clips per source, then at most
        # three distinct sources per speaker. No source counts as multiple votes.
        sim = 0.65 * (self.c @ c) + 0.35 * (self.w @ w)

        def source_mean(group):
            return float(np.mean(sorted([np.mean(np.sort(sim[ids])[-2:]) for ids in group])[-3:]))

        v = dict(
            p=softmax(j @ self.eng.W + self.eng.b),
            a=softmax(c @ self.a + self.b),
            w=softmax(w @ self.g + self.h),
            source=np.array([source_mean(g) for g in self.groups]),
            cos=np.array([np.mean(np.sort(group @ c)[-5:]) for group in self.eng._camp_by_cls]),
            vec=j,
            span=span,
            sources=[len(g) for g in self.groups],
        )
        self.memo[span] = v
        return v


def independent(wins):
    """Two distinct leading windows must cover different times. A tie casts no vote."""
    leaders = []
    for v in wins:
        i, gap = rank(v["p"])
        if v["p"][i] >= 0.54 and gap >= 0.18 and v["cos"][i] >= 0.39:
            leaders.append((i, v))
    pairs = {}
    for pos, (i, v) in enumerate(leaders):
        for k, u in leaders[pos + 1 :]:
            if k == i:
                continue
            l, h = v["span"]
            a, b = u["span"]
            if min(h - l, b - a) - max(0, min(h, b) - max(l, a)) < 0.38 * 16000:
                continue
            score = min(float(v["p"][i]), float(u["p"][k]))
            key = frozenset((i, k))
            if score > pairs.get(key, (0, None))[0]:
                pairs[key] = (score, (i, k))
    if not pairs:
        return None, 0.0
    score, ids = max(pairs.values(), key=lambda x: x[0])
    return "+".join(LABELS[i] for i in ids), score


def aggregate(row, scorer, span):
    # One observation per distinct span. Preserve time order.
    spans = list(dict.fromkeys((l, h) for kind, l, h in row["voice_windows"] if kind in ("single", "multi")))
    wins = [v for s in spans if (v := scorer.view(s)) is not None]
    full = scorer.view(span)
    if full is None and not wins:
        return None
    others = [v for v in wins if v is not full]

    def blend(key):
        if not others:
            return full[key]
        v = np.mean([x[key] for x in others], axis=0)
        return 0.55 * full[key] + 0.45 * v if full is not None else v

    f = {key: blend(key) for key in ("p", "a", "w", "source", "cos")}
    f["vec"] = _l2_norm(blend("vec"))
    f["solo"] = Counter()
    for w in wins:
        i, g = rank(w["p"])
        if w["p"][i] >= 0.72 and w["cos"][i] >= 0.42:
            f["solo"][LABELS[i]] += 1
    f["two"], f["strength"] = independent(wins)
    f["sources"] = (full or wins[0])["sources"]
    f["distinct"] = bool(others and full)
    f["full"] = full
    f["tops"] = [LABELS[rank(v["p"])[0]] for v in wins]
    f["local"] = np.mean([v["p"] for v in wins], axis=0) if wins else None
    return f


def anchor_map(frames):
    anchors = []
    for idx, row in enumerate(frames):
        f = row["f"]
        if f is None or row["C"] not in LABELS or row["score"] < 0.69 or row["end"] - row["start"] < 1.25:
            continue
        i, gap = rank(f["p"])
        if (
            LABELS[i] == row["C"]
            and gap >= 0.36
            and f["cos"][i] >= 0.4
            and i in (rank(f["a"])[0], rank(f["w"])[0])
            and not f["two"]
        ):
            anchors.append((idx, i, f["vec"]))
    return anchors


def scene_neighbor(frames, pos, anchors):
    row = frames[pos]
    # Leave out immediate neighbors and overlapping cuts. Require two separate
    # turns from the same identity and competition from another identity.
    sims = {}
    for idx, i, v in anchors:
        other = frames[idx]
        if max(row["start"] - other["end"], other["start"] - row["end"]) < 3.0:
            continue
        sims.setdefault(i, []).append((float(v @ row["f"]["vec"]), other["start"]))
    scores = {}
    for i, vs in sims.items():
        first = max(vs)
        second = max((s for s, t in vs if abs(t - first[1]) >= 4), default=None)
        if second is not None:
            scores[i] = (first[0] + second) / 2
    if len(scores) < 2:
        return None
    i, k = sorted(scores, key=scores.get, reverse=True)[:2]
    return i, scores[i], scores[i] - scores[k]


def neighbor(frames, pos, f):
    if not 0 < pos < len(frames) - 1:
        return None
    left, r, right = frames[pos - 1 : pos + 2]
    if (
        r["end"] - r["start"] > 2.25
        or left["C"] != right["C"]
        or left["C"] not in LABELS
        or min(left["score"], right["score"]) < 0.64
        or left["smooth"]
        or right["smooth"]
        or not -0.15 <= r["start"] - left["end"] <= 1.15
        or not -0.15 <= right["start"] - r["end"] <= 1.15
    ):
        return None
    i = LABELS.index(left["C"])
    if f["p"][i] >= 0.19 and f["p"].max() - f["p"][i] <= 0.29 and f["cos"][i] >= 0.33:
        return left["C"]


def propose(frames, pos, anchors):
    r = frames[pos]
    b, c, f = r["B"], r["C"], r["f"]
    picks = {k: c for k in MODES}
    picks["B"] = b
    why = {}
    out = dict(
        Bscore=r["Bscore"], Cscore=r["score"], pred=picks, reason=why, method=r["method"], evidence=None
    )
    if f is None:
        return out

    def change(mode, name, reason):
        if name and parts(name) != parts(c):
            picks[mode] = name
            why[mode] = reason

    i, gap = rank(f["p"])
    main = LABELS[i]
    ai, ag = rank(f["a"])
    wi, wg = rank(f["w"])
    fused = 0.55 * f["a"] + 0.45 * f["w"]
    mi, mg = rank(fused)
    si, sg = rank(f["source"])
    two = f["two"]
    full = f["full"]
    solo = f["solo"]
    near = scene_neighbor(frames, pos, anchors)
    local = f["local"]
    d = out["evidence"] = dict(
        top=main,
        margin=round(gap, 4),
        camp=LABELS[ai],
        wesp=LABELS[wi],
        sources=LABELS[si],
        source_gap=round(sg, 4),
        windows=f["tops"],
        solo=dict(solo),
        whole=LABELS[rank(full["p"])[0]] if full else None,
        two=two,
        strength=round(f["strength"], 4),
        scene=[LABELS[near[0]], round(near[1], 4), round(near[2], 4)] if near else None,
        # fixed order in report metadata. Diagnostic scores, not correctness probabilities.
        scores=[[round(float(v), 3) for v in f[key]] for key in ("p", "cos", "a", "w", "source")],
    )
    has_two = len(parts(c)) > 1
    soft = weak(c, r["score"]) or has_two
    # D1 tests both removing and recovering double labels.
    if two and parts(two) == parts(b):
        change("D1", two, "两人在不同时段各自领先")
    elif (
        has_two
        and not two
        and main in parts(c)
        and gap >= 0.19
        and f["cos"][i] >= 0.37
        and set(solo) <= {main}
        and (d["whole"] == main or ai == wi == i)
    ):
        change("D1", main, "仅一人有稳定支持")
    if soft and not two:
        if (
            full
            and local is not None
            and len(f["tops"])
            and f["distinct"]
            and i in (rank(full["p"])[0], rank(local)[0])
            and min(full["p"][i], local[i]) >= 0.21
            and gap >= 0.12
            and f["cos"][i] >= 0.36
            and (c != OTHER or (f["cos"][i] >= 0.38 and gap >= 0.22))
        ):
            change("D2", main, "整句与局部加权后领先")
        if (
            mi in (ai, wi)
            and mg >= 0.14
            and fused[mi] >= 0.38
            and f["cos"][mi] >= 0.34
            and (ai == wi or (mi == i and mg >= 0.25))
            and (c != OTHER or (ai == wi and f["cos"][mi] >= 0.37))
        ):
            change("D3", LABELS[mi], "两个分类头融合")
        if (
            f["sources"][si] >= 2
            and sg >= 0.028
            and f["source"][si] >= 0.30
            and f["p"][si] >= 0.15
            and si in (i, ai, wi)
            and f["cos"][si] >= 0.35
            and (c != OTHER or f["cos"][si] >= 0.38)
        ):
            change("D4", LABELS[si], "不同素材来源共同支持")
        change("D5", neighbor(frames, pos, f), "前后同一人且本句有声纹支持")
        if near:
            j, sim, diff = near
            if (
                sim >= 0.44
                and diff >= 0.075
                and f["p"][j] >= 0.14
                and f["cos"][j] >= 0.33
                and j in (i, ai, wi, si)
            ):
                change("D6", LABELS[j], "同场不同时间的清晰句相似")
    # Ensembles use changes only. The individual proposals are correlated.
    votes = Counter(picks[k] for k in why if picks[k] in LABELS)
    if two and parts(two) == parts(b):
        if f["strength"] >= 0.65:
            change("S", two, "较强分时证据")
        change("M", two, "保留分时双人")
    elif votes and not two:
        leader, n = votes.most_common(1)[0]
        if n >= 2 and sum(v == n for v in votes.values()) == 1 and (c != OTHER or n >= 3):
            change("M", leader, "至少两项改判一致")
            if n >= 3 and ai == wi == i and leader == main and set(solo) <= {main}:
                change("S", leader, "三项改判且双模型一致")
    change("R", picks["M"], why.get("M", "沿用均衡组合"))
    if two and (parts(two) & parts(c)) and (parts(two) == parts(b) or f["strength"] >= 0.63):
        if parts(two) == parts(c):
            picks["R"] = c
            why.pop("R", None)
        else:
            change("R", two, "独立时段补第二人")
    return out


def infer(eng, scorer, wav, intervals, start):
    # tag_c is the exact 2.8 implementation, with tracing always enabled.
    rows = [dict(start_sec=s, end_sec=e, content="") for s, e in intervals]
    if not rows:
        return []
    tagged = tag_c(eng, wav, rows, start, True, dw.tag, dw.assign)
    with WavSliceReader(wav) as reader:
        spans = []
        for s, e in intervals:
            s, e = max(s - start, 0.0), min(e - start, reader.total_samples / 16000)
            # A second, tighter crop than padded short inputs and coarse fallback buckets.
            # Never enlarge a sub-450ms fragment into adjacent speech for this probe.
            if e - s < 0.45:
                spans.append(None)
            elif eng.device == "cuda":
                spans.append(_snap_audio_bounds(s, e, reader.total_samples, 16000))
            else:
                spans.append((round(s * 16000), round(e * 16000)))
        need = [s for s in spans if s and s not in eng.pool]
        if need:
            eng.extract_spans_batch(
                reader.read_float32,
                need,
                16000,
                need_wesp=True,
                batch_int16_fetcher=reader.read_int16_batch if reader.supports_int16_batch else None,
            )
    frames = []
    for row, span in zip(tagged, spans, strict=True):
        orig = row.get("before_check", row)
        frames.append(
            dict(
                start=row["start_sec"],
                end=row["end_sec"],
                B=orig["speaker_name"],
                Bscore=orig["speaker_conf"],
                C=row["speaker_name"],
                score=row["speaker_conf"],
                smooth=row["methods"][0] == "smooth",
                method=row["methods"][0],
                f=aggregate(row, scorer, span),
            )
        )
    anchors = anchor_map(frames)
    return [propose(frames, i, anchors) for i in range(len(frames))]
