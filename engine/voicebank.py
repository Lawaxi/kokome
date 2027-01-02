"""只读加载双模型库。保留每条样本的来源 BV，供跨来源近邻计算。"""

import json, hashlib, shutil
import archive as a
from setup_dual import digest
from enrollment import NAMES


def sources(root, seven, verify):
    chosen = []
    for group in ["six", "camera"] if seven else ["six"]:
        home = root / group
        index = a.read(home / "index.json")
        labels = a.read(home / "labels.json")
        if not index or not labels:
            raise ValueError(f"缺少 {home} 的 index.json 或 labels.json")
        seen = set()
        for block in index["groups"]:
            for row in block["rows"]:
                clip = row["clip"]
                who = labels.get(clip)
                if group == "camera":
                    if who != "camera":
                        continue
                    if labels.get(row.get("parent_clip")) == "camera":
                        raise ValueError("摄像头样本包含父子重复片段")
                elif who not in NAMES or who == "camera":
                    continue
                path = home / "clips" / clip
                if path.resolve().parent != (home / "clips").resolve():
                    raise ValueError("声纹样本名无效")
                h = digest(path) if verify or (group == "camera" and path.is_file()) else None
                if group == "camera" and h:
                    if h in seen:
                        continue
                    seen.add(h)
                chosen.append((who, row["bvid"], h))
    return chosen


def load(seven=False, root=None, verify=False):
    import numpy as np

    root = root or a.BASE / "bank"
    folder = root / ("seven" if seven else "six")
    bank = folder / "jxmn_dual.npz"
    with np.load(bank, allow_pickle=False) as z:
        names = list(z["members"])
        expected = [i for i in NAMES if i != "camera"] + (["camera"] if seven else [])
        if names != expected:
            raise ValueError("声纹库成员顺序不符")
        c, w, y, W, b = (z[k] for k in ("X_camp", "X_wesp", "y", "W", "b"))
        sig = str(z["signature"])
    n = len(y)
    k = len(names)
    if (
        y.shape != (n,)
        or y.dtype.kind not in "iu"
        or n == 0
        or y.min() < 0
        or y.max() >= k
        or W.shape != (448, k)
        or b.shape != (k,)
        or c.shape != (n, 192)
        or w.shape != (n, 256)
        or min(np.bincount(y.astype(int), minlength=k)) < 3
        or not all(np.isfinite(x).all() for x in (c, w, W, b))
    ):
        raise ValueError("声纹库样本或特征维度不符")
    info = a.read(folder / "sources.json") if not verify else None
    if info:
        if info["signature"] != sig or info["sha256"] != digest(bank):
            raise ValueError("声纹库已变化，请重新迁入")
        rows = info["rows"]
    else:
        items = sources(root, seven, verify)
        if verify and hashlib.sha256(json.dumps(items).encode()).hexdigest() != sig:
            raise ValueError("标注与已训练声纹库不匹配，请核对旧库")
        rows = [[name, bv] for name, bv, _ in items]
    if [r[0] for r in rows] != [names[i] for i in y]:
        raise ValueError("声纹来源与标签顺序不符，请用完整旧库迁入")
    return bank, c, w, y, W, b, np.asarray([r[1] for r in rows])


def migrate(old):
    root = old / "data" / "private"
    for group in ["six", "seven"]:
        if group == "seven" and not (root / group / "jxmn_dual.npz").is_file():
            continue
        bank, _, _, y, _, _, ids = load(group == "seven", root, True)
        names = [i for i in NAMES if i != "camera"] + (["camera"] if group == "seven" else [])
        import numpy as np

        with np.load(bank, allow_pickle=False) as z:
            sig = str(z["signature"])
        target = a.BASE / "bank" / group
        target.mkdir(parents=True, exist_ok=True)
        tmp = target / "incoming.tmp"
        shutil.copyfile(bank, tmp)
        tmp.replace(target / bank.name)
        a.save(
            target / "sources.json",
            dict(signature=sig, sha256=digest(bank), rows=[[names[i], str(v)] for i, v in zip(y, ids)]),
        )
        print(group, "已迁入", len(y), "条声纹")
