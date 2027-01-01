from archive import *
import numpy as np
import hashlib, sys

V = D / "private"
from enrollment import BANK, NAMES, SOURCES, candidates


def unit(a):
    a = np.array(a, dtype=float)
    return a / max(np.linalg.norm(a), 1e-9)


def identify(vec, bank):
    scores = sorted(
        [(float(np.dot(unit(vec), unit(v))), k) for k, v in bank.items()], reverse=True
    )
    if not scores:
        return None, 0
    score, k = scores[0]
    ok = score >= cfg["threshold"] and (
        len(scores) == 1 or score - scores[1][0] >= cfg["margin"]
    )
    return (k if ok else None), round(max(0, min(1, score)), 4)


def split_turns(turns):
    """Partition the local pyannote timeline at actual speaker changes."""
    from collections import Counter, defaultdict

    events = defaultdict(Counter)
    for s, e, k in turns:
        if e > s:
            events[s][k] += 1
            events[e][k] -= 1
    live = Counter()
    out = []
    last = None
    for t in sorted(events):
        if live and last is not None:
            label = next(iter(live)) if len(live) == 1 else None
            if out and out[-1][1] == last and out[-1][2] == label:
                out[-1] = (out[-1][0], t, label)
            else:
                out.append((last, t, label))
        live += events[t]
        last = t
    return out


def extract_turns(turns, pcm_data, t, embed):
    rows = []
    for s, e, k in split_turns(turns):
        row = dict(start=s + t, end=e + t, label=k, overlap=k is None)
        if k is not None and e - s >= 1.5:
            mid = int((s + e) * 8000)
            segment = pcm_data[
                max(int(s * 16000), mid - 48000) : min(int(e * 16000), mid + 48000)
            ]
            vec = embed(segment)
            if vec is not None:
                row["vec"] = vec
        rows.append(row)
    return rows


def process(jobs):
    import torch
    from pyannote.audio import Pipeline, Model

    folder = M / "pyannote-community-1"
    if not (folder / "config.yaml").exists():
        raise FileNotFoundError(f"缺少 Community-1 模型 {folder}，请先下载完整模型")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    pipe = Pipeline.from_pretrained(str(folder))
    pipe.to(device)
    weights = folder / "embedding" / "pytorch_model.bin"
    sig = hashlib.sha256(weights.read_bytes()).hexdigest()
    model = Model.from_pretrained(str(weights)).eval().to(device)

    def embed(x):
        with torch.inference_mode():
            vec = model(torch.from_numpy(x).view(1, 1, -1).to(device))[0].cpu().numpy()
        if np.isfinite(vec).all() and np.linalg.norm(vec) > 0:
            return unit(vec).tolist()

    for num, j in enumerate(jobs, 1):
        dest = Path(j["dest"])
        if dest.exists():
            prev = read(dest)
            if prev["model"] == sig and (
                all((dest.parent / r["clip"]).is_file() for r in prev["rows"])
                if j.get("enroll")
                else prev.get("timeline_version") == 2
                or not any(r["overlap"] for r in prev["rows"])
            ):
                continue
        t = j["start"]
        print(f"[{num}/{len(jobs)}] 说话人分析", j["key"], t, flush=True)
        a = pcm(j["file"], t, j["length"])
        if not len(a):
            raise ValueError("音频为空")
        w = torch.from_numpy(a).view(1, -1)
        turns = []
        if len(a) >= 16000:
            opts = (
                {"max_speakers": 2}
                if j.get("enroll") and len(SOURCES.get(j["bvid"], [])) == 2
                else {}
            )
            ann = pipe(dict(waveform=w, sample_rate=16000), **opts).speaker_diarization
            turns = [
                (max(0, x.start), min(len(a) / 16000, x.end), str(k)) for x, k in ann
            ]
        if j.get("enroll"):
            save(
                dest,
                dict(model=sig, bvid=j["bvid"], rows=candidates(j, turns, a, embed)),
            )
            continue
        rows = extract_turns(turns, a, t, embed)
        save(
            dest,
            dict(
                model=sig,
                bvid=j["bvid"],
                host=j.get("sample"),
                timeline_version=2,
                rows=rows,
            ),
        )


def run_worker(jobs):
    if not jobs:
        return
    V.mkdir(parents=True, exist_ok=True)
    for j in jobs:
        Path(j["dest"]).parent.mkdir(parents=True, exist_ok=True)
    save(V / "queue.json", jobs)
    py = Path(sys.executable).parent.parent / cfg["diar_env"] / "python.exe"
    command = (
        [str(py)]
        if py.exists() and not os.environ.get("CONDA_EXE")
        else [
            os.environ.get("CONDA_EXE", "conda"),
            "run",
            "--no-capture-output",
            "-n",
            cfg["diar_env"],
            "python",
        ]
    )
    sp.run(command + [str(ROOT / "voice.py")], check=True)


def center(vs):
    mat = np.array(vs)
    scores = mat @ unit(mat.mean(0))
    return unit(mat[scores >= np.quantile(scores, 0.15)].mean(0)).tolist()


def attributed(data, bank):
    if set(bank["vectors"]) != set(NAMES):
        raise ValueError("请用菜单 7 重建独立六人库")
    if data["model"] != bank["model"]:
        raise ValueError("声纹模型版本改变，请重新采样")
    # Anonymous labels are only comparable inside a single worker window.
    rows = [dict(r) for r in data["rows"]]
    vectors = bank["vectors"]
    groups = {}
    for r in rows:
        r.update(
            speaker_id=None, score=0, method="overlap" if r["overlap"] else "short"
        )
        if r["overlap"]:
            continue
        if r.get("vec") is not None:
            r["speaker_id"], r["score"] = identify(r["vec"], vectors)
            r["method"] = "direct" if r["speaker_id"] else "uncertain"
        if r.get("label") is not None:
            groups.setdefault(r["label"], []).append(r)
    for group in groups.values():
        anchors = [r for r in group if r["speaker_id"]]
        # A conflict means the anonymous group may contain two speakers.
        if len(anchors) < 2 or len({r["speaker_id"] for r in anchors}) != 1:
            continue
        speaker = anchors[0]["speaker_id"]
        template = center([r["vec"] for r in anchors])
        winner, confidence = identify(template, vectors)
        if winner != speaker:
            continue
        for r in group:
            if r["speaker_id"]:
                continue
            v = r.get("vec")
            if v is None:
                if r["end"] - r["start"] >= 1.5:
                    continue
                r.update(speaker_id=speaker, score=confidence, method="cluster_short")
                continue
            # The segment must independently prefer the same person with a
            # clear lead AND match their voice in this recording.
            scores = sorted(
                [(float(unit(v) @ unit(ref)), who) for who, ref in vectors.items()],
                reverse=True,
            )
            best, who = scores[0]
            if (
                who == speaker
                and best >= cfg["threshold"] - 0.10
                and best - scores[1][0] >= cfg["margin"]
                and float(unit(v) @ unit(template)) >= cfg["threshold"]
            ):
                r.update(speaker_id=speaker, method="cluster_match")
    return rows


if __name__ == "__main__":
    process(read(V / "queue.json"))
