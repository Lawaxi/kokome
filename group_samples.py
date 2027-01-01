"""Append-only mixed-speaker enrollment; never uses attendance or predicted names."""
import random, subprocess, hashlib, wave, math
from pathlib import Path
import archive as a
import enrollment as en

SOURCES = [('BV1wGmZzMEMc',3409,4490),('BV1YUyPzwE3p',3260,3930),('BV1jXCPzvEXW',3998,4674),('BV1cMWU6vEEf',0,795),('BV1YF4a62EKs',2520,2604),('BV1Bsxd69EG4',3488,4016),('BV1Q51AzbEQK',3781,4800),('BV1ryC4zuEJe',900,2048),('BV1WmkizNE28',0,600)]
TESTS = [('BV1jXCPzvEXW',3441,3698),('BV1wGmZzMEMc',3300,4327)]
TARGET = 100
KEYS = ('ahua','dengdeng','moli','qianqian','xueji','chenzai')

def training_ranges(bv,s,e):
    ranges=[(s,e)]
    for b,u,v in TESTS:
        if b==bv:
            ranges=[(x,y) for l,r in ranges for x,y in [(l,min(r,u)),(max(l,v),r)] if y-x>=3] if any(l<v and r>u for l,r in ranges) else ranges
    return ranges

def plan(sources=None):
    jobs=[]
    events={e['bvid']:e for e in a.catalog()}
    for bv,s,e in (SOURCES if sources is None else sources):
        event=events.get(bv)
        if event is None:
            # Register missing recording in rehearsal collection.
            event=a.register(bv,"8454333")
            p=next(p for p in event["parts"] if p["page"]==1)
            a.download(event,p)
            f=a.audio(event,p)
        else:
            p=next(p for p in event['parts'] if p['page']==1)
            a.download(event,p)
            f=a.audio(event,p)
        sec=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(f)]))
        if sec+1<e: raise ValueError(f'{bv} P1 时长 {sec} 不足 {e}，请检查分P')
        stamp=f'{f.stat().st_size}_{f.stat().st_mtime_ns}'
        for l,r in training_ranges(bv,s,min(e,sec)):
            for start in range(int(l),int(r),240):
                length=min(240,r-start)
                if length<3: continue
                jobs.append(dict(file=str(f),bvid=bv,key=f.stem,page=1,offset=0,duration=sec,start=start,length=length,enroll=True,mixed=True,dest=str(en.HOME/'clips'/f'mixed_{f.stem}_{stamp}_{start}_{length}.json')))
    return jobs

def collect(jobs,limit=None,record_latest=False):
    doc,labels=en.load()
    groups=doc['groups']
    mixed=next((g for g in groups if g.get('speaker')=='mixed'),None)
    if mixed is None:
        mixed=dict(title='多人随机素材',speaker='mixed',rows=[]); groups.append(mixed)
    seen={r['digest'] for g in groups for r in g['rows'] if 'digest' in r}
    additions={}
    existing_clips={r['clip'] for g in groups for r in g['rows']}
    for j in jobs:
        d=a.read(Path(j['dest']))
        if not d: raise ValueError('缺少采样结果')
        for r in d['rows']:
            if r['digest'] in seen or r['clip'] in existing_clips: continue
            if not (en.HOME/'clips'/r['clip']).is_file(): raise ValueError('缺少音频 '+r['clip'])
            seen.add(r['digest'])
            row=dict(r,block=j['key']+'_'+str(j['start']),bvid=j['bvid'],page=1,time=(r['start']+r['end'])/2)
            additions.setdefault(j['bvid'],[]).append(row)
    added=[]
    for bv,pool in additions.items():
        if limit:
            left=min(r['start'] for r in pool)
            length=max(r['end'] for r in pool)-left
            reduced=en.spread([dict(r,time=r['time']-left) for r in pool],length,min(limit,len(pool)))
            pool=[dict(r,time=r['time']+left) for r in reduced]
        mixed['rows'].extend(pool)
        added.extend(r['clip'] for r in pool)
    if limit or record_latest:
        a.save(en.HOME/'supplement28.json',added)
        print('本次定向追加',len(added),'条')
    a.save(en.HOME/'index.json',doc)
    print('多人候选累计',len(mixed['rows']),'条；原确认和丢弃记录保留。')

