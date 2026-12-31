from urllib.parse import urlsplit
from uuid import uuid4

from flask import Blueprint, request

from core import dt, dump, editor, json, many, one, require, sql, text

events = Blueprint("events", __name__, url_prefix="/api/events")
PLATFORMS = ("weibo", "bilibili", "xiaohongshu", "douyin", "netease", "other")
CAST = ("qianqian", "moli", "ahua", "dengdeng", "xueji",
        "yunquan", "xiaozhou", "chudai", "juju", "tuzi")


@events.get("")
def listing():
    rows = many("SELECT id, event_date AS date, event_level AS level, title, place, members, links "
                "FROM events ORDER BY event_date DESC, id DESC")
    for row in rows:
        row.update(date=row["date"].isoformat(), members=json.loads(row["members"]),
                   links=json.loads(row["links"]))
    return dict(events=rows)


def clean_link(link):
    require(isinstance(link, dict) and link.get("platform") in PLATFORMS, "请选择链接平台")
    url = text(link["url"], 2048)
    parsed = urlsplit(url)
    require(parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username
            and not any(c.isspace() or ord(c) < 32 or c == chr(92) for c in url),
            "请输入完整的 http 或 https 链接")
    return dict(platform=link["platform"], label=text(link.get("label", ""), 100, True), url=url)


def clean_event(data):
    require(isinstance(data, dict))
    date = dt.date.fromisoformat(data["date"])
    require(date.year >= 1000 and date.isoformat() == data["date"], "日期无效")
    require(data["level"] in ("minor", "major"))
    selection = data.get("members", [])
    require(isinstance(selection, list) and all(k in CAST for k in selection), "活动成员无效")
    cast = [k for k in CAST if k in selection]
    links = data.get("links", [])
    require(isinstance(links, list))
    return dict(date=date.isoformat(), level=data["level"], title=text(data["title"], 300, True),
                place=text(data.get("place", ""), 200, True), members=cast,
                links=[clean_link(link) for link in links])


def seed_events(path):
    items = json.loads(path.read_text(encoding="utf-8"))["events"]
    existing = many("SELECT id, event_date FROM events")
    ids = {row["id"] for row in existing}
    dates = {row["event_date"].isoformat() for row in existing}
    added = 0
    for raw in items:
        item = clean_event(raw)
        if raw["id"] in ids or item["date"] in dates:
            continue
        sql("INSERT INTO events (id,event_date,event_level,title,place,members,links) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (raw["id"], item["date"], item["level"], item["title"], item["place"],
             dump(item["members"]), dump(item["links"])))
        added += 1
    return added


@events.post("")
@events.post("/<event_id>")
@editor
def save(event_id=None):
    item = clean_event(request.get_json())
    fields = "event_date=%s,event_level=%s,title=%s,place=%s,members=%s,links=%s"
    args = [item["date"], item["level"], item["title"], item["place"],
            dump(item["members"]), dump(item["links"])]
    if event_id is None:
        event_id = f"{item['date']}-{item['level']}-{uuid4().hex}"
        sql("INSERT INTO events SET " + fields + ",id=%s", args + [event_id])
    else:
        one("SELECT id FROM events WHERE id=%s FOR UPDATE", (event_id,))
        sql("UPDATE events SET " + fields + " WHERE id=%s", args + [event_id])
    return dict(event=dict(id=event_id, **item))
