import datetime as dt
import fcntl, json, os, re, subprocess, sys, time, uuid
from contextlib import contextmanager
from zoneinfo import ZoneInfo
from flask import Blueprint, request, send_file
from core import owner, editor, user, require, text, dump, bv, one, sql, Problem
import recording_config as cfg
import recording_media as media

recording = Blueprint("recording", __name__, url_prefix="/api/recording")
CAST = {
    "qianqian": "千",
    "moli": "茉",
    "ahua": "花",
    "dengdeng": "等",
    "xueji": "姬",
    "chenzai": "",
    "camera": "",
}
TIMESTAMP = r"(\d{4}-\d\d-\d\d \d\d_\d\d_\d\d)"


def recording_time(name):
    match = re.search(TIMESTAMP + r"(?:[._ -]\d+)?(?:-merged)?\.[^.]+$", name, re.I)
    if match:
        try:
            return dt.datetime.strptime(match[1], "%Y-%m-%d %H_%M_%S")
        except ValueError:
            pass
    return dt.datetime.max


def file_order(item):
    return recording_time(item["name"]), item["ref"]


def metadata(p):
    match = re.fullmatch(r"[^-]+-(.+)-" + TIMESTAMP + r"(?:[._ -]\d+)?(?:-merged)?", p.stem, re.I)
    if not match:
        return dict(title=p.stem, date="", start_time="")
    try:
        d = dt.datetime.strptime(match[2], "%Y-%m-%d %H_%M_%S").replace(
            tzinfo=ZoneInfo(cfg.ZONE)
        )
        d = d.astimezone(ZoneInfo("Asia/Shanghai"))
        return dict(title=match[1].strip(), date=str(d.date()), start_time=str(d.time()))
    except ValueError:
        return dict(title=match[1], date="", start_time="")


def prepare():
    for p in [cfg.WORK, cfg.OUTPUT, cfg.JOBS]:
        p.mkdir(mode=0o700, exist_ok=True)


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(dump(data), "utf8")
    tmp.replace(path)


def resolve(ref, *, allow_xml=False):
    kind, sep, name = ref.partition("/")
    require(
        sep
        and kind in ("raw", "out")
        and name
        and not name.startswith("/")
        and not any(x in name for x in ("\\", "\0")),
        "路径无效",
    )
    base = (cfg.SOURCE if kind == "raw" else cfg.OUTPUT).resolve()
    p = base / name
    require(
        p.resolve() == p
        and p.is_relative_to(base)
        and p.is_file()
        and (p.suffix.lower() in media.EXT or (allow_xml and p.suffix.lower() == ".xml"))
        and not any(x.startswith(".") for x in p.relative_to(base).parts),
        "文件不存在",
        404,
    )
    return p


def xml_for(p):
    x = p.with_suffix(".xml")
    if x.is_file() and not x.is_symlink():
        return x
    for ext in (".XML", ".Xml", ".XmL", ".xMl", ".xmL", ".xML", ".XMl"):
        x = p.with_suffix(ext)
        if x.is_file() and not x.is_symlink():
            return x
    return None


def deletable(ref):
    return user()["role"] == "owner" or bool(
        re.fullmatch(r"out/clip_" + str(user()["id"]) + r"_[a-f0-9]{32}\.(?:mp4|xml)", ref)
    )


def info(ref, p, worker=False):
    stat = p.stat()
    data = metadata(p)
    if ref.startswith("out/") and p.with_suffix(".meta").is_file():
        data = json.loads(p.with_suffix(".meta").read_text("utf8"))
    return dict(
        ref=ref,
        name=p.name,
        size=stat.st_size,
        xml=bool(xml_for(p)) if worker else False,
        delete=False if worker else deletable(ref),
        **data,
    )


