"""K6/K7 paired replay. No GPU, audio files or network required."""
import unittest
import k223 as k

A,B='阿花','茉莉'
OTHER=k.OTHER


def track(scores, name='x', n=9):
    return [dict(who=name,start=i*6.,end=i*6.+2,scores=scores) for i in range(n)]


def lane():
    row=dict(start=0,end=2,top=A,cos=[.39,.30],tracks={'y':2},overlap=0,
             base=dict.fromkeys(('J','B','C','R','D1','D2','D3','D4'),A))
    return dict(rows=[row],evidence=[])


class TestReplay(unittest.TestCase):
    def test_policy_and_pending(self):
        t=A+'+'+B
        r=dict(truth=t,dual_role=dict(truth=t,kind='brief',primary=A))
        self.assertTrue(k.acceptable(r,A))
        self.assertFalse(k.acceptable(r,B))
        self.assertTrue(k.acceptable(r,B+'+'+A))
        self.assertFalse(k.acceptable(r,A+'+'+OTHER))
        for kind in ('handoff','overlap'):
            r['dual_role']['kind']=kind
            self.assertFalse(k.acceptable(r,A))
            self.assertTrue(k.acceptable(r,B+'+'+A))
        r['truth']=A+'+'+OTHER
        self.assertIsNone(k.acceptable(r,A))
        r['truth']=None
        self.assertIsNone(k.acceptable(r,A))

    def test_recurrence(self):
        def check(ev):
            return k.recurring(ev,[A,B],[A])['x']['recurring']
        self.assertFalse(check(track([.30,.62],n=7)))
        self.assertFalse(check(track([.62,.30])))
        self.assertTrue(check(track([.30,.62])))
        self.assertTrue(check(track([.34,.30])))
        self.assertFalse(check([dict(v,start=i*2,end=i*2+2) for i,v in enumerate(track([.32,.62]))]))

    def test_three_modes_and_no_leak(self):
        sample=lane()
        a=k.infer(sample,[A,B],[A])[0][0]
        self.assertEqual((a['Off'],a['On'],a['Auto']),(A,OTHER,A))
        sample['evidence']=track([.31,.61])
        b=k.infer(sample,[A,B],[A])[0][0]
        self.assertEqual((b['Off'],b['On'],b['Auto']),(A,OTHER,OTHER))
        sample['rows'][0].update(text='茉莉',truth=B,dual_role={},pred={'Turn':B},experiment223={})
        sample.update(has_other=False,bvid='unseen')
        self.assertEqual(k.infer(sample,[A,B],[A])[0][0],b)
        b.clear()
        self.assertEqual(k.infer(sample,[A,B],[A])[0][0]['Auto'],OTHER)

    def test_multi_and_rare_guest(self):
        sample=lane()
        sample['evidence']=track([.29,.30])
        self.assertFalse(k.infer(sample,[A,B],[A,B])[0][0]['auto_uses_guest'])
        sample['rows'][0]['tracks']={'x':2}
        self.assertTrue(k.infer(sample,[A,B],[A,B])[0][0]['auto_uses_guest'])
        sample['rows'][0]['cos']=[.2,.18]
        sample['evidence']=[]
        self.assertEqual(k.infer(sample,[A,B],[A,B])[0][0]['Off'],OTHER)

    def test_pair_counts(self):
        v=dict.fromkeys(k.MODES,A)
        v['On']=OTHER
        out=k.summary([dict(truth=t,experiment223=v) for t in (A,OTHER,None,A+'+'+B)])
        self.assertEqual(out['paired']['Off/On'],dict(different=4,rated=2,better=1,worse=1))
        self.assertEqual(out['scores']['On']['labelled'],3)
        self.assertEqual(out['scores']['On']['rated'],2)
        self.assertEqual(out['scores']['On']['known_as_other'],1)

    def test_time_evidence(self):
        p=dict.fromkeys(('B','C','J','R','D1','D2','D3','D4'),A)
        r=dict(start=0,end=3,overlap=0,tracks={'a':1.8,'b':1.2},base=p,top=A,
               local=[dict(name=n,strong=True,score=.6,gap=.1) for n in (A,B)],pred={'List':A})
        def run():
            return k.refine(r,A,{},[A,B],False,A,B)[0]
        self.assertEqual(run(),A+'+'+B)
        r['tracks']={'a':2.9,'b':.1}
        self.assertEqual(run(),A)
        self.assertEqual(k.refine(r,A+'+'+B,{},[A,B],False,A,A)[0],A)
