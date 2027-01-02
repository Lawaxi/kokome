"""KOKOME 增量字幕工具，运行于原 jxmn 环境。"""

import sys, os, shutil, json, re, time
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "engine"))
os.environ.pop("JXMN_CAMERA_WORKER", None)
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
import archive as a
import exchange231 as x
from video_admin import IDS
from unattended import awake, short_error
from setup_dual import digest, FILES
from k221 import save

WORK = a.D
TASKS = WORK / "tasks"
OUT = WORK / "subtitles"
BACKUP = WORK / "backup"
MODELS = ["Qwen3-ASR-1.7B", "Qwen3-ForcedAligner-0.6B", "Nemotron-3-Diarization"]
PEOPLE = {"possible_missing_participant", "participant_unheard", "check_other", "camera_unavailable"}
NAMES = {i: n for n, i in IDS.items()}


@contextmanager
def lock():
    with open(ROOT / ".running", "a+b") as fp:
        if fp.tell() == 0:
            fp.write(b"0")
            fp.flush()
        fp.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("已有一个程序在运行，请先关闭它。") from None
        yield


def website():
    import requests

    cfg = a.read(ROOT / "config.json", a.read(ROOT / "config.example.json"))
    host = cfg["website"].strip().rstrip("/")
    u = urlsplit(host)
    if u.scheme != "https" or not u.hostname or u.username or u.query or u.fragment:
        raise ValueError("website 请使用 HTTPS 站点地址")
    with requests.Session() as s:

        def call(path, body=None, csrf=None):
            r = s.request(
                "GET" if body is None else "POST",
                host + "/api/" + path,
                json=body,
                headers={"X-CSRF-Token": csrf} if csrf else {},
                timeout=(12, 45),
                allow_redirects=False,
            )
            if r.status_code != 200:
                raise RuntimeError(f"网站 {path} 返回 {r.status_code}，请检查网址、账号和权限")
            return r.json()

        user = cfg.get("username", "").strip()
        pw = cfg.get("password", "")
        if user or pw:
            if not (user and pw):
                raise ValueError("用户名和密码须一起填写或一起留空")
            session = call("session")
            if not call("login", dict(username=user, password=pw), session["csrf"]).get("user"):
                raise ValueError("网站未确认登录")
        return parse(call("videos"), True)


def parse(doc, online=False):
    if isinstance(doc, dict):
        if doc.get("schema", x.VIDEOS) != x.VIDEOS:
            raise ValueError("请使用网站导出的 videos.json")
        doc = doc.get("items") if online else doc.get("videos", doc.get("items", [doc]))
    if not isinstance(doc, list):
        raise ValueError("没有视频列表")
    seen = set()
    rows = []
    for row in doc:
        if not isinstance(row, dict):
            raise ValueError("视频记录无效")
        if online or "has_subtitles" in row:
            if type(row.get("has_subtitles")) != bool:
                raise ValueError("无法确定网站字幕状态，已停止")
            if row["has_subtitles"]:
                continue
        v = dict(row)
        bv = x.check_bv(v["bvid"])
        if bv in seen:
            raise ValueError("重复 BV " + bv)
        seen.add(bv)
        for k in ("has_subtitles", "revision"):
            v.pop(k, None)
        v["category"] = v.get("category") or (v.get("categories") or ["other"])[0]
        v["participants"] = v.get("participants") or []
        v.setdefault("has_other", None)
        v["title"] = v.get("title") or ""
        v["parts"] = sorted(v["parts"], key=lambda p: p["page"])
        for i, p in enumerate(v["parts"], 1):
            if p["page"] != i or (
                p.get("cid") is not None and not re.fullmatch("[1-9][0-9]*", str(p["cid"]))
            ):
                raise ValueError(bv + " 分P序号或 CID 有误")
            p.setdefault("part_title", "")
        x.validate(v)
        rows.append(v)
    return rows


def task_path(bv):
    return TASKS / (x.check_bv(bv) + ".json")


def output(bv):
    return OUT / (x.check_bv(bv) + ".json")


def store(t):
    save(task_path(t["video"]["bvid"]), t)


def archive(t):
    bv = t["video"]["bvid"]
    path = output(bv)
    if path.exists():
        home = BACKUP / bv / str(time.time_ns())
        save(home / "metadata.json", t)
        path.replace(home / path.name)
    t.pop("complete", None)
    t["checked"] = False