@recording.get("/files")
@editor
def files():
    prepare()
    rows, comments = [], []
    for k, base in [("raw", cfg.SOURCE), ("out", cfg.OUTPUT)]:
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            is_xml = p.suffix.lower() == ".xml"
            if (not is_xml and p.suffix.lower() not in media.EXT) or p.name.endswith(".part.mp4"):
                continue
            ref = k + "/" + p.relative_to(base).as_posix()
            try:
                if is_xml:
                    path = resolve(ref, allow_xml=True)
                    comments.append(dict(ref=ref, name=p.name, size=path.stat().st_size,
                                         delete=deletable(ref), **metadata(path)))
                else:
                    rows.append(info(ref, resolve(ref)))
            except (OSError, Problem):
                continue
    pairs = {}
    for item in comments:
        root, ext = item["ref"].rsplit(".", 1)
        if ext == "xml" or root not in pairs:
            pairs[root] = item["ref"]
    for item in rows:
        item["xmlRef"] = pairs.get(item["ref"].rsplit(".", 1)[0])
        item["xml"] = bool(item["xmlRef"])
    return dict(
        comments=sorted(comments, key=file_order),
        items=sorted(rows, key=file_order),
        mounted=cfg.SOURCE.is_dir(),
        logged=user()["role"] == "owner" and cfg.COOKIES.is_file(),
        source=cfg.BILI_SOURCE,
        ad=cfg.AD,
    )


@recording.get("/file")
@editor
def view():
    p = resolve(request.args["ref"], allow_xml=True)
    download = request.args.get("download") == "1"
    require(download or p.suffix.lower() == ".mp4", "仅支持 MP4 在线预览", 415)
    mime = {".mp4": "video/mp4"}
    res = send_file(p, conditional=True, as_attachment=download, mimetype=mime.get(p.suffix.lower()))
    res.headers["Accept-Ranges"] = "bytes"
    res.headers["Cache-Control"] = "private, no-store"
    return res


@contextmanager
def lock():
    prepare()
    with (cfg.WORK / "busy.lock").open("a") as fp:
        try:
            fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("已有处理任务，请稍后再试", 409)
        yield fp


@recording.post("/remove")
@editor
def remove():
    data = request.get_json()
    refs = data.get("refs", [data.get("ref")])
    require(isinstance(refs, list) and refs and all(isinstance(r, str) for r in refs))
    with lock():
        paths = {}
        for ref in refs:
            p = resolve(ref, allow_xml=True)
            require(deletable(ref), "无权删除", 403)
            require(
                ref.startswith("out/") or time.time() - p.stat().st_mtime > 30,
                f"{p.name} 刚写入，请确认已停录",
            )
            paths[p] = ref
        require(len({p.suffix.lower() == ".xml" for p in paths}) == 1, "请分别删除录播和弹幕")
        for p, ref in paths.items():
            p.unlink()
            if ref.startswith("out/") and p.suffix.lower() != ".xml":
                p.with_suffix(".meta").unlink(missing_ok=True)
    return dict(ok=True)


def publication(data, n):
    labels = data["labels"]
    require(isinstance(labels, list) and len(labels) == n)
    labels = [text(t, 80) for t in labels]
    date = dt.date.fromisoformat(data["date"])
    clock = data.get("start_time") or None
    if clock:
        dt.time.fromisoformat(clock)
    title = text(data["title"], 250)
    theme = text(data.get("theme", ""), 200, True)
    mc = text(data.get("mc", ""), 1000, True)
    require(
        isinstance(data["members"], list) and all(k in CAST for k in data["members"])
    )
    members = [k for k in CAST if k in data["members"]]
    who = "".join(CAST[k] for k in members)
    headline = (
        f"见习魔女kokome {date:%y%m%d}《{title}》"
        + (f"【{theme}】" if theme else "")
        + (f"（{who}）" if who else "")
    )
    headline = text(data.get("headline") or headline, 80)
    desc = text(data.get("description", cfg.AD), 1800, True).rstrip() + ("\nMC：" + mc if mc else "")
    require(len(desc) <= 2000, "简介超过 2000 字")
    tags = data["tags"]
    require(
        isinstance(tags, list)
        and 0 < len(tags) <= 12
        and type(data["tid"]) == int
        and data["tid"] > 0
    )
    require(data.get("other") is None or type(data["other"]) is bool)
    video = dict(
        title=title,
        date=str(date),
        start_time=clock,
        participants=members,
        mc_topic=mc,
        special_topics=[theme] if theme else [],
        categories=data["categories"],
        has_other=data.get("other"),
    )
    return dict(
        headline=headline,
        desc=desc,
        tags=[text(t, 40) for t in tags],
        labels=labels,
        tid=data["tid"],
        source=text(data["source"], 500),
        video=video,
    )


