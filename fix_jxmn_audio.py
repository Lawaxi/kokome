"""Windows · jxmn-diarization. Run with --fix for targeted repair, no flags for diagnosis."""
from pathlib import Path
from importlib import metadata
import argparse
import json
import os
import re
import subprocess
import sys

BASE = Path(__file__).resolve().parent
LOG = BASE / "jxmn_audio_check.txt"
INDEX = "https://download.pytorch.org/whl/cu128"
SUPPORTED = {"2.8.0", "2.9.0", "2.9.1", "2.10.0", "2.11.0"}
VC_URL = "https://aka.ms/vc14/vc_redist.x64.exe"

# Import native libraries in child processes. Windows cannot replace a loaded DLL.
PROBE = r"""
import ctypes, sys, json, pathlib, importlib.metadata as md, traceback
data=dict(gpu=False,cuda=None,torch_ok=False,audio_ok=False,vc_missing=[],dll_errors=[],version=None)
try:
    import torch
    data.update(torch_ok=True, version=str(torch.__version__), cuda=torch.version.cuda)
    if torch.cuda.is_available():
        torch.zeros(1,device='cuda')
        data['gpu']=True
        print('GPU:',torch.cuda.get_device_name(0))
except Exception:
    traceback.print_exc()
print('Torch:',data['version'],'CUDA runtime:',data['cuda'],'GPU usable:',data['gpu'])
try:
    import torchaudio
    print('TorchAudio:',torchaudio.__version__)
    data['audio_ok']=True
except Exception:
    traceback.print_exc()
if not data['audio_ok'] or not data['torch_ok']:
    try:
        p=pathlib.Path(md.distribution('torchaudio').locate_file('torchaudio/lib/libtorchaudio.pyd'))
        print('libtorchaudio.pyd:', p, 'exists:',p.is_file())
    except md.PackageNotFoundError:
        print('torchaudio not installed')
    vc=['MSVCP140.dll','VCRUNTIME140_1.dll','VCRUNTIME140.dll']
    libs=vc+['torch_cpu.dll']
    if data['cuda']:
        libs+=['torch_cuda.dll','cudart64_'+str(data['cuda']).split('.')[0]+'.dll']
    for lib in libs:
        try:
            ctypes.WinDLL(lib)
            print(lib,'OK')
        except OSError as e:
            print(lib,'FAILED',e)
            data['dll_errors'].append(lib)
            if lib in vc:
                data['vc_missing'].append(lib)
print('JXRESULT='+json.dumps(data))
"""

LOAD = r"""
from pathlib import Path
import sys, torch
from pyannote.audio import Pipeline, Model
print('pyannote.audio import OK',flush=True)
folder=Path(sys.argv[1])
missing=[x for x in ['config.yaml','embedding/pytorch_model.bin','segmentation/pytorch_model.bin','plda/plda.npz','plda/xvec_transform.npz'] if not (folder/x).is_file()]
if missing:
    print('Missing model files:',folder,missing)
    sys.exit(3)
device=torch.device('cuda')
p=Pipeline.from_pretrained(str(folder))
p.to(device)
m=Model.from_pretrained(str(folder/'embedding'/'pytorch_model.bin')).eval().to(device)
with torch.inference_mode():
    v=m(torch.randn(1,1,48000,device=device)*0.01)
    if not torch.isfinite(v).all().item(): raise RuntimeError('Embedding check failed')
print('Community-1 OK | CUDA | embedding shape',tuple(v.shape))
"""


def note(text):
    line = re.sub(r"(?i)https?://[^\s]+", "[URL]", str(text))
    line = re.sub(r"hf_[a-zA-Z0-9]{10,}", "[TOKEN]", line)
    line = line.replace(str(Path.home()), "%USERPROFILE%")
    print(line, flush=True)
    with LOG.open("a",encoding="utf-8") as f:
        print(line,file=f)


