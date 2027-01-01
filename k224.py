"""Additional host check for the K6/K7 experiment. No review data enter decisions."""
from collections import defaultdict
import k222
import k223
from k221_rules import OTHER, members, local_vote

MODES=('Off','On','Auto','Guard')


def infer(lane, labels, allowed):
    """Start at Auto. Reconsider only a rejected lone host with independent track support."""
    prior=k222.profiles(lane['evidence'], labels, allowed)
    pool=defaultdict(list)
    for w in lane['evidence']:
        pool[w['who']].append(w)
    host=allowed[0] if len(allowed)==1 else None
    for row in lane['rows']:
        exp=row['experiment223']
        keep=exp['Auto']
        tracks=row['tracks']
        dur=row['end']-row['start']
        if (not host or len(tracks)!=1 or not row['cos'] or dur<=0 or dur>1.5
                or keep!=OTHER or exp['Off']!=host or exp['On']!=OTHER
                or not exp['auto_uses_guest'] or row['overlap']>0):
            yield keep
            continue
        tid,seconds=next(iter(tracks.items()))
        if (seconds<.75*dur or prior.get(tid)!=host
                or lane['track_stats223'].get(tid,{}).get('recurring')
                or row['cos'][labels.index(host)]<.43):
            yield keep
            continue
        local=local_vote(pool[tid],row['start'],row['end'],labels)
        if local.get('name')==host and local['score']>=.42 and local['seconds']>=1.4:
            yield host
        else:
            yield keep


def refresh(report, recalculate=False):
    groups=defaultdict(list)
    for doc in report['sources']:
        for name,lane in doc['lanes'].items():
            rows=lane['rows']
            if recalculate or any('guard224' not in r for r in rows):
                for r,y in zip(rows,infer(lane,report['labels'],doc['allowed']),strict=True):
                    r['guard224']=y
            lane['comparison_224']=summarize(rows)
            groups['/'.join([doc['group'],name,doc['bank']])].extend(rows)
    report['comparison_224']={k:summarize(rows) for k,rows in groups.items()}
    return report


def summarize(rows):
    views=[dict(r,experiment223=dict(r['experiment223'],Guard=r['guard224'])) for r in rows]
    return k223.summary(views,modes=MODES,comparisons=('Off/On','On/Guard','Auto/Guard'))


def print_report(report):
    print('\n2.24  各段独立统计，Guard 在自动模式上复核主讲短句。')
    for doc in report['sources']:
        lane='holdout' if 'holdout' in doc['lanes'] else 'full'
        block=doc['lanes'][lane]['comparison_224']
        print(doc['bvid'],lane,'共',block['total'],'句')
        for mode,m in block['scores'].items():
            if m['labelled']==0:
                print('  尚无姓名标注，开关分歧',block['paired']['Off/On']['different'],'句')
                break
            print(f"  {mode:6s} 目标 {m['accepted']}/{m['rated']}  严格 {m['strict']}/{m['labelled']}  "
                  f"成员独讲 {m['single_ok']}/{m['single']}  纯其他 {m['visitor_ok']}/{m['visitor']}  "
                  f"未计入目标的双人 {m['labelled']-m['rated']}")
