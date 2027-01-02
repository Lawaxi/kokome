"""Official iframe fallback, optional same-origin media relay, and bounded clips."""

import os, subprocess, tempfile, threading, functools
from urllib.parse import urlsplit
import requests
from flask import Blueprint, send_file, Response
from core import *

media = Blueprint("media", __name__, url_prefix="/api")
slots = threading.BoundedSemaphore(2)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEAD = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}

_bili = requests.Session()
_bili.headers.update(HEAD)


def init_buvid():
    """B 站会用 412 拦截不带访客 Cookie 的请求。"""
    try:
        d = _bili.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=8).json()["data"]
        b3, b4 = d["b_3"], d["b_4"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return  # 取不到就照常请求，下次再试
    _bili.cookies.set("buvid3", b3, domain=".bilibili.com")
    _bili.cookies.set("buvid4", b4, domain=".bilibili.com")


def bili_get(url, **kwargs):
    if not _bili.cookies.get("buvid3", domain=".bilibili.com"):
        init_buvid()
    r = _bili.get(url, **kwargs)
    if r.status_code == 412:  # Cookie 可能失效，换一个再试一次
        _bili.cookies.clear()
        init_buvid()
        r = _bili.get(url, **kwargs)
    return r


def bili_data(endpoint, b):
    try:
        res = bili_get("https://api.bilibili.com/x/" + endpoint,
                       params={"bvid": bv(b)}, timeout=8)
        require(res.status_code == 200, f"B 站 HTTP {res.status_code}", 502)
        payload = res.json()
    except requests.RequestException as exc:
        raise Problem(f"B 站请求失败 · {type(exc).__name__}", 502) from exc
    except ValueError as exc:
        raise Problem("B 站未返回 JSON", 502) from exc
    require(isinstance(payload, dict), "B 站响应格式异常", 502)
    require(payload.get("code") == 0,
            f"B 站 {payload.get('code')} · {str(payload.get('message', ''))[:100]}", 502)
    return payload.get("data")


@functools.lru_cache(300)
def live_info(b, slot):
    v = bili_data("web-interface/wbi/view", b)
    require(isinstance(v, dict) and v.get("bvid") == b and v.get("pages"),
            "B 站未返回对应视频的分 P 信息", 502)
    return v


def usable_pages(pages):
    return bool(isinstance(pages, list) and pages and all(
        isinstance(p, dict) and p.get("page") == i and p.get("cid")
        and isinstance(p.get("part"), str) and isinstance(p.get("duration"), (int, float))
        for i, p in enumerate(pages, 1)))


def sync_metadata(b):
    errors = []
    details = {}
    try:
        item = bili_data("web-interface/wbi/view", b)
        require(isinstance(item, dict) and item.get("bvid") == b, "未找到对应 BV", 502)
        require(isinstance(item.get("title"), str) and item["title"].strip()
                and isinstance(item.get("desc", ""), str), "稿件资料不完整", 502)
        details = item
    except Problem as exc:
        errors.append(f"稿件接口：{exc}")
    pages = details.get("pages")
    if not usable_pages(pages) or details.get("videos", len(pages)) != len(pages):
        try:
            pages = bili_data("player/pagelist", b)
            require(usable_pages(pages), "分 P 数据不完整", 502)
        except Problem as exc:
            raise Problem("；".join(errors + [f"分 P：{exc}"]), 502) from exc
    warning = "" if details else "仅获取到分 P（" + "；".join(errors) + "）"
    return dict(details, title=details.get("title", ""), pages=pages), warning


def lookup(b, fresh=False):
    warning = ""
    if fresh:
        v, warning = sync_metadata(bv(b))
        live_info.cache_clear()
    else:
        v = live_info(b, int(time.time() / 600))
    require(isinstance(v.get("title"), str) and isinstance(v["pages"], list)
            and all(isinstance(x, dict) and isinstance(x.get("part"), str)
                    and x.get("cid") and "duration" in x and "page" in x for x in v["pages"]),
            "B 站返回的视频信息不完整", 502)
    title = v["title"]
    date = re.search(r"(20\d\d)[./年-](\d{1,2})[./月-](\d{1,2})", title)
    short = re.search(r'(?i)kokome\s*(\d{6})(?!\d)',title)
    original = re.search('《([^》]+)》',title)
    try:
        day = dt.date(*map(int,date.groups())) if date else None
        if short:day=dt.date.fromisoformat('20'+short[1][:2]+'-'+short[1][2:4]+'-'+short[1][4:])
    except ValueError:
        day=None
    words = "".join(re.findall(r"[（(]([^()（）]+)[）)]", re.sub("【.*?】|《.*?》", "", title)))
    topics = re.findall(r"(?im)^[ \t]*MC[ \t]*[:：][ \t]*([^\r\n]+)", v.get("desc") or "")
    return dict(
        bvid=b,
        **({"warning": warning} if warning else {}),
        title=original[1] if original else "",
        date=day.isoformat() if day else None,
        special_topics=re.findall("【([^】]+)】", title),
        mc_topic="\n".join(x.strip() for x in topics if not re.match(r"https?://", x.strip())),
        participants=[k for k, ch in zip(MEMBERS, "千茉花等姬") if ch in words],
        parts=[
            dict(page=x["page"], cid=x["cid"], duration_sec=x["duration"], part_title=x["part"])
            for x in v["pages"]
        ],
    )


def part(b, p):
    v = json.loads(one("SELECT parts FROM videos WHERE bvid=%s", (bv(b),))["parts"])
    require(0 < p <= len(v), "分 P 不存在", 404)
    return v[p - 1]


@media.get("/videos/<b>/durations")
def durations(b):
    bv(b)
    existing = part(b, 1)
    limit("duration", 150, 60)
    v = lookup(b)
    old = json.loads(one("SELECT parts FROM videos WHERE bvid=%s FOR UPDATE", (b,))["parts"])
    require(len(v["parts"]) == len(old), "B 站分 P 已发生变化", 409)
    for orig, new in zip(old, v["parts"]):
        require(orig.get("cid", new["cid"]) == new["cid"], "CID 已发生变化", 409)
        orig.update(duration_sec=new["duration_sec"], cid=new["cid"])
    sql("UPDATE videos SET parts=%s WHERE bvid=%s", (dump(old), b))
    return dict(parts=old)


def local(b, p):
    return config.MEDIA_DIR / f"{bv(b)}_P{p}.mp4"


# Only trusted links returned by the Bilibili extractors are accepted.
import logging, secrets, contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin

log = logging.getLogger("kokome.media")


def checked(url):
    if not isinstance(url, str) or any(ord(c) < 32 or c in " \\" for c in url):
        raise Problem("媒体地址格式错误", 502)
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme not in ("http", "https")
        or parsed.username is not None
        or parsed.port not in (None, 443 if parsed.scheme == "https" else 80)
        or not (
            host.endswith((".bilivideo.com", ".bilivideo.cn", ".bilibili.com", ".hdslb.com"))
            or re.fullmatch(r"upos-[a-z0-9-]+\.akamaized\.net", host)
        )
    ):
        raise Problem(f"未支持的媒体节点: {parsed.scheme}://{host}:{parsed.port or (443 if parsed.scheme == 'https' else 80)}", 502)
    return url


