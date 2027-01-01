import re, json, os, subprocess as sp, time, datetime as dt, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
D = ROOT / "data"
M = ROOT / "models"


def read(p, default=None):
    return json.loads(p.read_text("utf-8-sig")) if p.exists() else default


def save(p, obj):
    p.parent.mkdir(exist_ok=True, parents=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), "utf8"
    )
    tmp.replace(p)


cfg = read(ROOT / "settings.json")
C = cfg["collections"]
members = cfg["members"]
BV = r"BV[0-9A-Za-z]{10}"


def parse(title, desc, c):
    _, typ, host = C[c]
    date = None
    warn = []
    m = re.search(r"(20\d\d)[./年-](\d{1,2})[./月-](\d{1,2})", title)
    if m:
        try:
            date = dt.date(*map(int, m.groups())).isoformat()
        except ValueError:
            pass
    if not date:
        warn.append("日期缺失或错误")
    ids = []
    # 只在圆括号中按单字匹配所有历史成员。顺序取首次出现位置。
    aliases = {v[1]: k for k, v in members.items()}
    outside_special = re.sub(r"【.*?】|\[.*?\]", "", title)
    for note in re.findall(r"[(（]([^()（）]+)[)）]", outside_special):
        ids.extend(aliases[ch] for ch in note if ch in aliases)
    if host and host not in ids:
        ids.insert(0, host)
    topics = re.findall(r"(?im)^[ \t]*MC[ \t]*[：:][ \t]*([^\r\n]*)", desc)
    return dict(
        type=typ,
        host=host,
        participants=list(dict.fromkeys(ids)) or None,
        date=date,
        start_time=None,
        end_time=None,
        timezone="Asia/Shanghai",
        title=None,
        notes=None,
        mc_topic="\n".join(x.strip() for x in topics if x.strip()) or None,
        special_events=[
            s.strip()
            for pair in re.findall(r"【([^】]+)】|\[([^\]]+)\]", title)
            for s in pair
            if s.strip()
        ],
        warnings=warn,
    )


def get(path, **params):
    import requests, http.cookiejar

    jar = http.cookiejar.MozillaCookieJar(str(ROOT / "cookies.txt"))
    if (ROOT / "cookies.txt").exists():
        jar.load(ignore_discard=True)
    time.sleep(1)
    r = requests.get(
        "https://api.bilibili.com/x/" + path,
        params=params,
        cookies=jar,
        timeout=25,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Referer": f"https://space.bilibili.com/{cfg['uid']}/",
        },
    )
    r.raise_for_status()
    j = r.json()
    if j["code"]:
        raise RuntimeError(
            f"B站 {j['code']} {j.get('message')}，请检查登录态或稍后重试"
        )
    return j["data"]


def listing(c):
    seen = set()
    for pn in range(1, 10001):
        x = get(
            "polymer/web-space/seasons_archives_list",
            mid=cfg["uid"],
            season_id=c,
            page_num=pn,
            page_size=30,
            sort_reverse="false",
        )
        total = int(
            (x.get("page") or {}).get("total")
            or (x.get("meta") or {}).get("total")
            or 0
        )
        rows = x["archives"]
        if not rows:
            if not seen or len(seen) < total:
                raise ValueError(f"合集不完整 {len(seen)}/{total}")
            return
        before = len(seen)
        for row in rows:
            b = row["bvid"]
            if b not in seen:
                seen.add(b)
                yield b
        if total and len(seen) >= total:
            return
        if before == len(seen):
            raise ValueError("分页重复")


def register(b, c, refresh=False):
    assert re.fullmatch(BV, b) and c in C
    p = D / "source" / f"{b}.json"
    raw = read(p)
    if refresh or not raw:
        x = get("web-interface/view", bvid=b)
        if x["bvid"] != b or not x["pages"]:
            raise ValueError(b)
        raw = dict(collections=(raw or {}).get("collections", []), view=x)
    if c not in raw["collections"]:
        raw["collections"].append(c)
    save(p, raw)
    return event(raw)


