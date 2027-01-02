import time, sys, subprocess, os
import archive as a
import bank230
import pcm230
import k221 as k
from video_admin import IDS
from setup_dual import digest

FAST = a.D / "audio"
ROOT = a.ROOT


def metadata(bv, formal=False, provided=None):
    m = provided
    if not m or not m.get("reviewed") or type(m.get("has_other")) is not bool or not m.get("participants"):
        raise ValueError(f"{bv} 缺少已审核的出席名单或陌生人设置，请复核资料")
    names = {v: n for n, v in IDS.items()}
    has_camera = "camera" in m["participants"]
    use_camera = formal and has_camera and bank230.seven().is_file()
    if formal and has_camera and not use_camera:
        print(bv, "摄像头七人库尚未建立，暂按其他处理。迁入七人库后重跑此场。")
    allowed = [names[x] for x in m["participants"] if names[x] in k.LABELS or (use_camera and x == "camera")]
    if not allowed:
        raise ValueError("没有当前声纹库支持的成员")
    return m, allowed, bool(m["has_other"] or (has_camera and not use_camera))


def parts(bv, expected=None):
    path = a.D / "source" / f"{bv}.json"
    view = a.read(path)
    if view and expected:
        cached = [(p["page"], str(p["cid"])) for p in view["pages"]]
        supplied = [(p["page"], str(p.get("cid"))) for p in expected]
        if supplied != cached:
            view = None
    if not view:
        reply = a.get("web-interface/view", bvid=bv)
        if (
            reply["bvid"] != bv
            or not reply["pages"]
            or any(
                type(p["cid"]) is not int or p["cid"] <= 0 or p["page"] != i
                for i, p in enumerate(reply["pages"], 1)
            )
        ):
            raise ValueError("B站返回的分P信息不完整")
        view = dict(
            bvid=bv,
            title=reply["title"],
            pages=[{k: p[k] for k in ("page", "cid", "duration", "part")} for p in reply["pages"]],
        )
        a.save(path, view)
    if view["bvid"] != bv:
        raise ValueError("BV 不符")
    return view, [
        dict(
            page=p["page"],
            cid=p["cid"],
            duration_sec=p["duration"],
            part_title=p["part"],
            url=f"https://www.bilibili.com/video/{bv}?p={p['page']}",
        )
        for p in view["pages"]
    ]


def media(bv, p, root=None):
    e = dict(bvid=bv)
    path = a.audio(e, p)
    print(a.key(e, p), a.download(e, p), flush=True)
    return path


def run_part(
    bv,
    view,
    p,
    allowed,
    guest,
    bank,
    trial=None,
    *,
    fast=False,
    release_dir=None,
    release_event=None,
    release_audio=None,
):
    import migration as m
    from zj.terms28 import context
    from multi_lab import environment

    t = time.perf_counter()
    audio = release_audio
    download = time.perf_counter() - t
    folder = release_dir
    folder.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    wav = folder / "source.wav"
    # Extract the independent Bilibili audio track.
    dur, pcm, pcm_check = pcm230.decode(audio, wav, p, bv, m.convert, k.wav_info)
    prepare = time.perf_counter() - t
    ref = dict(key=a.key({"bvid": bv}, p), start=0, end=dur, pcm_hash=pcm)
    event = release_event or dict(bvid=bv, bilibili=dict(title=view["title"]))
    job = folder / "asr.json"
    official_sec = 0.0
    payload = dict(wav=str(wav), ref=ref, event=event)

    payload.update(batch=4, profile="fast227", official_requested=False, official=[])
    cmd = [sys.executable, str(ROOT / "speed225.py"), str(job)]
    payload["prompt"] = context(event, p, m.CONTEXT)
    if release_dir is not None:
        from exchange231 import prompt, TERMS

        payload["prompt"] = prompt(payload["prompt"])
        cfg_file = ROOT / "config" / "hotwords.json"
        print("Qwen 热词文件", cfg_file if cfg_file.is_file() else "缺失，使用内置提示词", flush=True)
        print("本 P 转写热词", payload["prompt"], flush=True)
    k.save(job, payload)

    from qwen_memory import execute

    t = time.perf_counter()
    execute(cmd)
    asr = time.perf_counter() - t
    asr_out = a.read(job.with_suffix(".out"))
    ref["rows"] = asr_out["rows"]
    t = time.perf_counter()
    raw = folder / "nem.json"
    subprocess.run(
        environment("nemotron") + [str(ROOT / "multi_model_worker.py"), "nemotron", str(wav), str(raw)],
        check=True,
    )
    nem = time.perf_counter() - t
    task = folder / "voice.json"
    k.save(task, [dict(wav=str(wav), ref=ref, raw=a.read(raw), full_only=True)])
    use_camera = release_dir is not None and "摄像头" in allowed
    bank_path = bank230.seven() if use_camera else k.BANK
    labels = k.LABELS + (["摄像头"] if use_camera else [])
    t = time.perf_counter()
    subprocess.run(
        [sys.executable, str(ROOT / "k219.py"), "worker", str(task)],
        check=True,
        env=dict(
            os.environ,
            JXMN_CAMERA_WORKER="1" if use_camera else "0",
            OPENBLAS_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
        ),
    )
    data = a.read(task.with_suffix(".out"))
    voice = time.perf_counter() - t
    if data["bank"] != bank or digest(bank_path) != bank or data["labels"] != labels:
        raise ValueError("声纹库发生变化")
    lane = data["sources"][0]["lanes"]["full"]
    t = time.perf_counter()
    if release_dir is not None:
        if data["sources"][0]["key"] != ref["key"]:
            raise ValueError("分 P 声纹结果与输入不符")
        return dict(
            duration=dur,
            pcm_hash=pcm,
            pcm_check=pcm_check,
            lane=lane,
            asr_rows=asr_out["rows"],
            asr_detail=dict(asr_out.get("detail") or {}, asr_terms=TERMS),
            timing=dict(download=download, prepare=prepare, asr=asr, nemotron=nem, voice=voice),
        )