def crop_audio(row, start, end):
    """Times relative to the currently playing clip; never overwrite source."""
    with wave.open(str(en.HOME/'clips'/row['clip']), 'rb') as w:
        rate=w.getframerate(); total=w.getnframes(); params=w.getparams()
        if not all(math.isfinite(x) for x in (start,end)) or not 0<=start<end<=total/rate+0.001:
            raise ValueError('时间超出当前录音范围')
        l=round(start*rate); r=min(total,round(end*rate))
        if r-l<1.5*rate: raise ValueError('至少保留1.5秒连续单人语音，建议2秒以上')
        w.setpos(l); buf=w.readframes(r-l)
    digest=hashlib.sha256(buf).hexdigest()[:16]
    name=f"crop_{Path(row['clip']).stem[:55]}_{l}_{r}_{digest}.wav"
    origin=row.get('start')
    if origin is None:
        if 'time' not in row:raise ValueError('原片段缺少起点信息，无法裁剪')
        origin=max(0,row['time']-total/rate/2)
    child=dict(row,clip=name,digest=digest,start=origin+l/rate,end=origin+r/rate,parent_clip=row['clip'])
    child.pop('vec',None) # dual worker extracts fresh features from the cropped WAV
    child['time']=(child['start']+child['end'])/2
    return child,params,buf


def crop_dialog(row):
    import winsound
    import tempfile
    with wave.open(str(en.HOME/'clips'/row['clip']), 'rb') as w:
        duration=w.getnframes()/w.getframerate()
    selected=[]
    print(f'当前录音 0–{duration:.3f} 秒（相对时间）')
    print('输入 起点 终点，例如 0 2.4；R 重听原音；U 撤销上个裁剪；S 保存；Q 取消')
    while True:
        cmd=input('裁剪 > ').strip().lower()
        if cmd=='q': return None
        if cmd=='s':
            if selected: return selected
            print('尚未选择片段'); continue
        if cmd=='u':
            if selected: selected.pop()
            continue
        if cmd=='r':
            winsound.PlaySound(str(en.HOME/'clips'/row['clip']),winsound.SND_FILENAME|winsound.SND_NODEFAULT); continue
        try:
            start,end=map(float,cmd.split())
            child,params,buf=crop_audio(row,start,end)
            if any(child['start']<x[0]['end'] and child['end']>x[0]['start'] for x in selected):
                raise ValueError('与已选择片段重叠，请调整时间')
        except ValueError as exc:
            print('无效区间：',exc); continue
        with tempfile.TemporaryDirectory() as folder:
            preview=Path(folder)/'preview.wav'
            with wave.open(str(preview),'wb') as w:
                w.setparams(params); w.writeframes(buf)
            while True:
                winsound.PlaySound(str(preview),winsound.SND_FILENAME|winsound.SND_NODEFAULT)
                key=en.keypress('1-6 指定成员 / Enter 重听 / 0 放弃该裁剪 > ')
                if key in ('0','n','q'): break
                if key in tuple('123456'):
                    selected.append((child,params,buf,KEYS[int(key)-1]))
                    print(f"已选择 {start:.2f}–{end:.2f} {en.NAMES[KEYS[int(key)-1]]}；可继续裁剪或 S 保存")
                    break


def commit_crop(doc,labels,row,selected):
    group=next(g for g in doc['groups'] if any(r['clip']==row['clip'] for r in g['rows']))
    existing={r['clip'] for g in doc['groups'] for r in g['rows']}
    children=[]
    for child,params,buf,who in selected:
        name=child['clip']
        if name in existing: raise ValueError('该裁剪已存在，请勿重复保存')
        with wave.open(str(en.HOME/'clips'/name),'wb') as w:
            w.setparams(params); w.writeframes(buf)
        children.append(child); existing.add(name)
    group['rows'].extend(children)
    a.save(en.HOME/'index.json',doc)
    labels[row['clip']]=None
    for child,_,_,who in selected: labels[child['clip']]=who
    a.save(en.HOME/'labels.json',labels)
    return children


def pick_source(fresh):
    from collections import Counter
    counts=Counter(r['bvid'] for r in fresh)
    sources=list(counts)
    if not sources:
        print('没有未审核素材。'); return []
    for i,bv in enumerate(sources,1):
        print(f'{i:2d} {bv} ({counts[bv]} 条)')
    while True:
        choice=input('输入来源序号或 BV 号（回车返回） > ').strip()
        if not choice or choice.lower()=='q': return []
        if choice.isdigit() and 1<=int(choice)<=len(sources):
            choice=sources[int(choice)-1]
        if choice in counts:
            return [r for r in fresh if r['bvid']==choice]
        print('该来源没有未审核素材，请重新选择。')


