# KOKOME 新增录播字幕

在本机逐场识别 B 站录播。**网站公开列表无需用户名和密码**。识别完成自动输出可上传的字幕包，不会自动上传或改动网站。

## 已经在用增量版

保留原目录的配置、模型、声纹和 work。启动 start.cmd，用 3 打开原版录播资料审核页。选分 P 预览，点击识别提示里的时间按钮可定位，播放器受限时用「打开 B 站」。保存后回到命令窗口按回车退出复核，输入 W 续跑全部未完成任务，S 选择场次。页面保留的「10 → W」指旧版菜单，新版对应「3 → W」。

## 首次准备仓库

在已有环境的电脑上，若尚未迁入声纹，用菜单 5 输入旧项目根目录。请保留旧样本直至迁入完成。运行 `python prepare.py` 校验本地声纹。私有仓库需要包含下表文件。

| 声纹库 | 文件 |
| --- | --- |
| 六人库，必需 | bank/six/jxmn_dual.npz 和 bank/six/sources.json |
| 七人库，有摄像头声纹时使用 | bank/seven/jxmn_dual.npz 和 bank/seven/sources.json |

用 `git ls-files bank` 确认上述文件已受版本控制。声纹属于敏感数据，请限制仓库访问范围。不要提交原始采样、账号、Cookies、模型、工作记录或私有运行库。提交空白 config.example.json，个人 config.json 仅在本机保留。

## 新电脑安装

Windows、NVIDIA 显卡，安装驱动、Miniconda、Git 和 FFmpeg。克隆已包含声纹的私有仓库，在 Miniconda Prompt 进入项目根目录。以下示例沿用旧版 CUDA 12.8 环境。已有可运行的两个环境时跳过创建步骤。

```bat
nvidia-smi
ffmpeg -version
ffprobe -version
conda create -n jxmn python=3.12 -y
conda activate jxmn
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements.txt
python -m pip check
conda create -n jxmn-nemotron python=3.12 -y
conda run -n jxmn-nemotron python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
conda run -n jxmn-nemotron python -m pip install "git+https://github.com/huggingface/transformers" accelerate numpy
python prepare.py --download
python main.py
```

准备脚本先校验声纹，再下载缺少的 Qwen3-ASR-1.7B、Qwen3-ForcedAligner-0.6B、Nemotron-3-Diarization、CAM++ 和 WeSpeaker，准备 .jxmn-vp 和 .jxmn-vad。首次联网需要访问 Hugging Face、GitHub 和 PyPI。也可以先从旧电脑复制完整的 models 文件夹，再执行准备脚本。中断可重新执行，已有不完整的模型目录请先移走。无需实验模型或重新采样。

## 配置

首次启动从 config.example.json 生成 config.json。更改后重启程序。

| 字段 | 用法 |
| --- | --- |
| website | 默认 https://kkm.lawaxi.net |
| username、password | 都留空即可获取公开列表。仅在需要登录时一同填写，密码为本地明文 |
| aligner_cpu | 默认 false，显存紧张时设为 true，让对齐在 CPU 上执行 |

B 站登录独立于网站账号。需要时将 Netscape 格式的 cookies.txt 放在 main.py 旁。遇到 HTTP 412 时稍后重试并检查登录状态。

## 日常操作

1. 菜单 1 读取未配字幕的视频，或用 2 拖入网站导出的 videos.json。文件缺少字幕状态时列出全部条目。输入编号或 BV 号，回车依次全部识别，Q 只登记供复核。
2. 沿用旧版 10 的识别流程。已完成场次跳过，中断后通过 3 续跑。每场全部分 P 完成后生成一份 `work/subtitles/BV号.json`，格式为 jxmn.subtitles.v2，在网站字幕上传窗口选择它。网站应已收录对应 BV 和分 P。无需再次导出。
3. 菜单 3 可在识别前后复核资料。列表和「全库」导出范围是当前本地任务。确认名单不改字幕，修改资料会备份已有字幕到 work/backup，并保存资料到 work/metadata。修改只在本地生效。复核页导出的资料 JSON 不能代替字幕包。
4. 确认已上传或另存后，菜单 4 输入 CLEAR 清除整个 work，包括音频、字幕、缓存、资料和备份。保留配置、模型、声纹与项目根目录的输入文件。
