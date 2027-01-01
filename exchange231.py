"""Local interchange. Reading and packing existing results requires no GPU or site."""
import datetime as dt
import hashlib
import json
import math
import re
import sys
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import archive as a
import video_admin as admin

VIDEOS = 'jxmn.videos.v1'
SUBS = 'jxmn.subtitles.v2'
TERMS = 'jxmn-terms-231'
PUBLIC = ('ahua','dengdeng','moli','qianqian','xueji')
PRIORITY = ('见习魔女kokome','见习魔女','kokome','血姬','血姬哥')


def prompt(base):
    words = [w.strip() for w in base.strip().rstrip('。').split('、') if w.strip()]
    return '、'.join(dict.fromkeys([*PRIORITY,*words]))+'。'


def normalize(row):
    text = row['content']
    s = re.sub(r'见\s*习\s*魔\s*女', '见习魔女', text)
    s = re.sub(r'(?<![a-zA-Z])(?:k\s*o\s*k\s*o\s*m\s*e|果酷妹)(?![a-zA-Z])','kokome',s,flags=re.I)
    s = re.sub(r'见习魔女\s*kokome','见习魔女kokome',s)
    s = re.sub(r'[雪血]\s*姬','血姬',s)
    if s != text:
        row['raw_content'] = row.get('raw_content') or text
        row['content'] = s
        row['term_fix'] = TERMS
    return row


def clock(value):
    if value in ('',None):
        return None
    match = re.fullmatch(r'(\d{1,2}):(\d{2})(?::(\d{2}))?',str(value))
    if not match:
        raise ValueError('具体时间请填 HH:MM 或 HH:MM:SS')
    return dt.time(*map(int,match.groups('0'))).isoformat()


def title_time(title):
    m = re.search(r'20\d\d[./年-]\d{1,2}[./月-]\d{1,2}日?[ T　]+(\d{1,2}[:：]\d{2}(?:[:：]\d{2})?)(?![\d:：])',title)
    if m:
        try:
            return clock(m[1].replace('：',':'))
        except ValueError:
            pass


def mc(desc):
    topics=[]
    for line in desc.splitlines():
        m=re.fullmatch(r'\s*MC\s*[:：]\s*(.+?)\s*',line,re.I)
        if m and m[1].strip() and not re.fullmatch(r'(?:(?:https?://|www\.|b23\.tv/)\S+\s*)+',m[1],re.I):
            topics.append(m[1].strip())
    return '\n'.join(dict.fromkeys(topics)) or None


def check_bv(bv):
    if not isinstance(bv,str) or not re.fullmatch(a.BV,bv):
        raise ValueError('BV 格式无效')
    return bv


def validate(v, task=False):
    bv=check_bv(v['bvid'])
    if v.get('date') is not None:
        if dt.date.fromisoformat(v['date']).isoformat()!=v['date']:
            raise ValueError(bv+' 日期请填 YYYY-MM-DD')
    if v.get('mc_topic') is not None and not isinstance(v['mc_topic'],str):
        raise ValueError(bv+' MC 话题应为文字或 null')
    clock(v.get('start_time'))
    cat=v['category']
    if not isinstance(cat,str) or not cat.strip() or cat in a.C:
        raise ValueError(bv+' 请填写独立分类')
    people=v['participants']
    if not isinstance(people,list) or any(i not in admin.IDS.values() for i in people) or len(set(people))!=len(people):
        raise ValueError(bv+' 参演人员 ID 无效或重复')
    if type(v['has_other']) is not bool and v['has_other'] is not None:
        raise ValueError(bv+' 陌生人标志须为 true/false/null')
    if task and (not people or type(v['has_other']) is not bool):
        raise ValueError(bv+' 请先确认参演人员及是否有陌生人')
    if not isinstance(v['parts'],list) or not v['parts']:
        raise ValueError(bv+' 缺少分 P')
    seen=set()
    for p in v['parts']:
        i=p['page']
        if type(i) is not int or i<1 or i in seen or not isinstance(p['part_title'],str):
            raise ValueError(bv+' 分 P 序号或标题无效')
        seen.add(i)
    topics=v.get('special_topics',[])
    if not isinstance(topics,list) or not all(isinstance(t,str) for t in topics):
        raise ValueError(bv+' 特殊主题须为字符串数组')
    return v


