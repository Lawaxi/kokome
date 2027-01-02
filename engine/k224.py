"""Additional host check for the K6/K7 experiment. No review data enter decisions."""

from collections import defaultdict
import k222
from k221_rules import OTHER, local_vote

MODES = ("Off", "On", "Auto", "Guard")


def infer(lane, labels, allowed):
    """Start at Auto. Reconsider only a rejected lone host with independent track support."""
    prior = k222.profiles(lane["evidence"], labels, allowed)
    pool = defaultdict(list)
    for w in lane["evidence"]:
        pool[w["who"]].append(w)
    host = allowed[0] if len(allowed) == 1 else None
    for row in lane["rows"]:
        exp = row["experiment223"]
        keep = exp["Auto"]
        tracks = row["tracks"]
        dur = row["end"] - row["start"]
        if (
            not host
            or len(tracks) != 1
            or not row["cos"]
            or dur <= 0
            or dur > 1.5
            or keep != OTHER
            or exp["Off"] != host
            or exp["On"] != OTHER
            or not exp["auto_uses_guest"]
            or row["overlap"] > 0
        ):
            yield keep
            continue
        tid, seconds = next(iter(tracks.items()))
        if (
            seconds < 0.75 * dur
            or prior.get(tid) != host
            or lane["track_stats223"].get(tid, {}).get("recurring")
            or row["cos"][labels.index(host)] < 0.43
        ):
            yield keep
            continue
        local = local_vote(pool[tid], row["start"], row["end"], labels)
        if local.get("name") == host and local["score"] >= 0.42 and local["seconds"] >= 1.4:
            yield host
        else:
            yield keep
