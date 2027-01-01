from archive import *
import argparse, shutil, sys


def main():
    a = argparse.ArgumentParser()
    a.add_argument(
        "action",
        choices="trial auto check scan add list download samples review bank test batch export".split(),
    )
    a.add_argument("target", nargs="*", help="合集 ID 或 BV，可多个")
    a.add_argument("--page", type=int)
    a.add_argument("--limit", type=int)
    a.add_argument("--start", type=int, default=None)
    a.add_argument("--seconds", type=int, default=90)
    a.add_argument("--refresh", action="store_true")
    a.add_argument("--profile", type=str.upper, choices=("A","B","AB","C"))
    a.add_argument('--legacy-c',action='store_true',help='batch 或 export 使用原来的 C 流程和目录')
    a.add_argument('--internal',action='store_true',help='仅供本地使用的完整说话人导出')
    args = a.parse_args()
    if args.internal and (args.action!='export' or args.legacy_c):
        a.error('--internal 只用于正式 export')
    if args.legacy_c and args.action not in ('batch','export'):
        a.error('--legacy-c 只用于 batch 或 export')
    if args.profile and args.action != "test":
        a.error("--profile 只适用于 test")
    act = args.action
    if act in ("trial", "auto"):
        import unattended

        if args.target or args.page:
            a.error("trial 和 auto 无需其他参数。要自选合集或分P请使用 download")
        return unattended.main(act)
    if act in ("review", "bank", "samples", "test", "export"):
        from voice import run_worker
        from group_samples import review, plan, collect
        from migration import build
        from recognize import run, export
    if act == "samples":
        if args.target or args.page or args.start is not None or args.limit:
            sys.exit("固定素材模式请直接运行 python jxmn.py samples")
        from unattended import awake

        folder = M / "pyannote-community-1"
        missing = [
            f
            for f in [
                "config.yaml",
                "embedding/pytorch_model.bin",
                "segmentation/pytorch_model.bin",
            ]
            if not (folder / f).is_file()
        ]
        if missing:
            sys.exit(
                f"缺少本地 Community-1 模型文件 {folder} {missing}。先按说明准备说话人环境，无需重新下载录播。"
            )
        with awake():
            print("追加多人素材，保留所有旧试听记录。")
            from local_samples import local_jobs
            from group_samples import SOURCES
            choice=input("1 全部预设素材（可追加本地） / 2 仅指定 BV [2] > ").strip() or "2"
            if choice == "1":
                jobs = plan() + local_jobs()
            elif choice == "2":
                bv=input("BV [BV1WmkizNE28] > ").strip() or "BV1WmkizNE28"
                sources=[row for row in SOURCES if row[0]==bv]
                if not sources:
                    sys.exit("该 BV 不在预设采样列表中")
                jobs=plan(sources)
            else:
                sys.exit("已取消")
            if not jobs:
                sys.exit("没有可用音频")
            from enrollment import uncached

            run_worker(uncached(jobs, folder / "embedding" / "pytorch_model.bin"))
        return collect(jobs, record_latest=True)
    if act == "check":
        from setup_dual import RUNTIME, MODELS, FILES
        from enrollment import HOME

        print(
            "双模型运行库",
            (RUNTIME / "ready").is_file(),
            "448 维声纹库",
            (HOME / "jxmn_dual.npz").is_file(),
        )
        for filename in FILES:
            print(filename, (MODELS / filename).is_file())
        print("首次运行 8 或 9 自动准备双模型。以下 Community-1 环境仅供 5 采样。")
        if shutil.which("conda") or os.environ.get("CONDA_EXE"):
            sp.run(
                [
                    os.environ.get("CONDA_EXE", "conda"),
                    "run",
                    "--no-capture-output",
                    "-n",
                    cfg["diar_env"],
                    "python",
                    "-c",
                    "import torch,pyannote.audio; print('pyannote',pyannote.audio.__version__,'CUDA',torch.cuda.is_available())",
                ]
            )
        for k in ["ffmpeg", "ffprobe"]:
            print(k, shutil.which(k))
        for k in ["Qwen3-ASR-1.7B", "Qwen3-ForcedAligner-0.6B", "pyannote-community-1"]:
            print(k, (M / k).is_dir())
        for mod in "torch yt_dlp requests qwen_asr silero_vad".split():
            sp.run(
                [
                    sys.executable,
                    "-c",
                    f'import {mod};print("{mod} OK")'
                    + (
                        ';print("CUDA",torch.cuda.is_available())'
                        if mod == "torch"
                        else ""
                    ),
                ]
            )
        return
    if act == "review":
        return review()
    if act == "bank":
        import bank230
        return bank230.build()
    if act in ["scan", "add"]:
        failed = []
        for c in (args.target[:1] if act == "add" else args.target) or list(C):
            if c not in C:
                raise ValueError("合集 ID 错误")
            print(C[c][0])
            try:
                if act == "add":
                    ids = re.findall(BV, " ".join(args.target[1:]))
                    if not ids:
                        raise ValueError("请指定 BV")
                else:
                    ids = listing(c)
                for b in ids:
                    try:
                        e = register(b, c, args.refresh)
                        print(
                            b, e["live"]["date"], len(e["parts"]), e["live"]["warnings"]
                        )
                    except Exception as ex:
                        failed.append((c, b, str(ex)))
                        print(b, ex)
                        if "-352" in str(ex) or "-412" in str(ex):
                            break
            except Exception as ex:
                failed.append((c, str(ex)))
                print(c, ex)
        catalog()
        save(D / "scan_errors.json", failed)
        if failed:
            sys.exit("存在扫描错误，见 data/scan_errors.json")
        return
    if args.seconds <= 0 or (args.start or 0) < 0:
        raise ValueError("时间范围错误")
    events = [
        e
        for e in catalog()
        if not args.target
        or e["bvid"] in args.target
        or set(e["collections"]).intersection(args.target)
    ]
    if not events:
        sys.exit("无匹配场次，请先 scan 或 add")
    if act == "list":
        for e in events:
            print(e["bvid"], len(e["parts"]), "P", e["bilibili"]["title"], e["live"])
        return
    if act == "export":
        if args.legacy_c:
            return export(events)
        import pipeline229
        return pipeline229.publish(events,internal=args.internal)
    items = [
        (e, p)
        for e in events
        for p in e["parts"]
        if not args.page or p["page"] == args.page
    ]
    if not items:
        sys.exit("无匹配分P")
    items = items[: args.limit]
    if act == "test":
        if len(items) != 1:
            sys.exit("请指定一个 BV 及 --page 1")
        from compare25 import test_part
        return test_part(*items[0], args.start or 0, args.seconds, args.profile or "C")
    if args.start is not None:
        sys.exit("--start 仅用于 test")
    if act == 'batch' and not args.legacy_c:
        import pipeline229
        if not pipeline229.batch(items, refresh=args.refresh):
            sys.exit('未全部完成，详见 data/batch229_status.json')
        return
    failed = []
    for e, p in items:
        try:
            if act == "download":
                download(e, p)
            else:
                sp.run(
                    [sys.executable, str(ROOT / "part.py"), e["bvid"], str(p["page"])],
                    check=True,
                )
        except Exception as ex:
            print(key(e, p), ex)
            failed.append((key(e, p), str(ex)))
    save(D / (act + "_errors.json"), failed)
    if failed:
        sys.exit("有失败项，请查看 data 下的错误清单")


if __name__ == "__main__":
    main()
