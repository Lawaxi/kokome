"""Run with python -m unittest test_k221. No models or network access."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import k221 as k
from k221_rules import *
from k221_review import validate


def row(s,who='阿花',cos=None):
    return dict(start=s,end=s+2,pred=dict.fromkeys(['B','C','J','D1','D2','D3','D4','R'],who),
                text='你好',top='阿花',tracks={'0':2},overlap=0,truth=None,
                cos=cos or [.59,.41,.4,.4,.4,.4])


def example():
    rows = [row(i*2) for i in range(5)]
    rows[1]['pred']['J']='阿花+等等'
    rows[3]=row(6,'臣在')
    return dict(rows=rows,evidence=[])


class Rules(unittest.TestCase):
    def test_old(self):
        if not k.OLD.exists(): self.skipTest('未提供 2.19 数据')
        data=json.loads(k.OLD.read_text('utf8'))
        out=k.evaluate(k.from_old(k.OLD))
        for key,group in out['summary'].items():
            scores=data['results'][key.split('/')[1]]['scores']
            for mode in ('B','C','J','K6-strict'):
                orig=scores[mode if mode!='K6-strict' else 'K6-J-0.15-0.4']
                for metric in ['n','ok','true_dual','dual_tp','dual_exact','false_dual']:
                    self.assertEqual(orig[metric],group['metrics'][mode][metric])
    def test_no_truth(self):
        d=example()
        before=predict(d,k.LABELS,k.LABELS,False)
        for r in d['rows']:
            r.update(truth='血姬',text='茉莉')
        self.assertEqual(before,predict(d,k.LABELS,k.LABELS,False))
        self.assertEqual(before[1]['pred']['K6'],'阿花')
    def test_double_kept(self):
        d=example()
        d['rows'][1].update(tracks={'0':2,'1':1.1},overlap=1.1)
        self.assertEqual(predict(d,k.LABELS,k.LABELS,False)[1]['pred']['K7-plus'],'阿花+等等')
    def test_open(self):
        p=predict(example(),k.LABELS,['茉莉'],True)
        self.assertEqual(p[0]['pred']['J'],'阿花')
        self.assertEqual(p[0]['pred']['Open'],OTHER)
        self.assertEqual(p[0]['pred']['List'],OTHER)
        d=dict(rows=[row(0,cos=[.28]*6)],evidence=[])
        self.assertEqual(predict(d,k.LABELS,k.LABELS,False)[0]['pred']['Open'],OTHER)
    def test_guest_flag(self):
        d=dict(rows=[row(0,cos=[.39,.3,.3,.3,.3,.3])],evidence=[])
        self.assertEqual(predict(d,k.LABELS,['阿花'],False)[0]['pred']['Open'],'阿花')
        self.assertEqual(predict(d,k.LABELS,['阿花'],True)[0]['pred']['Open'],OTHER)
    def test_track_reuse(self):
        pool=[dict(start=s,end=s+3,scores=v) for s,v in [(0,[.6,.3]),(33,[.33,.57])]]
        self.assertEqual(local_vote(pool,0,1,['a','b'])['name'],'a')
        self.assertEqual(local_vote(pool,33,34,['a','b'])['name'],'b')
        self.assertFalse(local_vote(pool,16,18,['a','b']))
    def test_metrics(self):
        pairs=[(s,dict.fromkeys(MODES,p)) for s,p in
               [('阿花+等等','等等+阿花'),(None,'阿花'),(OTHER,'等等'),('千千',OTHER)]]
        m=metrics(pairs)['Open']
        self.assertEqual([m[x] for x in ('n','ok','dual_exact','guest_as_known','known_rejected')],[3,1,1,1,1])
    def test_review(self):
        valid={'0':'阿花+'+OTHER,'1':None}
        self.assertEqual(validate(valid,2,k.LABELS+[OTHER]),valid)
        for v in [{'2':'阿花'},{'1':'摄像头'},{'0':'千千+千千'},{'1':'阿花+茉莉+千千'}]:
            self.assertRaises(ValueError,validate,v,2,k.LABELS)
    def test_holdout_and_reviews(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(k,'HOME',Path(tmp)):
            for t in k.TESTS:
                bv=t['bvid']
                d=example()
                ref=dict(key=bv+'_P1_1',start=t['start'],end=t['end'],pcm_hash='pcm',rows=[
                    dict(start_sec=r['start']+t['start'],end_sec=r['end']+t['start'],content=r['text']) for r in d['rows']])
                doc=k.attach(dict(key=ref['key'],lanes={'full':d,'holdout':d}),ref,'bank',520,False)
                self.assertTrue(doc['has_other'])
                self.assertEqual(len(doc['allowed']),len(t['participants']))
                k.install(doc)
                k.save(k.HOME/'reviews'/(k.review_id(doc)+'.json'),{'0':OTHER,'1':None})
                doc['pcm_hash']='changed'
                self.assertFalse(k.marks(doc))
            out=k.evaluate(k.load_docs())
            self.assertEqual(out['summary']['guest/holdout/bank']['metrics']['Open']['n'],3)
            self.assertEqual(out['summary']['guest/full/bank']['metrics']['Open']['n'],3)