def candidates(f):
    primary = f.get("baseUrl") or f.get("base_url") or f.get("url")
    backups = f.get("backupUrl") or f.get("backup_url") or []
    result = []
    for u in [primary, *backups]:
        try:
            value = checked(u)
        except (ValueError, Problem):
            continue
        if value not in result:
            result.append(value)
    return tuple(result)


def play_tracks(data):
    dash = data.get("dash") or {}
    videos = sorted(
        dash.get("video") or [],
        key=lambda v: (
            str(v.get("codecs", "")).startswith("avc1"),
            int(v.get("height") or 0) <= 1080,
            int(v.get("id") or 0),
            int(v.get("bandwidth") or 0),
        ),
        reverse=True,
    )
    audios = sorted(
        dash.get("audio") or [],
        key=lambda a: (str(a.get("codecs", "")).startswith("mp4a"), int(a.get("bandwidth") or 0)),
        reverse=True,
    )
    tracks = []
    for group in [videos, audios]:
        for item in group:
            urls = candidates(item)
            if urls:
                tracks.append(urls)
                break
    if len(tracks) == 2:
        return tuple(tracks)
    combined = data.get("durl") or []
    if len(combined) == 1 and candidates(combined[0]):
        return (candidates(combined[0]),)
    raise Problem("未提供可用的完整音视频轨", 502)


