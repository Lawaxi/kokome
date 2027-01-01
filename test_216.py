"""No models, private user data, network, or GPUs needed for these checks."""
from pathlib import Path
import tempfile, unittest, wave, json
from unittest.mock import patch
import numpy as np
import archive as a
import report28
import lab216 as lab
import speaker215 as sp
from zj import engine as core
import dual_worker as dw

def engine():
    e=object.__new__(sp.ReuseEngine)
    e.members=list(core.VOICEPRINT_MEMBERS)
    e.idx_map={k:i for i,k in enumerate(e.members)}
    e.device='cuda'
    e.backend='synthetic'
    e.reject_cos_th=.36
    return e

def vectors():
    y=np.tile(np.arange(6),4)
    c=np.eye(6,192,dtype='float32')[y]
    w=np.eye(6,256,dtype='float32')[y]
    return c,w,y,np.repeat(['a','b','c','d'],6)

def mock_extract(eng,fetch,spans,sr,**opts):
    c,w,*_=vectors()
    result=[]
    for l,h in spans:
        if h-l<7200:result.append(None);continue
        i=(l//13333)%6
        vc,vw=c[i],w[i]
        if i==3:vc,vw=core._l2_norm(c[1]+c[2]),core._l2_norm(w[1]+w[2])
        result.append((vc,core._l2_norm(np.r_[vc*.75,vw*.25])))
    return result

def mock_heads(c,w,y,**opts):
    return np.vstack([np.eye(192,6)*7,np.eye(256,6)*7]).astype('float32'),np.zeros(6,'float32')

def dummy_refs():
    rows=[dict(start_sec=s,end_sec=e,index=i,content='示例文本 '+str(i),truth=t,kind='纠正' if t else '未审')
          for i,(s,e,t) in enumerate([(10.,10.32,'千千'),(10.5,11.7,'阿花'),(12.,14.,'茉莉+等等'),
                                      (14.2,17.8,'臣在'),(18.,19.,None)])]
    raw=bytes(32000*10)
    doc=dict(key='BV1jXCPzvEXW_P1_44205081231',start=10,end=20,rows=rows,
             pcm_hash=lab.hashlib.sha256(raw).hexdigest())
    return doc,raw

def fixture(root):
    doc,raw=dummy_refs()
    wav=root/'x.wav'
    job=lab.clean_job(doc,wav,raw)
    e=engine()
    cache=root/'embed.npz'
    e.begin(cache)
    c,w,y,sources=vectors()
    e.set_classifier(c,y,*mock_heads(c,w,y))
    with patch.object(core.VoiceprintEngine,'extract_spans_batch',mock_extract),patch.object(sp,'fit_calibrated_classifier',mock_heads):
        score=sp.Scorer(e,c,w,y,sources)
        def run():return sp.infer(e,score,wav,job['times'],doc['start'])
        result=run()
        assert e.fresh>0
        e.commit(cache)
        e.begin(cache)
        score.memo.clear()
        second=run()
        assert e.fresh==0 and second==result
        base=sp.tag_c(e,wav,[dict(start_sec=s,end_sec=t,content='ignored') for s,t in job['times']],10,True,dw.tag,dw.assign)
        for row,old in zip(result,base,strict=True):
            assert row['pred']['B']==old.get('before_check',old)['speaker_name']
            assert row['pred']['C']==old['speaker_name']
            assert row['Cscore']==old['speaker_conf']
            row['jitter']=[row['pred'],row['pred']]
    docs=[doc,dict(doc,key='BV1wGmZzMEMc_P1_44534399123')]
    run=lab.collect(docs,[dict(full=result)]*2,'full',True)
    data=dict(clips=None,modes=lab.modes(True),labels=sp.LABELS,bank_size=24,created='演示',runs=dict(full=run,holdout=run))
    del data['clips']
    lab.report(root/'preview.html',data,docs,[raw]*2)
    return data

class Tests(unittest.TestCase):
    def test_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=fixture(Path(tmp))
            self.assertNotIn('示例文本',json.dumps(data,ensure_ascii=False))
            b=data['runs']['full']
            self.assertEqual(b['pending'],2)
            self.assertEqual(b['scores']['C']['all']['n'],8)
            self.assertEqual(b['scores']['M']['jitter']['changed'],0)
    def test_independent(self):
        def frame(i,start):
            return dict(span=(start,start+15200),p=np.eye(6)[i],cos=np.eye(6)[i]*.8)
        self.assertIsNone(sp.independent([frame(0,0),frame(1,1000)])[0])
        self.assertEqual(sp.independent([frame(0,0),frame(1,8000)])[0],'+'.join(sp.LABELS[:2]))
    def test_scores(self):
        def r(t,c,m):
            return dict(key='demo',truth=t,pred={'C':c,'M':m,'B':c},start=0,end=.7,Bscore=.45)
        rows=[r('阿花+千千','千千','千千+阿花'),r('臣在','臣在','千千'),
              r(None,'等等','等等'),r('千千','千千','千千+等等'),r('千千','阿花','等等')]
        m=lab.metrics(rows,'M')
        self.assertEqual(m['all'],dict(ok=1,n=4,gain=1,loss=2,changes=4))
        self.assertEqual(m['public'],dict(extra=3,missed=1,hit=3,staff_only_as_member=1))
        self.assertEqual(m['false_dual'],1)
        self.assertEqual(m['dual']['ok'],1)
    def test_custom(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            doc,raw=dummy_refs()
            page=root/'c.html'
            report28.write(page,[doc],[raw])
            docs,pcm=lab.custom(page)
            self.assertFalse(any(r['truth'] for r in docs[0]['rows']))
            self.assertEqual(pcm[0],raw)
            marks=[dict(r,key=doc['key']) for r in doc['rows']]
            mark=root/'mark.json'
            a.save(mark,marks)
            refs,_=lab.custom(page,mark)
            job=lab.clean_job(refs[0],root/'clip.wav',raw)
            self.assertEqual(set(job),{'wav','times','start','bv'})
            self.assertEqual(refs[0]['rows'][0]['truth'],'千千')
            marks[0]['start_sec']+=.1
            a.save(mark,marks)
            with self.assertRaises(ValueError):lab.custom(page,mark)
    def test_edges(self):
        shifted,valid=lab.shifted([(10,10.4),(11,12)],10,12,-.16)
        self.assertEqual(valid,[False,True])
        self.assertEqual(shifted[0],(10,10.4))
    def test_fixed(self):
        docs=a.read(a.ROOT/'review28_cases.json')
        self.assertEqual(sum(bool(r['truth']) for d in docs for r in d['rows']),409)
        self.assertEqual(sum('+' in (r['truth'] or '') for d in docs for r in d['rows']),26)


    def test_holdout_without_shared_source(self):
        # No matching BV => full predictions are reusable, both lanes now include timing probes.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            doc,raw=dummy_refs()
            job=lab.clean_job(doc,root/'test.wav',raw)
            c,w,y,sources=vectors()
            samples=[(dw.VOICEPRINT_MEMBERS[i],v,None,None) for i,v in zip(y,sources)]
            bank=root/'bank.npz'
            W,b=mock_heads(c,w,y)
            np.savez(bank,members=np.asarray(dw.VOICEPRINT_MEMBERS),X_camp=c,X_wesp=w,y=y,W=W,b=b,signature='abc')
            for n in (core.CAMP_MODEL_NAME,core.WESP_MODEL_NAME):
                (root/n).write_bytes(b'dummy')
            task=root/'task.json'
            a.save(task,dict(jobs=[job,dict(job,bv='a')],sig='abc',bank=lab.digest(bank),strict=True,jitter=True))
            with (patch.object(dw,'BANK',bank),patch.object(dw.en,'HOME',root),
                  patch.object(lab,'MODELS',root),patch.object(dw,'inputs',return_value=(samples,'abc')),
                  patch.object(dw,'get_engine',return_value=engine()),
                  patch.object(core.VoiceprintEngine,'extract_spans_batch',mock_extract),
                  patch.object(core,'fit_calibrated_classifier',mock_heads),
                  patch.object(sp,'fit_calibrated_classifier',mock_heads)):
                lab.worker(task)
            res=a.read(task.with_suffix('.out'))['results']
            self.assertEqual([x['same_bv'] for x in res],[0,6])
            self.assertTrue(any('jitter' in r for r in res[0]['full']))
            self.assertTrue(all(any("jitter" in r for r in d["holdout"]) for d in res))
            self.assertEqual(res[1]['extracted'],0)
            self.assertEqual(lab.digest(bank),a.read(task)['bank'])

    def test_new_rules(self):
        def p(c,d5,d6):return dict(C=c,D5=d5,D6=d6)
        a,b,c=sp.LABELS[:3]
        u,v=p(a,a,b),p(b,b,c)
        self.assertEqual(lab.route(u),a)
        self.assertEqual(lab.route(p(a,b,c)),b)
        self.assertEqual(lab.route(p(a+'+'+b,a,b)),b)
        self.assertEqual(lab.route(p(lab.OTHER,b,c)),lab.OTHER)
        def j(center,left,right):
            return lab.combine(center,{},[left,right],True)['pred']['J']
        self.assertEqual(j(u,v,v),b)
        self.assertEqual(j(u,u,v),a)
        self.assertEqual(j(p(lab.OTHER,b,c),u,u),lab.OTHER)
        pair=p(a+'+'+c,a,a+'+'+c)
        self.assertEqual(j(pair,v,v),a+'+'+c)
        self.assertEqual(j(pair,u,u),a)
        self.assertEqual(j(u,pair,pair),a)
        self.assertNotIn('J',lab.combine(u,{},None,False)['pred'])
        self.assertEqual(lab.combine(u,{},None,True)['pred']['J'],a)

if __name__=='__main__':unittest.main()