def event(raw):
    x = raw["view"]
    b = x["bvid"]
    cs = raw["collections"]
    meta = parse(x["title"], x.get("desc") or "", cs[0])
    if len(cs) > 1:
        meta["warnings"].append("跨合集，核对类型及主持成员")
    if x["owner"]["mid"] != cfg["uid"]:
        meta["warnings"].append("UP主不同")
    patch = D / "edits" / f"{b}.json"
    if not patch.exists():
        save(patch, {})
    meta.update(read(patch, {}))
    return dict(
        bvid=b,
        collections=cs,
        live=meta,
        bilibili=dict(
            url="https://www.bilibili.com/video/" + b,
            aid=x["aid"],
            title=x["title"],
            description=x.get("desc"),
            cover=x.get("pic"),
            owner=x["owner"],
            pub_ts=x["pubdate"],
        ),
        parts=[
            dict(
                page=i["page"],
                cid=i["cid"],
                part_title=i["part"],
                duration_sec=i["duration"],
                url=f"https://www.bilibili.com/video/{b}?p={i['page']}",
            )
            for i in x["pages"]
        ],
    )


def catalog():
    a = [event(read(p)) for p in sorted((D / "source").glob("BV*.json"))]
    a.sort(key=lambda e: e["live"]["date"] or "", reverse=True)
    save(D / "catalog.json", a)
    print(
        len(a),
        "场",
        sum(len(e["parts"]) for e in a),
        "P",
        round(sum(p["duration_sec"] for e in a for p in e["parts"]) / 3600, 2),
        "小时",
    )
    return a


def key(e, p):
    return f"{e['bvid']}_P{p['page']}_{p['cid']}"


def audio(e, p):
    return D / "audio" / C[e["collections"][0]][0] / (key(e, p) + ".m4a")


def download(e, p, *, destination=None):
    import yt_dlp

    f = destination or audio(e, p)
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists():
        try:
            validate_audio(f, p)
            return "cached"
        except (ValueError, sp.CalledProcessError):
            bad = f.with_suffix(f".{time.time_ns()}.check")
            f.replace(bad)
            print("已隔离损坏或时长不符的旧文件", bad)
    opts = dict(
        format="bestaudio[ext=m4a]/bestaudio",
        noplaylist=True,
        outtmpl=str(f.with_suffix("")) + ".%(ext)s",
        retries=3,
        fragment_retries=3,
        socket_timeout=30,
        skip_unavailable_fragments=False,
        noprogress=not sys.stdout.isatty(),
        continuedl=True,
        postprocessors=[dict(key="FFmpegExtractAudio", preferredcodec="m4a")],
    )
    if (ROOT / "cookies.txt").exists():
        opts["cookiefile"] = str(ROOT / "cookies.txt")
    with yt_dlp.YoutubeDL(opts) as y:
        if y.download([p["url"]]):
            raise RuntimeError("下载失败")
    try:
        validate_audio(f, p)
    except (ValueError, sp.CalledProcessError):
        if f.exists():
            f.replace(f.with_suffix(f".{time.time_ns()}.check"))
        raise
    return "downloaded"


def validate_audio(f, p):
    import math

    info = json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name",
                "-of",
                "json",
                str(f),
            ],
            timeout=60,
        )
    )
    kinds = [s.get("codec_type") for s in info.get("streams", [])]
    if "audio" not in kinds or "video" in kinds:
        raise ValueError("文件不是独立音轨")
    dur = float(info.get("format", {}).get("duration", "0"))
    if (
        not math.isfinite(dur)
        or dur <= 0
        or abs(dur - p["duration_sec"]) > max(2, dur * 0.01)
    ):
        raise ValueError(f"音轨时长 {dur:.1f}s 与分P {p['duration_sec']}s 不符")
    return dur


def pcm(path, t, n):
    import numpy as np

    a = sp.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(t),
            "-i",
            str(path),
            "-t",
            str(n),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "-",
        ]
    )
    return np.frombuffer(a, dtype="<i2").astype("float32") / 32768