def video_list(bvs=()):
    selected=set(bvs)
    saved=a.read(admin.META,{})
    videos=[]
    for path in sorted((a.D/'source').glob('BV*.json')):
        if selected and path.stem not in selected:
            continue
        raw=a.read(path)
        view=raw['view']
        bv=check_bv(view['bvid'])
        if bv!=path.stem:
            raise ValueError(path.name+' 文件名与 BV 不一致')
        title=view['title']
        desc=view.get('desc') or ''
        live=a.parse(title,desc,str(raw['collections'][0]))
        edit=a.read(a.D/'edits'/path.name,{})
        live.update(edit)
        h=saved.get(bv,{})
        people=h.get('participants',[i for i in live.get('participants') or [] if i in admin.IDS.values()])
        topics=[x.strip() for x in re.findall('【([^】]+)】',title) if x.strip()]
        item=dict(bvid=bv,date=h.get('date',live.get('date')) or None,
                  start_time=clock(h.get('start_time',live.get('start_time') or title_time(title))),
                  category=('solo_'+live['host'] if live['type']=='solo' else live['type']),mc_topic=edit.get('mc_topic',mc(desc)) or None,
                  special_topics=edit.get('special_events',topics) or [],notes='',
                  parts=[dict(page=p['page'],part_title=p.get('part') or '',
                              cid=int(p['cid']),duration_sec=p['duration']) for p in view['pages']],
                  participants=people,has_other=h.get('has_other',live.get('has_other')))
        videos.append(validate(item))
    if not videos:
        raise ValueError('没有本地视频源，请先用 S 扫描合集')
    orphan=(selected or set(saved))-{v['bvid'] for v in videos}
    if orphan:
        raise ValueError('以下 H 记录缺少对应原始分 P，请用 S 或 A 补齐后导出 '+' '.join(sorted(orphan)))
    videos.sort(key=lambda v:(v['date'] or '9999',v['start_time'] or '',v['bvid']))
    return dict(schema=VIDEOS,videos=videos)


def export_videos(bvs=()):
    obj=video_list(bvs)
    path=(new_folder() if bvs else a.D/'exchange')/'videos.json'
    a.save(path,obj)
    items=obj['videos']
    parts=[p for v in items for p in v['parts']]
    print('J 2.34',path.resolve(),len(items),'场',len(parts),'P，含有效 duration_sec',
          sum(bool(p.get('duration_sec')) for p in parts),'P，含 cid',sum(bool(p.get('cid')) for p in parts),'P')
    for label,field in [('日期','date'),('参演人员','participants'),('陌生人标记','has_other')]:
        missing=[v['bvid'] for v in items if v[field] is None or v[field]==[]]
        if missing:
            print('待核对',label,len(missing),'场',*missing)
    return path


def issue(code,message,severity='warning',**more):
    return dict(code=code,severity=severity,message=message,**more)


