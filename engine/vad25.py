"""Run reference Silero in a separate interpreter without changing conda packages."""

import os
import sys
import tempfile
from pathlib import Path
import subprocess
import json

ROOT = Path(__file__).resolve().parent
LIB = ROOT.parent / ".jxmn-vad" / (sys.implementation.cache_tag + "-" + sys.platform + "-121")


def _child(lib, *args):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    subprocess.run(
        [sys.executable, "-S", str(Path(__file__).resolve()), str(lib), *map(str, args)],
        cwd=ROOT,
        env=env,
        check=True,
    )


def prepare():
    if (LIB / "ready").is_file():
        return
    LIB.parent.mkdir(parents=True, exist_ok=True)
    print("首次准备枝江版 Silero VAD，依赖单独放在", LIB, flush=True)
    with tempfile.TemporaryDirectory(dir=LIB.parent) as tmp:
        dst = Path(tmp) / "env"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--target",
                str(dst),
                "--only-binary=:all:",
                "--ignore-installed",
                "--no-compile",
                "faster-whisper==1.2.1",
                "onnxruntime>=1.20,<2",
            ],
            check=True,
        )
        _child(dst)
        (dst / "ready").touch()
        if not (LIB / "ready").is_file():
            dst.rename(LIB)


def spans(wav):
    prepare()
    with tempfile.TemporaryDirectory(dir=wav.parent) as tmp:
        out = Path(tmp) / "vad.json"
        _child(LIB, wav.resolve(), out.resolve())
        return json.loads(out.read_text("utf8"))


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    from faster_whisper.vad import get_vad_model
    from zj import reference

    get_vad_model()
    if len(sys.argv) == 4:
        items = reference.segment_wav_spans_for_qwen3(Path(sys.argv[2]))
        Path(sys.argv[3]).write_text(json.dumps(items), "utf8")