def child(*args):
    run=subprocess.run([sys.executable,*args], env={**os.environ,"PYTHONUTF8":"1",
        "HF_HUB_OFFLINE":"1","PYANNOTE_METRICS_ENABLED":"0"},
        encoding="utf-8",errors="replace",stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    note(run.stdout.rstrip())
    return run


def probe():
    r=child("-c",PROBE)
    rows=[line[9:] for line in r.stdout.splitlines() if line.startswith('JXRESULT=')]
    if r.returncode or not rows:
        raise SystemExit("诊断子进程异常退出，未继续安装。请查看日志。")
    return json.loads(rows[-1])


def version(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def action(state,force_pair=False):
    if state["vc_missing"]:
        return "runtime"
    if state["audio_ok"] and state["gpu"] and not force_pair:
        return "ok"
    if not force_pair and state["torch_ok"] and state["gpu"] and state["cuda"]=="12.8":
        ver=state["version"].split("+")[0]
        if ver in SUPPORTED:
            return ver
    return "pair"


def install(which):
    if which=="pair":
        packages=["torch==2.11.0+cu128","torchaudio==2.11.0+cu128"]
        if version("torchvision"):
            packages.append("torchvision==0.26.0+cu128")
    else:
        packages=["torchaudio=="+which+"+cu128"]
    note("将重装 "+", ".join(packages))
    # No blanket upgrades. The pip resolver only replaces explicitly listed packages.
    cmd=[sys.executable,"-m","pip","--isolated","install","--only-binary=:all:",
         "--force-reinstall","--no-deps","--index-url",INDEX,*packages]
    rc=subprocess.call(cmd)
    if rc:
        note("pip 安装未成功，退出码 "+str(rc)+"。详细下载错误见本窗口。")
        raise SystemExit(rc)


def main():
    parser=argparse.ArgumentParser(description="jxmn 说话人环境检查与定向修复")
    opt=parser.add_mutually_exclusive_group()
    opt.add_argument("--fix",action="store_true",help="在当前声纹环境按检查结果修复")
    opt.add_argument("--pair",action="store_true",help="强制使用 2.11.0 + cu128 组合，下载量较大")
    args=parser.parse_args()
    if sys.platform!="win32" or sys.maxsize<=2**32 or sys.version_info[:2]!=(3,12):
        raise SystemExit("此工具用于 Windows x64、Python 3.12 的 jxmn-diarization 环境。")
    if Path(sys.prefix).name.lower()!="jxmn-diarization" or not (Path(sys.prefix)/"conda-meta").is_dir():
        raise SystemExit("当前解释器不在 jxmn-diarization 中，已停止。请先 conda activate jxmn-diarization")
    LOG.write_text("",encoding="utf-8")
    note("Python "+sys.version+" | "+sys.executable)
    for name in ["torch","torchaudio","torchvision","torchcodec","pyannote.audio"]:
        note(name+" : "+str(version(name)))
    child("-m","pip","check")
    state=probe()
    which=action(state,args.pair)
    if which=="runtime":
        note("微软 VC++ 运行库加载失败。请安装或修复官方 x64 运行库，重开 CMD 后再运行。")
        print(VC_URL)
        return 1
    if which!="ok":
        if not (args.fix or args.pair):
            note("仅诊断，未修改。加 --fix 可执行修复。")
            return 1
        if which=="pair":
            note("未能沿用已知的 cu128 组合，改用 2.11.0 配套包，可能需要下载数 GB。")
        install(which)
        check=child("-m","pip","check")
        if check.returncode:
            note("环境仍有依赖冲突，请保留上方 pip check 输出。")
        state=probe()
    if not state["audio_ok"] or not state["gpu"]:
        note("TorchAudio 或 GPU 检查仍未通过，停止。无需重新下载模型。")
        return 1
    note("TorchAudio + CUDA OK，正在离线验证 Community-1 和声纹模型。")
    r=child("-c",LOAD,str(BASE/"models"/"pyannote-community-1"))
    if r.returncode:
        note("TorchAudio 已通过，后续失败在 pyannote 或模型加载阶段。")
        return 1
    note("验证通过。可切回 jxmn 环境，在菜单 5 采样。")
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    finally:
        if LOG.exists(): print("本地诊断日志",LOG)
