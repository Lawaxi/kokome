"""Opt-in production backend, retaining original segmentation and cleanup."""
import os,subprocess,tempfile,time
from pathlib import Path
from types import SimpleNamespace

def stream(wav,spans,prompt,torch,stats):
    import numpy as np
    import archive as a
    from zj.reference import _read_wav_span_chunks_as_float32 as read_audio
    from compare25 import decode
    from qwen_asr import Qwen3ForcedAligner
    distro=os.getenv('JXMN_WSL_DISTRO','Ubuntu'); prefix=['wsl.exe','-d',distro,'--']
    def wpath(p):
        return subprocess.check_output(prefix+['wslpath','-a',str(p)],text=True,encoding='utf8').strip()
    with tempfile.TemporaryDirectory(prefix='vllm_',dir=wav.parent) as tmp:
        root=Path(tmp); job=root/'job.json'
        for i in range(0,len(spans),16):
            blocks=read_audio(wav,spans[i:i+16])
            if len(blocks)!=len(spans[i:i+16]): raise RuntimeError('WAV 切块不完整')
            for j,(_,_,audio) in enumerate(blocks,i): np.save(root/f'{j}.npy',audio,allow_pickle=False)
        a.save(job,dict(spans=spans,prompt=prompt)); start=time.perf_counter()
        subprocess.run(prefix+['bash','-lc','exec "$HOME/.jxmn-vllm/bin/python" "$@"','jxmn',wpath(Path(__file__).with_name('vllm_wsl.py')),wpath(job),wpath(a.M/'Qwen3-ASR-1.7B'),'--memory',os.getenv('JXMN_VLLM_MEMORY','.75'),'--batch',os.getenv('JXMN_VLLM_BATCH','16')],check=True)
        texts=a.read(root/'texts.json'); stats['vllm_sec']=time.perf_counter()-start
        if not isinstance(texts,list) or len(texts)!=len(spans): raise RuntimeError('vLLM 返回数量不符')
        start=time.perf_counter(); aligner=Qwen3ForcedAligner.from_pretrained(str(a.M/'Qwen3-ForcedAligner-0.6B'),dtype=torch.bfloat16,device_map='cuda:0')
        class Result:
            def __init__(self,text,ts): self.value=SimpleNamespace(text=text,time_stamps=ts)
            def transcribe(self,**kwargs): return [self.value]
        for i in range(0,len(spans),4):
            blocks=read_audio(wav,spans[i:i+4]); group=texts[i:i+4]; valid=[j for j,t in enumerate(group) if t.strip()]; aligned={}
            if valid:
                result=aligner.align(audio=[(blocks[j][2],16000) for j in valid],text=[group[j] for j in valid],language=['Chinese']*len(valid))
                if len(result)!=len(valid): raise RuntimeError('对齐返回数量不符')
                aligned=dict(zip(valid,result))
            for j,(s,e,x) in enumerate(blocks): yield decode(Result(group[j],aligned.get(j)),x,s,e,prompt)
            print('ForcedAligner',min(i+4,len(spans)),'/',len(spans),flush=True)
        stats['align_sec']=time.perf_counter()-start