def add(rows):
    ids = []
    for v in rows:
        bv = v["bvid"]
        old = a.read(task_path(bv))
        if old and old["original"] != v and old["video"] != v:
            if old["original"] != old["video"]:
                ans = input(
                    f"{bv} 来源和本地资料都已变化。输入 1 使用新资料，2 保留本地，回车跳过 > "
                ).strip()
                if ans == "2":
                    ids.append(bv)
                    continue
                if ans != "1":
                    continue
            archive(old)
            old = None
        if not old:
            store(dict(video=v, original=v, issues=[], checked=False))
        elif old["video"] == v and old["original"] != v:
            old["original"] = v
            store(old)
        ids.append(bv)
    return ids


def revise(t, v):
    x.validate(v, True)
    bv = v["bvid"]
    if t["video"] != v:
        archive(t)
        t.update(video=v, issues=[], error="", pending=True)
        store(t)
        save(WORK / "metadata" / (bv + ".json"), dict(schema=x.VIDEOS, videos=[v]))


def done(t):
    p = output(t["video"]["bvid"])
    return bool(t.get("complete") and p.is_file() and digest(p) == t["complete"])


def inspect_assets(seven=False):
    from voicebank import load

    for name in MODELS:
        if not (a.M / name / "config.json").is_file():
            raise FileNotFoundError("缺少模型目录或 config.json：" + name)
    for name in FILES:
        f = a.M / "jxmn-dual" / name
        if not f.is_file() or not f.stat().st_size:
            raise FileNotFoundError(str(f))
    load(seven)


def prepare(seven):
    import setup_dual, vad25, multi_lab
    from importlib.util import find_spec

    for tool in ["ffprobe", "ffmpeg"]:
        if not shutil.which(tool):
            raise RuntimeError("找不到 " + tool)
    for mod in ["torch", "qwen_asr", "yt_dlp", "requests", "numpy"]:
        if not find_spec(mod):
            raise RuntimeError("请使用原 jxmn 环境，缺少 " + mod)
    multi_lab.environment("nemotron")
    inspect_assets(seven)
    setup_dual.ensure_runtime()
    vad25.prepare()


def run(ids, force=False):
    import bank230

    with awake():
        for i, bv in enumerate(ids, 1):
            t = a.read(task_path(bv))
            v = t["video"]
            print(f"[{i}/{len(ids)}] {bv}", flush=True)
            if not force and done(t):
                print("已有完整字幕，跳过")
                continue
            try:
                x.validate(v, True)
                prepare("camera" in v["participants"] and bank230.seven().is_file())
                item = x.recognize(v, refresh=force)
                archive(t)
                save(output(bv), dict(schema=x.SUBS, visibility="admin", subtitle_sets=[item]))
                t.update(
                    complete=digest(output(bv)),
                    issues=item["issues"],
                    checked=False,
                    pending=False,
                    error="",
                    counts={
                        n: sum(n in r["speaker_ids"] for p in item["parts"] for r in p["rows"])
                        for n in v["participants"]
                    },
                )
                store(t)
                print("已生成", output(bv))
                for issue in t["issues"]:
                    print("＊", issue["message"])
            except Exception as exc:
                page = getattr(exc, "jxmn_page", None)
                t["error"] = (f"P{page} " if page else "") + short_error(exc)
                store(t)
                print("本场未完成：", t["error"])
                if isinstance(exc, (ImportError, FileNotFoundError)) or "412" in str(exc):
                    break


def clear():
    if not WORK.exists():
        print("没有本地记录")
        return
    if WORK.is_symlink() or WORK.resolve() != ROOT / "work" or not (WORK / ".jxmn-local").is_file():
        raise ValueError("work 不是本程序创建的目录，拒绝清空")
    print(
        f"将删除 {len(list(TASKS.glob('*.json')))} 场本地记录、全部音频、缓存、备份及 {len(list(OUT.glob('*.json')))} 份字幕。"
    )
    if input("确认已经上传或另存？输入 CLEAR 删除 > ").strip() == "CLEAR":
        shutil.rmtree(WORK)
        print("已清空，模型、声纹、配置和输入文件保留。")


