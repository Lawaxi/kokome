import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack, nullcontext
import pipeline229 as p

class Resume(unittest.TestCase):
    def test_resume(self):
        with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
            home=Path(d); bank=home/'bank'; bank.write_bytes(b'bank')
            meta={'participants':['ahua']}; allowed=['阿花']; guest=False
            e={'bvid':'BV1234567890','parts':[{'page':1,'cid':1},{'page':2,'cid':2}]}
            items=[(e,x) for x in e['parts']]; calls=[]; fail=[True]
            def process(e,x,*args):
                calls.append(x['page'])
                if x['page']==2 and fail[0]: raise RuntimeError('interrupt')
                return dict(x,rows=[{'content':'test'}],signature='sig',reused=False)
            def finish(e,parts,*args):
                p.k.save(p.result_path(e['bvid']),dict(bvid=e['bvid'],pipeline=p.STAMP,bank=p.digest(bank),metadata=meta,allowed=allowed,guest=guest,parts=parts))
            for obj,name,value in [(p.a,'D',home),(p.k,'BANK',bank),(p,'bank_for',lambda _:bank),(p.scene,'metadata',lambda *a,**k:(meta,allowed,guest)),(p,'signature',lambda *a:'sig'),(p,'context',lambda *a:{}),(p,'process',process),(p,'finish',finish)]:
                stack.enter_context(patch.object(obj,name,value))
            stack.enter_context(patch('unattended.awake',nullcontext))
            self.assertFalse(p.batch(items)); self.assertEqual(calls,[1,2])
            fail[0]=False; calls.clear()
            self.assertTrue(p.batch(items)); self.assertEqual(calls,[2])
            calls.clear(); self.assertTrue(p.batch(items)); self.assertEqual(calls,[])
            self.assertTrue(p.batch(items,True)); self.assertEqual(calls,[1,2])
if __name__=='__main__': unittest.main()
