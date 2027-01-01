import tempfile,unittest,wave,sys
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace as NS
from contextlib import nullcontext
import speed225 as s
import k224
import k221 as k
import archive as a
import migration as m
import vad25

class Model:
    max_new_tokens=512
    def transcribe(self,audio,language,context,return_time_stamps):
        assert len(audio)==len(language)==len(context)
        return [dict(text='你好。',time_stamps=[dict(text='你好',start_time=1.1,end_time=1.8)]) for _ in audio]

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.torch=NS(inference_mode=nullcontext,cuda=Mock(OutOfMemoryError=MemoryError))
        self.model=Model()
        self.items=[(0,4,None),(5,9,None)]
    def test_batch(self):
        def run(b):return s.decode(self.model,self.items,'热词',b,self.torch)
        self.assertEqual(run(1),run(2))
        self.assertEqual(run(2)[0][1]['rows'][0]['start_sec'],6.1)
        self.assertEqual(self.model.max_new_tokens,512)
        old=self.model.transcribe
        def fail(**kw):
            if len(kw['audio'])>1:raise RuntimeError('CUDA out of memory')
            return old(**kw)
        self.model.transcribe=fail
        rows,broke=run(2)
        self.assertTrue(broke)
        self.assertEqual(rows,run(1)[0])
        self.model.transcribe=Mock(side_effect=RuntimeError('other failure'))
        with self.assertRaisesRegex(RuntimeError,'other failure'):run(2)
    def test_summary(self):
        t=dict.fromkeys(s.STAGES,10)
        t.update(recognition=30,total=50,download=1000)
        r=s.timing_summary([dict(duration=600,timing=t)])
        self.assertEqual((r['minutes_per_hour'],r['factor']),(5,12))
        self.assertEqual(s.scores([dict(speaker_name='阿花',speaker_conf={'阿花':.38}),dict(speaker_name=k.OTHER)]),dict(lt_040=1,other=1))
    def test_worker(self):
        wav=self.home/'source.wav'
        with wave.open(str(wav),'wb') as w:
            w.setparams((1,2,16000,0,'NONE',''))
            w.writeframes(bytes(32000*16))
        job=self.home/'asr.json'
        k.save(job,dict(wav=str(wav),ref=dict(end=16),batch=2,prompt='热词',event={},official_requested=True,
                         official=[dict(start_sec=12,end_sec=13,content='大家晚上好啊')]))
        with patch.dict(sys.modules,torch=self.torch),patch.object(vad25,'spans',return_value=[[0,4],[5,9],[9,12]]),patch.object(m,'get_model',return_value=self.model):
            s.asr_worker(job)
        out=a.read(job.with_suffix('.out'))
        self.assertEqual(out['detail']['chunks'],3)
        self.assertEqual(out['detail']['fusion']['official_input'],1)
        self.assertEqual(out['rows'][0]['start_sec'],1.1)
    def test_guard(self):
        h='阿花'
        rows=[dict(start=1,end=2,tracks={'0':1},cos=[.48,.3],overlap=0,
             experiment223=dict(Off=h,On=k.OTHER,Auto=k.OTHER,auto_uses_guest=True))]
        ev=[dict(who='0',start=i*2,end=i*2+2,scores=[.57,.38]) for i in range(10)]
        lane=dict(track_stats223={'0':dict(recurring=False)},rows=rows,evidence=ev)
        def output():return list(k224.infer(lane,[h,'等等'],[h]))
        self.assertEqual(output(),[h])
        rows[0].update(truth='等等',text='等等')
        self.assertEqual(output(),[h])
        rows[0]['tracks']['1']=.1
        self.assertEqual(output(),[k.OTHER])
        rows[0]['tracks']={'0':1}
        lane['track_stats223']['0']['recurring']=True
        self.assertEqual(output(),[k.OTHER])
