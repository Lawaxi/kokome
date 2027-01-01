"""Common single / batch selector for local production jobs. No network uploads."""

import re
import sys
from pathlib import Path
import archive as a

LABELS = {
    "10": "正式识别",
    "f": "识别并复核",
    "j": "视频清单",
    "u": "上传用字幕包",
    "e": "本地五人导出",
    "r": "站点任务识别",
}
INBOX = a.D / "exchange" / "inbox" / "videos.json"


def select(text, rows):
    if not text:
        return list(rows)
    selected = {}
    for key in re.split(r"[\s,，、]+", text.strip()):
        if key in a.C:
            found = [r for r in rows if key in r.get("collections", [])]
        elif key.isdecimal() and 1 <= int(key) <= len(rows):
            found = [rows[int(key) - 1]]
        else:
            ids = re.findall(a.BV, key)
            found = [r for r in rows if r["bvid"] in ids]
        if not found:
            raise ValueError("没有匹配场次 " + key)
        for r in found:
            selected[r["bvid"]] = r
    return list(selected.values())


def local_rows(op):
    if op == "u":
        return [
            dict(bvid=p.stem, collections=a.read(a.D / "source" / p.name, {}).get("collections", []))
            for p in sorted((a.D / "lines_229").glob("BV*.json"))
            if re.fullmatch(a.BV, p.stem)
        ]
    if op == "j":
        return [
            dict(bvid=p.stem, collections=a.read(p).get("collections", []))
            for p in sorted((a.D / "source").glob("BV*.json"))
            if re.fullmatch(a.BV, p.stem)
        ]
    return a.catalog()


def main(op):
    import exchange231 as x

    first_scope = None
    if op == "r":
        INBOX.parent.mkdir(parents=True, exist_ok=True)
        source = (
            input("拖入站点 JSON，或填 BV / L / 回车全部处理 data/exchange/inbox/videos.json，Q 返回 > ")
            .strip()
            .strip('"')
        )
        if source.lower() == "q":
            return
        if source.lower().endswith(".json"):
            path = Path(source)
        else:
            path = INBOX
            first_scope = source
        if not path.is_file():
            raise ValueError("找不到站点任务 " + str(path))
        doc = a.read(path)
        if isinstance(doc, dict) and doc.get("schema", x.VIDEOS) != x.VIDEOS:
            raise ValueError("请提供站点导出的视频资料 JSON")
        rows = doc.get("videos", [doc]) if isinstance(doc, dict) else doc
        if not isinstance(rows, list) or not rows:
            raise ValueError("请选择站点视频资料 JSON")
    else:
        rows = local_rows(op)
    if not rows:
        raise ValueError("暂无正式结果，请先运行 10" if op == "u" else "暂无素材")
    print(LABELS[op], len(rows), "场")
    options = {
        "u": "，+ 包含历史，也可拖入旧字幕 JSON",
        "e": "，I 内部完整",
        "10": "，W 仅待重跑，! 强制重算",
        "f": "，! 强制重算",
        "r": "，! 强制重算",
    }.get(op, "")
    while True:
        if first_scope is not None:
            val, first_scope = first_scope, None
        else:
            val = input("单场填 BV，批量用空格分隔，回车全部（识别自动续跑），L 列表，Q 返回" + options + " > ").strip()
        if val.lower() == "q":
            return
        if val.lower() == "l":
            for i, r in enumerate(rows, 1):
                print(i, r["bvid"], r.get("title") or r.get("bilibili", {}).get("title", ""))
            if op != "r":
                print("也可填合集 ID", "  ".join(f"{k} {v[0]}" for k, v in a.C.items()))
            continue
        if op == "u" and val.strip('"').lower().endswith(".json"):
            return x.upgrade(Path(val.strip('"')))
        flag = {"u": "+", "e": "i", "10": "!", "f": "!", "r": "!"}.get(op)
        special = bool(flag and val.lower().startswith(flag))
        if special:
            val = val[1:].strip()
        if op == "10" and val.lower() == "w":
            import review234
            pending = review234.pending_ids(a.read(x.admin.META, {}))
            chosen = [r for r in rows if r["bvid"] in pending]
            if not chosen:
                print("没有资料变动后待重跑的场次")
                return
            print("待重跑", len(chosen), "场", *(r["bvid"] for r in chosen))
            break
        try:
            chosen = select(val, rows)
        except ValueError as exc:
            print(exc)
            continue
        break
    bvs = [r["bvid"] for r in chosen]
    if op == "j":
        return x.export_videos(bvs if val else ())
    if op == "u":
        return x.pack(bvs, history=special)
    if op == "r":
        return x.run_jobs(path, refresh=special, selection=chosen)
    import pipeline229 as prod

    if op == "e":
        return prod.publish(chosen, internal=special)
    ok = prod.batch([(e, p) for e in chosen for p in e["parts"]], refresh=special)
    status = a.read(a.D / "batch229_status.json")
    if op == "f" and status["complete"]:
        import full_scene as viewer

        viewer.HOME = a.D / "lines_229"
        viewer.BVS = tuple(status["complete"])
        viewer.serve()
    if not ok:
        raise SystemExit("未全部完成，详见 data/batch229_status.json")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        print("已停止")
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        print("未完成", exc)
        sys.exit(1)
