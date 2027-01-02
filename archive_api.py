import random
from flask import Blueprint, Response
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError
from core import *

archive = Blueprint("archive", __name__, url_prefix="/api")
BASE = "SELECT bvid,title,CAST(live_date AS CHAR) AS date,CAST(start_time AS CHAR) AS start_time,participants,has_other,mc_topic,special_topics,notes,parts,revision, EXISTS (SELECT 1 FROM subtitle_sets t JOIN subtitles s ON s.track=t.id WHERE t.bvid=videos.bvid AND t.status='complete') AS has_subtitles FROM videos"


def video_list(b=None):
    rows = many(
        BASE + (" WHERE bvid=%s" if b else "") + " ORDER BY live_date DESC,start_time DESC,bvid",
        (b,) if b else (),
    )
    cats = {}
    for c in many(
        "SELECT * FROM video_categories" + (" WHERE bvid=%s" if b else "") + " ORDER BY position",
        (b,) if b else (),
    ):
        cats.setdefault(c["bvid"], []).append(c["code"])
    for r in rows:
        r.update(
            has_subtitles=bool(r["has_subtitles"]),
            categories=cats.get(r["bvid"], []),
            has_other=None if r["has_other"] is None else bool(r["has_other"]),
        )
        for k in ["parts", "participants", "special_topics"]:
            r[k] = json.loads(r[k])
    if b:
        require(rows, "该 BV 尚未收录", 404)
    return rows


def store_video(v, edit=False):
    b = bv(v["bvid"])
    prev = one("SELECT parts,revision FROM videos WHERE bvid=%s FOR UPDATE", (b,), False)
    if edit:
        require(prev and prev["revision"] == v["revision"], "资料已变化，请刷新后再保存", 409)
    elif prev:
        # Re-importing a J manifest can supply previously absent technical metadata.
        parts = json.loads(prev["parts"])
        incoming = v.get("parts", [])
        if not isinstance(incoming, list) or len(parts) != len(incoming):
            return False
        changed = False
        for old, new in zip(parts, incoming):
            if not isinstance(new, dict) or new.get("page") != old["page"]:
                return False
            cid = new.get("cid")
            if not isinstance(cid, int) or cid <= 0:
                continue
            if old.get("cid") and old["cid"] != cid:
                return False
            if not old.get("cid"):
                if old.get("source_part_title", old["part_title"]) != new.get("part_title"):
                    return False
                old["cid"] = cid
                changed = True
            if not old.get("duration_sec") and new.get("duration_sec"):
                old["duration_sec"] = number(new["duration_sec"])
                changed = True
        if changed:
            sql("UPDATE videos SET parts=%s,revision=revision+1 WHERE bvid=%s", (dump(parts), b))
            return "filled"
        return False
    primary = v.get("category")
    cats = v.get("categories", [] if primary in (None, "", "other") else [primary])
    require(isinstance(cats, list) and all(isinstance(x, str) for x in cats))
    cats = list(dict.fromkeys(cats))
    valid = {i["code"] for i in many("SELECT code FROM categories")}
    require(set(cats) <= valid, b + " 分类不存在")
    date = dt.date.fromisoformat(v["date"]) if v.get("date") else None
    clock = dt.time.fromisoformat(v["start_time"]).strftime("%H:%M:%S") if v.get("start_time") else None
    people = names(v.get("participants", []))
    other = v.get("has_other")
    require(other is None or type(other) == bool)
    topics = v.get("special_topics") or []
    require(isinstance(topics, list))
    topics = [text(t, 250) for t in topics]
    parts = v["parts"]
    require(isinstance(parts, list) and 0 < len(parts) <= 1000, "分 P 缺失")
    old = json.loads(prev["parts"]) if prev else []
    if edit and v.get("sync_token"):
        from flask import current_app
        from itsdangerous import URLSafeSerializer, BadData
        from recording_api import remap
        try:
            key, rev, remote = URLSafeSerializer(current_app.secret_key, salt="video-sync").loads(v["sync_token"])
        except BadData as exc:
            raise Problem("同步信息无效，请重新同步") from exc
        require(key == b and rev == prev["revision"], "请重新同步", 409)
        old = remap(old, remote)
    if prev:
        require(len(old) == len(parts), "已入库的分 P 数量不可变更")
    clean = []
    for i, p in enumerate(parts):
        require(type(p["page"]) == int and p["page"] == i + 1, "分 P 需要从 1 连续编号")
        d = dict(page=i + 1, part_title=text(p.get("part_title", ""), 512, True))
        original = old[i] if old else p
        source_title = original.get("source_part_title", original.get("part_title", ""))
        if d["part_title"] != source_title:
            d["source_part_title"] = text(source_title, 512, True)
        if p.get("duration_sec") is not None:
            d["duration_sec"] = number(p["duration_sec"])
        if old and old[i].get("cid"):
            d["cid"] = old[i]["cid"]
        elif p.get("cid"):
            d["cid"] = int(p["cid"])
        clean.append(d)
    fields = "title=%s,live_date=%s,start_time=%s,participants=%s,has_other=%s,mc_topic=%s,special_topics=%s,notes=%s,parts=%s"
    vals = [
        text(v.get("title") or "", 250, True),
        date,
        clock,
        dump(people),
        other,
        text(v.get("mc_topic") or "", 4000, True) or None,
        dump(topics),
        text(v.get("notes", ""), 4000, True),
        dump(clean),
        b,
    ]
    if prev:
        sql("UPDATE videos SET " + fields + ",revision=revision+1 WHERE bvid=%s", vals)
        sql("DELETE FROM video_categories WHERE bvid=%s", (b,))
    else:
        sql("INSERT INTO videos SET " + fields + ",danmaku='{}',bvid=%s", vals)
    for i, c in enumerate(cats):
        sql("INSERT INTO video_categories VALUES(%s,%s,%s)", (b, c, i))
    return True