def jobfile(key):
    require(re.fullmatch("[0-9a-f]{32}", key))
    return cfg.JOBS / (key + ".json")


def read_job(key):
    path = jobfile(key)
    require(path.exists(), "任务不存在", 404)
    job = json.loads(path.read_text("utf8"))
    require(user()["role"] == "owner" or (job["op"] == "clip" and job["uid"] == user()["id"]), "无权访问", 403)
    return job


def public(j):
    return {
        k: j[k]
        for k in ("id", "op", "state", "msg", "percent", "bvid", "result", "name", "events")
        if k in j
    }


@recording.get("/jobs")
@editor
def jobs():
    prepare()
    items = []
    counts = {True: 0, False: 0}
    for p in sorted(
        cfg.JOBS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        try:
            job = read_job(p.stem)
            upload = job["op"] == "upload"
            if counts[upload] < 30 or job["state"] in ("running", "pending"):
                items.append(public(job))
                counts[upload] += 1
            if min(counts.values()) >= 30 or (user()["role"] != "owner" and counts[False] >= 30):
                break
        except Problem:
            continue
    if any(j["state"] == "running" for j in items):
        try:
            with lock():
                for item in items:
                    if item["state"] != "running":
                        continue
                    j = read_job(item["id"])
                    if j["state"] == "running":
                        j.update(
                            state="pending" if j.get("bvid") else "error",
                            msg="任务中断，已投稿时请先核对创作中心",
                        )
                        write(jobfile(j["id"]), j)
                    item.update(public(j))
        except Problem as e:
            if e.code != 409:
                raise
    return dict(items=items)


@recording.post("/run")
@editor
def run():
    data = request.json
    op = data["op"]
    require(op in ("clip", "merge", "upload", "retry"))
    require(op == "clip" or user()["role"] == "owner", "仅站长可操作", 403)
    with lock() as fp:
        if op == "retry":
            job = read_job(data["id"])
            require(job.get("bvid") and job["state"] == "pending")
        else:
            require(op != "merge" or user()["role"] == "owner", "仅站长可合并", 403)
            refs = data["files"]
            require(
                isinstance(refs, list)
                and 0 < len(refs) <= 100
                and all(isinstance(x, str) for x in refs)
                and len(set(refs)) == len(refs)
            )
            paths = [resolve(r) for r in refs]
            require(
                all(
                    p.stat().st_size
                    and (ref.startswith("out/") or time.time() - p.stat().st_mtime > 15)
                    for p, ref in zip(paths, refs)
                ),
                "请等待文件写入完成",
            )
            require(op != "clip" or len(paths) == 1)
            require(op != "merge" or len(paths) > 1)
            job = dict(
                id=uuid.uuid4().hex,
                op=op,
                uid=user()["id"],
                files=refs,
                name=paths[0].name,
                exact=user()["role"] == "owner" and data.get("exact") is True,
                start=data.get("start", ""),
                end=data.get("end", ""),
            )
            if op == "merge":
                job.update(merge_xml=data.get("merge_xml") is True,
                           delete_sources=data.get("delete_sources") is True)
                if job["merge_xml"]:
                    require(all(xml_for(p) for p in paths), "每段录播都必须有同目录同名 XML")
                    require(all(recording_time(p.name) != dt.datetime.max for p in paths),
                            "无法从文件名确定录制时间")
            if op == "upload":
                require(cfg.COOKIES.is_file(), "请先配置 B 站 cookies.json")
                job["pub"] = publication(data, len(paths))
                from core import many

                cats = job["pub"]["video"]["categories"]
                require(
                    isinstance(cats, list)
                    and set(cats)
                    <= {r["code"] for r in many("SELECT code FROM categories")},
                    "分类不存在",
                )
                job["xml"] = data.get("xml", True)
                job["name"] = job["pub"]["headline"]
        job.update(state="running", msg="准备中", percent=0)
        write(jobfile(job["id"]), job)
        with (cfg.JOBS / (job["id"] + ".log")).open("ab") as log:
            subprocess.Popen(
                [sys.executable, str(cfg.ROOT / "recording_worker.py"), job["id"]],
                cwd=cfg.ROOT,
                pass_fds=(fp.fileno(),),
                start_new_session=True,
                stdout=log,
                stderr=log,
            )
    return public(job)


def remap(old, fresh):
    require(len(fresh) >= len(old), "远端分 P 减少，已保留原资料", 409)
    result = []
    for idx, p in enumerate(fresh):
        require(p["page"] == idx + 1, "远端分 P 编号异常")
        if idx < len(old):
            known = old[idx]
            if known.get("cid"):
                require(
                    str(known["cid"]) == str(p["cid"]),
                    "分 P 顺序或内容变动，已停止更新以保护弹幕和字幕",
                    409,
                )
            elif len(fresh) > 1:
                require(
                    known.get("source_part_title", known.get("part_title", ""))
                    == p["part_title"]
                    or (
                        known.get("duration_sec")
                        and abs(known["duration_sec"] - p["duration_sec"]) < 2
                        and sum(
                            abs((x.get("duration_sec") or -100) - p["duration_sec"]) < 2
                            for x in old
                        )
                        == 1
                    ),
                    "无法确认历史分 P 顺序",
                    409,
                )
            if "source_part_title" in known:
                p = dict(
                    p, source_part_title=p["part_title"], part_title=known["part_title"]
                )
        result.append(p)
    return result


@recording.post("/refresh/<b>")
@owner
def refresh(b):
    from media import lookup

    fresh = lookup(bv(b), fresh=True)
    from pathlib import Path
    row = one("SELECT parts,revision FROM videos WHERE bvid=%s", (b,))
    require(row["revision"] == request.json["revision"], "资料已更新，请刷新", 409)
    raw = fresh["parts"]
    fresh["parts"] = remap(json.loads(row["parts"]), raw)
    candidates = []
    for part in raw:
        name = re.sub(r"\.(mp4|xml|flv|ts|mkv|mov|m4v|webm)$", "", part["part_title"].strip(), flags=re.I)
        if "/" in name or "\\" in name:
            continue
        data = metadata(Path(name + ".mp4"))
        if data["date"] and data["title"]:
            candidates.append(data)
    from flask import current_app
    from itsdangerous import URLSafeSerializer
    token = URLSafeSerializer(current_app.secret_key, salt="video-sync").dumps([b, row["revision"], raw])
    return dict(fresh, sync_token=token,
                recording=min(candidates, key=lambda d: (d["date"], d["start_time"]), default=None))


def passport(action, **params):
    import requests

    stage = "获取二维码" if action == "generate" else "查询扫码状态"
    try:
        response = requests.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/" + action,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"},
            timeout=10, **({"params": params} if params else {}),
        )
    except requests.RequestException as exc:
        raise Problem(f"{stage}失败 · {type(exc).__name__}", 502) from exc
    require(response.status_code == 200, f"{stage}失败 · B 站 HTTP {response.status_code}", 502)
    try:
        body = response.json()
    except ValueError as exc:
        raise Problem(f"{stage}失败 · B 站未返回 JSON（HTTP 200）", 502) from exc
    require(isinstance(body, dict), f"{stage}失败 · B 站响应格式异常", 502)
    if body.get("code") != 0:
        raise Problem(f"{stage}失败 · B 站 {body.get('code')} {str(body.get('message',''))[:100]}", 502)
    require(isinstance(body.get("data"), dict), f"{stage}失败 · B 站缺少 data", 502)
    return body["data"], response


