"""K6/K7 offline replay. Decisions take acoustic evidence and fixed test conditions only."""
from collections import Counter, defaultdict

OTHER = '其他/原声'
MODES = ('B','C','J','K6-strict','K6','K7','K7-plus','List','Open-L','Open','Open-H')


def members(label):
    return frozenset(label.split('+')) if label else frozenset()


def join(labels):
    return '+'.join(dict.fromkeys(labels)) or OTHER


def local_vote(pool, s, e, labels):
    # A diarization ID can be reused for another voice. No global fallback.
    mass = 0.
    sums = [0.] * len(labels)
    votes = Counter()
    for v in pool:
        dist = max(0, s-v['end'], v['start']-e)
        if dist >= 12:
            continue
        duration = v['end']-v['start']
        weight = min(2.5, duration)/(1+(dist/4)**2)
        scores = v['scores']
        mass += weight
        for i, score in enumerate(scores):
            sums[i] += weight * score
        i, j = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:2]
        if scores[i]-scores[j] >= .02:
            votes[i] += weight
    if mass < .6:
        return {}
    i,j = sorted(range(len(sums)), key=sums.__getitem__, reverse=True)[:2]
    score, gap = sums[i]/mass, (sums[i]-sums[j])/mass
    purity = votes[i]/mass
    strong = mass >= 1.4 and score >= .42 and gap >= .035 and purity >= .6
    return dict(name=labels[i], score=round(score,4), gap=round(gap,4),
                purity=round(purity,3), seconds=round(mass,2), strong=strong)


def features(rows, i, by_id, labels):
    r = rows[i]
    s,e = r['start'],r['end']
    order = sorted(r['tracks'],key=lambda k:(-r['tracks'][k],k))
    dur = e-s
    t2 = r['tracks'][order[1]] if len(order)>1 else 0
    t1 = r['tracks'][order[0]] if order else 0
    overlap = r['overlap']
    # Respect the shorter speaker's share even in long sentences.
    substantial = (t2 >= max(.38, dur*.22) and
                   (overlap>=.26 or t2>=max(.65,dur*.30)))
    strict = (t2 >= min(.8,dur*.4) and (overlap>=.15 or t2>=max(.65,dur*.4)))
    local = [local_vote(by_id[k],s,e,labels) for k in order[:2]]
    local += [{}]*(2-len(local))
    prev = rows[i-1] if i else None
    nxt = rows[i+1] if i+1<len(rows) else None
    left = prev['pred']['J'] if prev and -.2<=s-prev['end']<=1.6 else None
    right = nxt['pred']['J'] if nxt and -.2<=nxt['start']-e<=1.6 else None
    cos = dict(zip(labels,r['cos'],strict=True)) if r['cos'] else {}
    return dict(local=local, left=left, right=right, cos=cos, strict=strict,
                substantial=substantial, main=t1, second=t2, dur=dur, overlap=overlap)


def count_decision(p, top, f):
    j = p['J']
    if '+' not in j or f['substantial'] or top not in members(j):
        return j, '保留原判'
    l,r = f['left'],f['right']
    if l!=r and {l,r}==members(j):
        return j, '相邻两人交接'
    secondary = next(iter(members(j)-{top}))
    if f['cos'].get(secondary,0)>=.5 and f['dur']<1.5:
        return j, '短句第二人声纹较强'
    if l==r==top:
        return top, '前后同人，次轨短或缺失'
    # These probes share the same features and are not independent probabilities.
    if sum(p[k]==top for k in ('D1','D2','D3','D4'))>=2 and top in (l,r):
        return top, '相邻主讲与局部声纹一致'
    return j, '单轨不足以否定双人'


def identity_decision(p, top, f, current, why, expand):
    a,b = f['local']
    cos = f['cos']
    if not cos:
        return current, why
    x,y = a.get('name'),b.get('name')
    if ('+' in current and '+' in p['R'] and members(current)!=members(p['R'])
        and top in members(current)&members(p['R']) and f['second']>=.5
        and members(p['R']) in (members(f['left']), members(f['right']))):
        return p['R'], '分时声纹与相邻双人一致'
    if f['substantial'] and a.get('strong') and b.get('strong') and x!=y:
        pair = join([x,y])
        if '+' in current:
            if members(pair)!=members(current) and (members(pair)==members(p['R']) or
                    (top in (x,y) and min(cos[x],cos[y])>=.35 and
                     sum(cos[n] for n in (x,y)) > sum(cos.get(n,0) for n in members(current))+.04)):
                return pair, '两条局部声轨纠正双人姓名'
        elif (expand and current in (x,y) and f['overlap']>=.4 and f['second']>=.30*f['dur'] and
              ('+' in p['B'] or '+' in p['R']) and min(cos[x],cos[y])>=.34):
            return pair, '重叠与双人候选相互支持'
    if ('+' in current and top not in members(current) and p['R']==p['D2']==p['D4']==top
        and f['second'] < .3*f['dur'] and top in cos and cos[top]>=.4):
        return top,'整句、分时和跨来源复核一致'
    if '+' in current and not f['substantial'] and a.get('strong') and x==top and x in members(current):
        other = next(iter(members(current)-{x}))
        if (other not in (f['left'],f['right']) and x in (f['left'],f['right'])
            and cos[x]-cos.get(other,0)>.06):
            return x,'局部轨支持主讲，第二人证据弱'
    if (current!=OTHER and '+' not in current and not f['substantial'] and a.get('strong')
        and x!=current and f['main']>=.5*f['dur'] and x in (f['left'],f['right'])
        and cos[x]>=.36 and cos[x]>=cos.get(current,0)-.025
        and (x==top or (expand and f['dur']<1.6))):
        return x,'局部主轨与邻句相符'
    return current,why