def files():
    fs = request.files.getlist("files")
    require(fs, "请选择文件")
    for f in fs:
        yield json.loads(
            f.read().decode("utf-8-sig"),
            parse_constant=lambda v: (_ for _ in ()).throw(Problem("非有限数值")),
        )


@archive.get("/videos")
def videos():
    return dict(items=video_list())


@archive.post("/videos/<b>/delete")
@owner
def delete_video(b):
    args = (bv(b),)
    row = one("SELECT revision FROM videos WHERE bvid=%s FOR UPDATE", args)
    require(request.get_json()["revision"] == row["revision"], "资料已变化，请刷新后再删除", 409)
    sql("DELETE s FROM subtitles s JOIN subtitle_sets t ON t.id=s.track WHERE t.bvid=%s", args)
    sql("DELETE FROM subtitle_sets WHERE bvid=%s", args)
    sql("DELETE FROM video_categories WHERE bvid=%s", args)
    sql("DELETE FROM videos WHERE bvid=%s", args)
    return dict(ok=True)


@archive.post("/videos/import")
@owner
def initial():
    count = skip = filled = 0
    for doc in files():
        rows = doc.get("videos", [doc]) if isinstance(doc, dict) else doc
        require(isinstance(rows, list) and rows)
        for v in rows:
            result = store_video(v)
            if result == "filled":
                filled += 1
            elif result:
                count += 1
            else:
                skip += 1
    return dict(saved=count, skipped=skip, filled=filled)


@archive.post("/videos/export")
@owner
def export():
    keys = request.get_json().get("bvids")
    require(isinstance(keys, list))
    select = set(map(bv, keys))
    items = video_list()
    if select:
        items = [v for v in items if v["bvid"] in select]
    require(items and (not select or len(items) == len(select)), "没有匹配的视频")
    for v in items:
        v.pop("revision")
        v.pop("has_subtitles")
        v["category"] = v["categories"][0] if v["categories"] else "other"
    return Response(
        dump(dict(schema="jxmn.videos.v1", videos=items)),
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="videos.json"'},
    )