def safe_error(exc):
    if isinstance(exc, Problem):
        return str(exc)
    msg = str(exc)
    match = re.search(r"(?:HTTP(?: Error)? |status code[ :]+)([45]\d\d)", msg, re.I)
    if match:
        return "HTTP " + match[1]
    if "CERTIFICATE_VERIFY_FAILED" in msg:
        return "TLS 证书校验失败"
    if "Requested format" in msg:
        return "缺少可用音视频格式"
    if "timed out" in msg:
        return "连接超时"
    return type(exc).__name__


def fallback(b, p):
    import yt_dlp

    class Quiet:
        def debug(self, *args):
            pass

        warning = error = debug

    options = dict(
        noplaylist=True,
        quiet=True,
        logger=Quiet(),
        socket_timeout=10,
        retries=1,
        extractor_retries=1,
        format="bv[ext=mp4][vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv[ext=mp4]+ba[ext=m4a]",
    )
    with yt_dlp.YoutubeDL(options) as y:
        item = y.extract_info(f"https://www.bilibili.com/video/{bv(b)}?p={p}", download=False)
        require(not item.get("entries"), "未定位到指定分 P", 502)
        tracks = tuple(candidates(f) for f in item.get("requested_formats") or [item])
        require(len(tracks) in (1, 2) and all(tracks), "提取器未返回可用媒体节点", 502)
        return tracks


@functools.lru_cache(128)
def extract(b, p, cid, slot):
    bv(b)
    try:
        if not cid:
            pages = live_info(b, int(time.time() / 600))["pages"]
            cid = next(row["cid"] for row in pages if row["page"] == p)
        r = bili_get(
            "https://api.bilibili.com/x/player/playurl",
            params=dict(bvid=b, cid=int(cid), qn=64, fnval=16, fnver=0, fourk=0),
            timeout=(6, 12),
        )
        require(r.status_code == 200, f"播放接口 HTTP {r.status_code}", 502)
        body = r.json()
        require(body.get("code") == 0, "播放接口返回 " + str(body.get("code")), 502)
        return play_tracks(body["data"])
    except Exception as err:
        why = safe_error(err)
        log.warning("%s P%d B站播放接口 %s", b, p, why)
        if any(token in why for token in ("412", "429", "-352")):
            raise Problem(why + "，请稍后重试", 502) from err
    try:
        return fallback(b, p)
    except Exception as err:
        detail = f"{why}，yt-dlp {safe_error(err)}"
        log.warning("%s P%d %s", b, p, detail)
        raise Problem("取流失败，" + detail, 502) from err


def sources(b, p, info=None):
    return extract(b, p, (info or part(b, p)).get("cid"), int(time.time() / 300))


def fetch(track, span):
    errors = []
    for url in track:
        try:
            for _ in range(4):
                h = dict(HEAD, **{"Accept-Encoding": "identity"})
                if span:
                    h["Range"] = span
                r = requests.get(
                    checked(url), headers=h, stream=True, timeout=(6, 16), allow_redirects=False
                )
                if r.is_redirect:
                    r.close()
                    url = checked(urljoin(url, r.headers["Location"]))
                    continue
                if r.status_code in (200, 206) and not r.headers.get(
                    "Content-Type", ""
                ).lower().startswith(("text/", "application/json")):
                    if not span:
                        return r
                    wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", span)
                    actual = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
                    if r.status_code == 206 and actual and wanted and int(actual[1]) == int(wanted[1]) and (not wanted[2] or int(actual[2]) <= int(wanted[2])) and int(actual[1]) <= int(actual[2]) < int(actual[3]):
                        return r
                r.close()
                raise Problem(f"CDN HTTP {r.status_code}", 502)
            raise Problem("重定向次数过多", 502)
        except (ValueError, Problem, requests.RequestException) as exc:
            errors.append(safe_error(exc))
            log.warning("CDN %s %s", urlsplit(url).hostname, errors[-1])
    raise Problem("媒体节点不可用，" + " / ".join(errors), 502)