def roster(value, allowed):
    return join(n if n in allowed else OTHER for n in value.split('+'))


def reject(value, f, allowed, guest, level):
    # No renormalization over the roster. Even one permitted name must beat outsiders.
    cos = f['cos']
    a,b = f['local']
    cutoff = (.43 if guest else .34) + level*.035
    notes = []
    kept = []
    for n in value.split('+'):
        if n not in allowed:
            kept.append(OTHER)
            notes.append('名单外' if n!=OTHER else '原拒识')
            continue
        score = cos.get(n)
        match = any(t.get('strong') and t['name']==n for t in ([a,b] if f['substantial'] else [a]))
        conflict = a.get('strong') and a['name']!=n and not f['substantial']
        outside = max((v for k,v in cos.items() if k not in allowed),default=-1)
        weak_track = a and a['score']<cutoff and a['seconds']>=1.4
        reject = (score is None or
                  (not match and (score<cutoff or
                   (guest and (score<outside+.015 or ((conflict or weak_track) and score<cutoff+.06))))) or
                  (match and score<cutoff-.09))
        kept.append(OTHER if reject else n)
        notes.append('声纹不足' if reject else '局部轨支持' if match else '本句通过')
    # Weak secondary evidence alone must not invent an extra guest.
    if OTHER in kept and any(n!=OTHER for n in kept) and not f['substantial']:
        kept = [n for n in kept if n!=OTHER]
        notes.append('次轨不足，保留主讲')
    return join(kept), '、'.join(notes)


def predict(lane, labels, allowed, guest):
    rows = lane['rows']
    by_id = defaultdict(list)
    for v in lane['evidence']:
        by_id[v['who']].append(v)
    output = []
    for i,r in enumerate(rows):
        f = features(rows,i,by_id,labels)
        p = r['pred']
        top = r['top']
        pred = {k:p[k] for k in ('B','C','J')}
        why = {}
        j = p['J']
        pred['K6-strict'] = j if '+' not in j or f['strict'] else (top if top in members(j) else j.split('+')[0])
        pred['K6'],why['K6'] = count_decision(p,top,f)
        for key in ('K7','K7-plus'):
            pred[key],why[key] = identity_decision(p,top,f,pred['K6'],why['K6'],key=='K7-plus')
        pred['List'] = roster(pred['K7-plus'],allowed)
        for key,level in [('Open-L',-1),('Open',0),('Open-H',1)]:
            pred[key],why[key] = reject(pred['K7-plus'],f,allowed,guest,level)
        output.append(dict(pred=pred,reason=why,local=f['local'],substantial=f['substantial']))
    return output


def metrics(pairs):
    out = {}
    for mode in MODES:
        n = Counter()
        per = defaultdict(Counter)
        for truth,p in pairs:
            n.update(total=1, output_dual=int('+' in p[mode]),
                     output_other=int(OTHER in members(p[mode])),
                     output_only_other=int(p[mode]==OTHER),
                     changed=int(members(p[mode])!=members(p['J'])))
            if not truth: continue
            t, v = members(truth),members(p[mode])
            dual,guess = len(t)>1,len(v)>1
            old = members(p['J'])
            n.update(n=1,ok=int(t==v),true_dual=int(dual),dual_tp=int(dual and guess),
                     dual_exact=int(dual and t==v),false_dual=int(not dual and guess),
                     lost_dual=int(dual and old==t and v!=t),fixed=int(old!=t and v==t),
                     broken=int(old==t and v!=t),other_true=int(OTHER in t),
                     other_tp=int(OTHER in t and OTHER in v),other_pred=int(OTHER in v),
                     guest_as_known=int(t=={OTHER} and bool(v-{OTHER})),
                     guest_only=int(t=={OTHER}),known_rejected=int(OTHER not in t and OTHER in v),
                     single=int(len(t)==1 and OTHER not in t),
                     single_exact=int(len(t)==1 and OTHER not in t and t==v))
            for name in t|v:
                per[name].update(actual=int(name in t),pred=int(name in v),tp=int(name in t&v))
        out[mode] = dict(n,per_name=dict(per))
    return out
