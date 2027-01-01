"""2.22 experimental attribution and secondary audit, independent of manual truth."""
from collections import Counter, defaultdict
from k221_rules import OTHER, members, join

MODES = ('Open','Focus','Turn')
TAG = '2.22'


def profiles(evidence, labels, allowed):
    # Tracks only supply a prior. Never bind an anonymous ID to a member for the whole stream.
    by_track = defaultdict(list)
    for v in evidence:
        by_track[v['who']].append(v['scores'])
    result = {}
    for tid,vs in by_track.items():
        if len(vs)<8:
            continue
        mean = [sum(col)/len(vs) for col in zip(*vs,strict=True)]
        n,j = sorted(range(len(labels)),key=mean.__getitem__,reverse=True)[:2]
        frac = sum(row.index(max(row))==n for row in vs)/len(vs)
        if mean[n]>=.46 and mean[n]-mean[j]>=.055 and frac>=.75:
            result[tid] = labels[n] if labels[n] in allowed else OTHER
        elif len(allowed)==1:
            # A frequent guest may sound like several different absent members.
            m = labels.index(allowed[0])
            host_fraction = sum(row.index(max(row))==m for row in vs)/len(vs)
            if host_fraction<.25 and (mean[m]<.40 or mean[n]-mean[m]>=.015):
                result[tid] = OTHER
    return result


def decide(r, prior, labels, allowed, guest):
    pred = r['pred']
    base = pred['Open']
    tracks = sorted(r['tracks'].items(),key=lambda t:(-t[1],t[0]))
    dur = r['end']-r['start']
    if not tracks or dur<=0 or not r['cos']:
        return base,base,'证据不足','未判'
    (first,t1),(second,t2) = (tracks+[(None,0.)])[:2]
    overlap = min(r['overlap'],t2)
    # Distinguish a genuine handoff from a very short second voice.
    handoff = (min(t1,t2)-overlap>=max(.36,.23*dur) and
               t1+t2-overlap>=.63*dur and overlap<.30*dur)
    simultaneous = overlap>=max(.32,.20*dur) and t2>=.26*dur
    if len(tracks)>2 and tracks[2][1]>.18*dur:
        handoff = simultaneous = False
    kind = '交接候选' if handoff else '重叠候选' if simultaneous else '短次轨或证据不足'
    a,b = r['local']
    cos = dict(zip(labels,r['cos'],strict=True))
    x,y = prior.get(first),prior.get(second)
    focus,why = base,'沿用 Open'
    if guest and len(allowed)==1:
        host = allowed[0]
        score = cos[host]
        margin = score-max(v for n,v in cos.items() if n!=host)
        local_host = a.get('name')==host and a.get('score',0)>=.45
        stable = x==host and (not a.get('strong') or local_host)
        if (stable and dur>=.45 and t1>=.25*dur and
            (local_host or (a.get('gap',0)<.02 and a.get('name')!=host and host in members(pred['List'])))):
            if ((host in members(pred['List']) and (local_host or score>=.32)) or
                (a.get('strong') and local_host and score>=.30 and margin>0)):
                focus,why = host,'主轨与本句或邻近独讲相符'
        elif (x==OTHER and not a.get('strong',False) and t1>=.65*dur and dur>=1.25
              and not local_host and margin<.08 and score<.52):
            focus,why = OTHER,'主轨持续指向名单外'
        elif (host in members(pred['List']) and local_host and score>=.36 and margin>=.025):
            focus,why = host,'局部独讲支持在场成员'
        if x==y==OTHER and a.get('name')!=host and b.get('name')!=host and t2>=.3*dur:
            return OTHER,OTHER,'两轨都缺少在场成员声纹',kind
        if (handoff or simultaneous) and set((x,y))=={host,OTHER}:
            host_local = a if x==host else b
            guest_local = b if x==host else a
            distinct = (guest_local.get('name')!=host and
                        (guest_local.get('gap',0)>=.015 or '+' in pred['List']))
            if (distinct and host_local.get('name')==host and host_local.get('score',0)>=.40
                and (score>=.36 or host in members(pred['List']))):
                return focus,join([x,y]),'双轨均有支持',kind
        if '+' in base and (handoff or simultaneous):
            return focus,base,'保留已有两人和时间证据',kind
        if '+' in base and not (handoff or simultaneous) and x and t1>.6*dur:
            focus,why = x,'次轨短，主轨稳定'
    else:
        # Keep a split recognized by the baseline unless there is positive single-speaker evidence.
        if ('+' in base and not (handoff or simultaneous) and t2<.20*dur and
            a.get('strong') and a['name']==r['top'] and a['name'] in allowed and
            a['name'] in members(base) and t1>=.65*dur):
            main = a['name']
            other = next(iter(members(base)-{main}))
            if cos[main]-cos.get(other,0)>=.055:
                focus,why = main,'主讲声纹领先且次轨短'
        if handoff or simultaneous:
            def identity(v,t):
                n=v.get('name')
                if n in allowed and (v.get('strong') or
                    (t==n and v.get('score',0)>=.45 and v.get('gap',0)>=.02)):
                    return n
            u,v = identity(a,x),identity(b,y)
            if u and v and u!=v and min(cos[u],cos[v])>=.36:
                pair = join([u,v])
                supported = any(members(pair)==members(pred[k]) for k in ('B','C','J','K7-plus'))
                if supported and (members(base)&members(pair)) and OTHER not in members(base):
                    return focus,pair,'两人声纹和原判候选一致',kind
    return focus,focus,why,kind


def summarize(rows):
    out = {}
    for mode in MODES:
        n=Counter()
        for r in rows:
            if not r.get('truth'): continue
            t=members(r['truth'])
            p=members(r['pred'][mode])
            ok=t==p
            n.update(n=1,exact=int(ok),false_dual=int(len(t)==1 and len(p)>1))
            if len(t)==1:
                group='visitor' if OTHER in t else 'single'
                n[group]+=1
                n[group+'_ok']+=int(ok)
            else:
                n['dual']+=1
                n['dual_exact']+=int(ok)
                n['dual_one_in_pair']+=int(len(p)==1 and p<t)
                n['dual_wrong']+=int(not ok and not (len(p)==1 and p<t))
                policy=r.get('dual_role') or {}
                group=policy.get('kind')
                if group not in ('brief','handoff','overlap'):
                    n['dual_pending']+=1
                    continue
                if group=='brief' and policy.get('primary') in t:
                    ok = ok or p=={policy['primary']}
                n[group]+=1
                n[group+'_ok']+=int(ok)
            n['rated']+=1
            n['accepted']+=int(ok)
        if n:
            for field in ('rated','accepted','single','single_ok','visitor','visitor_ok','dual','dual_pending',
                          'brief','brief_ok','handoff','handoff_ok','overlap','overlap_ok'):
                n.setdefault(field,0)
        out[mode]=dict(n)
    return out


def apply(lane,labels,allowed,guest,roles):
    prior=profiles(lane['evidence'],labels,allowed)
    for i,row in enumerate(lane['rows']):
        focus,turn,why,kind=decide(row,prior,labels,allowed,guest)
        row['pred'].update(Focus=focus,Turn=turn)
        row['turn_reason']=why
        row['turn_pattern']=kind
        role=roles.get(str(i),{})
        if role and role.get('truth')==row['truth']:
            row['dual_role']=role
    lane['comparison_222']=summarize(lane['rows'])
