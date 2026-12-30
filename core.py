import datetime as dt
import hashlib, json, math, re, time
from functools import wraps
import pymysql
from flask import g, session, request
import config

MEMBERS = dict(
    qianqian="千千",
    moli="茉莉",
    ahua="阿花",
    dengdeng="等等",
    xueji="血姬",
    chenzai="臣在",
    camera="摄像头",
)
BV = r"BV[0-9A-Za-z]{10}"


class Problem(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def require(test, msg="数据格式错误", status=400):
    if not test:
        raise Problem(msg, status)


def text(v, n=200, optional=False):
    require(
        isinstance(v, str) and len(v) <= n and (optional or v.strip()), f"请检查文字长度（最多 {n} 字）"
    )
    return v.strip()


def number(v, limit=864000):
    require(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= limit, "数值超出范围")
    return v


def names(v):
    require(isinstance(v, list) and all(x in MEMBERS for x in v), "成员 ID 无效")
    return [k for k in MEMBERS if k in v]


def bv(v):
    require(isinstance(v, str) and re.fullmatch(BV, v), "BV 号无效")
    return v


def dump(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def db():
    if "db" not in g:
        g.db = pymysql.connect(**config.MYSQL, cursorclass=pymysql.cursors.DictCursor, connect_timeout=6)
    return g.db


def sql(q, args=()):
    cur = db().cursor()
    cur.execute(q, args)
    return cur


def one(q, args=(), needed=True):
    row = sql(q, args).fetchone()
    if needed:
        require(row, "记录不存在", 404)
    return row


def many(q, args=()):
    return list(sql(q, args).fetchall())


def user():
    if "account" not in g:
        g.account = None
        if session.get("uid"):
            g.account = one(
                "SELECT id,username,nickname,role,avatar FROM accounts WHERE id=%s AND enabled=1 AND auth_version=%s",
                (session["uid"], session.get("av")),
                False,
            )
    return g.account


def access(*roles):
    def wrap(fn):
        @wraps(fn)
        def check(*args, **kw):
            require(user() and user()["role"] in roles, "没有操作权限", 403)
            return fn(*args, **kw)

        return check

    return wrap


owner = access("owner")
editor = access("owner", "admin")


def limit(kind, maximum, seconds):
    slot = int(time.time()) // seconds
    key = hashlib.sha256(f"{kind}/{request.remote_addr}/{slot}".encode()).hexdigest()
    sql("DELETE FROM rate_limits WHERE ending<%s LIMIT 30", (int(time.time()),))
    sql(
        "INSERT INTO rate_limits VALUES(%s,1,%s) ON DUPLICATE KEY UPDATE hits=hits+1",
        (key, (slot + 1) * seconds),
    )
    hits = one("SELECT hits FROM rate_limits WHERE bucket=%s", (key,))["hits"]
    db().commit()
    require(hits <= maximum, "操作过于频繁，请稍后重试", 429)
