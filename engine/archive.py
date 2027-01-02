import json, subprocess as sp, time, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent
D = BASE / "work"
M = BASE / "models"


def read(p, default=None):
    return json.loads(p.read_text("utf-8-sig")) if p.exists() else default


def save(p, obj):
    p.parent.mkdir(exist_ok=True, parents=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), "utf8")
    tmp.replace(p)


cfg = {"uid": 3493292834556007, "aligner_cpu": False}
cfg["aligner_cpu"] = read(BASE / "config.json", {}).get("aligner_cpu", False)
C = {}
BV = r"BV[0-9A-Za-z]{10}"


def audio(e, p):
    return D / "audio" / (key(e, p) + ".m4a")


def get(path, **params):
    import requests, http.cookiejar

    jar = http.cookiejar.MozillaCookieJar(str(BASE / "cookies.txt"))
    if (BASE / "cookies.txt").exists():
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
    if r.status_code == 412:
        raise RuntimeError("B站资料接口返回 HTTP 412。请核对 cookies.txt 或稍后重试，已完成的分P会保留。")
    r.raise_for_status()
    j = r.json()
    if j["code"]:
        raise RuntimeError(f"B站 {j['code']} {j.get('message')}，请检查登录态或稍后重试")
    return j["data"]


def key(e, p):
    return f"{e['bvid']}_P{p['page']}_{p['cid']}"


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
    if (BASE / "cookies.txt").exists():
        opts["cookiefile"] = str(BASE / "cookies.txt")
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
    if not math.isfinite(dur) or dur <= 0 or abs(dur - p["duration_sec"]) > max(2, dur * 0.01):
        raise ValueError(f"音轨时长 {dur:.1f}s 与分P {p['duration_sec']}s 不符")
    return dur