def diagnose(doc):
    out=[]
    staff=doc['metadata']['participants']
    if 'camera' in staff and '摄像头' not in doc['allowed']:
        out.append(issue('camera_unavailable','勾选了摄像头，但本次未启用七人库',member_id='camera'))
    hits=defaultdict(list)
    counts=Counter()
    total=other=0
    for p in doc['parts']:
        page=p['page']
        pcm=p.get('pcm_check') or {}
        if pcm.get('ok'):
            out.append(issue('pcm_recovered',pcm['message'],'info',page=page))
        detail=p.get('asr_detail') or {}
        if detail.get('oom') or detail.get('oom_events'):
            out.append(issue('batch_reduced','显存不足，已降低批量重试','info',page=page))
        retries=[{key:r.get(key) for key in ('start','end','remaining')} for r in detail.get('retries',[]) if r.get('remaining')]
        if retries:
            out.append(issue('asr_filtered','复查后仍有过滤或未解决的音频块，可能含音乐或静音','info',
                             page=page,count=len(retries),windows=retries))
        for r in p['rows']:
            total+=1
            if not r['speaker_ids']:
                other+=1
            counts.update(r['speaker_ids'])
            old=r.get('legacy') or {}
            n=old.get('name')
            if n in admin.IDS and admin.IDS[n] not in staff and (old.get('score') or 0)>=.60:
                hits[(n,page)].append(r)
    for (n,page),rows in hits.items():
        start=0
        best=[]
        for i,r in enumerate(rows):
            while r['start_sec']-rows[start]['start_sec']>90:
                start+=1
            if i-start+1>len(best):
                best=rows[start:i+1]
        if len(best)>=3:
            out.append(issue('possible_missing_participant',f'原判多次识别到名单外的{n}单独发言，请核对名单',
                             page=page,member_id=admin.IDS[n],count=len(rows),window_count=len(best),
                             start_sec=best[0]['start_sec'],end_sec=best[-1]['end_sec']))
    if total>=100:
        for n in doc['allowed']:
            if not counts[admin.IDS[n]]:
                out.append(issue('participant_unheard',n+'在名单中但没有署名台词，可能未发言',member_id=admin.IDS[n]))
        if not doc['metadata']['has_other'] and other/total>=.25:
            out.append(issue('check_other','未勾选陌生人，但未署名台词较多，也可能是环境音',count=other,total=total))
    return out


def algorithm(doc):
    pipeline=doc['pipeline']
    return dict(id='jxmn/'+pipeline['asr']+'/'+pipeline['voice'],version=doc['algorithm'],
                asr='Qwen3-ASR-1.7B',aligner='Qwen3-ForcedAligner-0.6B',
                diarization='Nemotron-3-Diarization',voice_models=['CAM++','WeSpeaker ResNet34'],
                profile=pipeline['asr'],rules=pipeline['voice'],bank_sha256=doc.get('bank'),
                voice_roster=doc.get('voice_roster',6))


def stamp(doc):
    doc.update(set_id=str(uuid.uuid4()),created_at=dt.datetime.now(dt.timezone.utc).isoformat(),
               algorithm_info=algorithm(doc),issues=diagnose(doc))
    return doc


