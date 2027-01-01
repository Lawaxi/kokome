from archive import C, ROOT, catalog
import subprocess, sys


def execute(*args):
    subprocess.run([sys.executable, str(ROOT / "jxmn.py"), *args])


def pick():
    for i, (k, v) in enumerate(C.items(), 1):
        print(i, v[0], k)
    val = input("填序号、合集 ID 或 BV，直接回车选全部 > ").strip()
    if val in map(str, range(1, len(C) + 1)):
        val = list(C)[int(val) - 1]
    return [val] if val else []


def group_test():
    from group_samples import TESTS

    choice = input("1 原测试  2 新测试  Enter 两段都跑 > ").strip()
    if choice not in ("", "1", "2"):
        return
    profile = input("C 新版（内含原判对照）  B 原版  A/AB 旧对照 [C] > ").strip().upper() or "C"
    if profile not in ("A", "B", "AB", "C"):
        print("可选 C、B、A、AB")
        return
    for bvid, begin, end in (TESTS if not choice else [TESTS[int(choice) - 1]]):
        if not (ROOT / "data" / "source" / (bvid + ".json")).is_file():
            execute("add", "8454333", bvid)
        execute(
            "test",
            bvid,
            "--page",
            "1",
            "--start",
            str(begin),
            "--seconds",
            str(end - begin),
            "--profile",
            profile,
        )


def menu():
    while True:
        print(
            "\n见习魔女  /  jxmn\n"
            "录播管理\n"
            " 1 环境检查      2 单P试下载      3 六合集挂机      4 下载音轨\n"
            " S 扫描合集      L 浏览目录       A 补录BV      H 视频资料审核\n"
            "声纹素材与建库\n"
            " 5 追加采样      6 随机试听       7 长声纹采样      8 建库（含摄像头）\n"
            " P 定向补样      K 声纹库检查      I 摄像头试听剪辑\n"
            "正式识别 · 导出 · 网站上传\n"
            " D 模型加载检查  10 正式识别       F 识别并复核     E 本地五人导出\n"
            " J 网站视频清单   U 网站字幕包      R 站点任务识别   Z 识别提示复核\n"
            "测试与实验\n"
            " 9 多人测试      T 自选测试       G 整场测速与浏览  V 声纹实验\n"
            " N K6/K7 实验    M 多人模型实验   Q 退出"
        )
        a = input("选择 > ").strip().lower()
        if a in ("10", "f", "e", "j", "u", "r"):
            try:
                subprocess.run([sys.executable, str(ROOT / "release233.py"), a])
            except KeyboardInterrupt:
                pass
            continue
        if a == "d":
            from qwen_memory import execute as check_qwen

            try:
                check_qwen([sys.executable, str(ROOT / "qwen_memory.py")])
            except (RuntimeError, subprocess.CalledProcessError) as exc:
                print("加载失败", exc)
            continue
        if a == "q":
            break
        if a == "i":
            subprocess.run([sys.executable, str(ROOT / "camera_samples.py")])
            continue
        if a in ("h", "z"):
            try:
                subprocess.run([sys.executable, str(ROOT / "video_admin.py")] + (["--issues"] if a == "z" else []))
            except KeyboardInterrupt:
                pass
            continue
        if a == "g":
            subprocess.run([sys.executable, str(ROOT / "full_scene.py")])
            continue
        if a == "n":
            subprocess.run([sys.executable, str(ROOT / "k221.py")])
            continue
        if a == "m":
            subprocess.run([sys.executable, str(ROOT / "multi_lab.py")])
            continue
        if a == "7":
            subprocess.run([sys.executable, str(ROOT / "stage_samples.py")])
            continue
        if a == "v":
            print(" 1 固定两段全对照（默认）   2 加测排除同 BV 声纹")
            print(
                " 3 新场验证（含时间偏移，可带复核记录）   4 原版 V（2.8）\n 5 完整测试（含 1、2 和 ±160 ms 时间偏移）  Q 返回"
            )
            choice = input("声纹实验 [1] > ").strip().lower() or "1"
            if choice in ("1", "2", "3", "5"):
                subprocess.run([sys.executable, str(ROOT / "lab216.py"), choice])
            elif choice == "4":
                subprocess.run([sys.executable, str(ROOT / "tools28.py"), "v"])
            continue
        if a in ("k", "p"):
            subprocess.run([sys.executable, str(ROOT / "tools28.py"), a])
            continue
        if a in ("1", "5", "6", "8"):
            execute({"1": "check", "5": "samples", "6": "review", "8": "bank"}[a])
        elif a in ("2", "3"):
            execute("trial" if a == "2" else "auto")
        elif a in ("s", "l", "4"):
            target = pick()
            if a == "4" and not target and input("将处理全部录播，输入 Y 继续 > ").lower() != "y":
                continue
            execute({"s": "scan", "l": "list", "4": "download"}[a], *target)
        elif a == "9":
            group_test()
        elif a == "t":
            rows = catalog()
            for i, e in enumerate(rows, 1):
                print(i, e["bvid"], len(e["parts"]), "P", e["bilibili"]["title"])
            index = input("场次序号 > ")
            if index.isdigit() and 1 <= int(index) <= len(rows):
                execute(
                    "test",
                    rows[int(index) - 1]["bvid"],
                    "--page",
                    input("分P [1] > ") or "1",
                    "--start",
                    input("起始秒 [0] > ") or "0",
                    "--seconds",
                    input("时长秒 [90] > ") or "90",
                )
        elif a == "a":
            target = pick()
            if target and target[0] in C:
                execute("add", *target, input("粘贴 BV 号或视频链接，可多个 > "))


if __name__ == "__main__":
    menu()
