"""No network, real audio, models or edits to the install required."""
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import archive as a
import full_scene as f
import k221 as k
import multi_lab
import pipeline229 as prod
import migration
import jxmn


def sample(i,who):
    return dict(start=i,end=i+1,cos=[.7,.2,.2,.2,.2,.2],top=who,text='录播'+str(i),
                tracks={'0':1},overlap=0,
                pred=dict.fromkeys(['B','C','J','R','D1','D2','D3','D4'],who),
                legacy=dict(name=who,score=.77))


class Pipeline(unittest.TestCase):
    def setUp(self):
        ctx=ExitStack()
        self.addCleanup(ctx.close)
        self.home=h=Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        self.bv=bv='BV1cd826jEfL'
        self.audio=h/'x.m4a'
        self.audio.write_bytes(b'example')
        for mod,name,value in [(a,'D',h),(k,'BANK',h/'six.npz'),(f,'META',h/'metadata.json')]:
            ctx.enter_context(patch.object(mod,name,value))
        k.BANK.write_bytes(b'new')
        v=dict(bvid=bv,title='测试',aid=8,desc='MC：话题',owner=dict(name='见习魔女',mid=a.cfg['uid']),
               pubdate=1234567890,pages=[dict(page=i,cid=i*10,part='P'+str(i),duration=10) for i in (1,2)])
        k.save(h/'source'/(bv+'.json'),dict(view=v,collections=['8454333']))
        self.meta=dict(date='2026-10-01',title='新标题',reviewed=True,has_other=False,participants=['ahua','chenzai'])
        k.save(f.META,{bv:self.meta})
        self.event=a.catalog()[0]
        self.items=[(self.event,p) for p in self.event['parts']]
        self.calls=[]
        self.fail=0
        ctx.enter_context(patch.object(f,'media',return_value=self.audio))
        ctx.enter_context(patch.object(migration,'convert'))
        ctx.enter_context(patch.object(k,'wav_info',return_value=(10.,'test')))
        ctx.enter_context(patch.object(multi_lab,'environment',return_value=['conda','nem']))
        ctx.enter_context(patch.object(f.subprocess,'run',side_effect=self.worker))

    def worker(self,cmd,**kwargs):
        path=Path(cmd[-1])
        self.calls.append(cmd[1])
        if 'speed225.py' in cmd[1]:
            job=a.read(path)
            self.assertEqual((job['batch'],job['profile'],job['event']['live']['title']),(4,'fast227','新标题'))
            if self.fail and ('_P%d_'%self.fail) in job['ref']['key']:
                raise RuntimeError('模拟中断')
            rows=[dict(start_sec=i,end_sec=i+1,content='录播'+str(i)) for i in range(2)]
            k.save(path.with_suffix('.out'),dict(rows=rows,detail=dict(fusion=dict(official_input=0,official_gap_filled=0))))
        elif 'k219.py' in cmd[1]:
            ref=a.read(path)[0]['ref']
            lane=dict(evidence=[],rows=[sample(i,'阿花') for i in range(2)])
            src=dict(key=ref['key'],lanes=dict(full=lane))
            k.save(path.with_suffix('.out'),dict(bank=prod.digest(k.BANK),labels=k.LABELS,sources=[src]))
        else:
            k.save(path,dict(segments=[dict(start=0,end=2,speaker='0')]))

    def test_batch_preview_and_export(self):
        legacy=self.home/'lines'/('old.json')
        k.save(legacy,['untouched'])
        with patch('builtins.input',return_value=self.bv),patch.object(f,'serve'),patch.object(f,'HOME'),patch.object(f,'BVS'):
            prod.preview(f,True)
            self.assertEqual(f.BVS,(self.bv,))
            self.assertEqual(f.HOME,self.home/'lines_229')
        self.assertEqual(len(self.calls),6)
        with patch.object(sys,'argv',['jxmn.py','batch',self.bv]):jxmn.main()
        self.assertEqual(len(self.calls),6)
        with patch.object(sys,'argv',['jxmn.py','export',self.bv]):root=jxmn.main()
        doc=a.read(root/'events'/(self.bv+'.json'))
        self.assertEqual(doc['live']['title'],'新标题')
        self.assertEqual(doc['live']['participants'],['ahua'])
        self.assertEqual(doc['live']['mc_topic'],'话题')
        self.assertEqual(len(doc['parts']),2)
        self.assertEqual(doc['parts'][1]['subtitles'][0]['member_ids'],['ahua'])
        self.assertNotIn('legacy',str(doc))
        self.assertNotIn('chenzai',str(doc))
        self.assertEqual(len(a.read(root/'members.json')),5)
        db=sqlite3.connect(root/'jxmn.sqlite')
        try:
            self.assertEqual(db.execute('select count(*) from subtitles').fetchone()[0],4)
            self.assertEqual(db.execute('select count(*) from subtitles_fts').fetchone()[0],4)
        finally:db.close()
        self.assertEqual(a.read(legacy),['untouched'])
        self.assertFalse(list(self.home.rglob('part_*')))

    def test_resume(self):
        self.fail=2
        self.assertFalse(prod.batch(self.items))
        self.assertFalse(prod.result_path(self.bv).exists())
        self.fail=0
        self.calls.clear()
        self.assertTrue(prod.batch(self.items))
        self.assertEqual(len(self.calls),3)
        path=prod.result_path(self.bv)
        old=path.read_bytes()
        self.fail=2
        self.assertFalse(prod.batch(self.items,refresh=True))
        self.assertEqual(old,path.read_bytes())

    def test_changed_roster(self):
        self.assertTrue(prod.batch(self.items))
        k.save(f.META,{self.bv:dict(self.meta,participants=['moli','camera'])})
        self.assertIsNone(prod.publish([self.event]))
        self.assertTrue(prod.batch(self.items))
        self.assertEqual(len(self.calls),6)
        doc=a.read(prod.result_path(self.bv))
        self.assertTrue(doc['guest'])
        self.assertEqual(doc['allowed'],['茉莉'])
        self.assertTrue(all('阿花' not in r['speaker_name'] for p in doc['parts'] for r in p['rows']))
        self.assertTrue(list((self.home/'private'/'previous_229'/self.bv).glob('*.json')))
        k.BANK.write_bytes(b'changed')
        self.assertIsNone(prod.publish([self.event]))
        self.assertTrue(prod.batch(self.items))
        self.assertEqual(len(self.calls),12)

    def test_public_filter(self):
        def public(ids):
            return prod.public_line(dict(speaker_ids=ids,speaker_conf={'阿花':.5,'千千':.48,'臣在':.4},
                                         content='内容',source='asr_qwen3',start_sec=1,end_sec=2))
        self.assertIsNone(public(['chenzai','camera','yunquan']))
        self.assertIsNone(public([]))
        self.assertEqual(public(['ahua','chenzai']),public(['ahua']))
        self.assertEqual(public(['ahua','qianqian'])['speaker_conf'],.48)
        self.assertTrue(public(['ahua','qianqian'])['overlap'])

    def test_unreviewed(self):
        k.save(f.META,{})
        self.assertFalse(prod.batch(self.items))
        self.assertFalse(self.calls)
        self.assertFalse(prod.result_path(self.bv).exists())

if __name__=='__main__':unittest.main()
