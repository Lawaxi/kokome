import json
import tempfile
import unittest
import wave
import sys
from pathlib import Path
from unittest.mock import patch, Mock
from contextlib import nullcontext
from types import SimpleNamespace as NS

import numpy as np
import archive as a
import compare25 as c
import dual_worker as d
from zj import reference as ref
from zj.engine import VoiceprintEngine
import report25 as report


def row(s,e,content,**kw):
    return dict(start_sec=s,end_sec=e,content=content,**kw)


class Reference(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.wav = self.root / "a.wav"
        with wave.open(str(self.wav), "wb") as w:
            w.setparams((1,2,16000,0,"NONE",""))
            w.writeframes(bytes(32000*33))

    def test_merge(self):
        with patch.object(ref, "_detect_speech_spans_in_block",
                          side_effect=[[(28*16000,30*16000)],[(0,16000)]]) as detector:
            self.assertEqual(ref.segment_wav_spans_for_qwen3(self.wav, block_sec=30),[(28,31)])
            self.assertEqual(detector.call_args.kwargs["max_chunk_sec"],30)
        self.assertEqual(ref.segment_wav_spans_for_qwen3(self.wav,use_silero_vad=False),[])

    def test_decode(self):
        model = Mock(max_new_tokens=512)
        model.transcribe.return_value = [dict(text="你好。",time_stamps=[
            dict(text="你好",start_time=1.123,end_time=1.956)])]
        item = c.decode(model,np.zeros(48000),3400,3403)
        self.assertEqual(item["tokens"][0][1],3401.123)
        self.assertEqual(item["rows"][0]["end_sec"],3401.96)
        self.assertEqual(model.max_new_tokens,512)
        self.assertEqual(item["limit"],67)
        model.transcribe.return_value = [NS(text=c.m.CONTEXT,time_stamps=None)]
        self.assertEqual(c.decode(model,None,0,30)["rows"],[])
        model.transcribe.side_effect = RuntimeError("oom")
        with self.assertRaises(RuntimeError):
            c.decode(model,None,0,30)
        self.assertEqual(model.max_new_tokens,512)

    def test_resume(self):
        cache=self.root/"cache"
        model=Mock(max_new_tokens=512)
        model.transcribe.side_effect=[[NS(text="今天真好。")],RuntimeError("interrupted"),[NS(text="是啊。")]]
        torch=NS(inference_mode=nullcontext,cuda=Mock())
        with patch.dict(sys.modules,torch=torch), patch.object(c.vad25,"spans",return_value=[[0,4],[4,10]]) as seg, patch.object(c.m,"get_model",return_value=model):
            with self.assertRaises(RuntimeError):
                c.reference_asr(self.wav,cache,3300)
            rows,chunks=c.reference_asr(self.wav,cache,3300)
            self.assertEqual(model.transcribe.call_count,3)
            self.assertEqual(seg.call_count,1)
            self.assertEqual([x["begin"] for x in chunks],[3300,3304])
            self.assertEqual(len(rows),2)

    def test_windows(self):
        engine=object.__new__(VoiceprintEngine)
        engine.device="cpu"
        engine.trace_windows=True
        seen=[]
        def take(f,spans,*args,**kwargs):
            seen.extend(spans)
            return [(0,0)]*len(spans)
        engine.extract_spans_batch=take
        engine.score_window=lambda *args: (d.NON_MEMBER_LABEL,[],False,.1,.1)
        with patch.dict("os.environ",JXMN_REFINE="0"):
            rows=d.tag(engine,self.wav,[row(3300.1,3300.26,"看这个直播。"),row(3304,3306,"第二句。")],3300)
        self.assertEqual([tuple(w[1:]) for r in rows for w in r["voice_windows"]],seen)
        self.assertEqual(rows[-1]["voice_windows"][-1][0],"fallback")

    def test_official(self):
        line=row(20.004,21.117,"你们好")
        out=ref.clean_bcc_payload([line,line,row(22,23,"【音乐】")])
        self.assertEqual([(i.start_sec,i.end_sec) for i in out],[(20,21.12)])

    def test_labels_are_posthoc(self):
        doc=dict(key="BV1wGmZzMEMc_P1_44534399123",start=3920,end=3930,lanes={})
        for k in ("A","B"):
            doc["lanes"][k]=dict(rows=[row(3925,3926,"看这个直播！",speaker_name="千千" if k=="B" else "其他/原声")])
        self.assertEqual(report.evaluate(doc)[0]["hits"],{"A":False,"B":True})
        doc["lanes"]["A"]["rows"]*=2
        self.assertEqual(report.evaluate(doc)[0]["hits"],{})

    def test_lanes(self):
        e=dict(bvid="BV1jXCPzvEXW",bilibili={"title":"测试</script>"})
        p=dict(page=1,cid=44205081231)
        raw=[row(3442,3443,"你好")]
        def tag(cmd,env,**kwargs):
            path=Path(cmd[-1])
            job=a.read(path)
            self.assertTrue(job["debug"])
            a.save(path,[dict(r,speaker_ids=[],member_ids=[],overlap=False,
                         speaker_name="其他/原声",methods=[],speaker_conf=0,score_type="拒识分")
                         for r in job["rows"]])
            return NS(returncode=0)
        with (patch.object(a,"D",self.root),patch.object(a,"audio",return_value=self.wav),
              patch.object(c.m,"convert",side_effect=lambda s,w,*args:w.write_bytes(s.read_bytes())),
              patch.object(c.m,"asr",return_value=raw),patch.object(c.m,"official",return_value=[]) as other,
              patch.object(c,"reference_asr",return_value=(raw,[])),patch.object(d,"inputs",return_value=([],"same")),
              patch.object(c.sp,"run",side_effect=tag) as worker):
            c.process(e,p,3441,33,"AB",True)
            self.assertEqual([x.kwargs["env"]["JXMN_REFINE"] for x in worker.call_args_list],["1","0"])
            self.assertEqual(other.call_count,1)
            self.assertFalse((a.D/"lines").exists())
            html=next((a.D/"tests").glob("*AB.html")).read_text("utf8")
            self.assertNotIn("测试</script>",html)
            self.assertNotIn("%%PCM%%",html)
            self.assertNotIn("%%DATA%%",html)

if __name__ == "__main__":
    unittest.main()
