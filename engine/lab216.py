import speaker215 as sp

LABELS = sp.LABELS
OTHER = sp.OTHER


def same(one, two):
    return bool(one and two) and set(one.split("+")) == set(two.split("+"))


def shifted(times, start, limit, delta):
    shifted_times = []
    valid = []
    for s, e in times:
        ok = s + delta >= start and e + delta <= limit
        shifted_times.append((s + delta, e + delta) if ok else (s, e))
        valid.append(ok)
    return shifted_times, valid


def route(p):
    # Trust same-recording anchors only for resolving an existing double.
    if "+" in p["C"]:
        return p["D6"]
    if p["C"] == OTHER:
        return OTHER
    return p["D5"]


def combine(p, why, offsets, timed):
    preds = dict(p, G=route(p))
    reason = dict(why)
    if not same(preds["G"], p["C"]):
        reason["G"] = "双人由同场清晰句复核" if "+" in p["C"] else "相邻句和本句声纹支持"
    out = dict(pred=preds, reason=reason)
    if not timed:
        return out
    center = preds["G"]
    preds["J"] = center
    reason["J"] = reason.get("G", "沿用 G 判定")
    if not offsets or len(offsets) != 2:
        reason["J"] = "边界无法双向移动，沿用 G"
        return out
    early, late = (dict(v, G=route(v)) for v in offsets)
    out["jitter"] = [early, late]
    out["sensitive"] = any(not same(x["G"], center) for x in (early, late))
    target = early["G"]
    if (
        target in LABELS
        and target == late["G"]
        and center != OTHER
        and (center in LABELS or target in center.split("+"))
        and target != center
    ):
        preds["J"] = target
        reason["J"] = "提前与推后都指向同一单人，原 G 为 " + center
    return out
