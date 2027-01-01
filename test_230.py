"""Camera queue, worker isolation, exports and timestamp recovery. No model downloads."""
import os,sys,tempfile,unittest,subprocess,wave,sqlite3
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import ExitStack
import archive as a
import bank230 as b
import camera_samples as cam
import enrollment as en
import full_scene as f
import k221 as k
import migration
import pipeline229 as prod
import pcm230
import test_229 as previous


class Camera(unittest.TestCase):
    def setUp(self):
        ctx=ExitStack()
        self.addCleanup(ctx.close)
        self.home=Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        ctx.enter_context(patch.object(a,'D',self.home))
        ctx.enter_context(patch.object(cam,'HOME',self.home/'private'/'camera'))
        ctx.enter_context(patch.dict(sys.modules,winsound=Mock(SND_FILENAME=1,SND_NODEFAULT=2,SND_ASYNC=4)))
        (cam.HOME/'clips').mkdir(parents=True)
        with wave.open(str(cam.HOME/'clips'/'a.wav'),'wb') as w:
            w.setparams((1,2,16000,0,'NONE',''))
            w.writeframes(b'\x00\x01'*32000+b'\x01\x00'*32000)
        self.row=dict(bvid='BV1eHVz6BErV',start=2250.,end=2254.,clip='a.wav')
        a.save(cam.HOME/'index.json',dict(version=2,groups=[dict(rows=[self.row])]))
        a.save(cam.HOME/'labels.json',dict.fromkeys(['a.wav'],'camera'))

    def test_crop(self):
        orig=en.HOME
        with patch('builtins.input',side_effect=['3','0 1.7','2.2 4','s']),patch.object(en,'keypress',side_effect=['c','1','1','q']):
            cam.review()
        self.assertEqual(orig,en.HOME)
        self.assertEqual(len(b.camera_inputs()),2)
        rows=a.read(cam.HOME/'index.json')['groups'][0]['rows']
        self.assertEqual(rows[-1]['start'],2252.2)
        self.assertIsNone(a.read(cam.HOME/'labels.json')['a.wav'])
        with patch('builtins.input',side_effect=['2']),patch.object(en,'keypress',side_effect=[]):
            cam.review()

    def test_undo(self):
        with patch('builtins.input',side_effect=['3','0 2','s']),patch.object(en,'keypress',side_effect=['c','1','u','q']):
            cam.review()
        self.assertEqual(len(b.camera_inputs()),1)
        self.assertEqual(a.read(cam.HOME/'labels.json'),{'a.wav':'camera'})
        self.assertEqual(a.read(cam.HOME/'index.json')['groups'][0]['rows'],[self.row])

    def test_seven_classifier(self):
        code="""
import dual_worker as dw, numpy as np, lab216 as lab
assert dw.VOICEPRINT_MEMBERS[-1]=='camera' and lab.LABELS[-1]=='摄像头'
assert len(lab.LABELS)==7 and '摄像头' not in lab.PUBLIC
assert dw.BANK.parent.name=='seven'
e=object.__new__(dw.VoiceprintEngine)
e.members=list(dw.VOICEPRINT_MEMBERS)
e.idx_map={k:i for i,k in enumerate(e.members)}
e.reject_cos_th=.36
y=np.arange(7).repeat(3)
c,w=np.eye(192,dtype=np.float32)[y],np.eye(256,dtype=np.float32)[y]
W,b=dw.fit_calibrated_classifier(c,w,y,steps=150)
assert W.shape==(448,7)
e.set_classifier(c,y,W,b)
z=dw._l2_norm(np.r_[.75*c[-1],.25*w[-1]])
assert e.score_window(c[-1],z,e.members)[0]=='camera'
"""
        subprocess.run([sys.executable,'-c',code],cwd=a.ROOT,env=dict(os.environ,JXMN_CAMERA_WORKER='1'),check=True)
        self.assertNotIn('camera',en.NAMES)

    def test_gap_and_truncation(self):
        source=self.home/'test.m4a'
        target=self.home/'test.wav'
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i',
                        'sine=frequency=440:sample_rate=16000:duration=12','-af',
                        "aselect='not(between(t,4,7))'",'-c:a','aac',str(source)],check=True)
        bv=self.row['bvid']
        p=dict(page=1,cid=42,duration_sec=12)
        dur,_,log=pcm230.decode(source,target,p,bv,migration.convert)
        self.assertAlmostEqual(dur,12,delta=.1)
        self.assertLess(log['decoded'],10)
        self.assertGreater(log['gaps'],2.8)
        with wave.open(str(target)) as w:
            w.setpos(5*16000)
            self.assertEqual(w.readframes(1600),bytes(3200))
        with self.assertRaisesRegex(ValueError,'PCM 时长检查失败'):
            pcm230.decode(source,target,dict(p,duration_sec=30),bv,migration.convert)
        self.assertTrue(source.is_file())


class CameraExport(unittest.TestCase):
    setUp=previous.Pipeline.setUp

    def worker(self,cmd,**kwargs):
        if 'k219.py' not in cmd[1]:return previous.Pipeline.worker(self,cmd,**kwargs)
        self.assertEqual(kwargs['env']['JXMN_CAMERA_WORKER'],'1')
        ref=a.read(Path(cmd[-1]))[0]['ref']
        lane=dict(evidence=[],rows=[previous.sample(i,'摄像头') for i in range(2)])
        for r in lane['rows']:r['cos']=[.2]*6+[.79]
        k.save(Path(cmd[-1]).with_suffix('.out'),dict(bank=prod.digest(b.seven()),labels=k.LABELS+['摄像头'],
             sources=[dict(key=ref['key'],lanes=dict(full=lane))]))

    def test_both_exports(self):
        b.seven().parent.mkdir(parents=True,exist_ok=True)
        b.seven().write_bytes(b'7')
        k.save(f.META,{self.bv:dict(self.meta,participants=['ahua','camera'])})
        self.assertEqual(f.metadata(self.bv,True)[1:],(['阿花','摄像头'],False))
        self.assertEqual(f.metadata(self.bv)[1:],(['阿花'],True))
        self.assertTrue(prod.batch(self.items))
        doc=a.read(prod.result_path(self.bv))
        self.assertEqual(doc['parts'][0]['rows'][0]['speaker_ids'],['camera'])
        for internal in (True,False):
            root=prod.publish([self.event],internal=internal)
            self.assertEqual('internal_export' in root.parts,internal)
            out=a.read(root/'events'/(self.bv+'.json'))
            self.assertEqual('camera' in out['live']['participants'],internal)
            self.assertEqual(len(out['parts'][0]['subtitles']),2 if internal else 0)
            db=sqlite3.connect(root/'jxmn.sqlite')
            try:self.assertEqual(db.execute("select count(*) from subtitles where speaker_name='摄像头'").fetchone()[0],4 if internal else 0)
            finally:db.close()

if __name__=='__main__':unittest.main()
