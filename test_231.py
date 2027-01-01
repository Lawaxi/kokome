"""Offline checks for the video and subtitle interfaces. No actual audio, keys or models."""
import copy
import json
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

import archive as a
import exchange231 as x
import video_admin as h
import pipeline229 as prod
import test_229


class Exchange(unittest.TestCase):
    def setUp(self):
        test_229.Pipeline.setUp(self)
        self.patch=patch.object(h,'META',prod.scene.META)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def worker(self,cmd,**kwargs):
        if 'speed225.py' in cmd[1]:
            path=Path(cmd[-1])
            job=a.read(path)
            self.assertTrue(job['prompt'].startswith('见习魔女kokome、见习魔女、kokome、血姬、'))
            # Adapt the pre-existing stub which asserts a specific H-only title.
            if job['event']['live']['title']=='':
                job['event']['live']['title']='新标题'
                a.save(path,job)
        return test_229.Pipeline.worker(self,cmd,**kwargs)

    def test_pure(self):
        path=self.home/'source'/(self.bv+'.json')
        raw=a.read(path)
        raw['view'].update(title='标题(2026-4-3 19：13) 【一】【 二 】《标题》（千）',
                           desc='链接 https://b23.tv/X\n  MC：话题一  \r\n不是MC：忽略\nmc : 话题二\nMC：https://b23.tv/a\nMC：\nhttps://x',pic='cover')
        a.save(path,raw)
        v2='BV1YUyPzwE3p'
        raw['view'].update(title='另一个（云花）',bvid=v2,pages=raw['view']['pages'][:1])
        a.save(path.with_name(v2+'.json'),raw)
        data=a.read(x.export_videos())
        self.assertEqual(data['schema'],x.VIDEOS)
        v,w=data['videos']
        self.assertEqual(v,dict(bvid=self.bv,date='2026-10-01',start_time='19:13:00',
          category='rehearsal',mc_topic='话题一\n话题二',special_topics=['一','二'],notes='',
          participants=['ahua','chenzai'],has_other=False,
          parts=[dict(page=1,part_title='P1',cid=10,duration_sec=10),dict(page=2,part_title='P2',cid=20,duration_sec=10)]))
        self.assertIsNone(w['date'])
        self.assertIsNone(w['has_other'])
        self.assertEqual(w['participants'],['ahua'])
        self.assertEqual(len(w['parts']),1)
        self.assertIsNone(w['start_time'])
        self.assertFalse(self.calls)
        self.assertFalse((self.home/'lines_229').exists())
        self.assertEqual(raw,a.read(path.with_name(v2+'.json')))

    def test_h(self):
        h.update(self.bv,dict(self.meta,start_time='21:42',participants=[]))
        self.assertEqual(h.catalog()[0]['start_time'],'21:42:00')
        self.assertEqual(x.video_list()['videos'][0]['participants'],[])
        with self.assertRaises(ValueError):
            h.update(self.bv,dict(self.meta,start_time='25:42'))
        h.update(self.bv,dict(self.meta,start_time=''))
        self.assertIsNone(x.video_list()['videos'][0]['start_time'])
        with h.ThreadingHTTPServer(('127.0.0.1',0),h.Handler) as srv:
            thread=threading.Thread(target=srv.serve_forever,daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen('http://127.0.0.1:%s/videos.json'%srv.server_port,timeout=4) as res:
                    self.assertEqual(json.load(res),x.video_list())
            finally:
                srv.shutdown()
                thread.join()

    def test_version(self):
        self.assertTrue(prod.batch(self.items))
        orig=a.read(prod.result_path(self.bv))
        self.assertTrue(prod.batch(self.items,True))
        one=a.read(x.pack([self.bv]))['subtitle_sets'][0]
        self.assertEqual(one['parts'][0]['asr_terms'],x.TERMS)
        multi=a.read(x.pack(history=True))['subtitle_sets']
        self.assertEqual(len(multi),2)
        self.assertEqual(multi[0],one)
        self.assertEqual(multi[1]['set_id'],orig['set_id'])
        self.assertNotEqual(one['set_id'],orig['set_id'])
        self.assertEqual(one['algorithm'],multi[1]['algorithm'])
        self.assertNotIn('audio_stamp',str(multi))
        for key in ('set_id','issues','created_at','algorithm_info'):
            orig.pop(key)
        orig['algorithm']='2.30'
        self.assertEqual(x.package(orig)['set_id'],x.package(copy.deepcopy(orig))['set_id'])
        self.assertEqual(x.package(orig)['algorithm']['version'],'2.30')

    def test_warning(self):
        self.assertTrue(prod.batch(self.items))
        doc=a.read(prod.result_path(self.bv))
        doc['metadata']['participants']=['ahua']
        for p in doc['parts']:
            for i in range(4):
                p['rows'].append(dict(p['rows'][0],legacy=dict(name='臣在',score=.72),start_sec=i+2,end_sec=i+3))
        warnings=x.diagnose(doc)
        self.assertEqual(len(warnings),2)
        self.assertEqual(warnings[0]['member_id'],'chenzai')
        self.assertEqual(warnings[1]['page'],2)
        self.assertEqual(doc['metadata']['participants'],['ahua'])

    def test_roundtrip(self):
        data=x.video_list()
        v=data['videos'][0]
        v.update(participants=['ahua'],has_other=True,category='festival')
        self.assertEqual(x.tasks(v),x.tasks([v]))
        f=self.home/'tasks.json'
        a.save(f,data)
        before=h.META.read_bytes()
        result=a.read(x.run_jobs(f))['subtitle_sets'][0]
        self.assertEqual(result['status'],'complete')
        self.assertEqual(result['input']['allowed'],['阿花'])
        self.assertEqual(len(result['parts']),2)
        self.assertEqual(h.META.read_bytes(),before)
        self.assertFalse(prod.result_path(self.bv).exists())
        self.assertEqual(len(self.calls),6)
        other=a.read(x.run_jobs(f))['subtitle_sets'][0]
        self.assertEqual(len(self.calls),6)
        self.assertNotEqual(result['set_id'],other['set_id'])
        v['parts'].pop()
        a.save(f,data)
        failed=a.read(x.run_jobs(f))['subtitle_sets'][0]
        self.assertEqual(failed['issues'][0]['code'],'parts_mismatch')
        self.assertEqual(failed['status'],'failed')
        self.assertFalse(failed['parts'])

    def test_invalid(self):
        v=x.video_list()['videos'][0]
        for data in ([],[v,v],dict(v,bvid='../bad'),dict(v,participants=['unk']),
                     dict(v,has_other=None),dict(v,parts=v['parts']*2),dict(v,schema=x.SUBS)):
            with self.assertRaises(ValueError):
                x.tasks(data)
        dest=self.home/'kept.json'
        a.save(dest,{'kept':True})
        with self.assertRaises(ValueError):
            x.write_bundle(dest,[dict(set_id='id')]*2)
        self.assertTrue(a.read(dest)['kept'])

    def test_terms(self):
        row=x.normalize(dict(content='见 习 魔 女 果酷妹，雪姬。K O K O M E，见习魔女。学习血迹。'))
        self.assertEqual(row['content'],'见习魔女kokome，血姬。kokome，见习魔女。学习血迹。')
        self.assertIn('雪姬',row['raw_content'])
        self.assertEqual(x.normalize(dict(row)),row)
        self.assertEqual(x.prompt('血姬、个性热词。').split('、').count('血姬'),1)
