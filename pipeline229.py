"""One pipeline for F8, batch and export. No dependency on N review data."""
import copy
import datetime as dt
import gzip
import json
import re
import sqlite3
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import archive as a
import full_scene as scene
import bank230
import k221 as k
import k221_rules as rules
import k228
import speed225 as speed
from setup_dual import digest
from video_admin import IDS

import exchange231 as exchange

VERSION = '2.31'
PUBLIC = ('ahua', 'dengdeng', 'moli', 'qianqian', 'xueji')
# Keep valid 2.29 caches. The model digest and roster already distinguish six from seven.
STAMP = dict(version='2.29', asr='fast227', voice='Hybrid228')


def bank_for(allowed):
    return bank230.seven() if '摄像头' in allowed else k.BANK


def attribute(lane, allowed, guest):
    """Rebuild all rule inputs from raw k219 features, without labels or BV-specific rules."""
    labels = list(k.LABELS)+(['摄像头'] if '摄像头' in allowed else [])
    if any(r['cos'] and len(r['cos'])!=len(labels) for r in lane['rows']):
        raise ValueError('声纹特征与当前名单维数不符')
    raw = [dict((key, r[key]) for key in
                ('start','end','top','cos','tracks','overlap','pred')) for r in lane['rows']]
    data = dict(rows=raw, evidence=lane['evidence'])
    previous = speed.predict(data, allowed, labels)
    pool = defaultdict(list)
    for w in data['evidence']:
        pool[w['who']].append(w)
    for i, r in enumerate(raw):
        r['local'] = rules.features(raw, i, pool, labels)['local']
        r['guard224'] = previous[i]['Guard']
    decisions, _ = k228.infer(data, labels, allowed, guest)
    mode = 'On' if guest else 'Off'
    out = []
    for r, old, new in zip(lane['rows'], previous, decisions, strict=True):
        name = new['Hybrid']
        if not rules.members(name) <= set(allowed) | {rules.OTHER}:
            raise ValueError('检测到名单外标签 '+name)
        scores = dict(zip(labels, r['cos']))
        reason = new['local_reason'] if guest else 'guard224'
        if name == old[mode]:
            reason = old[mode+'_reason']
        reason = {
            'guard224':'自动访客判断与主讲保护','host_guard':'单主讲保护',
            'recover_local':'局部声纹恢复主讲','recover_dominant':'优势声轨恢复主讲',
            'recover_pair':'声轨与声纹支持双人','two_tracks':'两条声轨支持换人',
            'replace_secondary':'修正第二人','retain':'沿用上一步','insufficient':'证据不足，沿用原判',
            'continuous_main':'主讲连续','local_main':'局部支持主讲','separate_windows':'分时声纹',
            'repair_pair':'修正双人姓名','handoff':'发言交接','overlap':'重叠发言',
            'no_track':'无有效轨迹','crowded':'多轨混杂','ambiguous':'声纹不明确',
            'contradiction':'声轨与声纹冲突','host_and_guest':'主讲与其他'
        }.get(reason,reason)
        out.append(dict(start_sec=r['start'], end_sec=r['end'], content=r['text'],
                        speaker_name=name, speaker_ids=[IDS[n] for n in name.split('+') if n in labels],
                        speaker_conf={n:scores.get(n) for n in name.split('+')}, score_type='cosine',
                        baseline=r['pred']['B'], legacy=r.get('legacy') or dict(name=r['pred']['C'],score=None),
                        previous=old[mode], reason=reason, source='asr_qwen3'))
    return out


def context(e, meta):
    live = e['live']
    return dict(bvid=e['bvid'], bilibili=dict(title=e['bilibili']['title']),
                live=dict(title=meta['title'],date=meta['date'],type=live.get('type'),
                          host=live.get('host'),special_events=live.get('special_events',[])))


def signature(event, p, bank):
    from migration import CONTEXT, AUDIO_FILTER
    from zj.terms28 import context, DEFAULT_RULES_PATH
    return k.fingerprint([STAMP,event,p,bank,context(event,p,CONTEXT),AUDIO_FILTER,
                          digest(DEFAULT_RULES_PATH) if DEFAULT_RULES_PATH.exists() else None,
                          bool(a.cfg.get('aligner_cpu'))])


