import threading
import requests
from flask import Blueprint, request
from core import owner, Problem, require, text
import recording_config as cfg

remote = Blueprint("remote", __name__, url_prefix="/api/recording")
_token = None
_lock = threading.Lock()


def call(path, method="GET", data=None):
    global _token
    require(cfg.USER and cfg.PASSWORD, "请配置 stream-rec 账号", 503)
    try:
        for attempt in range(2):
            with _lock:
                if not _token:
                    r = requests.post(
                        cfg.URL + "/auth/login",
                        json=dict(username=cfg.USER, password=cfg.PASSWORD),
                        timeout=10,
                        allow_redirects=False,
                    )
                    require(r.status_code == 200, "stream-rec 登录失败", 502)
                    _token = r.json().get("token")
                    require(_token, "stream-rec 未返回令牌", 502)
                token = _token
            r = requests.request(
                method,
                cfg.URL + path,
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
                json=data,
                timeout=15,
                allow_redirects=False,
            )
            if r.status_code != 401:
                break
            with _lock:
                if token == _token:
                    _token = None
        require(
            200 <= r.status_code < 300,
            f"stream-rec 返回 {r.status_code}，请检查配置或服务日志",
            502,
        )
        if method == "GET":
            return r.json()
        return {"ok": True}
    except (requests.RequestException, ValueError, AttributeError) as exc:
        raise Problem("stream-rec 连接失败或返回格式不兼容", 502) from exc


@remote.get("/streamers")
@owner
def listing():
    rows = call("/streamers?filter=non-template") + call("/streamers?filter=template")
    return dict(
        items=[
            {
                k: s.get(k)
                for k in (
                    "id",
                    "name",
                    "url",
                    "state",
                    "platform",
                    "isTemplate",
                    "streamTitle",
                    "lastLiveTime",
                )
            }
            for s in rows
        ]
    )


@remote.get("/streamers/<int:i>")
@owner
def detail(i):
    return call(f"/streamers/{i}")


@remote.post("/streamers/<int:i>/state")
@owner
def switch(i):
    state = request.json["state"]
    require(type(state) == int and state in (0, 5))
    return call(f"/streamers/{i}?state={state}", "PUT")


@remote.post("/streamers/<int:i>/delete")
@owner
def delete(i):
    return call(f"/streamers/{i}", "DELETE")


@remote.post("/streamers")
@owner
def save():
    v = request.json
    require(isinstance(v, dict))
    text(v["name"], 200)
    require(text(v["url"], 2048).startswith("https://"))
    i = v.get("id")
    require(i is None or type(i) == int and i > 0)
    v["platform"] = text(v["platform"], 32).upper()
    for key in ["startTime", "endTime"]:
        if not v.get(key):
            v.pop(key, None)
    if not v.get("engine") or v["engine"] == "default":
        v.pop("engineConfig", None)
    return call(f"/streamers/{i}" if i else "/streamers", "PUT" if i else "POST", v)


@remote.route("/settings", methods=["GET", "POST"])
@owner
def settings():
    if request.method == "GET":
        return call("/config")
    require(isinstance(request.json, dict))
    return call("/config", "PUT", request.json)


@remote.route("/engines/<int:i>/<engine>", methods=["GET", "POST"])
@owner
def engines(i, engine):
    require(engine in ("ffmpeg", "kotlin", "streamlink"))
    path = f"/{i}/engines/{engine}"
    return call(path) if request.method == "GET" else call(path, "PUT", request.json)


import json
import time
from urllib.parse import urlsplit, urlunsplit

_feed_lock = threading.Lock()
_reader = None
_seen = 0
_updates = {}


def listen():
    import websocket

    url = urlsplit(cfg.URL)
    endpoint = urlunsplit(("wss" if url.scheme == "https" else "ws", url.netloc,
                           url.path.removesuffix("/api") + "/live/update", "", ""))
    while time.monotonic() - _seen < 50:
        sock = None
        try:
            sock = websocket.create_connection(endpoint, timeout=6, suppress_origin=True)
            heartbeat = time.monotonic()
            while time.monotonic() - _seen < 50:
                if time.monotonic() - heartbeat >= 24:
                    sock.send_binary(bytes([136]) * 4)
                    heartbeat = time.monotonic()
                try:
                    raw = sock.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not raw:
                    break
                if isinstance(raw, str):
                    event = json.loads(raw)
                    if isinstance(event, dict) and type(event.get("duration")) in (float, int):
                        with _feed_lock:
                            _updates[event.get("streamerId")] = (time.monotonic(), event)
        except (OSError, ValueError, websocket.WebSocketException):
            pass
        finally:
            if sock:
                sock.close()
        time.sleep(5)


@remote.get("/progress")
@owner
def progress():
    global _reader, _seen
    with _feed_lock:
        _seen = time.monotonic()
        if not _reader or not _reader.is_alive():
            _reader = threading.Thread(target=listen, daemon=True)
            _reader.start()
        return dict(items={str(k): {field: v.get(field) for field in ("duration", "fileSize", "bitrate")}
                           for k, (stamp, v) in _updates.items() if _seen - stamp < 15})
