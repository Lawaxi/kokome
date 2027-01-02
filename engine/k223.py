"""Paired flag experiment. The predictor has no access to answers, BV IDs or manual flags."""

from collections import defaultdict
from k221_rules import OTHER, join, members, predict
import k222
import json
from functools import lru_cache

MODES = ("Turn-off", "Turn-on", "Off", "On", "Auto")
GROUPS = ("single", "visitor", "brief", "handoff", "overlap")


def recurring(evidence, labels, allowed):
    """Use sustained non-roster votes, never a number of expected visitors."""
    grouped = defaultdict(list)
    for v in evidence:
        grouped[v["who"]].append(v)
    stats = {}
    for who, windows in grouped.items():
        outside, weak, blocks = 0, 0, set()
        seconds = 0.0
        for w in windows:
            scores = w["scores"]
            seconds += w["end"] - w["start"]
            blocks.add(int(w["start"] // 15))
            winner = labels[scores.index(max(scores))]
            outside += int(winner not in allowed)
            weak += int(max(scores) < 0.36)
        n = len(windows)
        reliable = n >= 8 and seconds >= 12 and len(blocks) >= 3
        stats[who] = dict(
            windows=n,
            seconds=round(seconds, 2),
            blocks=len(blocks),
            outside=outside,
            weak=weak,
            recurring=reliable and (outside / n >= 0.70 or weak / n >= 0.75),
        )
    return stats


def named(local, prior, allowed):
    name = local.get("name")
    if name not in allowed:
        return None
    if (
        local.get("strong")
        or (prior == name and local["score"] >= 0.45 and local["gap"] >= 0.025)
        or (
            local.get("purity", 0) >= 0.8
            and local.get("seconds", 0) >= 1
            and local.get("gap", 0) >= 0.07
            and local.get("score", 0) >= 0.45
        )
    ):
        return name
    return None


def refine(r, current, prior, allowed, guest, left, right):
    """Start from 2.22. Distinguish short interruptions from substantial contributions."""
    p = r["pred"]
    probes = r["base"]
    tracks = sorted(r["tracks"].items(), key=lambda t: (-t[1], t[0]))
    dur = r["end"] - r["start"]
    if not tracks or dur <= 0:
        return current, "no_track"
    (first, t1), (second, t2) = (tracks + [(None, 0)])[:2]
    ov = min(t2, r["overlap"])
    a, b = r["local"]
    x, y = prior.get(first), prior.get(second)
    pair = members(current)
    if len(tracks) > 2 and tracks[2][1] > 0.18 * dur:
        return current, "crowded"
    # Duration sums give activity, not a word-level boundary.
    turn = t2 - ov >= 0.30 and t2 >= 0.20 * dur and t1 + t2 - ov >= 0.62 * dur and ov < 0.22 * dur
    overlap = ov >= 0.32 and ov >= 0.18 * dur and t2 >= 0.26 * dur
    if guest and len(allowed) == 1:
        host = allowed[0]
        if {x, y} == {host, OTHER}:
            h, v = (a, b) if x == host else (b, a)
            guest_supported = v.get("name") not in (None, host) and v.get("score", 0) >= 0.36
            host_supported = h.get("name") == host and h.get("score", 0) >= 0.40 and h.get("gap", 0) >= 0.015
            corroborated = any("+" in probes[k] and host in members(probes[k]) for k in ("B", "R", "C"))
            # Catch short switches with strong independent evidence, including pause-heavy ASR.
            separated = (
                ov < 0.15
                and t2 - ov >= 0.30
                and t2 >= 0.15 * dur
                and (
                    corroborated
                    or (host in members(p["List"]) and left != right and {left, right} == {host, OTHER})
                )
            )
            supported_overlap = ov >= 0.25 and t2 >= 0.22 * dur and corroborated
            if (
                guest_supported
                and host_supported
                and (v.get("gap", 0) >= 0.01 or corroborated)
                and (turn or separated or supported_overlap)
            ):
                if corroborated or h.get("strong") or (left != right and {left, right} == {host, OTHER}):
                    return join([x, y]), "host_and_guest"
        return current, "retain"
    main = r["top"]
    if len(pair) == 2 and OTHER not in pair:
        # Do not infer a second voice simply because the classifier is uncertain.
        if not (turn or overlap) and t2 < 0.20 * dur and main in pair:
            if (
                main in (left, right)
                and a.get("strong")
                and a["name"] == main
                and t1 >= 0.80 * dur
                and t2 > 0
                and ov < 0.2
            ):
                return main, "continuous_main"
            if (
                a.get("strong")
                and a["name"] == main
                and probes["R"] == main
                and (main in (left, right) or probes["D1"] == probes["D2"] == probes["D3"] == main)
                and t1 >= 0.6 * dur
            ):
                return main, "local_main"
        proposal = members(probes["R"])
        if (
            len(proposal) == 2
            and proposal <= set(allowed)
            and proposal != pair
            and main in proposal
            and proposal & pair
            and main not in pair
            and main in (left, right)
            and a.get("name") in proposal - {main}
            and a.get("gap", 0) >= 0.04
        ):
            return probes["R"], "separate_windows"
    if not (turn or overlap) or OTHER in pair:
        return current, "retain"
    u, v = named(a, x, allowed), named(b, y, allowed)
    if not u or not v or u == v:
        return current, "ambiguous"
    ids = {u, v}
    if not pair & ids:
        return current, "contradiction"
    if len(pair) == 2 and members(probes["R"]) == ids and (main in ids or left in ids or right in ids):
        return join([u, v]), "repair_pair"
    if len(pair) == 1 and main in ids:
        if turn and {left, right} == ids and a.get("strong") and b.get("strong"):
            return join([u, v]), "handoff"
        if (
            overlap
            and t2 >= 0.35 * dur
            and t2 - ov >= 0.30
            and left == right
            and left in ids - pair
            and "+" in probes["R"]
        ):
            return join([u, v]), "overlap"
    return current, "retain"


def infer(lane, labels, allowed):
    # Explicit allowlist for inputs. Never consume manual labels or previously derived decisions.
    raw = []
    for r in lane["rows"]:
        ac = {k: r[k] for k in ("start", "end", "cos", "top", "tracks", "overlap")}
        ac["pred"] = r["base"]
        raw.append(ac)
    key = json.dumps([raw, lane["evidence"], labels, allowed], ensure_ascii=False, separators=(",", ":"))
    return json.loads(_compute(key))


@lru_cache(maxsize=12)
def _compute(key):
    # Reuse decisions while the reviewer edits marks. Do not share mutable output.
    raw, evidence, labels, allowed = json.loads(key)
    src = dict(rows=raw, evidence=evidence)
    prior = k222.profiles(src["evidence"], labels, allowed)
    stats = recurring(src["evidence"], labels, allowed)
    flagged = {tid for tid, v in stats.items() if v["recurring"]}
    results = [{} for _ in raw]
    for active in (False, True):
        probed = predict(src, labels, allowed, active)
        rows = [dict(r, base=r["pred"], **pr) for r, pr in zip(raw, probed, strict=True)]
        turns = [k222.decide(r, prior, labels, allowed, active)[1] for r in rows]
        for i, (r, base) in enumerate(zip(rows, turns, strict=True)):
            prev = turns[i - 1] if i and -0.2 <= r["start"] - rows[i - 1]["end"] <= 3.0 else None
            nxt = (
                turns[i + 1] if i + 1 < len(rows) and -0.2 <= rows[i + 1]["start"] - r["end"] <= 3.0 else None
            )
            label, reason = refine(r, base, prior, allowed, active, prev, nxt)
            key = "On" if active else "Off"
            results[i]["Turn-" + key.lower()] = base
            results[i][key] = label
            results[i][key + "_reason"] = reason
    for r, v in zip(raw, results, strict=True):
        # One known host shares a microphone with recurring guests. Use full-scene
        # calibration there. In crowded rooms restrict it to the affected intervals.
        hits = any(
            t in flagged and s >= min(0.30, 0.25 * (r["end"] - r["start"])) for t, s in r["tracks"].items()
        )
        use = hits or (len(allowed) == 1 and bool(flagged))
        v["Auto"] = v["On" if use else "Off"]
        v["auto_uses_guest"] = use
    return json.dumps([results, stats], ensure_ascii=False)