def atomic_cache(path, obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        with gzip.open(tmp,'wt',encoding='utf8',compresslevel=3) as out:
            json.dump(obj,out,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load_cache(path, sig, audio):
    if not path.is_file():
        return None
    try:
        with gzip.open(path,'rt',encoding='utf8') as f:
            v=json.load(f)
        if v['signature']==sig and v['audio']==audio:
            return v['result']
    except (OSError,EOFError,ValueError,KeyError,TypeError) as ex:
        print('缓存损坏，将重算',path.name,ex)
    return None


def process(e, p, meta, allowed, guest, bank, refresh, previous=None, cache_home=None):
    event=context(e,meta)
    bv=e['bvid']
    key=a.key(e,p)
    home=cache_home or a.D/'private'/'pipeline229'
    home.mkdir(parents=True,exist_ok=True)
    sig=signature(event,p,bank)
    cache=home/(key+'.json.gz')
    audio=scene.media(bv,p,scene.FAST)
    stat=audio.stat()
    stamp=[stat.st_size,stat.st_mtime_ns]
    if not refresh and previous and previous.get('audio_stamp')==stamp and previous.get('signature')==sig:
        print(key,'已完成，跳过',flush=True)
        return previous
    data=None if refresh else load_cache(cache,sig,stamp)
    reused=data is not None
    if reused:
        print(key,'复用转写、分离和声纹特征，按本次名单重算姓名',flush=True)
    else:
        with tempfile.TemporaryDirectory(dir=home,prefix='part_') as tmp:
            data=scene.run_part(bv,e['bilibili'],p,allowed,guest,bank,fast=True,
                                release_dir=Path(tmp),release_event=event,release_audio=audio)
        end_stat=audio.stat()
        if stamp!=[end_stat.st_size,end_stat.st_mtime_ns] or sig!=signature(event,p,bank):
            raise ValueError('运行期间音频或识别配置有变化')
    start=time.perf_counter()
    rows=attribute(data['lane'],allowed,guest)
    if not rows:
        raise ValueError('没有可用的声纹结果')
    prev=-1
    for row,asr in zip(rows,data['asr_rows'],strict=True):
        s,h=row['start_sec'],row['end_sec']
        if not (0<=s<h<=data['duration']+.01 and s>=prev and row['content'].strip()
                and abs(s-asr['start_sec'])<.001 and abs(h-asr['end_sec'])<.001
                and row['content']==asr['content']):
            raise ValueError('字幕与声纹时间或正文不匹配')
        prev=s
        if asr.get('raw_content'):
            row['raw_content']=asr['raw_content']
        exchange.normalize(row)
    timing=dict(data['timing'],rules=time.perf_counter()-start)
    timing['total']=sum(timing[n] for n in speed.STAGES)
    timing['recognition']=sum(timing[n] for n in ('nemotron','voice','rules'))
    if not reused:
        atomic_cache(cache,dict(signature=sig,audio=stamp,result=data))
    return dict(**p,rows=rows,duration=data['duration'],timing=timing,asr_detail=data['asr_detail'],
                pcm_check=data.get('pcm_check'),bands=speed.scores(rows),pcm_hash=data['pcm_hash'],signature=sig,reused=reused,audio_stamp=stamp)


def result_path(bv):
    return a.D/'lines_229'/(bv+'.json')


def current(doc,e,meta,allowed,guest,bank):
    if not doc or doc.get('pipeline')!=STAMP or doc.get('bvid')!=e['bvid']:
        return False
    if doc['bank']!=bank or doc['metadata']!=meta or doc['allowed']!=allowed or doc['guest']!=guest:
        return False
    parts=doc['parts']
    return len(parts)==len(e['parts']) and all(
        x['rows'] and a.key(e,x)==a.key(e,p) and x['signature']==signature(context(e,meta),p,bank)
        for p,x in zip(e['parts'],parts))


def resume_reason(doc,e,meta,allowed,guest):
    """Existing complete output is authoritative; cache signatures are not completion markers."""
    import review234
    if not isinstance(doc,dict): return '无已有字幕'
    if doc.get('bvid') != e['bvid']: return 'BV 不匹配'
    if doc.get('status','complete') != 'complete': return '字幕未完成'
    old=doc.get('metadata')
    if not isinstance(old,dict) or not old.get('participants'): return '缺少原始名单'
    if review234.stale(old,meta): return 'H 资料有变化'
    if set(doc.get('allowed',[])) != set(allowed) or doc.get('guest') != guest: return '识别名单或访客设置有变化'
    parts=doc.get('parts',[])
    if len(parts)!=len(e['parts']): return '分 P 数量不同'
    for p,x in zip(e['parts'],parts):
        if a.key(e,x)!=a.key(e,p): return '分 P 标识不同'
        if not isinstance(x.get('rows'),list) or not x['rows']: return '分 P 字幕缺失'
        if not all(isinstance(r,dict) and isinstance(r.get('content'),str) and r['content'].strip() and isinstance(r.get('start_sec'),(int,float)) and isinstance(r.get('end_sec'),(int,float)) and 0<=r['start_sec']<r['end_sec'] for r in x['rows']): return '分 P 字幕格式异常'
    return None


def finish(e, results, meta, allowed, guest, bank, started):
    bv=e['bvid']
    if scene.metadata(bv,formal=True)!=(meta,allowed,guest) or digest(bank_for(allowed))!=bank:
        raise ValueError('运行中 H 资料或声纹库已变动，保留上次整场结果')
    doc=compose(e,results,meta,allowed,guest,bank,started)
    commit(bv,doc)


def compose(e,results,meta,allowed,guest,bank,started):
    bv=e['bvid']
    timing={n:sum(x['timing'][n] for x in results) for n in results[0]['timing']}
    doc=dict(bvid=bv,title=e['bilibili']['title'],metadata=meta,allowed=allowed,guest=guest,
             mode='Hybrid · '+('有访客' if guest else '常规'),algorithm=VERSION,pipeline=STAMP,
             bank=bank,voice_roster=7 if '摄像头' in allowed else 6,parts=results,duration=sum(x['duration'] for x in results),
             timing=timing,wall_seconds=time.perf_counter()-started)
    if not current(doc,e,meta,allowed,guest,bank):
        raise ValueError('分 P 或识别配置已变化，整场未提交')
    return exchange.stamp(doc)


def commit(bv,doc):
    results=doc['parts']
    for notice in doc['issues']:
        if notice['severity']=='warning':
            print(bv,notice['message'])
    path=result_path(bv)
    if path.exists():
        previous=a.D/'private'/'previous_229'/bv/(digest(path)+'.json')
        if not previous.exists():
            k.save(previous,a.read(path))
    k.save(path,doc)
    brief={key:doc[key] for key in ('bvid','title','duration','timing','wall_seconds','mode','bank')}
    try:
        k.save(path.parent/'index'/path.name,dict(mtime=path.stat().st_mtime_ns,summary=brief))
    except OSError as exc:
        print('索引未保存，浏览时读取原文件',exc)
    print('整场完成',bv,'字幕',sum(len(p['rows']) for p in results),'句，本次用时 %.2f 分钟'%(doc['wall_seconds']/60),flush=True)


def batch(items, refresh=False):
    from unattended import awake
    jobs={}
    for event,p in items:
        jobs.setdefault(event['bvid'],(event,[]))[1].append(p)
    status=dict(pipeline=STAMP,complete=[],failed=[],partial=[],pending=list(jobs),pages=[])
    path=a.D/'batch229_status.json'
    if not jobs:
        raise ValueError('没有选中录播')
    if not k.BANK.is_file():
        raise ValueError('缺少六人声纹库，请先运行菜单 8')
    import review234
    review234.remember_batch(status)
    k.save(path,status)
    # Recover completed videos from their actual output, not a previous queue.
    todo = []
    for index, (bv, (e, ps)) in enumerate(jobs.items(), 1):
        if not refresh:
            try:
                meta, allowed, guest = scene.metadata(bv, formal=True)
                reason = resume_reason(a.read(result_path(bv)), e, meta, allowed, guest)
                if reason is None:
                    status['complete'].append(bv)
                    status['pending'].remove(bv)
                    continue
                if result_path(bv).exists():
                    print(bv, '需重跑:', reason, flush=True)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                print(bv, '无法验证已有字幕:', exc, flush=True)
        todo.append((index, bv, e, ps))
    k.save(path, status)
    review234.remember_batch(status)
    print(f"已完成，跳过 {len(status['complete'])} 场；待识别 {len(todo)} 场", flush=True)
    with awake():
        for index,bv,e,ps in todo:
            print(f'[{index}/{len(jobs)}]',bv,flush=True)
            start=time.perf_counter()
            stop=False
            model=None
            try:
                meta,allowed,guest=scene.metadata(bv,formal=True)
                model=bank_for(allowed)
                bank=digest(model)
                print('七人库' if model==bank230.seven() else '六人库',allowed,'访客',guest)
                selected={a.key(e,p) for p in ps}
                try:
                    prior=a.read(result_path(bv))
                    valid=resume_reason(prior,e,meta,allowed,guest) is None
                except (ValueError, KeyError, TypeError, AttributeError):
                    prior,valid=None,False
                parts=[]
                checkpoint=a.D/'private'/'completed_parts_235'/bv
                if refresh:
                    for cp in checkpoint.glob('*.json'):
                        cp.unlink(missing_ok=True)
                for i,p in enumerate(e['parts']):
                    if a.key(e,p) not in selected:
                        if valid:parts.append(prior['parts'][i])
                        continue
                    previous=prior['parts'][i] if valid else None
                    cp=checkpoint/(a.key(e,p)+'.json')
                    identity=dict(signature=signature(context(e,meta),p,bank),metadata=meta,allowed=allowed,guest=guest)
                    if not refresh and previous is None:
                        try:
                            saved=a.read(cp,{})
                            if saved.get('identity')==identity and saved['part']['rows']:
                                previous=saved['part']
                        except (OSError,ValueError,KeyError,TypeError):
                            pass
                    if not refresh and previous is not None:
                        value=previous
                        print(a.key(e,p),'已完成，跳过',flush=True)
                    else:
                        value=process(e,p,meta,allowed,guest,bank,refresh,previous)
                    k.save(cp,dict(identity=identity,part=value))
                    parts.append(value)
                    status['pages'].append(dict(key=a.key(e,p),reused=value is previous or value['reused'],lines=len(value['rows'])))
                    k.save(path,status)
                if valid and all(x is y for x,y in zip(parts,prior['parts'],strict=True)):
                    status['complete'].append(bv)
                elif len(parts)==len(e['parts']):
                    finish(e,parts,meta,allowed,guest,bank,start)
                    for cp in checkpoint.glob('*.json'):
                        cp.unlink(missing_ok=True)
                    status['complete'].append(bv)
                else:
                    print('只完成部分分 P，保留分 P 缓存。执行整场后可导出。')
                    status['partial'].append(bv)
            except Exception as exc:
                print(bv,'未更新',exc,flush=True)
                status['failed'].append(dict(bvid=bv,error=str(exc)))
                stop='Windows 1455' in str(exc) or 'HTTP 412' in str(exc) or (model is not None and not model.exists())
            status['pending'].remove(bv)
            k.save(path,status)
            review234.remember_batch(status)
            if stop:break
    print('完整',len(status['complete']),'部分',len(status['partial']),'未更新',len(status['failed']),'待跑',len(status['pending']),path)
    return not (status['failed'] or status['pending'])


def public_line(r):
    ids=[i for i in dict.fromkeys(r['speaker_ids']) if i in PUBLIC]
    if not ids:return None
    names=[a.members[i][0] for i in ids]
    scores={i:r['speaker_conf'].get(name) for i,name in zip(ids,names,strict=True)}
    # Compatibility scalar; the per-member values in JSON are authoritative.
    score=min((v if v is not None else 0. for v in scores.values()))
    return dict(start_sec=r['start_sec'],end_sec=r['end_sec'],content=r['content'],
                speaker_name='+'.join(names),member_ids=ids,member_id=ids[0] if len(ids)==1 else None,
                overlap=len(ids)>1,member_scores=scores,score_type='cosine',
                speaker_conf=max(0.,min(1.,score)),source=r['source'])


def public_event(e,bank,internal=False):
    bv=e['bvid']
    meta,allowed,guest=scene.metadata(bv,formal=True)
    if '摄像头' in allowed:bank=digest(bank230.seven())
    doc=a.read(result_path(bv))
    if not current(doc,e,meta,allowed,guest,bank):
        raise ValueError('缺少整场结果或资料、配置、声纹库已更改，请用 10 更新')
    out=copy.deepcopy(e)
    live=out['live']
    live.update(date=meta['date'],start_time=meta.get('start_time',live.get('start_time')),title=meta['title'],has_other=meta['has_other'],
                participants=[v for v in meta['participants'] if internal or v in PUBLIC])
    live.pop('warnings',None)
    if live.get('host') not in live['participants']:live['host']=None
    out.update(schema_version='jxmn.1',pipeline=STAMP,algorithm=doc.get('algorithm','2.29'))
    for part,x in zip(out['parts'],doc['parts'],strict=True):
        if internal:
            out['visibility']='private'
            part['subtitles']=[]
            for r in x['rows']:
                scores={i:r['speaker_conf'].get(n) for n,i in IDS.items() if i in r['speaker_ids']}
                value=min((v or 0. for v in scores.values()),default=0.)
                part['subtitles'].append(dict(start_sec=r['start_sec'],end_sec=r['end_sec'],
                    content=r['content'],speaker_name=r['speaker_name'],speaker_ids=r['speaker_ids'],
                    member_scores=scores,score_type='cosine',speaker_conf=max(0.,min(1.,value)),
                    source=r['source'],overlap='+' in r['speaker_name']))
        else:
            part['subtitles']=[s for r in x['rows'] if (s:=public_line(r))]
    return out


def publish(events,internal=False):
    from recognize import tables
    bank=digest(k.BANK)
    name=dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'-229'
    root=(a.D/'private'/'internal_export'/name) if internal else a.D/'export'/name
    root.parent.mkdir(parents=True,exist_ok=True)
    status=dict(pipeline=STAMP,exported=[],skipped=[])
    with tempfile.TemporaryDirectory(dir=root.parent,prefix='.staging229-') as tmp:
        folder=Path(tmp)/name
        people={v:a.members[v] for v in PUBLIC}
        if internal:people.update(chenzai=['臣在',None,'local'],camera=['摄像头',None,'local'])
        k.save(folder/'members.json',people)
        db=sqlite3.connect(folder/'jxmn.sqlite')
        try:
            db.executescript((a.ROOT/'schema.sql').read_text('utf8'))
            for src in events:
                try:
                    event=public_event(src,bank,internal)
                except (OSError,ValueError,KeyError,TypeError) as ex:
                    print('跳过',src['bvid'],ex)
                    status['skipped'].append(dict(bvid=src['bvid'],error=str(ex)))
                    continue
                with db:
                    for table,row in tables(event):
                        db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                                   tuple(row.values()))
                k.save(folder/'events'/(event['bvid']+'.json'),event)
                status['exported'].append(dict(bvid=event['bvid'],parts=len(event['parts']),
                                              lines=sum(len(p['subtitles']) for p in event['parts'])))
        finally:
            db.close()
        if status['exported']:
            k.save(folder/'manifest.json',dict(pipeline=STAMP,visibility='private' if internal else 'public',events=status['exported']))
            folder.replace(root)
    k.save(a.D/'export229_status.json',status)
    print('导出',len(status['exported']),'场，跳过',len(status['skipped']),'场',root if root.exists() else '未创建空导出')
    return root if root.exists() else None


def preview(ui,run):
    first=None
    if run:
        events=a.catalog()
        saved=a.read(scene.META,{})
        options=[e for e in events if saved.get(e['bvid'],{}).get('reviewed')]
        for i,e in enumerate(options,1):
            print(i,e['bvid'],len(e['parts']),'P',e['bilibili']['title'])
        value=input('输入一个序号或已审核 BV，回车返回 > ').strip()
        if not value or value.lower()=='q':return
        if value.isdecimal() and 1<=int(value)<=len(options):
            value=options[int(value)-1]['bvid']
        event=next((e for e in events if e['bvid']==value),None)
        if not event:
            print('库内无此视频，请先用 A 补录')
            return
        if not batch([(event,p) for p in event['parts']]):return
        first=value
    ui.HOME=a.D/'lines_229'
    ids=sorted([p.stem for p in ui.HOME.glob('BV*.json') if re.fullmatch(a.BV,p.stem)],
               key=lambda b:result_path(b).stat().st_mtime_ns,reverse=True)
    if not ids:
        print('暂无正式结果，请使用 F → 8 或 10')
        return
    if first in ids:ids.insert(0,ids.pop(ids.index(first)))
    ui.BVS=tuple(ids)
    ui.serve()