def legacy_id(doc):
    payload=json.dumps(doc,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    return str(uuid.uuid5(uuid.NAMESPACE_URL,'jxmn:lines229:'+hashlib.sha256(payload.encode()).hexdigest()))


# Only the admin upload format changes. Existing local review and E still use
# the old row shape, so re-exporting never invalidates recognition caches.
PARAM_FIELDS = ('score_type','speaker_conf','baseline','legacy','previous','reason','source','term_fix')
ID_NAMES = {i:n for n,i in admin.IDS.items()}


def recognition(row):
    """A front-end scalar and private model-specific details, never a probability."""
    if 'recognition' in row:
        block=row['recognition']
        if not isinstance(block,dict) or 'similarity' not in block or not isinstance(block.get('params',{}),dict):
            raise ValueError('每行 recognition 需要 similarity 和可选的 params 对象')
        value=block['similarity']
        if value is not None and (type(value) not in (float,int) or not 0<=value<=1):
            raise ValueError('similarity 应为 0 到 1 或 null')
        return dict(similarity=value,params=block.get('params',{}))
    params={k:row[k] for k in PARAM_FIELDS if k in row}
    scores=params.get('speaker_conf') or {}
    if params.get('score_type')!='cosine' or not isinstance(scores,dict):
        raise ValueError('其他算法应自行提供 recognition.similarity')
    values=[scores.get(ID_NAMES.get(i)) for i in row['speaker_ids']]
    # Only assigned identities count. Guest tokens have no enrolled voiceprint.
    # If a known identity lacks evidence, do not silently use the other score.
    value=None
    if values and all(type(v) in (float,int) and math.isfinite(v) for v in values):
        value=max(0.,min(1.,min(values)))
    params['aggregation']='min_assigned_cosine'
    return dict(similarity=value,params=params)


def upload_row(src):
    r=normalize(dict(src))
    result={k:r[k] for k in ('start_sec','end_sec','content','raw_content','speaker_name','speaker_ids') if k in r}
    result['public_member_ids']=[i for i in r['speaker_ids'] if i in PUBLIC]
    result['recognition']=recognition(r)
    return result


def package(doc):
    bv=check_bv(doc['bvid'])
    meta=doc['metadata']
    parts=[]
    if not doc['parts']:
        raise ValueError(bv+' 缺少分 P')
    for p in doc['parts']:
        detail=p.get('asr_detail') or {}
        rows=[]
        last=-1.
        for src in p['rows']:
            s,t=src['start_sec'],src['end_sec']
            if not (last<=s<t<=p['duration']+.01 and s>=0 and math.isfinite(t) and src['content'].strip()):
                raise ValueError(bv+' 字幕时间或内容异常')
            last=s
            rows.append(upload_row(src))
        if not rows or any(x['page']==p['page'] for x in parts):
            raise ValueError(bv+' 空分 P 或分 P 重复')
        parts.append(dict(page=p['page'],cid=p['cid'],duration_sec=p['duration'],rows=rows,
                          asr_terms=detail.get('asr_terms','legacy'),timing=p.get('timing'),
                          term_fixes=sum(bool(r['recognition']['params'].get('term_fix')) for r in rows)))
    return dict(set_id=doc.get('set_id') or legacy_id(doc),bvid=bv,created_at=doc.get('created_at'),
                status='complete',algorithm=doc.get('algorithm_info') or algorithm(doc),normalization=TERMS,
                input=dict(participants=meta['participants'],has_other=meta['has_other'],
                           allowed=doc['allowed'],guest_mode=doc['guest']),
                issues=doc['issues'] if 'issues' in doc else diagnose(doc),
                wall_seconds=doc.get('wall_seconds'),parts=parts)


def report(item):
    print(item['bvid'],item['algorithm']['version'],item['status'],len(item['issues']),'条提示')
    for note in item['issues']:
        pos='P'+str(note['page']) if note.get('page') else ''
        if 'start_sec' in note:
            pos+=' '+str(dt.timedelta(seconds=int(note['start_sec'])))
        print(' ',note['severity'],pos,note['message'])


# Keep complete sets together. Multiple files may be selected in one upload dialog.
BUNDLE_LIMIT = 64 * 1024**2


def write_bundle(path,items):
    path.parent.mkdir(parents=True,exist_ok=True)
    seen=set()
    prefix=('{"schema":"'+SUBS+'","visibility":"admin","subtitle_sets":[').encode()
    suffix=b']}\n'
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        files=[]
        out=None
        try:
            for item in items:
                sid=item['set_id']
                if sid in seen:
                    raise ValueError('字幕套次 ID 重复 '+sid)
                buf=json.dumps(item,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
                if out is None or out.tell()+len(buf)+2+len(suffix)>BUNDLE_LIMIT:
                    if out is not None:
                        out.write(suffix)
                        out.close()
                    name=path.name if not files else f'{path.stem}_{len(files)+1:03d}{path.suffix}'
                    files.append(Path(tmp)/name)
                    out=files[-1].open('wb')
                    out.write(prefix)
                else:
                    out.write(b',\n')
                seen.add(sid)
                out.write(buf)
            if not seen:raise ValueError('没有可打包的正式字幕')
            out.write(suffix)
        finally:
            if out is not None:out.close()
        for src in files:src.replace(path.parent/src.name)
    print(path,len(seen),'套，共',len(files),'个文件')
    return path


def new_folder():
    path=a.D/'exchange'/(dt.datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8])
    path.mkdir(parents=True)
    return path


def pack(bvs=(),history=False):
    home=a.D/'lines_229'
    paths=[home/(check_bv(b)+'.json') for b in dict.fromkeys(bvs)] if bvs else sorted(home.glob('BV*.json'))
    saved=a.read(admin.META,{})
    def items():
        for path in paths:
            files=[path]
            if history:
                files+=sorted((a.D/'private'/'previous_229'/path.stem).glob('*.json'))
            for f in files:
                if not f.is_file():
                    raise ValueError('未找到 '+str(f))
                doc=a.read(f)
                if not history:
                    from review234 import stale
                    if stale(doc.get('metadata',{}),saved.get(path.stem,{})):
                        print(path.stem,'H 资料已变，跳过旧字幕，请用 10 → W 重跑。')
                        continue
                item=package(doc)
                if item['bvid']!=path.stem:
                    raise ValueError('文件与 BV 不匹配 '+str(f))
                current=saved.get(path.stem,{})
                if current and any(current.get(k)!=item['input'][k] for k in ('participants','has_other')):
                    print(path.stem,'本套与当前 H 名单或陌生人设置不同，保留识别时的输入。')
                report(item)
                yield item
    return write_bundle(new_folder()/'subtitles.json',items())


def tasks(data):
    if isinstance(data,dict):
        if data.get('schema',VIDEOS)!=VIDEOS:
            raise ValueError('需要视频资料 JSON，格式为 '+VIDEOS)
        data=data.get('videos',[data])
    if not isinstance(data,list) or not data:
        raise ValueError('站点任务为空')
    seen=set()
    for v in data:
        if not isinstance(v,dict):
            raise ValueError('视频资料格式错误')
        validate(v,True)
        if v['bvid'] in seen:
            raise ValueError('同批包含重复 BV '+v['bvid'])
        seen.add(v['bvid'])
    return data


def recognize(v,refresh=False):
    import pipeline229 as prod
    from full_scene import metadata,parts
    bv=v['bvid']
    started=time.perf_counter()
    meta,allowed,guest=metadata(bv,formal=True,provided=dict(date=v.get('date'),title=v.get('title') or '',
                    participants=v['participants'],has_other=v['has_other'],reviewed=True))
    model=prod.bank_for(allowed)
    if not model.is_file():
        raise FileNotFoundError('请先用 8 建库')
    bank=prod.digest(model)
    view,source=parts(bv)
    lookup={p['page']:p for p in source}
    chosen=[]
    for part in sorted(v['parts'],key=lambda x:x['page']):
        p=lookup.get(part['page'])
        # Use the original identity even when the site edits the display label.
        if not p:
            raise ValueError('找不到分 P')
        if part.get('cid') is not None:
            if str(p['cid'])!=str(part['cid']):
                raise ValueError('分 P 的 CID 不符，请先核对换源情况')
        elif p['part_title'] not in (part['part_title'],part.get('source_part_title')):
            raise ValueError('分 P 序号或原始标题与本地/B站不一致，请核对视频资料')
        chosen.append(dict(p,part_title=part['part_title']))
    if len(chosen)!=len(source):
        raise ValueError('分 P 不完整，请下载整场视频资料')
    kind=v['category']
    host=None
    if kind in ('solo_qianqian','solo_moli','solo_ahua','solo_dengdeng'):
        host=kind[5:]
        kind='solo'
    event=dict(bvid=bv,bilibili=dict(title=view['title']),parts=chosen,
               live=dict(type=kind,host=host,special_events=v.get('special_topics',[])))
    results=[]
    for p in chosen:
        try:
            results.append(prod.process(event,p,meta,allowed,guest,bank,refresh,
                           cache_home=a.D/'private'/'exchange231'))
        except Exception as exc:
            exc.jxmn_page=p['page']
            raise
    if prod.digest(model)!=bank:
        raise ValueError('声纹库已变化')
    return package(prod.compose(event,results,meta,allowed,guest,bank,started))


def failure(v,exc):
    import pipeline229 as prod
    msg=str(exc)
    code,desc='processing_failed','识别失败，详见本机日志'
    for script,stage in [('speed225.py','字幕转写或时间对齐'),('multi_model_worker.py','说话人分离'),('k219.py','声纹提取')]:
        if script in msg:
            code,desc='worker_failed',stage+'失败，详见本机日志'
            break
    for marker,key,reason in [('Windows 1455','windows_commit','Windows 1455 系统提交内存不足'),('HTTP 412','bilibili_blocked','B站暂时拒绝下载'),
            ('分 P','parts_mismatch','分 P 资料不一致或缺失'),('建库','bank_missing','未找到声纹库'),
            ('声纹库','bank_changed','声纹库发生变化'),('PCM','pcm_failed','音轨时间轴检查未通过'),
            ('out of memory','oom','显存不足'),('音轨','audio_failed','未能取得有效音轨')]:
        if marker in msg:
            code,desc=key,reason
            break
    return dict(set_id=str(uuid.uuid4()),bvid=v['bvid'],status='failed',
                created_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                algorithm=algorithm(dict(pipeline=prod.STAMP,algorithm=prod.VERSION,voice_roster=None)),
                input=dict(participants=v['participants'],has_other=v['has_other']),
                issues=[issue(code,desc,'error',page=getattr(exc,'jxmn_page',None),error_type=type(exc).__name__)],
                parts=[])


def run_jobs(path,refresh=False,selection=None):
    from unattended import awake
    todo=tasks(a.read(path) if selection is None else selection)
    folder=new_folder()
    outcomes=[]
    print('任务目录',folder,flush=True)
    with awake():
        for i,v in enumerate(todo,1):
            bv=v['bvid']
            print(i,'/',len(todo),bv,flush=True)
            try:
                item=recognize(v,refresh)
            except Exception as exc:
                print(bv,'失败',exc,flush=True)
                item=failure(v,exc)
            report(item)
            record=folder/'records'/(bv+'.json')
            a.save(record,item)
            outcomes.append(record)
            if any(x['code'] in ('windows_commit','bilibili_blocked') for x in item['issues']):
                print('已停止。重试清单含本场，共',len(todo)-i+1,'场')
                a.save(folder/'pending.json',dict(schema=VIDEOS,videos=todo[i-1:]))
                break
    return write_bundle(folder/'subtitles.json',(a.read(f) for f in outcomes))


def upgrade(path):
    """Convert a previous admin upload without modifying files or generating a new take."""
    obj=a.read(path)
    if not isinstance(obj,dict) or obj.get('schema')!='jxmn.subtitles.v1' or obj.get('visibility')!='admin':
        raise ValueError('请选择 2.31 生成的 jxmn.subtitles.v1 管理端字幕包')
    for item in obj['subtitle_sets']:
        for part in item['parts']:
            part['rows']=[upload_row(row) for row in part['rows']]
    return write_bundle(new_folder()/'subtitles.json',obj['subtitle_sets'])


def main(args):
    if args and args[0]=='upgrade' and len(args)==2:
        return upgrade(Path(args[1]))
    if not args or args[0]=='j':
        return export_videos()
    if args[0]=='u':
        if len(args)>1:
            return pack([b for b in args[1:] if b!='--history'],'--history' in args)
        bvs=input('BV 号，多个用空格分隔，回车打包全部，拖入旧字幕 JSON 升级，Q 返回 > ').strip()
        if bvs.strip('"').lower().endswith('.json'):
            return upgrade(Path(bvs.strip('"')))
        if bvs.lower()!='q':
            return pack(bvs.split(),input('包含旧版归档？Y 包含，回车仅当前 > ').lower()=='y')
    elif args[0]=='r':
        path=args[1] if len(args)>1 else input('拖入站点视频 JSON，回车取消 > ').strip().strip('"')
        if path:
            return run_jobs(Path(path),'--refresh' in args)
    else:
        raise ValueError('可选 J / U / R，请使用小写命令')


if __name__=='__main__':
    try:
        main(sys.argv[1:])
    except (KeyError,TypeError,ValueError,OSError,RuntimeError) as ex:
        print('未完成',ex)
        sys.exit(1)
