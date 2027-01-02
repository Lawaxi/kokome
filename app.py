import os, secrets, click
from flask import Flask, jsonify, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.exceptions import HTTPException
from core import *
from archive_api import archive
from recording_api import recording
from recorder_client import remote
from events_api import events, seed_events
from media import media, live_info

app = Flask(__name__, static_folder=None)
app.config.from_object(config)
app.json.ensure_ascii = False
app.register_blueprint(archive)
app.register_blueprint(recording)
app.register_blueprint(remote)
app.register_blueprint(events)
app.register_blueprint(media)


@app.cli.command("init-db")
def init_db():
    for statement in (config.ROOT / "schema.sql").read_text("utf-8").split(";"):
        if statement.strip():
            sql(statement)
    added = seed_events(config.ROOT / "events.seed.json")
    if not one("SELECT id FROM accounts WHERE role='owner' LIMIT 1", needed=False):
        pw = os.getenv("KKM_OWNER_PASSWORD") or secrets.token_urlsafe(18)
        if len(pw) < 12:
            raise click.ClickException("初始密码至少 12 位")
        sql(
            "INSERT INTO accounts(username,email,nickname,role,password_hash,extra) VALUES('owner',%s,'站长','owner',%s,'{}')",
            (os.getenv("KKM_OWNER_EMAIL", "owner@lawaxi.net"), generate_password_hash(pw)),
        )
        db().commit()
        click.echo("owner  " + (pw if not os.getenv("KKM_OWNER_PASSWORD") else "使用已设置的密码"))
    else:
        db().commit()
        click.echo("已初始化，保留现有账号")
    click.echo(f"新增活动 {added} 场")


@app.before_request
def validate():
    if request.path.startswith("/api/"):
        require(bool(config.SECRET_KEY), "请设置 KKM_SECRET", 503)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            require(
                session.get("csrf")
                and secrets.compare_digest(
                    request.headers.get("X-CSRF-Token", "").encode(), session["csrf"].encode()
                ),
                "请刷新页面",
                403,
            )


@app.after_request
def finish(res):
    if "db" in g:
        if res.status_code < 400:
            g.db.commit()
        else:
            g.db.rollback()
    if request.path.startswith("/api/"):
        res.headers["Cache-Control"] = "private, no-store"
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "DENY"
    res.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; frame-src https://player.bilibili.com; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )
    return res


@app.teardown_appcontext
def close(exc):
    if "db" in g:
        g.pop("db").close()


@app.errorhandler(Exception)
def fail(e):
    if isinstance(e, Problem):
        return jsonify(error=str(e)), e.code
    if isinstance(e, HTTPException):
        return jsonify(error="上传过大" if e.code == 413 else e.name), e.code
    if isinstance(e, pymysql.IntegrityError):
        return jsonify(error="数据重复或关联记录有误"), 409
    if isinstance(e, (KeyError, TypeError, ValueError, IndexError, pymysql.DataError)):
        return jsonify(error="请检查输入内容或文件格式"), 400
    app.logger.exception("请求失败")
    return jsonify(error="服务器处理失败"), 500


@app.get("/api/embed/<b>")
def embed_ids(b):
    bv(b)
    limit("embed", 150, 60)
    v = live_info(b, int(time.time() / 600))
    return dict(aid=int(v["aid"]), bvid=v["bvid"], parts=[
        dict(page=int(p["page"]), cid=int(p["cid"])) for p in v["pages"]
    ])


@app.get("/api/session")
def me():
    return dict(
        user=user(),
        csrf=session.setdefault("csrf", secrets.token_urlsafe(24)),
        members=MEMBERS,
        categories=many("SELECT * FROM categories ORDER BY position,code"),
        clipLimit=config.CLIP_LIMIT,
    )