def initialize():
    if not WORK.exists():
        WORK.mkdir()
        (WORK / ".jxmn-local").touch()
    if WORK.is_symlink() or WORK.resolve() != ROOT / "work" or not (WORK / ".jxmn-local").is_file():
        raise ValueError("请先移走现有非程序 work 目录")


def migrate():
    from voicebank import migrate as migrate_bank

    old = Path(input("旧项目根目录（如 C:\\jxmn）> ").strip().strip('"')).resolve()
    if old == ROOT or ROOT.is_relative_to(old / "models"):
        raise ValueError("请将新程序放到独立目录")
    if (ROOT / "bank" / "six" / "jxmn_dual.npz").exists() and input(
        "本目录已有声纹库，输入 YES 确认更新 > "
    ).strip() != "YES":
        return
    migrate_bank(old)
    a.M.mkdir(exist_ok=True)
    from setup_dual import RUNTIME
    from vad25 import LIB

    for dst in (RUNTIME, LIB):
        source = old / dst.relative_to(ROOT)
        if not dst.exists() and (source / "ready").is_file():
            print("复制匹配当前 Python 版本的运行库", dst.parent.name)
            temp = dst.with_name(dst.name + ".incoming")
            shutil.copytree(source, temp, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
            temp.rename(dst)
    for n in MODELS:
        dest = a.M / n
        if not dest.exists():
            print("复制", n, flush=True)
            tmp = a.M / (n + ".incoming")
            shutil.copytree(
                old / "models" / n,
                tmp,
                ignore=shutil.ignore_patterns(".cache", "__pycache__"),
                dirs_exist_ok=True,
            )
            tmp.rename(dest)
    for n in FILES:
        dest = a.M / "jxmn-dual" / n
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copy2(old / "models" / "jxmn-dual" / n, dest)
    inspect_assets()
    print("迁入完成。原有模型目录未覆盖。")


def choose(ids):
    for i, bv in enumerate(ids, 1):
        t = a.read(task_path(bv))
        v = t["video"]
        print(
            i,
            bv,
            v.get("date") or "",
            v["title"] or v["parts"][0]["part_title"],
            len(v["parts"]),
            "P",
            "已完成" if done(t) else "待处理",
        )
    s = input("序号或 BV（多个用空格分隔），回车依次全部，Q 返回 > ").strip()
    if s.lower() == "q":
        return []
    if not s:
        return ids
    selected = []
    for word in re.split(r"[ ,，、]+", s):
        bv = ids[int(word) - 1] if word.isdecimal() and 1 <= int(word) <= len(ids) else word
        if bv not in ids:
            raise ValueError("没有此视频 " + word)
        if bv not in selected:
            selected.append(bv)
    return selected


def menu():
    while True:
        try:
            print(
                "\nKOKOME · 新增录播字幕\n1 网站未配字幕   2 读取 videos.json   3 复核 / 续跑   4 清空记录   5 迁入旧模型和声纹   0 退出"
            )
            op = input("> ").strip()
            if op == "0":
                return
            if op == "4":
                clear()
                continue
            if op == "5":
                migrate()
                continue
            if op not in ("1", "2", "3"):
                continue
            initialize()
            if op == "3":
                from review import review

                ids = review(sys.modules[__name__])
            else:
                if op == "1":
                    rows = website()
                else:
                    path = input("拖入 JSON 或回车读取程序目录的 videos.json > ").strip().strip('"')
                    path = Path(path) if path else ROOT / "videos.json"
                    if path.resolve().is_relative_to(WORK):
                        raise ValueError("请把输入 JSON 放在 work 外，避免清理时误删")
                    if not path.is_file():
                        raise FileNotFoundError(str(path))
                    rows = parse(a.read(path))
                if not rows:
                    print("没有待识别的视频")
                    continue
                ids = choose(add(rows))
            if ids:
                run(ids)
                print("可用 3 核对资料和提示。字幕目录：", OUT)
        except EOFError:
            return
        except KeyboardInterrupt:
            print("\n已停止。可用 3 续跑。")
        except Exception as exc:
            print("未完成：", short_error(exc))


if __name__ == "__main__":
    if not (ROOT / "config.json").exists():
        shutil.copyfile(ROOT / "config.example.json", ROOT / "config.json")
    with lock():
        menu()
