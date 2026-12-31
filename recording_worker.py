import datetime as dt
import sys, json, traceback
from xml.etree import ElementTree as ET
from recording_api import cfg, media, jobfile, write, resolve, xml_for, info
from archive_api import read_xml, store_video
from core import dump, db, sql, one, require, Problem


def chat(p):
    src = xml_for(p)
    if not src:
        return []
    require(src.stat().st_size <= 128 * 1024 * 1024, "弹幕文件超过 128 MB")
    data = src.read_bytes()
    if b"<d " not in data and b"<i>" in data and b"</i>" in data:
        return []
    return read_xml(data)


def produce(j, paths, report):
    clipping = j["op"] == "clip"
    name = ("clip_" + str(j["uid"]) if clipping else "merge") + "_" + j["id"] + ".mp4"
    dest = cfg.OUTPUT / name
    meta = info(j["files"][0], paths[0], worker=True)
    meta = {k: meta[k] for k in ("title", "date", "start_time")}
    offset = 0
    rows = []
    for p in paths:
        duration = media.inspect(p)[1]
        a = media.clip_time(j["start"], 0) if clipping else 0
        b = media.clip_time(j["end"], duration) if clipping else duration
        if a and meta["date"] and meta["start_time"]:
            d = dt.datetime.fromisoformat(
                meta["date"] + "T" + meta["start_time"]
            ) + dt.timedelta(seconds=a)
            meta.update(date=str(d.date()), start_time=d.strftime("%H:%M:%S"))
        for row in chat(p):
            if a <= row["start_sec"] < b:
                rows.append((round(offset + row["start_sec"] - a, 3), row))
        offset += duration
    try:
        if clipping:
            report("切片中", 20)
            media.clip(paths[0], dest, j["start"], j["end"], j["exact"])
        else:
            media.combine(paths, dest, report, j["exact"])
        if rows:
            root = ET.Element("i")
            for t, r in rows:
                ET.SubElement(
                    root, "d", p=f"{t},1,25,16777215,0,0,0,0", user=r["username"]
                ).text = r["content"]
            ET.ElementTree(root).write(
                dest.with_suffix(".xml"), encoding="utf-8", xml_declaration=True
            )
        write(dest.with_suffix(".meta"), meta)
        j["result"] = "out/" + name
    except Exception:
        for ext in (".mp4", ".xml", ".meta"):
            dest.with_suffix(ext).unlink(missing_ok=True)
        raise


def register(j):
    from app import app

    b = j["bvid"]
    with app.app_context():
        if one("SELECT bvid FROM videos WHERE bvid=%s", (b,), False):
            raise Problem("本站已有该 BV，未覆盖，请核对")
        store_video(dict(j["pub"]["video"], bvid=b, parts=j["parts"]))
        if j["xml"]:
            rows = json.loads(jobfile(j["id"]).with_suffix(".chat").read_text("utf8"))
            if rows:
                sql("UPDATE videos SET danmaku=%s WHERE bvid=%s", (dump(rows), b))
        db().commit()


def publish(j, paths, report):
    from recording_submit import submit

    if not j.get("bvid"):
        report("核对分 P 与弹幕", 0)
        j["parts"] = []
        chats = {}
        for i, p in enumerate(paths, 1):
            duration = media.inspect(p)[1]
            require(duration > 0, "视频时长异常")
            j["parts"].append(
                dict(
                    page=i, part_title=j["pub"]["labels"][i - 1], duration_sec=duration
                )
            )
            if j["xml"]:
                rows = chat(p)
                if rows:
                    chats[str(i)] = rows
        if j["xml"]:
            write(jobfile(j["id"]).with_suffix(".chat"), chats)
        j["bvid"] = submit(paths, j["pub"], report)
    report("正在写入本站", 98)
    register(j)
    try:
        jobfile(j["id"]).with_suffix(".chat").unlink(missing_ok=True)
    except OSError:
        pass


def work(key):
    path = jobfile(key)
    j = json.loads(path.read_text("utf8"))

    def report(msg, pct):
        if j["op"] == "upload" and msg != j.get("msg"):
            j["events"] = (j.get("events", []) + [msg])[-100:]
        j.update(msg=msg, percent=pct)
        write(path, j)

    try:
        paths = [] if j.get("bvid") else [resolve(r) for r in j["files"]]
        (publish if j["op"] == "upload" else produce)(j, paths, report)
        j.update(state="done", msg="已完成", percent=100)
    except Exception as e:
        if j["op"] == "upload":
            msg = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            traceback.print_exc()
            report(msg, j.get("percent", 0))
        else:
            msg = str(e)[:220] if isinstance(e, (Problem, ValueError)) else type(e).__name__
        if j.get("bvid"):
            j.update(state="pending", msg="已投稿，本站入库失败 · " + msg)
        else:
            j.update(
                state="error",
                msg=msg + (" · 请核查创作中心后再操作" if j["op"] == "upload" else ""),
            )
    write(path, j)


if __name__ == "__main__":
    work(sys.argv[1])