@media.get("/source/<b>/<int:p>")
def source(b, p):
    info = part(b, p)
    if local(b, p).is_file():
        return dict(split=False)
    require(config.REMOTE_SYNC, "同步播放未启用", 404)
    limit("source", 50, 60)
    return dict(split=len(sources(b, p, info)) == 2)


@media.get("/stream/<b>/<int:p>/<int:idx>")
def stream(b, p, idx):
    info = part(b, p)
    f = local(b, p)
    if f.is_file():
        require(idx == 0, "无此音轨", 404)
        return send_file(f, conditional=True)
    require(config.REMOTE_SYNC, "同步播放未启用", 404)
    tracks = sources(b, p, info)
    require(0 <= idx < len(tracks))
    span = request.headers.get("Range")
    if span:
        require(re.fullmatch(r"bytes=(?:\d+-\d*|-\d+)", span), "无效播放范围", 416)
    # Probe with a bounded range: some CDN nodes cap open-ended requests.
    track = tracks[idx]
    with fetch(track, "bytes=0-0") as probe:
        cr = re.fullmatch(r"bytes 0-0/(\d+)", probe.headers.get("Content-Range", ""))
        require(probe.status_code == 206 and cr, "媒体节点不支持随机访问", 502)
        total = int(cr[1])
    start, end = 0, total - 1
    if span:
        left, right = span[6:].split("-", 1)
        if left:
            start = int(left)
            if right:
                end = min(end, int(right))
        else:
            start = max(0, total - int(right))
        if start > end or start >= total:
            return Response(status=416, headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"})
    headers = {"Content-Length": str(end - start + 1), "Accept-Ranges": "bytes", "X-Accel-Buffering": "no"}
    if span:
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"
    mime = "audio/mp4" if idx else "video/mp4"
    if request.method == "HEAD":
        return Response(status=206 if span else 200, headers=headers, mimetype=mime)

    def segment(pos):
        stop = min(end, pos + 2 * 1024 * 1024 - 1)
        r = fetch(track, f"bytes={pos}-{stop}")
        match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
        if not (r.status_code == 206 and match and int(match[1]) == pos and pos <= int(match[2]) <= stop and int(match[3]) == total):
            r.close()
            raise Problem("媒体节点返回范围不符", 502)
        return r, int(match[2]) + 1

    first, next_pos = segment(start)
    def chunks():
        pos, r, target = start, first, next_pos
        try:
            while True:
                with r:
                    for block in r.iter_content(64 * 1024):
                        pos += len(block)
                        if pos > target:
                            raise IOError("CDN range overflow")
                        yield block
                if pos != target:
                    raise IOError("CDN range truncated")
                if pos > end:
                    break
                r, target = segment(pos)
        finally:
            r.close()
    response = Response(chunks(), status=206 if span else 200, mimetype=mime, headers=headers)
    response.call_on_close(first.close)
    return response


@contextlib.contextmanager
def relay(tracks):
    """Give FFmpeg seekable local URLs. Forward bounded byte ranges and verify all CDN redirects."""
    token = secrets.token_hex(16)
    paths = {f"/{token}/{i}.mp4": track for i, track in enumerate(tracks)}
    faults = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path not in paths:
                return self.send_error(404)
            m = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", "bytes=0-"))
            if not m:
                return self.send_error(416)
            start = int(m[1])
            end = int(m[2]) if m[2] else None
            sent = False
            try:
                while end is None or start <= end:
                    stop = start + 1024 * 1024 - 1
                    if end is not None:
                        stop = min(stop, end)
                    with fetch(paths[self.path], f"bytes={start}-{stop}") as r:
                        cr = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", ""))
                        require(
                            r.status_code == 206
                            and cr
                            and int(cr[1]) == start
                            and start <= int(cr[2]) <= stop,
                            "节点未返回指定媒体范围",
                            502,
                        )
                        if not sent:
                            total = int(cr[3])
                            end = min(end, total - 1) if end is not None else total - 1
                            self.send_response(206)
                            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                            self.send_header("Content-Length", str(end - start + 1))
                            self.send_header("Content-Type", "video/mp4")
                            self.send_header("Accept-Ranges", "bytes")
                            self.end_headers()
                            sent = True
                        for block in r.iter_content(32768):
                            self.wfile.write(block)
                            start += len(block)
                        require(start == int(cr[2]) + 1, "节点返回的媒体长度不符", 502)
            except (BrokenPipeError, ConnectionResetError):
                return
            except (Problem, requests.RequestException) as err:
                faults.append(safe_error(err))
                if not sent:
                    self.send_error(502)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        t = threading.Thread(target=http.serve_forever, args=(0.1,), daemon=True)
        t.start()
        try:
            yield [f"http://127.0.0.1:{http.server_port}{path}" for path in paths]
        except Problem as err:
            if faults:
                raise Problem("切片取流失败，" + faults[-1], 502) from err
            raise
        finally:
            http.shutdown()
            t.join()


def make_clip(b, p, info, start, dest, duration):
    file = local(b, p)
    if file.is_file():
        return cut([str(file)], start, dest, duration)
    with relay(sources(b, p, info)) as urls:
        cut(urls, start, dest, duration)


def cut(urls, s, dest, duration):
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y"]
    for url in urls:
        if url.startswith("http://127.0.0.1:"):
            cmd += ["-rw_timeout", "55000000"]
        cmd += ["-ss", str(s), "-i", url]
    cmd += [
        "-t",
        str(duration),
        "-map",
        "0:v:0",
        "-map",
        ("1:a:0" if len(urls) == 2 else "0:a:0?"),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-threads",
        "2",
        "-crf",
        "21",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        dest,
    ]
    try:
        subprocess.run(cmd, check=True, timeout=240, stderr=subprocess.PIPE)
        length = float(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", dest],
                timeout=10,
            )
        )
        require(abs(length - duration) < 0.6, "切片时长不符", 502)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        if isinstance(exc, FileNotFoundError):
            raise Problem("服务器找不到 " + str(exc.filename), 502) from exc
        if isinstance(exc, subprocess.TimeoutExpired):
            raise Problem("服务器切片超时", 504) from exc
        reason = re.sub(
            r"https?://\S+", "[stream]", (getattr(exc, "stderr", None) or b"").decode("utf8", "replace")
        )
        log.warning("FFmpeg %s %s", type(exc).__name__, reason[:450])
        raise Problem("FFmpeg 切片失败，请查看服务日志", 502) from exc


@media.post("/clips/<b>/<int:p>")
def clip(b, p):
    limit("clips", 8, 600)
    info = part(b, p)
    body = request.get_json()
    s = number(body["start"])
    end = number(body["end"])
    require(
        0.5 <= end - s <= config.CLIP_LIMIT and end <= float(info.get("duration_sec") or 864000) + 0.1,
        f"切片长度须在 0.5 至 {config.CLIP_LIMIT} 秒内且不能超过分 P",
    )
    require(slots.acquire(blocking=False), "正在处理其他切片", 429)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "clip.mp4")
            make_clip(b, p, info, s, dest, end - s)
            f = open(dest, "rb")

            def chunks():
                try:
                    while block := f.read(1024 * 512):
                        yield block
                finally:
                    f.close()

            res = Response(
                chunks(),
                mimetype="video/mp4",
                headers={
                    "Content-Disposition": f'attachment; filename="{b}_P{p}_{s}-{end}.mp4"',
                    "Content-Length": str(os.stat(dest).st_size),
                },
            )
            res.call_on_close(f.close)
            return res
    finally:
        slots.release()
