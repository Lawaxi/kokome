"""新机准备。默认只检查声纹，--download 补全缺少的模型。"""

import argparse
import shutil
import subprocess
import main
import voicebank
import setup_dual
import multi_lab


def prepare():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--download", action="store_true", help="下载正式模型并检查环境"
    )
    args = parser.parse_args()
    for group in ("six", "seven"):
        folder = main.ROOT / "bank" / group
        if group == "seven" and not folder.exists():
            continue
        for name in ["jxmn_dual.npz", "sources.json"]:
            if not (folder / name).is_file():
                raise FileNotFoundError(
                    f"缺少 bank/{group}/{name}，请在旧电脑用菜单 5 迁入并同步。"
                )
        print(group, len(voicebank.load(group == "seven")[-1]), "条声纹已通过校验")
    if not args.download:
        return
    for cmd in ("ffmpeg", "ffprobe"):
        if not shutil.which(cmd):
            raise RuntimeError("找不到 " + cmd)
    from huggingface_hub import snapshot_download

    for name in main.MODELS:
        target = main.a.M / name
        if (
            (target / "config.json").is_file()
            and any(target.glob("*.safetensors"))
            and not (target / ".incoming").exists()
        ):
            print("沿用本地模型", name)
            continue
        target.mkdir(parents=True, exist_ok=True)
        marker = target / ".incoming"
        marker.touch()
        snapshot_download(
            ("nvidia/" if name.startswith("Nemotron") else "Qwen/") + name,
            local_dir=str(target),
        )
        marker.unlink()
    setup_dual.ensure_models()
    main.prepare(False)
    subprocess.run(
        multi_lab.environment("nemotron")
        + [
            "-c",
            "from transformers import AutoProcessor,AutoModelForAudioFrameClassification as M; import sys,torch; p=AutoProcessor.from_pretrained(sys.argv[1],local_files_only=True); assert hasattr(p,'extract_speaker_dict'); print('Nemotron CUDA:',torch.cuda.is_available())",
            str(main.a.M / main.MODELS[-1]),
        ],
        check=True,
    )
    import torch

    print("ASR CUDA:", torch.cuda.is_available())


if __name__ == "__main__":
    prepare()
