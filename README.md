# jxmn · 见习魔女 KOKOME 录播字幕工具

面向 B 站历史录播的本地批量处理工具。以合集为入口，自动整理视频资料、下载各分 P 音轨、识别语音及说话人，生成可检索、可定位播放的字幕数据。主要服务于见习魔女 KOKOME 录播库，也可作为同类项目的开发参考。

本项目是本地数据生产端，不是网站服务器，也不是实时直播录制器。通常无需保存完整视频，仅保存音轨、BV/CID、分 P 信息及字幕即可。识别在本机运行，网站只需导入生成的数据，不需要部署 GPU 或识别模型。

## 功能概览

- 扫描 B 站合集、分页获取历史投稿、按 BV 去重、补录遗漏视频；按分 P 下载及校验音轨，支持中断续跑。
- 自动解析直播日期、类别、参演成员、MC 话题等资料，提供浏览器审核界面。
- Qwen3-ASR-1.7B 中文转写、ForcedAligner 时间戳对齐、热词及文本纠错、语音检测与断句；可选 B 站官方字幕融合。
- CAM++ 与 WeSpeaker 双模型声纹识别，结合 Nemotron 说话人分离与单双人判定；支持工作人员及未知说话人。
- 声纹素材采集、试听、剪辑、建库、验证及定向补样。
- 整场及分 P 断点续跑、识别提示复核、资料变动后的字幕备份和定向重跑。
- 导出网站视频清单、字幕套次 JSON、本地公开版 JSON/SQLite；接收网站下发的识别任务。
- 可选 WSL2 + vLLM 加速文字识别；保留历史算法实验供开发参考。

## 快速开始

已有完整环境、模型和声纹库时，直接双击 `start.cmd`，按以下顺序操作：

```text
1 环境检查 → 2 单 P 试下载 → 3 六合集挂机
                         ↓
                    H 视频资料审核
                         ↓
                    10 正式识别
                         ↓
                    Z 识别提示复核
                         ↓
            如需修改名单：保存 → 10 输入 W
                         ↓
               J 视频清单 + U 字幕包
```

第一次使用还需完成下文的环境安装、模型下载及声纹建库。仅下载音轨或导出视频资料不需要识别模型。已有音轨和字幕不要删除，程序会尽量复用。

## 1. 环境准备

### 系统与硬件

主要开发环境为 Windows、NVIDIA CUDA 显卡、Conda、Python 3.12。RTX 4070 Laptop 8GB 是本项目适配的硬件之一；其他显卡需根据驱动、PyTorch 和显存情况验证。建议使用 SSD，预留模型、音轨、临时 PCM 及缓存所需空间。长时间挂机时接通电源，不要合盖休眠。

安装 Miniconda 或 Anaconda、NVIDIA 驱动及 FFmpeg（包括 `ffprobe`），确保在终端可运行 `conda`、`ffmpeg -version`、`ffprobe -version` 和 `nvidia-smi`。pyannote/TorchCodec 可能还需要共享版 FFmpeg DLL。

将完整源码放在同一目录，例如 `C:\jxmn`。必须包含 `zj/` 参考算法模块；它不是 pip 包。若收到的增量包没有该目录，请从原完整项目补齐。不要覆盖已有的自定义配置。

### Python 环境

以下命令在已初始化 Conda 的 CMD 或 Miniconda Prompt 中运行。已存在的环境无需重复创建。CUDA 12.8 轮子为原开发环境的示例，其他硬件应选择匹配的 PyTorch 版本。

```bat
cd /d C:\jxmn
conda create -n jxmn python=3.12 -y
conda activate jxmn
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements.txt
python -m pip install modelscope huggingface_hub
python -m pip check

conda create -n jxmn-diarization python=3.12 -y
conda activate jxmn-diarization
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
python -m pip install "pyannote.audio>=4,<5"
python -m pip check

conda activate jxmn
install_multi_models.cmd nemotron
```

以上仅为正式工作流及首次声纹建库所需环境。`jxmn` 是主环境；`jxmn-diarization` 用于 Community-1 采样（已有可用声纹库且无需补样时可省略）；`jxmn-nemotron` 用于 10 正式识别中的说话人分离。不要无参数运行 `install_multi_models.cmd`，否则会额外安装历史实验环境。

## 2. 正式识别与声纹建库所需模型

| 模型 | 本地目录（相对于项目根目录） | 用途 |
| --- | --- | --- |
| Qwen3-ASR-1.7B | `models/Qwen3-ASR-1.7B/` | 正式文字识别 |
| Qwen3-ForcedAligner-0.6B | `models/Qwen3-ForcedAligner-0.6B/` | 时间戳对齐 |
| Nemotron 3 Diarization | `models/Nemotron-3-Diarization/` | 正式说话人分离 |
| pyannote Community-1 | `models/pyannote-community-1/` | 声纹候选采样 |
| CAM++ / WeSpeaker | `models/jxmn-dual/` | 双模型声纹特征 |

