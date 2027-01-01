import unittest
import k222 as k
from k222_review import make_role

class Test222(unittest.TestCase):
    def test_brief(self):
        for choice,who in [('1','千千'),('2','茉莉')]:
            t='千千+茉莉'
            r=dict(truth=t,dual_role=make_role(t,choice),pred=dict(Open=who,Focus='茉莉' if who=='千千' else '千千',Turn='茉莉+千千'))
            v=k.summarize([r])
            self.assertEqual([v[m]['accepted'] for m in k.MODES],[1,0,1])
            self.assertEqual([v[m]['exact'] for m in k.MODES],[0,0,1])

    def test_dual(self):
        for choice in ['3','4','0','clear']:
            t='茉莉+其他/原声'
            r=dict(truth=t,dual_role=make_role(t,choice),pred=dict(Open='茉莉',Focus=k.OTHER,Turn=t))
            v=k.summarize([r])
            self.assertEqual(v['Turn']['exact'],1)
            if choice in ('3','4'):
                self.assertEqual([v[m]['accepted'] for m in k.MODES],[0,0,1])
            else:
                self.assertEqual([v[m]['rated'] for m in k.MODES],[0,0,0])

    def test_single_and_split(self):
        n='茉莉'
        r=dict(start=0,end=3,tracks={'a':1.5,'b':1.5},overlap=0,cos=[.50,.37],top=n,
               pred={'Open':n,'List':n+'+'+k.OTHER},local=[dict(name=n,score=.56,strong=True),dict(name='等等',gap=.09)])
        def run():
            return k.decide(r,{'a':n,'b':k.OTHER},[n,'等等'],[n],True)
        self.assertEqual(run()[1],n+'+'+k.OTHER)
        self.assertEqual(run()[3],'交接候选')
        r.update(tracks={'a':2.8,'b':.2},overlap=.2)
        self.assertEqual(run()[1],n)
        r.update(tracks={'a':2.8,'b':1.5},overlap=1.5)
        self.assertEqual(run()[3],'重叠候选')
        self.assertEqual(run()[1],n+'+'+k.OTHER)
        before=run()
        r.update(text='测试',truth='等等',dual_role={'kind':'brief','primary':'等等'})
        self.assertEqual(before,run())

    def test_no_personalization_on_track_switch(self):
        events=[dict(who='x',scores=s) for s in [[.6,.3],[.3,.6]]*10]
        self.assertFalse(k.profiles(events,['阿花','千千'],['阿花','千千']))
