import asyncio
import json
import aiohttp
import recording_config as cfg
from core import bv, require


def submit(paths, v, report):
    from biliup.plugins.bili_webup import BiliBili, Data

    cookies = json.loads(cfg.COOKIES.read_text("utf-8-sig"))
    video = Data()
    video.title = v["headline"]
    video.desc = v["desc"]
    video.tid = v["tid"]
    video.set_tag(v["tags"])
    video.copyright = 2
    video.source = v["source"]

    def log(msg):
        report(msg, status.get("progress", 0))

    status = {}
    sizes = [p.stat().st_size for p in paths]
    total = max(1, sum(sizes))
    done = 0

    async def upload_chunks(params, file, chunk_size, afunc, tasks=3):
        nonlocal done
        file.seek(0)
        index = 0

        async def send():
            nonlocal done, index
            while True:
                chunk = file.read(chunk_size)
                if not chunk:
                    return
                n = index
                index += 1
                args = dict(
                    params,
                    chunk=n,
                    size=len(chunk),
                    partNumber=n + 1,
                    start=n * chunk_size,
                    end=n * chunk_size + len(chunk),
                )
                for attempt in range(10):
                    try:
                        await afunc(client, chunk, args.copy())
                        done += len(chunk)
                        pct = min(94, int(done * 94 / total))
                        if pct != status.get("progress"):
                            status["progress"] = pct
                            report(status.get("current_file", "上传中"), pct)
                        break
                    except (asyncio.TimeoutError, aiohttp.ClientError):
                        if attempt == 9:
                            raise
                        log(f"分块 {n + 1} 正在重试，第 {attempt + 1} 次")
                        await asyncio.sleep(min(2**attempt, 30))

        timeout = aiohttp.ClientTimeout(total=600, connect=30, sock_read=120)
        async with aiohttp.ClientSession(timeout=timeout) as client:
            await asyncio.gather(*(send() for _ in range(tasks)))

    if "cookie_info" not in cookies:
        cookies = {
            "cookie_info": {
                "cookies": [
                    dict(name=k, value=v) for k, v in cookies.get("cookies", {}).items()
                ]
            }
        }
    with BiliBili(video) as bili:
        # 仅替换当前实例的分片上传方法，避免影响录播和其他投稿任务。
        bili._upload = upload_chunks
        bili.login_by_cookies(cookies)
        log("B站登录验证成功")
        for i, (p, label) in enumerate(zip(paths, v["labels"]), 1):
            status.update(
                stage="uploading", current_file=f"P{i}/{len(paths)} · {label}"
            )
            log(f"上传 P{i}「{label}」 · {p.name}")
            part = bili.upload_file(str(p), lines="alia", tasks=3)
            if not isinstance(part, dict) or not part.get("filename"):
                raise ValueError(f"P{i} 未返回上传结果，未提交稿件")
            video.append(dict(part, title=label))
            done = sum(sizes[:i])
            status["progress"] = int(done * 94 / total)
            log(f"P{i} 上传完成")
        status.update(stage="submitting", progress=95)
        log("正在提交一份稿件")
        ret = bili.submit()
        if not ret or ret.get("code") != 0:
            raise ValueError((ret or {}).get("message") or "投稿失败")
        bvid = (ret.get("data") or {}).get("bvid", "")
        require(bvid, "投稿已提交但未返回 BV，请核查创作中心，勿重复投稿")
        return bv(bvid)