在主环境下载 Qwen：

```bat
modelscope download --model Qwen/Qwen3-ASR-1.7B --local_dir models/Qwen3-ASR-1.7B
modelscope download --model Qwen/Qwen3-ForcedAligner-0.6B --local_dir models/Qwen3-ForcedAligner-0.6B
```

Community-1 需先在 [模型页面](https://huggingface.co/pyannote/speaker-diarization-community-1) 接受使用条款，再使用自己的 Hugging Face 账号下载：

```bat
hf auth login
hf download pyannote/speaker-diarization-community-1 --local-dir models/pyannote-community-1
python setup_dual.py
```

`setup_dual.py` 下载并校验 CAM++、WeSpeaker 权重，准备私有推理依赖 `.jxmn-vp/`。Nemotron 权重需要另外从 NVIDIA 对应的 Nemotron 3 Diarization 模型仓库下载完整快照到上表目录；`install_multi_models.cmd nemotron` 只安装运行环境，不下载模型。模型目录需包含完整配置、处理器和权重，不要只复制单个权重文件。已有可用声纹库且不再采样时，无需额外下载 Community-1。

完成后运行 `python jxmn.py check`（菜单 1）及菜单 D。D 检查原生 Qwen 加载，不代表 Nemotron 或 vLLM 已通过测试。

## 3. 配置与录播获取

`settings.json` 定义 B 站 UID、合集、成员 ID、对齐及环境配置。当前预设为见习魔女的直播排练、四位成员个播及路演直播六个合集。更换归档对象时需修改合集与成员配置，并同步适配采样来源、声纹及场景规则；不是仅改 UID 就能完整迁移。

`config/hotwords.json` 为正式识别使用的可选自定义热词文件（若存在则保留并按需编辑）。`speakers.json` 及采样脚本定义相关说话人信息。成员 ID 应保持稳定。

如需登录态访问 B 站，可将本人浏览器导出的 Netscape 格式 `cookies.txt` 放在根目录。不是所有视频都需要 Cookie。遇到接口限制、登录要求或 HTTP 412，应暂停并检查正常访问状态，不要持续重试。Cookie 不得提交仓库或上传网站。

菜单 3 扫描全部已配置合集并下载音轨；也可先 S 扫描、L 浏览、A 补录、4 按范围下载。原始资料保存在 `data/source/`，音轨按合集及 BV/P/CID 保存。`catalog.json` 为重建索引，不建议手改。H 中核对日期、标题、分 P、参演成员、其他人设置；识别缺少音轨时也会尝试自动下载。

## 4. 声纹库（首次正式识别前）

声纹库不随源码发布，需要使用有权处理且获得适当授权的素材自行建立。预设公开成员为千千、茉莉、阿花、等等、血姬；臣在和摄像头为内部识别身份。未注册人员可标记为其他/原声。

1. **5** 生成预设六人候选素材；已有确认记录时不要随意重跑，重新采样可能重置试听标签。
2. **6** 逐条试听，仅确认目标人物清晰独白；不确定、混音或他人发言应丢弃。中断后继续选 6。
3. **7** 使用长声纹素材页面补充不同场次的有效语料；**P** 可指定 BV 和时间范围补样。
4. **I** 单独提取摄像头候选并试听；支持 C 剪辑，保存有效独白。七人库要求摄像头至少三条有效样本，实际应尽量覆盖多个 BV。
5. **8** 建立双模型声纹库。六人库位于 `data/private/six/`，七人库位于 `data/private/seven/`；保留原有库及标签。
6. **K** 检查声纹库；**9** 或 **T** 测试多人或自选片段，确认效果再批量运行。

H 中勾选摄像头的场次使用七人库，其他场次使用六人库。出席名单和未知访客设置会影响正式识别候选。声纹分数不是经过校准的概率，同场测试也不等同于跨场真实准确率。

## 5. 正式识别与断点续跑

进入 10，输入 BV 或直接回车。正式流程包含音轨检查、PCM 时间轴处理、语音切分、Qwen 转写和对齐、文本规则、Nemotron 分离、双模型声纹及单双人判定。音轨存在时间戳缺口时可补静音保持同步，但无法恢复缺失语音。

10、F、E、J、U、R 采用统一的选场方式：`L` 查看当前列表，输入 BV、多个空格分隔的 BV 或列表序号，回车全部，`Q` 返回；除 R 外也可按合集 ID 选择。各入口的可选范围不同。

- 10 默认跳过完整有效的已有字幕，未完成场次按分 P 续跑。`[34/230]` 表示原列表位置，不是已完成数。
- `! BV号` 强制重算指定场次，单独 `!` 强制重算全部；F、R 也支持强制模式。
- 10 输入 `W` 仅重跑资料变动后待重跑的场次。
- 已完成字幕位于 `data/lines_229/`，进度位于 `data/batch229_status.json`。不要为续跑删除这些文件或私有缓存。
- F 使用相同正式流程，结束后打开字幕复核页面。只浏览已有正式结果可使用 G 的相应入口。

### 识别提示复核

Z 与 H 共用资料审核页面。可筛选人员疑点、识别提示、失败记录和待重跑场次，点击时间定位分 P。漏填人员、已选人员未发言或未知占比偏高只是待核对线索，不是自动修改依据。名单正确时可确认并进入下一场。

修改已有字幕场次的资料时，程序备份旧字幕到 `data/private/review_234/`，并标记待重跑。重新识别失败时保留旧结果。普通 U 跳过待重跑的旧字幕。旧版只打印到终端、未保存的提示无法追溯。

## 6. 可选 vLLM 加速（实验性）

默认 `start.cmd` 使用 Windows 原生 Transformers。`start_vllm.cmd` 激活同一 Conda 环境并设置 `JXMN_VLLM=1`，通过 WSL2 调用 vLLM 进行文字生成，退出 WSL 推理进程后再在 Windows 加载 ForcedAligner。无需迁移整个项目，也不必重复下载 Qwen 权重。

PowerShell 中检查并安装（默认发行版 Ubuntu）：

```powershell
wsl -l -v
wsl nvidia-smi
wsl sudo apt update
wsl sudo apt install -y python3-venv
wsl bash /mnt/c/jxmn/setup_vllm.sh
```

脚本创建 `~/.jxmn-vllm` 并安装 `qwen-asr[vllm]`。若 Python 3.12 提示缺少 ensurepip，可安装 `python3.12-venv` 后重新创建失败的虚拟环境。其他发行版需相应调整安装命令；`JXMN_WSL_DISTRO` 可指定发行版。WSL 的代理配置与 Windows 不一定一致。

默认 BF16、显存利用率 0.75、ASR batch 16、最大上下文 4096、对齐 batch 4。可在启动前通过 `JXMN_VLLM_MEMORY`、`JXMN_VLLM_BATCH` 调低前两项。8GB 显存下是否可稳定运行仍需实机验证；显存利用率不是绝对上限。不要同时启动两份 GPU 识别任务。先用单场 `! BV号` 验证速度、文本、时间戳和说话人结果，再批量使用。已有完整结果默认跳过，切换后端不会自动重算全部历史。若失败，退出并用 `start.cmd` 恢复原生流程。

## 7. 网站交接与导出

| 功能 | 输出与用途 |
| --- | --- |
| J | `data/exchange/videos.json`（全部）或时间戳子目录（指定范围）；视频资料，包含 BV、日期、类别、人员及分 P 的 `page`、`part_title`、`cid`、`duration_sec` |
| U | `data/exchange/` 时间戳目录中的字幕上传包；支持多场、多套次，约 64 MiB 分包，单套过大则独占一包；`+` 包含历史套次 |
| R | 读取站点导出的视频任务 JSON（默认 `data/exchange/inbox/videos.json`，也可指定路径），独立识别并生成上传包，不覆盖本地 H 资料 |
| E | 本地五人公开版 JSON 和 SQLite 快照；`I` 模式为内部完整导出，含工作人员等身份，不应公开 |

先 J 导入网站视频资料，再 U 导入字幕。R 生成的字幕包无需再运行 U。具体输出目录以终端打印为准。网站交换协议以 `exchange231.py` 为准（视频清单 schema 为 `jxmn.videos.v1`）。字幕记录包含分 P 内起止秒、文字、说话人、识别信息及套次相关元数据。网站导入应按 BV、分 P 和套次匹配，保留人工修订。此工具不直接上传网络，也不要求本地 MySQL。

## 8. 日常功能菜单索引

| 分类 | 菜单 | 功能 |
| --- | --- | --- |
| 录播管理 | 1 | 检查环境、命令、模型与依赖 |
| | 2 | 单 P 下载试验及音轨验证 |
| | 3 | 全部配置合集扫描与挂机下载 |
| | 4 | 按合集或 BV 下载音轨 |
| | S | 扫描合集 |
| | L | 浏览本地录播目录 |
| | A | 补录指定合集中的 BV |
| | H | 浏览器视频资料审核 |
| 声纹素材 | 5 | 追加/生成预设声纹候选 |
| | 6 | 随机试听、确认或丢弃素材 |
| | 7 | 长声纹采样页面 |
| | 8 | 六人/七人双模型建库 |
| | P | 指定录播及时间定向补样 |
| | K | 声纹库检查与验证 |
| | I | 摄像头独立候选、试听及剪辑 |
| 正式工作流 | D | Qwen 模型加载检查 |
| | 10 | 正式识别、断点续跑及定向重跑 |
| | F | 正式识别并打开复核页面 |
| | E | 本地五人公开版或内部导出 |
| | J | 网站视频清单 |
| | U | 网站字幕上传包 |
| | R | 站点任务识别及打包 |
| | Z | 识别提示与人员疑点复核 |
| 退出 | Q | 退出程序 |

### 历史算法实验（普通用户无需安装或运行）

开发过程中曾对 NVIDIA Nemotron 3 Diarization、MOSS-Transcribe-Diarize 0.9B、dots.scribe-mini 进行独立模型对照，也测试过不同声纹库、单双人判定、访客规则和 Qwen 批处理策略。最终正式流程保留 Qwen3-ASR-1.7B、ForcedAligner、Nemotron 辅助分离及 CAM++ / WeSpeaker 双模型声纹方案。

MOSS 和 dots 未纳入 10 正式识别，不需要下载其权重或安装其运行环境。9、T、G、V、N、M 为开发测试或诊断入口，不是日常生产流程的必要步骤；已有声纹库的用户可直接使用 10。源码保留这些实验入口仅供后续研究参考。

## 9. 项目结构与数据管理

```text
menu.py                 主菜单
jxmn.py / archive.py    合集、资料、下载与命令行入口
release233.py           正式工作流选场
pipeline229.py          正式识别、缓存、断点与导出
full_scene.py           整场识别与测速浏览
speed225.py             ASR 推理及测速
vllm_bridge.py          Windows/WSL 推理桥接
vllm_wsl.py             WSL vLLM 文字生成
video_admin.py/.html    H/Z 资料审核页面
review234.py            提示复核、备份与待重跑
exchange231.py          网站交换协议
settings.json           合集及成员配置
zj/                     参考算法模块（必须保留）
models/                 本地模型，不入库
data/                   音轨、资料、缓存、结果，不入库
```

`data/source/` 为原始资料，`data/edits/` 和 `data/video_admin/` 为人工资料及审核状态，`data/audio/` 为音轨，`data/private/` 为声纹及内部缓存，`data/lines_229/` 为正式字幕，`data/exchange/` 为网站交接，`data/export/` 为本地导出。目录名中的旧版本号是兼容标识，不代表应删除或迁移。备份时优先保留人工标注、资料、声纹库及正式字幕。

## 10. 常见问题

- **Windows 1455 / 页面文件太小**：系统提交内存不足，不等同于显存不足。运行 `sysdm.cpl`，在高级 → 性能 → 高级 → 虚拟内存中启用系统管理分页文件，预留磁盘空间并按提示重启。程序可能生成较小的权重分片副本，原模型不变。
- **CUDA OOM**：关闭其他 GPU 程序；原生对齐显存不足可尝试 `settings.json` 中的 `aligner_cpu: true`。vLLM 单独调低 batch/显存预算或恢复原生后端。
- **音轨时长与分 P 不符**：查看下载校验和 `data/private/pcm230/` 诊断，不要直接忽略明显截断。
- **字幕重复识别**：查看批量入口打印的跳过数量及重跑原因；检查 H 资料是否变动、分 P 是否完整。不要删除旧结果。
- **Conda 无法激活**：在已初始化 Conda 的终端执行 `conda activate jxmn` 后运行 `python menu.py`；vLLM 模式使用 `start_vllm.cmd`。
- **缺少 zj 模块**：补齐完整源码中的 `zj/`，不是安装同名第三方包。

## 11. 开发、许可与隐私

本仓库应仅提交源码、必要的配置模板、HTML 页面、测试代码及可公开的测试夹具。不要提交账号 Cookie、访问令牌、音轨、声纹样本、人工标注、内部识别结果或模型权重。`.gitignore` 不会自动移除已经被 Git 跟踪的文件，发布前务必检查 `git status` 与 `git ls-files`，如曾提交密钥应立即撤销并更换。

可按需运行 `python test_local.py`、`python test_229.py`、`python test_234.py`、`python test_resume235.py` 等离线测试；测试通过不等于实际 GPU 性能或声纹准确率已验证。部分测试需要完整 `zj/` 及相应夹具。

项目部分声纹、字幕融合、清洗、对齐、WBI 和参考数据库逻辑适配自 [RicojrH/zhijiang-database](https://github.com/RicojrH/zhijiang-database)，保留其 MIT 许可文件 `LICENSE.zhijiang`。各模型和第三方依赖遵循各自许可；本项目自身许可由维护者另行确定。仅处理有权使用的录播和经适当授权的声纹素材，遵守平台规则及隐私要求。
