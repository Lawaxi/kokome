import os, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def environment(kind):
    conda = os.environ.get("CONDA_EXE") or shutil.which("conda")
    if not conda:
        raise RuntimeError("请在 Anaconda Prompt 中启动")
    return [conda, "run", "--no-capture-output", "-n", "jxmn-" + kind, "python"]


def union(intervals):
    result = []
    for s, e in sorted(intervals):
        if result and s <= result[-1][1]:
            result[-1][1] = max(e, result[-1][1])
        else:
            result.append([s, e])
    return result


def exclusive(rows, who):
    own = union([(r["start"], r["end"]) for r in rows if r["speaker"] == who])
    others = union([(r["start"], r["end"]) for r in rows if r["speaker"] != who])
    out = []
    for s, e in own:
        for a, b in others:
            if b <= s or a >= e:
                continue
            if a > s:
                out.append((s, a))
            s = max(s, b)
            if s >= e:
                break
        if s < e:
            out.append((s, e))
    return out