@recording.post("/qr")
@owner
def qr():
    import base64, io
    from flask import session

    d, _ = passport("generate")
    require(all(isinstance(d.get(k), str) and d[k] for k in ("url", "qrcode_key")),
            "B 站未返回二维码地址或密钥", 502)
    try:
        import qrcode
        from qrcode.image.pil import PilImage
        buf = io.BytesIO()
        qrcode.make(d["url"], image_factory=PilImage).save(buf, format="PNG")
    except (ImportError, AttributeError, ValueError, TypeError, OSError) as exc:
        raise Problem(f"生成二维码图片失败 · {type(exc).__name__}，请检查 qrcode[pil]", 500) from exc
    session["bili_qr"] = d["qrcode_key"]
    return dict(image="data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
                key=d["qrcode_key"])


@recording.post("/qr/poll")
@owner
def poll():
    from flask import session

    key = session.get("bili_qr")
    require(key and key == request.json.get("key"), "二维码已失效")
    data, r = passport("poll", qrcode_key=key)
    code = data.get("code")
    if code in (86090, 86101):
        return dict(done=False, scanned=code == 86090)
    require(code != 86038, "二维码已过期，请刷新二维码")
    require(code == 0, f"查询扫码状态失败 · B 站 {code}", 502)
    info = data.get("cookie_info", {})
    if not info.get("cookies"):
        flat = r.cookies.get_dict()
        info = {"cookies": [{"name": k, "value": v} for k, v in flat.items()]}
    save_cookies(info["cookies"], data.get("access_token", ""), info=info)
    session.pop("bili_qr", None)
    return dict(done=True)


