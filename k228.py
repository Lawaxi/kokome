"""N-only roster/guest experiments. Read acoustic and baseline features only."""
from collections import Counter, defaultdict
from pathlib import Path
import json
from k221_rules import OTHER, members, join
import k222
import k223



def mixed_tracks(evidence, labels):
    # One anonymous ID can be shared by multiple speakers. This is a reason
    # to check for unknowns, never an identity or a guest label on its own.
    pools=defaultdict(list)
    for window in evidence:
        pools[window['who']].append(window)
    result={}
    for who,windows in pools.items():
        n=len(windows)
        wins=Counter(labels[w['scores'].index(max(w['scores']))] for w in windows)
        weak=sum(max(w['scores'])<.43 for w in windows)
        periods=len({int(w['start']//15) for w in windows})
        top=max(wins.values())
        result[who]=dict(count=n,weak=weak,dominant=top,periods=periods,
            mixed=n>=20 and periods>=5 and top/n<.70 and weak/n>=.25)
    return result


def revise(r, allowed, labels, prior, current, neighbors):
    ex=r['experiment223']
    off=ex['Off']
    a,b=r['local']
    x,y=a.get('name'),b.get('name')
    tracks=sorted(r['tracks'].items(), key=lambda t:(-t[1],t[0]))
    dur=r['end']-r['start']
    if not tracks or dur<=0 or not r['cos'] or (len(tracks)>2 and tracks[2][1]>.18*dur):
        return current,'insufficient'
    (first,t1),(_,t2)=(tracks+[(None,0)])[:2]
    ov=min(t2,r['overlap'])
    cos=dict(zip(labels,r['cos'],strict=True))
    pair=t2>=max(.30,.2*dur) and t1+t2-ov>=.50*dur and (t2-ov>=.30 or ov>=.30)
    strong=a.get('strong') and b.get('strong') and x!=y and x in allowed and y in allowed
    if pair and strong and min(cos[x],cos[y])>=.34:
        ids={x,y}
        if len(members(current))==2 and ids&members(current) and max(cos,key=cos.get) in ids-members(current):
            return join([x,y]),'replace_secondary'
        if current==OTHER and (members(off)==ids or min(a['score'],b['score'])>=.5):
            return join([x,y]),'recover_pair'
        if not members(current)&ids and t2-ov>=.30 and min(cos[x],cos[y])>=max(r['cos'])-.04 and ids&neighbors:
            return join([x,y]),'two_tracks'
    # Only re-open a rejection with independent support for a named speaker.
    if current==OTHER and x in allowed:
        if x==off and a['score']>=.40 and (a['purity']>=.30 or prior.get(first)==x or x in neighbors):
            if cos[x]>=.38 or (cos[x]>=.34 and x in neighbors):
                return x,'recover_local'
        if not pair and t1>=.60*dur and a.get('strong') and cos[x]>=.35 and cos[x]>=max(r['cos'])-.05:
            if a['score']>=.48:
                return x,'recover_dominant'
    return current,'retain'


def infer(lane,labels,allowed,guest):
    prior=k222.profiles(lane['evidence'],labels,allowed)
    mixed=mixed_tracks(lane['evidence'], labels)
    alert=any(v['mixed'] for v in mixed.values()) or any(
        v['recurring'] for v in lane['track_stats223'].values())
    rows=lane['rows']
    results=[]
    for i,r in enumerate(rows):
        ex=r['experiment223']
        guard=r['guard224']
        if len(allowed)==1:
            local=guard if ex['auto_uses_guest'] else ex['On']
            hybrid=local if guest else guard
            blind=guard
            reason='host_guard'
        else:
            neighbors=set()
            if i and -.2<=r['start']-rows[i-1]['end']<=3:
                neighbors.add(rows[i-1]['experiment223']['On'])
            if i+1<len(rows) and -.2<=rows[i+1]['start']-r['end']<=3:
                neighbors.add(rows[i+1]['experiment223']['On'])
            local,reason=revise(r,allowed,labels,prior,ex['On'],neighbors)
            hybrid=local if guest else guard
            blind=local if alert else guard
        results.append(dict(Local=local,Hybrid=hybrid,Blind=blind,local_reason=reason))
    return results,dict(mixed=mixed,alert=alert)


def score(rows):
    views=[]
    for r in rows:
        v=r['experiment228']
        p=dict(r['experiment223'],Guard=r['guard224'],**v)
        views.append(dict(r,experiment223=p))
    names=('Off','On','Guard','Manual','Local','Hybrid','Blind')
    contrasts=('Manual/Hybrid','Guard/Blind','Hybrid/Blind','Off/Blind','On/Blind')
    result=k223.summary(views,names,contrasts)
    for mode,m in result['scores'].items():
        m['dual']=m['labelled']-m['single']-m['visitor']
        m['dual_exact']=m['strict']-m['single_ok']-m['visitor_ok']
        for n,tag in ((False,'dual_fewer_tracks'),(True,'dual_multiple_tracks')):
            group=[r for r in views if '+' in (r['truth'] or '') and (sum(t>0 for t in r['tracks'].values())>=2)==n]
            m[tag]=len(group)
            m[tag+'_exact']=sum(members(r['truth'])==members(r['experiment223'][mode]) for r in group)
    for key,pair in result['paired'].items():
        a,b=key.split('/')
        cases=[(members(r['truth']),members(p[a]),members(p[b]))
               for r in views if r.get('truth') and (p:=r['experiment223']) and members(p[a])!=members(p[b])]
        pair.update(labelled=len(cases),fixed=sum(t==y for t,x,y in cases),
                    broken=sum(t==x for t,x,y in cases),unlabelled=pair['different']-len(cases))
    return result


def refresh(report,recalculate=False):
    groups=defaultdict(list)
    for doc in report['sources']:
        for name,lane in doc['lanes'].items():
            rows=lane['rows']
            if recalculate or any('experiment228' not in r for r in rows):
                out,flags=infer(lane,report['labels'],doc['allowed'],doc['has_other'])
                lane['flags228']=flags
                for r,v in zip(rows,out,strict=True):
                    v['Manual']=r['experiment223']['On' if doc['has_other'] else 'Off']
                    r['experiment228']=v
            lane['comparison_228']=score(rows)
            groups['/'.join([doc['group'],name,doc['bank']])].extend(rows)
    report['comparison_228']={key:score(rows) for key,rows in groups.items()}
    return report


def print_report(report):
    print('\nN 2.28   Manual 旧手动   Guard 旧自动   Hybrid 新手动   Blind 新自动（不读访客开关）')
    for doc in report['sources']:
        lane=doc['lanes'].get('holdout') or doc['lanes']['full']
        stats=lane['comparison_228']
        print(doc['bvid'],'排除同 BV' if 'holdout' in doc['lanes'] else '全库',
              '共',stats['total'],'句，自动提示混杂或访客',lane['flags228']['alert'])
        for name in ('Manual','Guard','Hybrid','Blind'):
            m=stats['scores'][name]
            def ratio(x,y):
                return str(m[x])+'/'+str(m[y]) if m[y] else '未评'
            print(f"  {name:7} 严格 {ratio('strict','labelled')}  已细分目标 {ratio('accepted','rated')}  "
                  f"库内独讲 {ratio('single_ok','single')}  纯其他 {ratio('visitor_ok','visitor')}  "
                  f"双人全对 {ratio('dual_exact','dual')}  单误双 {m['single_as_dual']}")
        m=stats['scores']['Blind']
        print('  新自动双人全对，少于两轨',ratio('dual_fewer_tracks_exact','dual_fewer_tracks'),
              '至少两轨',ratio('dual_multiple_tracks_exact','dual_multiple_tracks'))
        p=stats['paired']['Manual/Hybrid']
        print('  新手动对旧手动，严格改对',p['fixed'],'改错',p['broken'],
              '新手动和新自动分歧',stats['paired']['Hybrid/Blind']['different'],
              '未分型或待定双人',m['labelled']-m['rated'])


def write_report(report,path):
    sources=[]
    for doc in report['sources']:
        key='holdout' if 'holdout' in doc['lanes'] else 'full'
        lane=doc['lanes'][key]
        rows=[]
        for row in lane['rows']:
            p=row['experiment228']
            rows.append(dict(start=round(row['start']+doc['offset'],3),text=row['text'],
                truth=row.get('truth'),kind=k223.category(row),tracks=sum(t>0 for t in row['tracks'].values()),
                before=p['Manual'],after=p['Hybrid'],blind=p['Blind'],guard=row['guard224'],
                change=members(p['Manual'])!=members(p['Hybrid']),
                auto_change=members(row['guard224'])!=members(p['Blind']),
                correct=members(row['truth'])==members(p['Hybrid']) if row.get('truth') else None))
        sources.append(dict(bv=doc['bvid'],page=int(doc['key'].split('_')[1][1:]),
            lane=key,summary=lane['comparison_228'],rows=rows))
    template=Path(__file__).with_name('k228_template.html').read_text('utf8')
    data=json.dumps(sources,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    path.write_text(template.replace('/*DATA*/[]',data),'utf8')