@app.post("/api/login")
def login():
    limit("login", 15, 300)
    v = request.get_json()
    row = one(
        "SELECT * FROM accounts WHERE username=%s AND enabled=1", (text(v["username"], 64),), False
    )
    require(
        row and check_password_hash(row["password_hash"], text(v["password"], 256)),
        "用户名或密码错误",
        401,
    )
    session.clear()
    session.update(uid=row["id"], av=row["auth_version"])
    return me()


@app.post("/api/logout")
def logout():
    session.clear()
    return me()


@app.post("/api/password")
def change_password():
    account = user()
    require(account, "请先登录", 401)
    limit("password", 10, 300)
    data = request.get_json()
    current = text(data.get("current", ""), 256)
    password = text(data.get("password", ""), 256)
    require(len(password) >= 10, "密码至少 10 位")
    row = one("SELECT password_hash,auth_version FROM accounts WHERE id=%s FOR UPDATE", (account["id"],))
    require(row["auth_version"] == session["av"] and check_password_hash(row["password_hash"], current),
            "当前密码错误或登录已过期", 403)
    sql("UPDATE accounts SET password_hash=%s,auth_version=auth_version+1 WHERE id=%s",
        (generate_password_hash(password), account["id"]))
    session["av"] += 1
    return dict(ok=True)


@app.route("/api/users", methods=["GET", "POST"])
@owner
def accounts():
    if request.method == "GET":
        rows = many(
            "SELECT id,username,email,nickname,role,avatar,extra,enabled FROM accounts ORDER BY id"
        )
        for r in rows:
            r.update(extra=json.loads(r["extra"]), enabled=bool(r["enabled"]))
        return dict(items=rows)
    v = request.get_json()
    uid = v.get("id")
    role = v["role"]
    require(role in ["owner", "admin", "user"])
    enabled = v.get("enabled", True)
    require(type(enabled) == bool and (uid is None or type(uid) == int))
    require(uid != user()["id"] or (role == "owner" and enabled), "不能停用自己的管理权限")
    username = text(v["username"], 64)
    email = text(v.get("email") or "", 200, True) or None
    require(not email or re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email), "邮箱格式错误")
    avatar = text(v.get("avatar", ""), 800, True)
    require(not avatar or avatar.startswith("https://"), "头像须为 HTTPS 地址")
    require(isinstance(v["extra"], dict), "其他信息应为 JSON 对象")
    args = [
        username,
        email,
        text(v.get("nickname", ""), 64, True) or username,
        role,
        avatar,
        dump(v["extra"]),
        enabled,
    ]
    fields = "username=%s,email=%s,nickname=%s,role=%s,avatar=%s,extra=%s,enabled=%s"
    if v.get("password") or not uid:
        pw = text(v.get("password", ""), 256)
        require(len(pw) >= 10, "密码至少 10 位")
        fields += ", password_hash=%s"
        args.append(generate_password_hash(pw))
    if uid:
        one("SELECT id FROM accounts WHERE id=%s FOR UPDATE", (uid,))
        sql("UPDATE accounts SET " + fields + ",auth_version=auth_version+1 WHERE id=%s", args + [uid])
        if uid == user()["id"]:
            session["av"] += 1
    else:
        sql("INSERT INTO accounts SET " + fields, args)
    return dict(ok=True)


@app.get("/")
@app.get("/Events", strict_slashes=False)
@app.get("/events", strict_slashes=False)
@app.get("/songs", strict_slashes=False)
@app.get("/upload", strict_slashes=False)
@app.get("/replays", strict_slashes=False)
@app.get("/member/<bvid>", strict_slashes=False)
@app.get("/users", strict_slashes=False)
@app.get("/watch/<bvid>", strict_slashes=False)
def index(bvid=None):
    return send_from_directory(config.ROOT / "dist", "index.html")


@app.get("/<path:name>")
def static_resource(name):
    return send_from_directory(config.ROOT / "dist", name)


if __name__ == "__main__":
    app.run("127.0.0.1", 5176, threaded=True)