def review():
    import winsound
    doc,labels=en.load()
    rows={r['clip']:r for g in doc['groups'] for r in g['rows']}
    # A split parent is intentionally rejected; do not re-enroll it.
    parents={r.get('parent_clip') for r in rows.values() if labels.get(r['clip']) in KEYS}
    rejected=[r for r in rows.values() if r['clip'] in labels and labels[r['clip']] is None and r['clip'] not in parents]
    fresh=[r for r in rows.values() if r['clip'] not in labels]
    report=a.read(en.HOME/'audit28.json',{})
    suspects=[rows[x['clip']] for x in report.get('items',[]) if x['flag'] and x['clip'] in rows and labels.get(x['clip'])==x['speaker']]
    latest=set(a.read(en.HOME/'supplement28.json',[]))
    targeted=[r for r in fresh if r['clip'] in latest]
    print(f'1 未审核 ({len(fresh)}) / 2 重新审核丢弃 ({len(rejected)}) / 3 两类全部 / 4 K 标记 ({len(suspects)}) / 5 定向补样 ({len(targeted)}) / 6 按来源试听 / Q 返回')
    while True:
        mode=en.keypress('选择 > ')
        if mode=='q': return
        if mode in ('1','2','3','4','5','6'): break
    pending=pick_source(fresh) if mode=='6' else {'1':fresh,'2':rejected,'3':fresh+rejected,'4':suspects,'5':targeted}[mode]
    if mode=='6' and not pending: return
    if mode=='4':
        if not pending:
            print('没有待核对的样本，请先运行 K。'); return
        print('按差值顺序试听，按空格保留原标注。改标前自动保留一份备份。')
        import time
        backup=en.HOME/'backup28'/str(time.time_ns())
        a.save(backup/'index.json',doc);a.save(backup/'labels.json',labels)
    else:random.shuffle(pending)
    print(' '.join(f'{i+1} {en.NAMES[k]}' for i,k in enumerate(KEYS))+' | 0/N 丢弃 | Enter 重听 | Q 保存退出 | U 撤销上一条 | C 裁剪/拆分')
    i=0
    splits={}
    original={r['clip']:(r['clip'] in labels,labels.get(r['clip'])) for r in pending}
    while i<len(pending):
        r=pending[i]; clip=r['clip']
        counts={k:sum(v==k for c,v in labels.items() if c in rows) for k in KEYS}
        print(' / '.join(f'{en.NAMES[k]} {counts[k]}/{TARGET}' for k in KEYS))
        print(f'{i+1}/{len(pending)} {r["bvid"]} {r.get("start",r.get("time",0)):.2f}s',en.NAMES.get(labels.get(clip),'未确认'))
        try:
            winsound.PlaySound(str(en.HOME/'clips'/clip),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            cmd=en.keypress('1-6 / 0 / Enter / C / U / Q > ')
        finally: winsound.PlaySound(None,0)
        if cmd=='q': return
        if mode=='4' and cmd==' ':
            i+=1; continue
        if cmd=='u' and i:
            i-=1; old=pending[i]['clip']; existed,value=original[old]
            if existed: labels[old]=value
            else: labels.pop(old,None)
            children=splits.pop(old,[])
            for child in children:
                labels.pop(child['clip'],None); rows.pop(child['clip'],None)
            a.save(en.HOME/'labels.json',labels)
            if children:
                names={c['clip'] for c in children}
                for g in doc['groups']: g['rows']=[r for r in g['rows'] if r['clip'] not in names]
                a.save(en.HOME/'index.json',doc)
            continue
        if cmd=='c':
            selected=crop_dialog(r)
            if selected:
                children=commit_crop(doc,labels,r,selected)
                splits[clip]=children
                rows.update({c['clip']:c for c in children}); i+=1
            continue
        if cmd not in ('1','2','3','4','5','6','0','n'): continue
        labels[clip]=KEYS[int(cmd)-1] if cmd in '123456' else None
        a.save(en.HOME/'labels.json',labels); i+=1
    print('本轮候选已听完，可以选8建库。')
