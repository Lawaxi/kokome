"""N-only roster/guest experiments. Read acoustic and baseline features only."""

from collections import Counter, defaultdict
from k221_rules import OTHER, members, join
import k222


def mixed_tracks(evidence, labels):
    # One anonymous ID can be shared by multiple speakers. This is a reason
    # to check for unknowns, never an identity or a guest label on its own.
    pools = defaultdict(list)
    for window in evidence:
        pools[window["who"]].append(window)
    result = {}
    for who, windows in pools.items():
        n = len(windows)
        wins = Counter(labels[w["scores"].index(max(w["scores"]))] for w in windows)
        weak = sum(max(w["scores"]) < 0.43 for w in windows)
        periods = len({int(w["start"] // 15) for w in windows})
        top = max(wins.values())
        result[who] = dict(
            count=n,
            weak=weak,
            dominant=top,
            periods=periods,
            mixed=n >= 20 and periods >= 5 and top / n < 0.70 and weak / n >= 0.25,
        )
    return result


def revise(r, allowed, labels, prior, current, neighbors):
    ex = r["experiment223"]
    off = ex["Off"]
    a, b = r["local"]
    x, y = a.get("name"), b.get("name")
    tracks = sorted(r["tracks"].items(), key=lambda t: (-t[1], t[0]))
    dur = r["end"] - r["start"]
    if not tracks or dur <= 0 or not r["cos"] or (len(tracks) > 2 and tracks[2][1] > 0.18 * dur):
        return current, "insufficient"
    (first, t1), (_, t2) = (tracks + [(None, 0)])[:2]
    ov = min(t2, r["overlap"])
    cos = dict(zip(labels, r["cos"], strict=True))
    pair = t2 >= max(0.30, 0.2 * dur) and t1 + t2 - ov >= 0.50 * dur and (t2 - ov >= 0.30 or ov >= 0.30)
    strong = a.get("strong") and b.get("strong") and x != y and x in allowed and y in allowed
    if pair and strong and min(cos[x], cos[y]) >= 0.34:
        ids = {x, y}
        if (
            len(members(current)) == 2
            and ids & members(current)
            and max(cos, key=cos.get) in ids - members(current)
        ):
            return join([x, y]), "replace_secondary"
        if current == OTHER and (members(off) == ids or min(a["score"], b["score"]) >= 0.5):
            return join([x, y]), "recover_pair"
        if (
            not members(current) & ids
            and t2 - ov >= 0.30
            and min(cos[x], cos[y]) >= max(r["cos"]) - 0.04
            and ids & neighbors
        ):
            return join([x, y]), "two_tracks"
    # Only re-open a rejection with independent support for a named speaker.
    if current == OTHER and x in allowed:
        if (
            x == off
            and a["score"] >= 0.40
            and (a["purity"] >= 0.30 or prior.get(first) == x or x in neighbors)
        ):
            if cos[x] >= 0.38 or (cos[x] >= 0.34 and x in neighbors):
                return x, "recover_local"
        if (
            not pair
            and t1 >= 0.60 * dur
            and a.get("strong")
            and cos[x] >= 0.35
            and cos[x] >= max(r["cos"]) - 0.05
        ):
            if a["score"] >= 0.48:
                return x, "recover_dominant"
    return current, "retain"


def infer(lane, labels, allowed, guest):
    prior = k222.profiles(lane["evidence"], labels, allowed)
    mixed = mixed_tracks(lane["evidence"], labels)
    alert = any(v["mixed"] for v in mixed.values()) or any(
        v["recurring"] for v in lane["track_stats223"].values()
    )
    rows = lane["rows"]
    results = []
    for i, r in enumerate(rows):
        ex = r["experiment223"]
        guard = r["guard224"]
        if len(allowed) == 1:
            local = guard if ex["auto_uses_guest"] else ex["On"]
            hybrid = local if guest else guard
            blind = guard
            reason = "host_guard"
        else:
            neighbors = set()
            if i and -0.2 <= r["start"] - rows[i - 1]["end"] <= 3:
                neighbors.add(rows[i - 1]["experiment223"]["On"])
            if i + 1 < len(rows) and -0.2 <= rows[i + 1]["start"] - r["end"] <= 3:
                neighbors.add(rows[i + 1]["experiment223"]["On"])
            local, reason = revise(r, allowed, labels, prior, ex["On"], neighbors)
            hybrid = local if guest else guard
            blind = local if alert else guard
        results.append(dict(Local=local, Hybrid=hybrid, Blind=blind, local_reason=reason))
    return results, dict(mixed=mixed, alert=alert)