@archive.post("/videos/<b>")
@owner
def change_video(b):
    v = request.get_json()
    require(v["bvid"] == bv(b))
    store_video(v, True)
    return dict(ok=True)


@archive.post("/resolve")
@owner
def resolve():
    from media import lookup

    return lookup(bv(request.get_json()["bvid"]))


def store_track(t):
    b = bv(t["bvid"])
    key = text(t["set_id"], 100)
    require(re.fullmatch("[a-zA-Z0-9_.:-]+", key), "字幕套次 ID 不正确")
    meta = t["algorithm"]
    require(isinstance(meta, dict), "缺少识别引擎")
    engine = text(meta.get("name") or meta.get("id") or meta.get("asr"), 200)
    status = t["status"]
    require(status in ["complete", "failed"])
    video = one("SELECT parts FROM videos WHERE bvid=%s FOR UPDATE", (b,), False)
    require(video, b + " 未入库，请先导入视频")
    prev = one("SELECT bvid,engine,source_hash FROM subtitle_sets WHERE set_id=%s", (key,), False)
    signature = hashlib.sha256(
        json.dumps(t, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    if prev:
        require(
            prev["bvid"] == b and prev["engine"] == engine and prev["source_hash"] == signature,
            "套次 ID 已存在且内容不同",
            409,
        )
        return False
    require(
        isinstance(t.get("issues", []), list)
        and all(isinstance(i, dict) and isinstance(i.get("message"), str) for i in t.get("issues", [])),
        "识别提示格式错误",
    )
    info = {k: v for k, v in t.items() if k != "parts"}
    info["pages"] = [{k: v for k, v in p.items() if k != "rows"} for p in t["parts"]]
    parts = json.loads(video["parts"])
    require(
        (status == "failed" and not t["parts"])
        or (status == "complete" and len(parts) == len(t["parts"])),
        b + " 分 P 数量不符",
    )
    track = sql(
        "INSERT INTO subtitle_sets(set_id,bvid,engine,status,details,source_hash,uploaded_by) VALUES(%s,%s,%s,%s,%s,%s,%s)",
        (key, b, engine, status, dump(info), signature, user()["id"]),
    ).lastrowid
    changed = False
    for i, p in enumerate(sorted(t["parts"], key=lambda x: x["page"])):
        require(p["page"] == i + 1 and p["rows"], b + " 分 P 错误")
        d = number(p["duration_sec"])
        cid = int(p["cid"])
        require(cid > 0 and d > 0 and parts[i].get("cid", cid) == cid, b + " 分 P 的 CID 不匹配")
        if not parts[i].get("duration_sec") or not parts[i].get("cid"):
            parts[i].update(cid=cid, duration_sec=parts[i].get("duration_sec") or d)
            changed = True
        values = []
        for j, r in enumerate(sorted(p["rows"], key=lambda x: x["start_sec"])):
            s, e = number(r["start_sec"]), number(r["end_sec"])
            require(s < e <= d + 0.05, b + " 时间戳越界")
            who = names(r["speaker_ids"])
            rec = r.get("recognition")
            if rec is None:
                scores = r.get("speaker_conf") or {}
                vals = [scores.get(MEMBERS[k]) for k in who]
                sim = max(0, min(1, min(vals))) if vals and None not in vals else None
                rec = dict(
                    similarity=sim,
                    params={
                        k: r[k]
                        for k in [
                            "score_type",
                            "speaker_conf",
                            "baseline",
                            "legacy",
                            "previous",
                            "reason",
                            "source",
                        ]
                        if k in r
                    },
                )
            require(
                isinstance(rec, dict) and "similarity" in rec and isinstance(rec.get("params", {}), dict)
            )
            if rec["similarity"] is not None:
                number(rec["similarity"], 1)
            if "其他" in r.get("speaker_name", "") or not who:
                who.append("other")
            values.append(
                (
                    track,
                    i + 1,
                    j,
                    s,
                    e,
                    text(r["content"], 10000),
                    dump(who),
                    dump(rec),
                    r.get("raw_content"),
                )
            )
        db().cursor().executemany(
            "INSERT INTO subtitles(track,page,seq,start_sec,end_sec,content,speakers,recognition,raw_content) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            values,
        )
    if changed:
        sql("UPDATE videos SET parts=%s,revision=revision+1 WHERE bvid=%s", (dump(parts), b))
    return True


@archive.post("/tracks")
@owner
def upload():
    saved = skipped = 0
    for doc in files():
        batch = doc.get("subtitle_sets", [doc]) if isinstance(doc, dict) else doc
        require(isinstance(batch, list) and batch)
        for t in batch:
            if store_track(t):
                saved += 1
            else:
                skipped += 1
    return dict(saved=saved, skipped=skipped)


@archive.get("/videos/<b>")
def detail(b):
    v = video_list(bv(b))[0]
    tracks = many(
        "SELECT id,set_id,engine,status,details,CAST(uploaded_at AS CHAR) uploaded FROM subtitle_sets WHERE bvid=%s ORDER BY id DESC",
        (b,),
    )
    for t in tracks:
        d = json.loads(t.pop("details"))
        t["version"] = d["algorithm"].get("version", "")
        if user() and user()["role"] == "owner":
            t["details"] = d
    v["tracks"] = [
        t for t in tracks if t["status"] == "complete" or (user() and user()["role"] == "owner")
    ]
    return v


FIELDS = "id,seq,start_sec,end_sec,content,speakers,revision,JSON_UNQUOTE(JSON_EXTRACT(recognition,'$.similarity')) AS similarity"


def show(r):
    r["speakers"] = json.loads(r["speakers"])
    r["similarity"] = None if r["similarity"] in (None, "null") else float(r["similarity"])
    return r


@archive.get("/videos/<b>/<int:page>/<int:track>")
def lines(b, page, track):
    bv(b)
    if track:
        one("SELECT id FROM subtitle_sets WHERE id=%s AND bvid=%s", (track, b))
        return dict(
            items=[
                show(r)
                for r in many(
                    f"SELECT {FIELDS} FROM subtitles WHERE track=%s AND page=%s ORDER BY seq",
                    (track, page),
                )
            ]
        )
    d = one("SELECT danmaku,revision FROM videos WHERE bvid=%s", (b,))
    return dict(items=json.loads(d["danmaku"]).get(str(page), []), revision=d["revision"])


SOLO_CODES = {"solo_qianqian", "solo_moli", "solo_ahua", "solo_dengdeng"}


def sample_pool(tracks, limit=6):
    """Choose different BVs first, then different lines. seq starts at zero per page."""
    random.shuffle(tracks)
    selected = tracks[:limit]
    if not selected:
        return []
    # Use only the selected tracks' (track,page,seq) index, no full-corpus RAND sort.
    ids = [row["track"] for row in selected]
    marks = ",".join(["%s"] * len(ids))
    pages = {}
    for part in many(
        f"SELECT track,page,MAX(seq) AS last_seq FROM subtitles WHERE track IN ({marks}) GROUP BY track,page",
        ids,
    ):
        pages.setdefault(part["track"], []).append((part["page"], part["last_seq"] + 1))
    choices = []
    for track in selected:
        parts = pages.get(track["track"], [])
        total = sum(n for _, n in parts)
        hits = []
        for pos in random.sample(range(total), min(total, limit)):
            for page, count in parts:
                if pos < count:
                    hits.append(dict(track, page=page, seq=pos))
                    break
                pos -= count
        choices.append(hits)
    return [rows[i] for i in range(limit) for rows in choices if i < len(rows)][:limit]


def random_quotes():
    # A multi-category BV belongs to its first eligible pool. Use only its latest complete set.
    rows = many("""SELECT t.id AS track,t.bvid,t.engine,c.code
           FROM (SELECT bvid,MAX(id) AS id FROM subtitle_sets WHERE status='complete' GROUP BY bvid) latest
           JOIN subtitle_sets t ON t.id=latest.id
           JOIN video_categories c ON c.bvid=t.bvid
           ORDER BY c.position,c.code""")
    pools = [[], []]
    used = set()
    for row in rows:
        code = row.pop("code")
        if row["bvid"] in used or (code != "rehearsal" and code not in SOLO_CODES):
            continue
        pools[0 if code == "rehearsal" else 1].append(row)
        used.add(row["bvid"])
    rehearsal, solo = map(sample_pool, pools)
    if not rehearsal or not solo:
        return rehearsal or solo
    size = min(3, len(rehearsal), len(solo))
    # Each pair is balanced, including the first screen.
    return [hit for pair in zip(rehearsal[:size], solo[:size]) for hit in random.sample(pair, 2)]


@archive.get("/search")
def search():
    q = text(request.args.get("q", ""), 120, True)
    people = names(request.args.getlist("who"))
    offset = max(0, int(request.args.get("offset", 0)))
    if not q and not people:
        hits = random_quotes()
        radius = 3
    else:
        radius = 2
        params = []
        where = ["t.status='complete'"]
        if q:
            where.append("LOCATE(%s,s.content)>0")
            params.append(q)
        if people:
            where.append("(" + " OR ".join("JSON_CONTAINS(s.speakers,%s)" for _ in people) + ")")
            params.extend(dump(k) for k in people)
        query = """SELECT s.track,s.page,s.seq,t.bvid,t.engine FROM subtitles s
        JOIN subtitle_sets t ON t.id=s.track JOIN videos v ON v.bvid=t.bvid WHERE """ + " AND ".join(
            where
        )
        query += " ORDER BY v.live_date DESC,v.start_time DESC,t.id DESC,s.page,s.seq LIMIT 13 OFFSET %s"
        hits = many(query, [*params, offset])
    if not hits:
        return dict(items=[], more=False)
    duplicates = {
        x["bvid"]
        for x in many(
            "SELECT bvid FROM subtitle_sets WHERE status='complete' GROUP BY bvid HAVING COUNT(*)>1"
        )
    }
    for hit in hits[:12]:
        hit["multiple"] = hit["bvid"] in duplicates
        n = hit["seq"]
        ctx = many(
            f"SELECT {FIELDS} FROM subtitles WHERE track=%s AND page=%s AND seq BETWEEN %s AND %s ORDER BY seq",
            (hit["track"], hit["page"], max(0, n - radius), n + radius),
        )
        hit["context"] = [show(r) for r in ctx]
        hit["start_sec"] = next(r["start_sec"] for r in ctx if r["seq"] == n)
    return dict(items=hits[:12], more=len(hits) > 12)


def read_xml(data, mode="relative", shift=0):
    raw = data.decode("utf-8-sig").strip()
    # Some live recorders flush complete <d> entries but never close the root.
    if raw.endswith("</d>") and "<i>" in raw:
        raw += "</i>"
    try:
        root = ElementTree.fromstring(raw, forbid_dtd=True)
    except (DefusedXmlException, ParseError) as e:
        raise Problem("弹幕 XML 无效") from e
    require(root.tag == "i" and mode in ("relative", "sent"))
    rows = []
    origin = None
    for i, el in enumerate(root.findall("d")):
        fields = el.attrib["p"].split(",")
        sec = number(float(fields[0]))
        if mode == "sent":
            stamp = float(fields[4])
            if stamp > 1e11:
                stamp /= 1000
            if origin is None:
                origin = stamp
            sec = number(max(0, stamp - origin))
        msg = (el.text or "").strip()
        if msg:
            rows.append(
                dict(
                    id=i + 1,
                    start_sec=round(number(max(0, sec + shift)), 3),
                    username=text(el.get("user") or "匿名", 200),
                    content=text(msg, 10000),
                )
            )
    require(rows, "XML 中没有弹幕")
    return sorted(rows, key=lambda r: r["start_sec"])


@archive.post("/videos/<b>/chat/<int:page>")
@owner
def chat_upload(b, page):
    extra = None
    if request.form.get("auto_info") == "1":
        from pathlib import Path
        from recording_api import metadata
        path = Path(request.files["file"].filename or "")
        extra = metadata(path)
        require(path.suffix.lower() == ".xml" and extra["date"] and extra["title"],
                "文件名格式错误，请使用 主播名-标题-YYYY-MM-DD HH_MM_SS[-merged].xml")
        text(extra["title"], 250)
    rows = read_xml(
        request.files["file"].read(), request.form["mode"], float(request.form.get("shift", 0))
    )
    v = one("SELECT parts,danmaku,revision FROM videos WHERE bvid=%s FOR UPDATE", (bv(b),))
    require(v["revision"] == int(request.form["revision"]), "资料已更新，请刷新", 409)
    require(1 <= page <= len(json.loads(v["parts"])))
    data = json.loads(v["danmaku"])
    data[str(page)] = rows
    if extra:
        sql("UPDATE videos SET danmaku=%s,title=%s,live_date=%s,start_time=%s,revision=revision+1 WHERE bvid=%s",
            (dump(data), extra["title"], extra["date"], extra["start_time"], b))
    else:
        sql("UPDATE videos SET danmaku=%s,revision=revision+1 WHERE bvid=%s", (dump(data), b))
    return dict(count=len(rows))


def audit(b, kind, key, old, new):
    sql(
        "INSERT INTO edit_history(account_id,bvid,target,target_id,before_edit,after_edit) VALUES(%s,%s,%s,%s,%s,%s)",
        (user()["id"], b, kind, key, dump(old), dump(new)),
    )


@archive.post("/videos/<b>/<int:page>/<int:track>")
@editor
def save_edits(b, page, track):
    require(track > 0, "直播弹幕不允许编辑", 403)
    payload = request.get_json()
    changes = payload["changes"]
    require(isinstance(changes, list) and 0 < len(changes) <= 20000)
    require(len({c["id"] for c in changes if type(c.get("id")) == int}) == len(changes))
    one("SELECT id FROM subtitle_sets WHERE id=%s AND bvid=%s", (track, b))
    for edit in changes:
        old = one(
            "SELECT content,revision,speakers,recognition FROM subtitles WHERE id=%s AND track=%s AND page=%s FOR UPDATE",
            (edit["id"], track, page),
        )
        require(old["revision"] == edit["revision"], "字幕已被其他人修改，请刷新", 409)
        old["speakers"] = json.loads(old["speakers"])
        old["recognition"] = json.loads(old["recognition"])
        speakers = edit.get("speakers", old["speakers"])
        require(speakers and all(s in [*MEMBERS, "other"] for s in speakers), "请指定说话人")
        new = dict(
            content=text(edit["content"], 10000),
            speakers=list(dict.fromkeys(speakers)),
            revision=old["revision"] + 1,
        )
        if old["content"] == new["content"] and old["speakers"] == new["speakers"]:
            continue
        new["recognition"] = (
            old["recognition"]
            if new["speakers"] == old["speakers"]
            else dict(similarity=None, params=dict(source="manual"))
        )
        sql(
            "UPDATE subtitles SET content=%s,speakers=%s,recognition=%s,revision=revision+1 WHERE id=%s",
            (new["content"], dump(new["speakers"]), dump(new["recognition"]), edit["id"]),
        )
        audit(b, "subtitle", str(edit["id"]), old, new)
    return dict(ok=True)
