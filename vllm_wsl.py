"""WSL-only Qwen text generation; no aligner or speaker models resident."""
import argparse,json,time
from pathlib import Path

def main():
    p=argparse.ArgumentParser(); p.add_argument('job'); p.add_argument('model'); p.add_argument('--memory',type=float,default=.75); p.add_argument('--batch',type=int,default=16); args=p.parse_args()
    import numpy as np
    from qwen_asr import Qwen3ASRModel
    job=Path(args.job); spec=json.loads(job.read_text(encoding='utf8')); start=time.perf_counter()
    model=Qwen3ASRModel.LLM(model=args.model,dtype='bfloat16',gpu_memory_utilization=args.memory,max_model_len=4096,max_num_seqs=args.batch,enforce_eager=True,max_inference_batch_size=args.batch,max_new_tokens=512)
    print('vLLM loaded',round(time.perf_counter()-start,2),flush=True)
    out=[]
    for i in range(0,len(spec['spans']),args.batch):
        group=spec['spans'][i:i+args.batch]; audio=[(np.load(job.parent/f'{j}.npy',allow_pickle=False),16000) for j in range(i,i+len(group))]
        result=model.transcribe(audio=audio,language=['Chinese']*len(group),context=[spec['prompt']]*len(group),return_time_stamps=False)
        if len(result)!=len(group): raise RuntimeError('ASR count mismatch')
        out.extend(str(r.text or '') for r in result); print('vLLM',len(out),'/',len(spec['spans']),flush=True)
    (job.parent/'texts.json').write_text(json.dumps(out,ensure_ascii=False),encoding='utf8')
    print('vLLM seconds',round(time.perf_counter()-start,2),flush=True)
if __name__=='__main__': main()
