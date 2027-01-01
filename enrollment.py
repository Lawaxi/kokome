"""Local-only enrollment. Never reads the event catalog or attendance fields."""

import hashlib
import re
import subprocess as sp
import wave
from pathlib import Path

import numpy as np

import archive as a

config = a.read(a.ROOT / "speakers.json")
NAMES = config["names"]
LOCAL = set(config["local_only"])
SOURCES = config["sources"]
HOME = a.D / "private" / "six"
BANK = HOME / "bank.json"


TARGET = 15
LIMIT = 30
ORDER = ("xueji", "chenzai", "qianqian", "moli", "dengdeng", "ahua")


def fetch_short(bv):
    """Fetch only missing staff samples, outside the fan site catalog."""
    folder = HOME / "audio"
    meta = folder / f"{bv}.json"
    pages = a.read(meta)
    if not pages:
        view = a.get("web-interface/view", bvid=bv)
        if view["bvid"] != bv or not view["pages"]:
            raise ValueError(f"无法核对 {bv} 的分 P 信息")
        pages = [
            dict(
                page=p["page"],
                cid=p["cid"],
                duration_sec=p["duration"],
                url=f"https://www.bilibili.com/video/{bv}?p={p['page']}",
            )
            for p in view["pages"]
        ]
        a.save(meta, pages)
    parts = {}
    for p in pages:
        event = dict(bvid=bv)
        path = folder / (a.key(event, p) + ".m4a")
        if not path.exists():
            print("补下载臣在采样音轨", bv, "P", p["page"], flush=True)
        a.download(event, p, destination=path)
        parts[p["page"]] = path
    return parts


def uncached(jobs, weights):
    sig = hashlib.sha256(weights.read_bytes()).hexdigest()
    pending = []
    for job in jobs:
        dest = Path(job["dest"])
        prev = a.read(dest)
        if (
            prev
            and prev["model"] == sig
            and all((dest.parent / row["clip"]).is_file() for row in prev["rows"])
        ):
            continue
        pending.append(job)
    print(f"已缓存 {len(jobs) - len(pending)} 个时间块，需分析 {len(pending)} 个")
    return pending


def plan():
    files = list((a.D / "audio").rglob("*.m4a"))
    jobs = []
    missing = []
    for bv, ids in SOURCES.items():
        parts = {}
        for f in files:
            m = re.fullmatch(re.escape(bv) + r"_P(\d+)_(\d+)\.m4a", f.name)
            if not m:
                continue
            page = int(m[1])
            if page in parts:
                raise ValueError(f"{bv} P{page} 有多个音频版本，请只保留正确版本")
            parts[page] = f
        if not parts and ids == ["chenzai"]:
            try:
                parts = fetch_short(bv)
            except Exception as exc:
                raise ValueError(
                    f"{bv} 采样音轨获取失败，旧试听记录保留。请检查网络或 cookies.txt 后重试菜单 5。{exc}"
                ) from exc
        if not parts:
            missing.append(bv)
            continue
        offset = 0.0
        for page, f in sorted(parts.items()):
            sec = float(
                sp.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "csv=p=0",
                        str(f),
                    ]
                )
            )
            print(bv, " / ".join(NAMES[k] for k in ids), f"P{page} {sec:.1f} 秒")
            stamp = f"{f.stat().st_size}_{f.stat().st_mtime_ns}"
            for start in range(0, int(sec), 240):
                n = min(240, sec - start)
                if n < 2:
                    continue
                tag = f"{f.stem}_{stamp}_{start}"
                jobs.append(
                    dict(
                        file=str(f),
                        bvid=bv,
                        key=f.stem,
                        page=page,
                        offset=offset,
                        duration=sec,
                        start=start,
                        length=n,
                        enroll=True,
                        dest=str(HOME / "clips" / (tag + ".json")),
                    )
                )
            offset += sec
    if missing:
        raise ValueError("未找到本地音轨，不会重新下载：" + " ".join(missing))
    return jobs


def slices(turns):
    # Cut away overlapping regions, retain clean stretches on either side.
    for s, e, k in turns:
        pieces = [(s, e)]
        for u, v, z in turns:
            if z == k or v <= s or u >= e:
                continue
            pieces = [
                piece
                for b, h in pieces
                for piece in [(b, min(h, u)), (max(b, v), h)]
                if piece[1] - piece[0] >= 2.5
            ]
        for b, h in pieces:
            n = max(1, int((h - b) / 5))
            for mid in b + (np.arange(n) + 0.5) * (h - b) / n:
                r = min(2.75, (h - b) / n / 2) - 0.08
                if r >= 1.2:
                    yield float(mid - r), float(mid + r), k


