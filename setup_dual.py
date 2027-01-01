"""Project-private inference libraries. Nothing is installed into either conda env."""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from archive import ROOT

MODELS = ROOT / "models" / "jxmn-dual"
RUNTIME = (
    ROOT
    / ".jxmn-vp"
    / f"{sys.platform}-{sys.version_info.major}{sys.version_info.minor}-1"
)
URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
FILES = {
    "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx": "e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25",
    "wespeaker_zh_cnceleb_resnet34_LM.onnx": "ad912392602573e08dc7a9f53da5b64588413ac135d62490b86ead7eb6e28381",
}


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ensure_models():
    import requests

    MODELS.mkdir(parents=True, exist_ok=True)
    for name, sha in FILES.items():
        target = MODELS / name
        if target.exists():
            if digest(target) == sha:
                continue
            raise RuntimeError(f"模型校验失败，请先移走错误文件 {target}")
        print("下载并校验", name, flush=True)
        for attempt in range(3):
            try:
                with requests.get(URL + name, stream=True, timeout=(15, 90)) as r:
                    r.raise_for_status()
                    part = target.with_suffix(".onnx.part")
                    with part.open("wb") as f:
                        for chunk in r.iter_content(1024 * 256):
                            f.write(chunk)
                if digest(part) != sha:
                    raise ValueError("下载内容校验失败")
                part.replace(target)
                break
            except (requests.RequestException, ValueError) as exc:
                if attempt == 2:
                    raise RuntimeError(
                        f"下载失败。可手动下载 {URL + name} 放到 {MODELS} 后重试。"
                    ) from exc


def ensure_runtime():
    if (RUNTIME / "ready").exists():
        return
    RUNTIME.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME.parent) as tmp:
        dest = Path(tmp) / "packages"
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--only-binary=:all:",
            "--target",
            str(dest),
        ]
        subprocess.run(
            cmd
            + [
                "sherpa-onnx==2.0.4",
                "sherpa-onnx-core==2.0.4",
                "kaldi-native-fbank==1.24.0",
            ],
            check=True,
        )
        if sys.platform == "win32" and os.getenv("JXMN_VP_DEVICE") != "cpu":
            if subprocess.call(cmd + ["onnxruntime-gpu==1.22.0"]):
                print("GPU 运行库下载失败，声纹改用 CPU。Qwen 仍使用原环境的 GPU。")
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys;sys.path.insert(0,sys.argv[1]);import sherpa_onnx,kaldi_native_fbank",
                str(dest),
            ],
            check=True,
        )
        (dest / "ready").write_text("1")
        dest.replace(RUNTIME)


def prepare():
    ensure_models()
    ensure_runtime()


if __name__ == "__main__":
    prepare()
    print("双模型已就绪。")
