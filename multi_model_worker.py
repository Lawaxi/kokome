"""Independent model process; no project voiceprint imports."""
import json, os, sys, time, subprocess, wave
from pathlib import Path
os.environ['HF_HUB_OFFLINE']='1'
os.environ['TRANSFORMERS_OFFLINE']='1'
ROOT=Path(__file__).resolve().parent
DIRS={'nemotron':'Nemotron-3-Diarization','moss':'MOSS-Transcribe-Diarize','dots':'dots.scribe-mini'}

def run(kind,wav,out):
    import torch
    import numpy as np
    model_path=str(ROOT/'models'/DIRS[kind])
    device='cuda' if torch.cuda.is_available() else 'cpu'
    if device=='cuda': torch.cuda.reset_peak_memory_stats()
    t=time.perf_counter()
    if kind=='nemotron':
        from transformers import AutoProcessor, AutoModelForAudioFrameClassification
        p=AutoProcessor.from_pretrained(model_path,local_files_only=True)
        m=AutoModelForAudioFrameClassification.from_pretrained(model_path,local_files_only=True).to(device).eval()
        with wave.open(wav,'rb') as f: audio=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(np.float32)/32768
        inputs=p(audio,sampling_rate=16000).to(m.device,dtype=m.dtype)
        with torch.inference_mode(): logits=m(**inputs).logits
        raw=p.extract_speaker_dict(logits,inputs.attention_mask)[0]
        rows=[dict(start=float(r['Start']),end=float(r['End']),speaker=str(r['Speaker']),text='') for r in raw]
    elif kind=='moss':
        from transformers import AutoModelForCausalLM, AutoProcessor
        from moss_transcribe_diarize import parse_transcript
        from moss_transcribe_diarize.inference_utils import build_transcription_messages,generate_transcription
        dtype=torch.bfloat16 if device=='cuda' else torch.float32
        m=AutoModelForCausalLM.from_pretrained(model_path,trust_remote_code=True,local_files_only=True,dtype='auto',attn_implementation='sdpa').to(dtype=dtype).to(device).eval()
        p=AutoProcessor.from_pretrained(model_path,trust_remote_code=True,local_files_only=True)
        result=generate_transcription(m,p,build_transcription_messages(wav),max_new_tokens=4096,do_sample=False,device=torch.device(device),dtype=dtype)
        raw=result['text']
        rows=[dict(start=float(r.start),end=float(r.end),speaker=str(r.speaker),text=r.text) for r in parse_transcript(raw)]
    else:
        exe=Path(sys.executable).parent/'Scripts'/'dots.scribe-mini.exe' if os.name=='nt' else Path(sys.executable).parent/'dots.scribe-mini'
        target=Path(out).with_suffix('.dots.json')
        subprocess.run([str(exe),wav,'--device',device,'--model',model_path,'--output',str(target)],check=True)
        raw=json.loads(target.read_text(encoding='utf-8-sig'))
        rows=[dict(start=float(r['start_s']),end=float(r['end_s']),speaker=str(r['speaker']),text=r['text']) for r in raw['segments']]
    if not rows: raise RuntimeError('模型没有返回可解析的发言区间')
    Path(out).write_text(json.dumps(dict(segments=rows,raw=raw,device=device,seconds=time.perf_counter()-t,peak_allocated_bytes=(torch.cuda.max_memory_allocated() if device=='cuda' and kind!='dots' else None)),ensure_ascii=False,default=lambda x:x.item()),encoding='utf8')

if __name__=='__main__': run(*sys.argv[1:])