def candidates(j, turns, pcm, embed):
    from pathlib import Path

    dest = Path(j["dest"])
    choices = {}
    for s, e, k in slices(turns):
        x = pcm[int(s * 16000) : int(e * 16000)]
        rms = float(np.sqrt(np.mean(x * x)))
        if rms < 0.002 or np.mean(abs(x) > 0.995) > 0.005:
            continue
        # Spread samples in time and avoid selecting only the loudest person.
        bucket = (k, int(s // 40))
        choices.setdefault(bucket, []).append((e - s, s, e, k, x))
    rows = []
    for group in choices.values():
        for _, s, e, k, x in sorted(group, key=lambda g: -g[0])[:None if j.get("mixed") else 2]:
            v = embed(x)
            if v is None:
                continue
            buf = (np.clip(x, -1, 0.99996) * 32768).astype("<i2").tobytes()
            digest = hashlib.sha256(buf).hexdigest()[:16]
            name = f"{j['key']}_{int((j['start'] + s) * 1000)}_{digest}.wav"
            with wave.open(str(dest.parent / name), "wb") as w:
                w.setparams((1, 2, 16000, 0, "NONE", ""))
                w.writeframes(buf)
            rows.append(
                dict(
                    clip=name,
                    start=j["start"] + s,
                    end=j["start"] + e,
                    vec=v,
                    label=k,
                    digest=digest,
                )
            )
    return rows


def quotas(capacities, target):
    # Equal shares per video. Redistribute slots when one video is short.
    result = {bv: 0 for bv in capacities}
    for _ in range(target):
        available = [bv for bv in capacities if result[bv] < capacities[bv]]
        if not available:
            break
        result[min(available, key=result.get)] += 1
    return result


def spread(rows, duration, count):
    """Cover the whole timeline. Fill occupied bins before borrowing from others."""
    if not count:
        return []
    bins = [[] for _ in range(count)]
    for r in rows:
        bins[min(count - 1, int(r["time"] * count / duration))].append(r)
    chosen, rest, empty = [], [], []
    for i, items in enumerate(bins):
        center = (i + 0.5) * duration / count
        if items:
            items.sort(key=lambda r: (abs(r["time"] - center), r["clip"]))
            chosen.append(items[0])
            rest.extend(items[1:])
        else:
            empty.append(center)
    for center in empty:
        best = min(rest, key=lambda r: abs(r["time"] - center))
        chosen.append(best)
        rest.remove(best)
    return sorted(chosen, key=lambda r: r["time"])


def select(videos, durations):
    cap = quotas({bv: len(rs) for bv, rs in videos.items()}, LIMIT)
    initial = quotas(cap, TARGET)
    first, extra = {}, {}
    for bv, rows in videos.items():
        pool = spread(rows, durations[bv], cap[bv])
        first[bv] = spread(pool, durations[bv], initial[bv])
        used = {r["clip"] for r in first[bv]}
        extra[bv] = [r for r in pool if r["clip"] not in used]
    # Interleave short videos, keeping the first 15 independent of the reserves.
    return [
        rs[i]
        for batch in (first, extra)
        for i in range(max(map(len, batch.values()), default=0))
        for rs in batch.values()
        if i < len(rs)
    ]


def collect(jobs):
    videos = {bv: [] for bv in SOURCES}
    durations = {bv: 0 for bv in SOURCES}
    seen, sigs = set(), set()
    for j in jobs:
        dest = Path(j["dest"])
        doc = a.read(dest)
        sigs.add(doc["model"])
        bv = j["bvid"]
        durations[bv] = max(durations[bv], j["offset"] + j["duration"])
        for r in doc["rows"]:
            if r["digest"] in seen:
                continue
            seen.add(r["digest"])
            if not (dest.parent / r["clip"]).is_file():
                raise ValueError(f"缺少试听文件 {r['clip']}，请重试菜单 5")
            r.update(
                block=j["key"] + "_" + str(j["start"]),
                bvid=bv,
                page=j["page"],
                time=j["offset"] + (r["start"] + r["end"]) / 2,
            )
            videos[bv].append(r)
    if len(sigs) != 1:
        raise ValueError("缺少采样结果或模型版本不一致")
    groups = []
    for speaker in ORDER:
        by_bv = {bv: videos[bv] for bv, ids in SOURCES.items() if ids == [speaker]}
        rows = select(by_bv, durations)
        if len(rows) < 3:
            raise ValueError(f"{NAMES[speaker]} 不足 3 段，无法建库。旧试听记录保留。")
        groups.append(dict(title=NAMES[speaker], speaker=speaker, rows=rows))
        print(
            NAMES[speaker],
            f"首轮 {min(TARGET, len(rows))} 条，备选 {max(0, len(rows) - TARGET)} 条",
        )
        if len(by_bv) > 1:
            for bv in by_bv:
                print(" ", bv, sum(r["bvid"] == bv for r in rows), "条")
    # Publish only after validation, even when every audio chunk came from cache.
    index = HOME / "index.json"
    previous = a.read(index)
    a.save(index, dict(version=2, model=sigs.pop(), groups=groups))
    try:
        a.save(HOME / "labels.json", {})
    except BaseException:
        if previous is None:
            index.unlink(missing_ok=True)
        else:
            a.save(index, previous)
        raise
    print("采样完成，已清空菜单 6 全部确认和丢弃记录。请选 6 开始试听。")


def load():
    doc = a.read(HOME / "index.json")
    if not doc or doc.get("version") != 2:
        raise ValueError("请先运行新版菜单 5 生成六人候选，成功后会清空旧试听记录。")
    return doc, a.read(HOME / "labels.json", {})


def keypress(prompt):
    import sys

    if sys.platform != "win32" or not sys.stdin.isatty():
        return input(prompt).lower()
    import msvcrt

    print(prompt, end="", flush=True)
    c = msvcrt.getwch().lower()
    if c in ("\0", "\xe0"):
        msvcrt.getwch()
        c = ""
    if c == "\x03":
        raise KeyboardInterrupt
    print(c.strip())
    return c


def confirmed(group, labels):
    return sum(labels.get(r["clip"]) == group["speaker"] for r in group["rows"])


def review_order(group, labels, redo):
    rows = group["rows"]
    if redo:
        yield from ((i, r) for i, r in enumerate(rows, 1) if r["clip"] in labels)
        return
    for i, r in enumerate(rows[:TARGET], 1):
        if r["clip"] not in labels:
            yield i, r
    # For each rejected slot, prefer a substitute from the same BV and time.
    gaps = [r for r in rows[:TARGET] if labels.get(r["clip"]) is None]

    def distance(x, y):
        return (x["bvid"] != y["bvid"], abs(x["time"] - y["time"]))

    for r in rows[TARGET:]:
        if gaps and labels.get(r["clip"]) == group["speaker"]:
            gaps.remove(min(gaps, key=lambda g: distance(g, r)))
    free = [
        (i, r)
        for i, r in enumerate(rows[TARGET:], TARGET + 1)
        if r["clip"] not in labels
    ]
    while free and gaps:
        index, r = min(free, key=lambda item: distance(item[1], gaps[0]))
        free.remove((index, r))
        yield index, r
        if labels.get(r["clip"]) == group["speaker"]:
            gaps.pop(0)


def listen(group, labels, redo=False):
    import winsound

    rows, name, speaker = group["rows"], group["title"], group["speaker"]
    print(f"\n只确认{name}清晰独白。Y 或空格确认，N 丢弃，回车重听，B 换组，Q 退出。")
    for i, row in review_order(group, labels, redo):
        clip = row["clip"]
        count = confirmed(group, labels)
        if not redo and count >= TARGET:
            break
        original = NAMES.get(labels.get(clip), "丢弃" if clip in labels else "未听")
        print(
            f"{name} 已确认 {count}/{TARGET} · 候选 {i}/{len(rows)} · {row['bvid']} P{row['page']} {row['start']:.1f}s · {original}"
        )
        while True:
            try:
                winsound.PlaySound(
                    str(HOME / "clips" / clip),
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
                cmd = keypress(f"Y {name} / N 丢弃 > ")
            finally:
                winsound.PlaySound(None, 0)
            if cmd in ("q", "b"):
                return cmd
            if cmd not in ("y", " ", "n"):
                continue
            if cmd != "n" and count >= TARGET and labels.get(clip) != speaker:
                print("已满 15 条。请先取消一条已确认的片段。")
                continue
            labels[clip] = None if cmd == "n" else speaker
            a.save(HOME / "labels.json", labels)
            break
    count = confirmed(group, labels)
    print(f"{name} 已确认 {count}/{TARGET} 条。")
    if count < TARGET and all(r["clip"] in labels for r in rows):
        print("候选已听完。可用 r 加组号复核已听片段。")
    return "done"


def review():
    doc, labels = load()
    groups = doc["groups"]
    while True:
        print("\n快速试听    已确认 / 目标    未听候选")
        for i, g in enumerate(groups, 1):
            left = sum(r["clip"] not in labels for r in g["rows"])
            print(
                f"{i} {g['title']}    {confirmed(g, labels):2}/{TARGET}        {left:2}"
            )
        sel = (
            input("回车连续试听，输入组号单听，r 加组号复核，q 返回 > ").strip().lower()
        )
        if sel == "q":
            return
        redo = sel.startswith("r")
        if sel == "":
            todo = [
                g
                for g in groups
                if confirmed(g, labels) < TARGET
                and any(r["clip"] not in labels for r in g["rows"])
            ]
            if not todo:
                if any(confirmed(g, labels) < 3 for g in groups):
                    print("候选已听完，仍有人不足 3 条。请用 r 加组号复核。")
                    continue
                print("已完成本轮试听。选 7 建库，选 6 可复核。")
                return
        else:
            num = sel[1:] if redo else sel
            if num not in {str(i) for i in range(1, len(groups) + 1)}:
                continue
            todo = [groups[int(num) - 1]]
        for g in todo:
            result = listen(g, labels, redo)
            if result == "q":
                return
            if result == "b":
                break
        if not sel and all(confirmed(g, labels) >= TARGET for g in groups):
            print("六人均已确认 15 条，请选 7 建库。")
            return


def build():
    from voice import center, identify

    doc, labels = load()
    pool = {k: [] for k in NAMES}
    for group in doc["groups"]:
        for r in group["rows"]:
            k = labels.get(r["clip"])
            if k in SOURCES[r["bvid"]]:
                pool[k].append(r)
    print("已确认", {NAMES[k]: len(rs) for k, rs in pool.items()})
    if any(len(rs) < 3 for rs in pool.values()):
        raise ValueError("每人至少确认三条才发布六人库。请返回 6 补样，已有库不变。")

    def mean(rs):
        return center([r["vec"] for r in rs])

    vectors = {k: mean(rs) for k, rs in pool.items()}
    report = {}
    print("同场按时间块留出，仅测已确认片段，不能估计陌生人误认率或跨场表现。")
    for k, rs in pool.items():
        out = dict(
            samples=len(rs), tested=0, correct=0, unknown=0, wrong=0, confused_with={}
        )
        for block in sorted({r["block"] for r in rs}):
            train = {
                u: [r for r in items if r["block"] != block]
                for u, items in pool.items()
            }
            if any(len(items) < 2 for items in train.values()):
                continue
            tmp = {u: mean(items) for u, items in train.items()}
            for r in rs:
                if r["block"] != block:
                    continue
                pred = identify(r["vec"], tmp)[0]
                out["tested"] += 1
                out[
                    "correct" if pred == k else "unknown" if pred is None else "wrong"
                ] += 1
                if pred and pred != k:
                    m = out["confused_with"]
                    m[pred] = m.get(pred, 0) + 1
        out["accuracy"] = out["correct"] / out["tested"] if out["tested"] else None
        accepted = out["correct"] + out["wrong"]
        out["accepted_accuracy"] = out["correct"] / accepted if accepted else None
        report[k] = out
        rate = (
            f"{out['correct'] / out['tested']:.1%}"
            if out["tested"]
            else "缺少独立时间块"
        )
        print(
            NAMES[k],
            rate,
            "测试",
            out["tested"],
            "错认",
            out["wrong"],
            "未知",
            out["unknown"],
        )
    a.save(BANK, dict(model=doc["model"], vectors=vectors, report=report))
    a.save(
        HOME / "validation.json",
        dict(
            method="within_recording_time_blocks",
            threshold=a.cfg["threshold"],
            margin=a.cfg["margin"],
            report=report,
        ),
    )
    print("本地六人声纹库", BANK)
