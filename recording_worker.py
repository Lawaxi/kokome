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


def merge_chat(files, durations, target):
    from defusedxml import ElementTree as safe
    from defusedxml.common import DefusedXmlException
    from core import number
    from recording_api import recording_time
    from zoneinfo import ZoneInfo

    rows, seen, timeline = [], set(), []
    offset = 0
    for src, duration in zip(files, durations):
        require(src.stat().st_size <= 128 * 1024 * 1024, "弹幕文件超过 128 MB")
        try:
            raw = src.read_text("utf-8-sig").strip()
            if raw.endswith("</d>") and "<i>" in raw:
                raw += "</i>"
            root = safe.fromstring(raw, forbid_dtd=True)
            require(root.tag == "i", f"弹幕 XML 格式错误 · {src.name}")
            current = set()
            start = recording_time(src.name).replace(tzinfo=ZoneInfo(cfg.ZONE)).timestamp()
            for el in root.findall("d"):
                fields = el.attrib["p"].split(",")
                sec = number(float(fields[0]))
                t = offset + min(sec, max(0, duration - .001))
                # The recorder replays recent chat at zero when a segment starts.
                if len(fields) >= 5 and float(fields[4] or 0) > 0:
                    key = (fields[4], tuple(fields[6:8]), el.get("user"), el.text)
                    if key in seen or (sec == 0 and key in current):
                        continue
                    current.add(key)
                    if sec == 0:
                        stamp = float(fields[4])
                        if stamp > 1e11:
                            stamp /= 1000
                        if stamp < start:
                            for origin, base, length in reversed(timeline):
                                if origin <= stamp < origin + length:
                                    t = base + stamp - origin
                                    break
                t = round(t, 3)
                fields[0] = str(t)
                el.set("p", ",".join(fields))
                rows.append((t, el))
            seen.update(current)
            timeline.append((start, offset, duration))
        except (ET.ParseError, DefusedXmlException, KeyError, ValueError) as exc:
            raise ValueError(f"弹幕 XML 无效 · {src.name}") from exc
        offset += duration
    out = ET.Element("i")
    out.extend(el for _, el in sorted(rows, key=lambda r: r[0]))
    ET.ElementTree(out).write(target, encoding="utf-8", xml_declaration=True, short_empty_elements=False)
    require(target.stat().st_size <= 128 * 1024 * 1024, "合并弹幕超过 128 MB")
    if rows:
        read_xml(target.read_bytes())


def merge(j, paths, report):
    import os, re
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from recording_api import recording_time

    xmls = []
    first = paths[0]
    name = "merge_" + j["id"] + ".mp4"
    if j.get("merge_xml"):
        xmls = [xml_for(p) for p in paths]
        require(all(xmls) and len(set(xmls)) == len(paths), "每段录播都必须有独立的同名 XML")
        require(all(recording_time(p.name) != dt.datetime.max for p in paths), "录播文件名缺少有效时间")
        first = min(paths, key=lambda p: recording_time(p.name))
        name = re.sub("-merged$", "", first.stem, flags=re.I) + "-merged.mp4"
    dest = cfg.OUTPUT / name
    require(not any(os.path.lexists(dest.with_suffix(ext)) for ext in (".mp4", ".meta", ".xml"))
            and not xml_for(dest), "合并目标已存在，请先移走同名文件")
    sources = paths + xmls
    def signature(p):
        st = p.lstat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns
    before = [signature(p) for p in sources]
    item = info(j["files"][paths.index(first)], first, worker=True)
    meta = {k: item[k] for k in ("title", "date", "start_time")}
    with TemporaryDirectory(dir=cfg.OUTPUT, prefix=".stage-") as tmp:
        video = Path(tmp) / name
        durations = media.combine(paths, video, report, j["exact"])
        outputs = [video.with_suffix(".meta")]
        write(outputs[0], meta)
        if xmls:
            report("合并对应字幕", 95)
            outputs.append(video.with_suffix(".xml"))
            merge_chat(xmls, durations, outputs[-1])
        require(before == [signature(p) for p in sources], "源文件发生变化，已取消合并")
        created = []
        try:
            for src in outputs + [video]:
                final = cfg.OUTPUT / src.name
                os.link(src, final)
                created.append(final)
        except Exception:
            for path in created:
                path.unlink(missing_ok=True)
            raise
    j["result"] = "out/" + name
    if j.get("delete_sources"):
        failures = []
        for p, original in zip(sources, before):
            try:
                if signature(p) != original:
                    failures.append(p.name)
                    continue
                p.unlink()
                if p in paths and cfg.OUTPUT in p.parents:
                    p.with_suffix(".meta").unlink(missing_ok=True)
            except OSError:
                failures.append(p.name)
        if failures:
            j["warning"] = "合并成功，以下文件未完全清理：" + "、".join(failures)


def produce(j, paths, report):
    if j["op"] == "merge":
        return merge(j, paths, report)
    name = "clip_" + str(j["uid"]) + "_" + j["id"] + ".mp4"
    dest = cfg.OUTPUT / name
    meta = info(j["files"][0], paths[0], worker=True)
    meta = {k: meta[k] for k in ("title", "date", "start_time")}
    offset = 0
    rows = []
    for p in paths:
        duration = media.inspect(p)[1]
        a = media.clip_time(j["start"], 0)
        b = media.clip_time(j["end"], duration)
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
        report("切片中", 20)
        media.clip(paths[0], dest, j["start"], j["end"], j["exact"])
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
        j.update(state="done", msg=j.get("warning", "已完成"), percent=100)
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
