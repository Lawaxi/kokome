"""Windows commit diagnostics and optional small safetensors shards. No system settings changed."""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

import archive as a

NAMES = ("Qwen3-ASR-1.7B", "Qwen3-ForcedAligner-0.6B")
EXIT_COMMIT = 55
MESSAGE = (
    "Windows 1455，系统提交内存不足。关闭占用内存的程序，检查页面文件设置与磁盘余量，重启后用 D 测试。"
)
LIMIT = 256 * 1024**2


def describe():
    if sys.platform != "win32":
        return ""
    try:

        class Memory(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                (key, ctypes.c_uint64)
                for key in ("ram", "free", "limit", "available", "virtual", "unused", "ext")
            ]

        m = Memory()
        m.size = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return "可用物理内存 %.1f GiB，当前进程可用提交额度 %.1f GiB" % (
                m.free / 2**30,
                m.available / 2**30,
            )
    except (OSError, AttributeError):
        pass
    return ""


def is_commit(error):
    while error is not None:
        if (
            getattr(error, "winerror", None) == 1455
            or "os error 1455" in str(error).lower()
            or "winerror 1455" in str(error).lower()
        ):
            return True
        error = error.__cause__
    return False


def tensor_files(root):
    single = root / "model.safetensors"
    if single.is_file():
        return [single]
    index = json.loads((root / "model.safetensors.index.json").read_text("utf8"))
    paths = []
    for filename in sorted(set(index["weight_map"].values())):
        if Path(filename).name != filename or not filename.endswith(".safetensors"):
            raise ValueError("模型索引路径无效")
        paths.append(root / filename)
    return paths


def repack(src, out, limit=LIMIT):
    """Copy whole tensors unchanged with bounded memory. A single large tensor stays whole."""
    out.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if (
            f.is_file()
            and f.suffix in (".json", ".txt", ".model", ".tiktoken", ".jinja", ".py")
            and not f.name.endswith(".index.json")
        ):
            shutil.copy2(f, out / f.name)
    weights = {}
    total = 0
    number = 0
    for original in tensor_files(src):
        with original.open("rb") as data:
            n = struct.unpack("<Q", data.read(8))[0]
            if not 0 < n <= 100_000_000:
                raise ValueError("无效权重头")
            head = json.loads(data.read(n))
            meta = head.pop("__metadata__", {"format": "pt"})
            ordered = sorted(head.items(), key=lambda x: x[1]["data_offsets"])
            cursor = 0
            while ordered:
                base = cursor
                batch = {}
                while ordered:
                    key, desc = ordered[0]
                    lo, hi = desc["data_offsets"]
                    if lo != cursor or hi < lo or key in weights:
                        raise ValueError("无效张量范围")
                    if batch and hi - base > limit:
                        break
                    ordered.pop(0)
                    batch[key] = dict(desc, data_offsets=[lo - base, hi - base])
                    cursor = hi
                number += 1
                filename = f"model-{number:05d}.safetensors"
                weights.update(dict.fromkeys(batch, filename))
                header = json.dumps(dict(batch, __metadata__=meta), separators=(",", ":")).encode()
                header += b" " * (-len(header) % 8)
                left = cursor - base
                total += left
                with (out / filename).open("wb") as target:
                    target.write(struct.pack("<Q", len(header)))
                    target.write(header)
                    while left:
                        block = data.read(min(left, 2**20))
                        if not block:
                            raise ValueError("模型权重不完整")
                        target.write(block)
                        left -= len(block)
            if data.read(1):
                raise ValueError("权重长度异常")
    if not weights:
        raise ValueError("模型缺少参数")
    a.save(
        out / "model.safetensors.index.json", dict(metadata=dict(total_size=total), weight_map=weights)
    )


def prepare():
    root = a.D / "private" / "qwen_small"
    root.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        src = a.M / name
        files = tensor_files(src)
        stamp = [
            (f.name, f.stat().st_size, f.stat().st_mtime_ns)
            for f in sorted(src.iterdir())
            if f.is_file()
        ]
        key = hashlib.sha256(json.dumps(stamp).encode()).hexdigest()[:16]
        dest = root / (name + "-" + key)
        if not dest.is_dir():
            size = sum(f.stat().st_size for f in files)
            if shutil.disk_usage(root).free < size + 2 * 1024**3:
                raise RuntimeError("磁盘剩余空间不足以生成小分片并预留 2 GiB")
            print("在 data/private/qwen_small 生成小分片", name, flush=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                folder = Path(tmp) / "weights"
                repack(src, folder)
                folder.rename(dest)
        os.environ["JXMN_SMALL_" + str(NAMES.index(name))] = str(dest)


def execute(cmd, force=False):
    env = dict(os.environ, HF_ENABLE_PARALLEL_LOADING="false", CUDA_MODULE_LOADING="LAZY")
    if force:
        env["JXMN_SMALL_SHARDS"] = "1"
    for attempt in range(2):
        try:
            subprocess.run(cmd, env=env, check=True)
            return
        except subprocess.CalledProcessError as e:
            if e.returncode != EXIT_COMMIT:
                raise
            if attempt or env.get("JXMN_SMALL_SHARDS") == "1":
                raise RuntimeError(MESSAGE) from None
            print("捕获 Windows 1455。退出原进程后，使用小分片重试一次。", flush=True)
            env["JXMN_SMALL_SHARDS"] = "1"
            os.environ["JXMN_SMALL_SHARDS"] = "1"


def worker(fn):
    try:
        if sys.platform == "win32":
            print(describe(), flush=True)
        if os.getenv("JXMN_SMALL_SHARDS") == "1":
            try:
                prepare()
            except (OSError, ValueError, RuntimeError, KeyError, struct.error) as exc:
                print("小分片准备失败", exc, flush=True)
                raise SystemExit(EXIT_COMMIT)
        fn()
    except Exception as exc:
        if not is_commit(exc):
            raise
        print("Windows 1455", describe(), flush=True)
        raise SystemExit(EXIT_COMMIT)


def test_load():
    from migration import get_model

    model = get_model()
    print("Qwen 1.7B 和对齐模型加载完成", describe(), flush=True)


if __name__ == "__main__":
    worker(test_load)
