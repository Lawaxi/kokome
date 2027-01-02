"""2.22 experimental attribution and secondary audit, independent of manual truth."""

from collections import defaultdict
from k221_rules import OTHER, members, join

MODES = ("Open", "Focus", "Turn")
TAG = "2.22"


def profiles(evidence, labels, allowed):
    # Tracks only supply a prior. Never bind an anonymous ID to a member for the whole stream.
    by_track = defaultdict(list)
    for v in evidence:
        by_track[v["who"]].append(v["scores"])
    result = {}
    for tid, vs in by_track.items():
        if len(vs) < 8:
            continue
        mean = [sum(col) / len(vs) for col in zip(*vs, strict=True)]
        n, j = sorted(range(len(labels)), key=mean.__getitem__, reverse=True)[:2]
        frac = sum(row.index(max(row)) == n for row in vs) / len(vs)
        if mean[n] >= 0.46 and mean[n] - mean[j] >= 0.055 and frac >= 0.75:
            result[tid] = labels[n] if labels[n] in allowed else OTHER
        elif len(allowed) == 1:
            # A frequent guest may sound like several different absent members.
            m = labels.index(allowed[0])
            host_fraction = sum(row.index(max(row)) == m for row in vs) / len(vs)
            if host_fraction < 0.25 and (mean[m] < 0.40 or mean[n] - mean[m] >= 0.015):
                result[tid] = OTHER
    return result


def decide(r, prior, labels, allowed, guest):
    pred = r["pred"]
    base = pred["Open"]
    tracks = sorted(r["tracks"].items(), key=lambda t: (-t[1], t[0]))
    dur = r["end"] - r["start"]
    if not tracks or dur <= 0 or not r["cos"]:
        return base, base, "证据不足", "未判"
    (first, t1), (second, t2) = (tracks + [(None, 0.0)])[:2]
    overlap = min(r["overlap"], t2)
    # Distinguish a genuine handoff from a very short second voice.
    handoff = (
        min(t1, t2) - overlap >= max(0.36, 0.23 * dur)
        and t1 + t2 - overlap >= 0.63 * dur
        and overlap < 0.30 * dur
    )
    simultaneous = overlap >= max(0.32, 0.20 * dur) and t2 >= 0.26 * dur
    if len(tracks) > 2 and tracks[2][1] > 0.18 * dur:
        handoff = simultaneous = False
    kind = "交接候选" if handoff else "重叠候选" if simultaneous else "短次轨或证据不足"
    a, b = r["local"]
    cos = dict(zip(labels, r["cos"], strict=True))
    x, y = prior.get(first), prior.get(second)
    focus, why = base, "沿用 Open"
    if guest and len(allowed) == 1:
        host = allowed[0]
        score = cos[host]
        margin = score - max(v for n, v in cos.items() if n != host)
        local_host = a.get("name") == host and a.get("score", 0) >= 0.45
        stable = x == host and (not a.get("strong") or local_host)
        if (
            stable
            and dur >= 0.45
            and t1 >= 0.25 * dur
            and (
                local_host
                or (a.get("gap", 0) < 0.02 and a.get("name") != host and host in members(pred["List"]))
            )
        ):
            if (host in members(pred["List"]) and (local_host or score >= 0.32)) or (
                a.get("strong") and local_host and score >= 0.30 and margin > 0
            ):
                focus, why = host, "主轨与本句或邻近独讲相符"
        elif (
            x == OTHER
            and not a.get("strong", False)
            and t1 >= 0.65 * dur
            and dur >= 1.25
            and not local_host
            and margin < 0.08
            and score < 0.52
        ):
            focus, why = OTHER, "主轨持续指向名单外"
        elif host in members(pred["List"]) and local_host and score >= 0.36 and margin >= 0.025:
            focus, why = host, "局部独讲支持在场成员"
        if x == y == OTHER and a.get("name") != host and b.get("name") != host and t2 >= 0.3 * dur:
            return OTHER, OTHER, "两轨都缺少在场成员声纹", kind
        if (handoff or simultaneous) and set((x, y)) == {host, OTHER}:
            host_local = a if x == host else b
            guest_local = b if x == host else a
            distinct = guest_local.get("name") != host and (
                guest_local.get("gap", 0) >= 0.015 or "+" in pred["List"]
            )
            if (
                distinct
                and host_local.get("name") == host
                and host_local.get("score", 0) >= 0.40
                and (score >= 0.36 or host in members(pred["List"]))
            ):
                return focus, join([x, y]), "双轨均有支持", kind
        if "+" in base and (handoff or simultaneous):
            return focus, base, "保留已有两人和时间证据", kind
        if "+" in base and not (handoff or simultaneous) and x and t1 > 0.6 * dur:
            focus, why = x, "次轨短，主轨稳定"
    else:
        # Keep a split recognized by the baseline unless there is positive single-speaker evidence.
        if (
            "+" in base
            and not (handoff or simultaneous)
            and t2 < 0.20 * dur
            and a.get("strong")
            and a["name"] == r["top"]
            and a["name"] in allowed
            and a["name"] in members(base)
            and t1 >= 0.65 * dur
        ):
            main = a["name"]
            other = next(iter(members(base) - {main}))
            if cos[main] - cos.get(other, 0) >= 0.055:
                focus, why = main, "主讲声纹领先且次轨短"
        if handoff or simultaneous:

            def identity(v, t):
                n = v.get("name")
                if n in allowed and (
                    v.get("strong") or (t == n and v.get("score", 0) >= 0.45 and v.get("gap", 0) >= 0.02)
                ):
                    return n

            u, v = identity(a, x), identity(b, y)
            if u and v and u != v and min(cos[u], cos[v]) >= 0.36:
                pair = join([u, v])
                supported = any(members(pair) == members(pred[k]) for k in ("B", "C", "J", "K7-plus"))
                if supported and (members(base) & members(pair)) and OTHER not in members(base):
                    return focus, pair, "两人声纹和原判候选一致", kind
    return focus, focus, why, kind