def save_cookies(cookies, token="", info=None):
    import tempfile

    prepare()
    cfg.COOKIES.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cfg.COOKIES.parent, delete=False) as f:
        f.write(
            dump(
                dict(
                    cookie_info=info if info is not None else dict(cookies=cookies),
                    access_token=token,
                )
            ).encode()
        )
    os.replace(f.name, cfg.COOKIES)


@recording.route("/account", methods=["GET", "POST"])
@owner
def account():
    import requests
    from flask import session

    change = request.method == "POST"
    if change and request.json.get("logout"):
        with lock():
            cfg.COOKIES.unlink(missing_ok=True)
            session.pop("bili_qr", None)
        return dict(logged=False)
    if change:
        required = ["SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5"]
        for k in required:
            require(request.json.get(k), f"缺少字段：{k}")
        save_cookies([dict(name=k, value=request.json[k]) for k in required],
                     request.json.get("access_token", ""))
        session.pop("bili_qr", None)
    if not cfg.COOKIES.is_file():
        return dict(logged=False)
    try:
        with open(cfg.COOKIES) as f:
            cookies_data = json.load(f)
        with requests.Session() as sess:
            sess.headers.update({
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/63.0.3239.108",
                "Referer": "https://www.bilibili.com/",
            })
            if "cookie_info" in cookies_data:
                cd = {c["name"]: c["value"] for c in cookies_data["cookie_info"]["cookies"]}
            else:
                cd = cookies_data.get("cookies", {})
            requests.utils.add_dict_to_cookiejar(sess.cookies, cd)
            result = sess.get("https://api.bilibili.com/x/web-interface/nav", timeout=10).json()
        if result["code"] == 0:
            return dict(logged=True, name=result["data"]["uname"], uid=result["data"].get("mid"))
        if change:
            raise Problem("Cookie 无效：" + result.get("message", ""))
        return dict(logged=False)
    except Problem:
        raise
    except Exception as exc:
        if change:
            raise Problem(str(exc)) from exc
        return dict(logged=False)
