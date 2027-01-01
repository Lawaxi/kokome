import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import archive as a
import exchange231 as x
from zj.terms28 import context


class Scores(unittest.TestCase):
    def row(self,ids,**values):
        return dict(start_sec=0,end_sec=1,content='你好',speaker_ids=ids,
                    speaker_name='+'.join(values),speaker_conf=values,
                    score_type='cosine',source='asr_qwen3',legacy={'score':.99})

    def test_speakers(self):
        single=self.row(['ahua'],阿花=.456)
        pair=self.row(['ahua','chenzai'],阿花=.456,臣在=.39)
        mixed=self.row(['ahua'],阿花=.48,其他=None)
        guest=self.row([],其他=None)
        for src,want in ((single,.456),(pair,.39),(mixed,.48),(guest,None),
                         (self.row(['ahua'],阿花=-.1),0.),
                         (self.row(['ahua','xueji'],阿花=.55,血姬=None),None)):
            dst=x.upload_row(src)
            self.assertEqual(dst['recognition']['similarity'],want)
            self.assertEqual(dst['recognition']['params']['speaker_conf'],src['speaker_conf'])
            self.assertFalse(set(dst).intersection(x.PARAM_FIELDS))
            self.assertEqual(dst,x.upload_row(dst))
        self.assertEqual(x.upload_row(pair)['public_member_ids'],['ahua'])

    def test_new_model(self):
        custom=dict(similarity=.75,params={'reliability':[1,2]})
        self.assertEqual(x.recognition(dict(recognition=custom)),custom)
        for val in (-1,1.01,float('nan'),'0.2',True):
            with self.assertRaises(ValueError):
                x.recognition(dict(recognition={'similarity':val}))
        with self.assertRaises(ValueError):
            x.recognition(dict(score_type='arbitrary',speaker_ids=[]))

    def test_upgrade(self):
        with TemporaryDirectory() as tmp,patch.object(a,'D',Path(tmp)):
            path=Path(tmp)/'subtitles.json'
            original=dict(schema='jxmn.subtitles.v1',visibility='admin',subtitle_sets=[
                dict(set_id='same',parts=[dict(rows=[self.row(['ahua'],阿花=.49)])]),
                dict(set_id='failed',parts=[])])
            a.save(path,original)
            new=a.read(x.upgrade(path))
            self.assertEqual(new['schema'],'jxmn.subtitles.v2')
            self.assertEqual([s['set_id'] for s in new['subtitle_sets']],['same','failed'])
            self.assertEqual(new['subtitle_sets'][0]['parts'][0]['rows'][0]['recognition']['similarity'],.49)
            self.assertEqual(a.read(path),original)

    def test_personal_terms(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'hotwords.json'
            cfg=dict(common=['特典','特典','星之守护者'],types={'rehearsal':['排练']})
            path.write_text(json.dumps(cfg))
            words=x.prompt(context({'live':{'type':'rehearsal'}},{},'',path))
            self.assertEqual(words.count('特典'),1)
            self.assertIn('星之守护者',words)
            self.assertIn('排练',words)
            self.assertIn('见习魔女kokome',words)
