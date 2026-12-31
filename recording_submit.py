import asyncio
import json
import threading
import aiohttp
import recording_config as cfg


def submit(paths, v, report):
    title, tags, tid, desc, source, part_titles = (
        v["headline"], v["tags"], v["tid"], v["desc"], v["source"], v["labels"]
    )
    with open(cfg.COOKIES) as f:
        cookies = json.load(f)
    status = dict(stage="queued", progress=0, msg="", bvid="", log=[])
    # Keep the reference's ordinary in-memory progress state. Persist progress
    # independently of the upload coroutine, never on every uploaded chunk.
    stop = threading.Event()
    mutex = threading.Lock()
    last = ["准备中"]
    def log(msg):
        print(msg, flush=True)
        with mutex:
            last[0] = msg
            report(msg, status["progress"])
    def progress():
        while not stop.wait(1):
            with mutex:
                report(last[0], status["progress"])
    thread = threading.Thread(target=progress, daemon=True)
    thread.start()
    try:
        from biliup.plugins.bili_webup import BiliBili, Data

        status["stage"] = "starting"
        video = Data()
        video.title = title
        video.desc = desc
        video.tid = tid
        video.set_tag(tags)
        video.copyright = 2
        video.source = source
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
                            status["progress"] = min(94, int(done * 94 / total))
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
                    "cookies": [dict(name=k, value=v) for k, v in cookies.get("cookies", {}).items()]
                }
            }
        with BiliBili(video) as bili:
            # 仅替换当前实例的分片上传方法，避免影响录播和其他投稿任务。
            bili._upload = upload_chunks
            bili.login_by_cookies(cookies)
            log("B站登录验证成功")
            for i, (p, label) in enumerate(zip(paths, part_titles), 1):
                status.update(stage="uploading", current_file=f"P{i}/{len(paths)} · {label}")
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
            log("B站投稿返回：" + json.dumps(ret, ensure_ascii=False, default=str))
            if not ret or ret.get("code") != 0:
                raise ValueError((ret or {}).get("message") or "投稿失败")
            bvid = (ret.get("data") or {}).get("bvid", "")
            log(f"投稿成功 {bvid}")
            if not bvid:
                raise ValueError("投稿返回缺少 BV 号，请核查创作中心")
            return bvid
    finally:
        stop.set()
        thread.join()
