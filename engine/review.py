"""旧版 video_admin.html 的本地接口。"""

import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def review(app):
    tasks = {p.stem: app.a.read(p) for p in sorted(app.TASKS.glob("BV*.json"))}
    if not tasks:
        print("暂无本地记录")
        return []
    key = secrets.token_urlsafe(24)
    cookie = "review_" + key[:10] + "=" + key
    lock = threading.Lock()
    tokens = {bv: secrets.token_hex(16) for bv in tasks}

    def history(bv):
        return sorted((app.BACKUP / bv).glob("*/metadata.json"), reverse=True)

    def report(t, source):
        return dict(source=source, issues=t.get("issues", []), meta=t["video"])

    def row(bv):
        t = tasks[bv]
        v = t["video"]
        saved = history(bv)
        done = app.done(t)
        reports = [report(t, "本次识别")] if done else []
        if t.get("pending") and saved:
            reports.append(report(app.a.read(saved[0]), "修改前的字幕"))
        issues = reports[0]["issues"] if reports else []
        flags = sorted(
            {
                i["code"]
                for i in issues
                if i["code"] in app.PEOPLE - {"camera_unavailable"}
            }
        )
        audit = dict(
            generated=done,
            pending=bool(t.get("pending")),
            confirmed=t.get("checked", False),
            failed=bool(t.get("error")),
            failure=t.get("error"),
            token=tokens[bv],
            flags=flags,
            count=len(issues),
            reports=reports,
            history=bool(saved),
        )
        return dict(
            v,
            original_title=v.get("original_title")
            or t["original"]["title"]
            or v["parts"][0]["part_title"],
            reviewed=bool(t.get("reviewed") or t.get("checked")),
            audit=audit,
        )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, code=200, html=False):
            buf = data if html else json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            if html:
                self.send_header(
                    "Set-Cookie", cookie + "; Path=/; HttpOnly; SameSite=Strict"
                )
            self.send_header(
                "Content-Type",
                ("text/html" if html else "application/json") + "; charset=utf-8",
            )
            self.send_header("Content-Length", str(len(buf)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "strict-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(buf)

        def authorized(self):
            return self.headers.get("Host") == address and cookie in self.headers.get(
                "Cookie", ""
            ).split("; ")

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/" + key and self.headers.get("Host") == address:
                return self.send((app.a.ROOT / "review.html").read_bytes(), html=True)
            if not self.authorized():
                return self.send({}, 403)
            with lock:
                if url.path == "/review":
                    return self.send(dict(names=app.IDS, rows=[row(b) for b in tasks]))
                if url.path == "/review/history":
                    bv = parse_qs(url.query).get("bvid", [""])[0]
                    if bv in tasks:
                        return self.send(
                            [
                                report(app.a.read(p), "历史字幕 " + p.parent.name)
                                for p in history(bv)
                            ]
                        )
                if url.path == "/videos.json":
                    return self.send(
                        dict(
                            schema=app.x.VIDEOS,
                            videos=[t["video"] for t in tasks.values()],
                        )
                    )
                if url.path == "/export":
                    items = [row(b) for b in tasks if row(b)["reviewed"]]
                    for item in items:
                        item.pop("audit")
                    return self.send(dict(schema_version=1, videos=items))
                self.send({}, 404)

        def do_POST(self):
            if (
                not self.authorized()
                or self.headers.get("Origin") != origin
                or self.path not in ("/review/save", "/confirm")
            ):
                return self.send({}, 403)
            try:
                n = int(self.headers["Content-Length"])
                if not 0 < n < 65536:
                    raise ValueError("请求大小无效")
                data = json.loads(self.rfile.read(n))
                bv = data["bvid"]
                with lock:
                    t = tasks[bv]
                    if data["token"] != tokens[bv]:
                        raise ValueError("资料已更新，请刷新页面")
                    confirm = self.path == "/confirm"
                    backup = False
                    if confirm:
                        if not app.done(t):
                            raise ValueError("请先完成识别")
                        t["checked"] = True
                    else:
                        v = dict(t["video"])
                        for k in (
                            "participants",
                            "has_other",
                            "title",
                            "date",
                            "start_time",
                        ):
                            v[k] = data[k]
                        v["start_time"] = app.x.clock(v["start_time"])
                        v["title"] = v["title"].strip()
                        if len(v["title"]) > 250:
                            raise ValueError("请核对标题")
                        if set(v["participants"]) == set(t["video"]["participants"]):
                            v["participants"] = t["video"]["participants"]
                        if v["start_time"] == app.x.clock(t["video"].get("start_time")):
                            v = (
                                {**v, "start_time": t["video"]["start_time"]}
                                if "start_time" in t["video"]
                                else {k: a for k, a in v.items() if k != "start_time"}
                            )
                        backup = v != t["video"] and app.done(t)
                        app.revise(t, v)
                    t["reviewed"] = True
                    app.store(t)
                    tokens[bv] = secrets.token_hex(16)
                    result = row(bv)
                    self.send(
                        result["audit"] if confirm else dict(result, backup=backup)
                    )
            except Exception as exc:
                self.send(dict(error=str(exc)), 400)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        address = "127.0.0.1:" + str(server.server_port)
        origin = "http://" + address
        link = origin + "/" + key + "?review=1"
        print("复核页面", link, flush=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            webbrowser.open(link)
            choice = (
                input("请先在网页保存。回车关闭复核，W 续跑全部未完成，S 选择场次 > ")
                .strip()
                .lower()
            )
        finally:
            server.shutdown()
    if choice == "w":
        return [b for b, t in tasks.items() if not app.done(t)]
    return app.choose(list(tasks)) if choice == "s" else []
