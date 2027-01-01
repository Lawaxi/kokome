#!/usr/bin/env bash
set -euo pipefail
nvidia-smi
python3 -m venv "$HOME/.jxmn-vllm"
source "$HOME/.jxmn-vllm/bin/activate"
python -m pip install -U pip
python -m pip install 'qwen-asr[vllm]'
python -c 'import torch; import vllm; from qwen_asr import Qwen3ASRModel; assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0), vllm.__version__)'
