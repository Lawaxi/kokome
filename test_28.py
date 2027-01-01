import unittest
from pathlib import Path
from unittest.mock import patch
import tempfile,wave
import numpy as np
from speaker28 import EvidenceEngine,decide,tag_c
import archive as a
import dual_worker as dw
import compare25,recognize,tools28
from zj.terms28 import context,correct_rows
import group_samples
from zj import engine as core


class TestC(unittest.TestCase):
    def test_conservative(self):
        def decision(multi,whole):
            wins=[dict(mode='multi',counts=x) for x in multi]
            if whole:wins.append(dict(mode='probe',label=whole,ranking=[[whole,.8,.9]]))
            return decide('阿花+千千','vote',wins)[0]
        self.assertEqual(decision([['阿花','千千'],['阿花']],'阿花'),'阿花')
        self.assertEqual(decision([['阿花','千千'],['千千']],'千千'),'千千')
        for votes,whole in [([['阿花'],['千千']],'千千'),([['阿花','千千']],'阿花'),
                           ([['千千']],'阿花'),([['千千']],None),([['血姬']],'血姬'),
                           ([['千千']],'其他/原声'),([['千千']],'千千+血姬')]:
            self.assertEqual(decision(votes,whole),'阿花+千千')
        for m in ['single','smooth','fallback']:
            self.assertEqual(decide('阿花+千千',m,[])[0],'阿花+千千')

    def test_feature_path(self):
        eng=object.__new__(EvidenceEngine)
        eng.members=list(core.VOICEPRINT_MEMBERS)
        eng.idx_map={k:i for i,k in enumerate(eng.members)}
        eng.device='cpu';eng.reject_cos_th=.36
        x=np.eye(192,dtype=np.float32)[:6]
        weight=np.eye(448,6,dtype=np.float32)*9
        eng.set_classifier(x,np.arange(6),weight,np.zeros(6))
        def vector(k):
            v=x[eng.idx_map[k]]
            return v, np.pad(v,(0,256))
        c,w=vector('chenzai');h,y=vector('ahua')
        overlap=((c+h)/2,(w+y)/2)
        with tempfile.TemporaryDirectory() as t:
            wav=Path(t)/'input.wav'
            with wave.open(str(wav),'wb') as f:
                f.setparams((1,2,16000,0,'NONE',''));f.writeframes(bytes(16000*6))
            for debug in (False,True):
                with patch.object(core.VoiceprintEngine,'extract_spans_batch',side_effect=[[(c,w),overlap],[(c,w)]]) as take:
                    r=tag_c(eng,wav,[dict(start_sec=3300,end_sec=3302,content='原句')],3300,debug,dw.tag,dw.assign)[0]
                self.assertEqual(r['speaker_ids'],['chenzai'])
                self.assertEqual(r['decision'],'whole_agrees')
                self.assertEqual(r['member_ids'],[])
                self.assertEqual(r['before_check']['speaker_name'],'臣在+阿花')
                self.assertNotIn('臣在',str(recognize.public_line(r)))
                self.assertEqual(r['speaker_evidence']['阿花']['solo'],0)
                self.assertEqual(r['speaker_evidence']['臣在']['solo'],1)
                self.assertEqual('windows' in r,debug)
                self.assertEqual(take.call_count,2)

    def test_dictionary(self):
        event=dict(live=dict(type='solo',host='moli',participants=['chenzai']),bilibili=dict(title='茉莉 MC'))
        prompt=context(event,{},'')
        self.assertTrue(prompt.startswith('茉莉、茉莉星超人'))
        self.assertIn('月神下的祈祷',prompt)
        self.assertIn('MC之王',prompt)
        self.assertIn('花开',prompt)
        self.assertEqual(len(prompt.split('、')),len(set(prompt.split('、'))))
        self.assertEqual(correct_rows([dict(content='说 M C 花题')],event)[0]['content'],'说 MC话题')

    def test_C_menu9(self):
        import migration as m
        with tempfile.TemporaryDirectory() as t,patch.object(a,'D',Path(t)),patch.object(m,'prepare'),patch.object(a,'download'),patch.object(compare25,'process',return_value={'C':{'rows':[]}}) as call:
            m.run([({'bvid':'bv'},dict(page=1,cid=1,duration_sec=122))])
            self.assertEqual(call.call_args.args[-1],'C')

    def test_K_no_leak(self):
        samples=[(k,b,Path(str(i)),None) for i,(k,b) in enumerate([('ahua','A'),('ahua','A'),('ahua','B'),('chenzai','C')])]
        x=np.array([[1.,0.],[1.,0.],[0.,1.],[1.,0.]])
        rows=tools28.rank_samples(samples,x,x,np.array([0,0,0,5]))
        row=next(r for r in rows if r['clip']=='0')
        self.assertEqual(row['own_neighbor'],'2')
        self.assertTrue(row['flag'])
        self.assertIsNone(next(r for r in rows if r['clip']=='3')['margin'])

    def test_P_ranges(self):
        self.assertEqual(tools28.seconds('1：03：01'),3781)
        self.assertEqual(group_samples.training_ranges('BV1jXCPzvEXW',3400,3800),[(3400,3441),(3698,3800)])

    def test_validation_blind(self):
        raw=bytes(32000)
        one=dict(start_sec=22,end_sec=23,content='试听',speaker_name='千千',truth='阿花',note='仅用于计分')
        def inference(wav,rows,start,profile,debug,readonly):
            self.assertEqual(set(rows[0]),{'start_sec','end_sec','content'})
            self.assertEqual((start,profile,debug,readonly),(22,'C',True,True))
            return [dict(rows[0],speaker_name='千千',speaker_conf=.42,score_type='分类分',
                         methods=['single'],decision='unchanged',windows=[])]
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            a.save(root/'review28_cases.json',[dict(key='example',bank='test',rows=[one],start=22,end=23)])
            with patch.object(a,'ROOT',root),patch.object(a,'D',root),patch.object(dw,'inputs',return_value=([],'test')), \
                    patch.object(tools28,'original_pcm',return_value=raw),patch.object(compare25,'attribute',side_effect=inference), \
                    patch.object(tools28,'audit',return_value={}),patch.object(tools28,'write'),patch('webbrowser.open'):
                tools28.validate()
            result=a.read(root/'tests'/'jxmn28_result.json')
            self.assertEqual(result['low_original']['计分'],1)
            self.assertEqual(result['overall']['新版正确'],0)
            self.assertEqual(result['per_speaker']['阿花']['misses'],1)
            self.assertNotIn('仅用于计分',str(result))

if __name__=='__main__':unittest.main()
