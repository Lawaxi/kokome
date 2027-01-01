"""Full recording benchmark; independent of the experimental review database."""
import json, time, sys, subprocess, os, re, webbrowser, shutil
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit
import archive as a
import bank230
import pcm230
import k221 as k
import speed225 as speed
from video_admin import META, IDS
from setup_dual import digest

BVS=('BV1GPep6BEwd','BV1L6t66jEtd','BV16G8H6zETA','BV16e836CEGH','BV1MXb26sEjs')
HOME=a.D/'tests'/'full_scene_223'
ROOT=a.ROOT
FAST=a.D/'tests'/'full_scene_227'
EXPERIMENT=a.D/'tests'/'full_scene_225'

def metadata(bv,formal=False,provided=None):
    m=a.read(META,{}).get(bv) if provided is None else provided
    if not m or not m.get('reviewed') or type(m.get('has_other')) is not bool or not m.get('participants'):
        raise ValueError(f'{bv} 缺少已审核的出席名单或陌生人设置，请使用 H')
    names={v:n for n,v in IDS.items()}
    has_camera='camera' in m['participants']
    use_camera=formal and has_camera and bank230.seven().is_file()
    if formal and has_camera and not use_camera:
        print(bv,'摄像头七人库尚未建立，暂按其他处理。用 8 建库后重跑此场。')
    allowed=[names[x] for x in m['participants'] if names[x] in k.LABELS or (use_camera and x=='camera')]
    if not allowed: raise ValueError('没有当前声纹库支持的成员')
    return m,allowed, bool(m['has_other'] or (has_camera and not use_camera))

def parts(bv):
    raw=a.read(a.D/'source'/f'{bv}.json')
    view=raw['view'] if raw else a.get('web-interface/view',bvid=bv)
    if view['bvid']!=bv: raise ValueError('BV 不符')
    return view,[dict(page=p['page'],cid=p['cid'],duration_sec=p['duration'],part_title=p['part'],url=f'https://www.bilibili.com/video/{bv}?p={p["page"]}') for p in view['pages']]

def media(bv,p,root=None):
    folder=(root or HOME)/bv; folder.mkdir(parents=True,exist_ok=True)
    path=folder/f'P{p["page"]}_{p["cid"]}.m4a'
    key=a.key(dict(bvid=bv),p)
    candidates=list((a.D/'audio').rglob(key+'.m4a'))
    candidates += [x for x in (a.D/'tests').rglob(key+'.m4a') if x.is_file()]
    candidates.append(path)
    for candidate in dict.fromkeys(candidates):
        if not candidate.is_file():continue
        try:
            a.validate_audio(candidate,p)
        except (ValueError,subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            print('跳过无效音轨:',candidate,exc,flush=True)
            continue
        print('复用本地音轨:',candidate,flush=True)
        return candidate
    print('未找到完整本地音轨，尝试原项目下载器:',key,flush=True)
    try:
        a.download(dict(bvid=bv),p,destination=path)
    except Exception as exc:
        if '412' in str(exc):
            raise RuntimeError('B站 HTTP 412：请检查项目 cookies.txt 登录态，或使用原菜单 4 下载此分P音轨后重试。已停止本次下载。') from exc
        raise
    return path

def run_part(bv,view,p,allowed,guest,bank,trial=None,*,fast=False,release_dir=None,release_event=None,release_audio=None):
    import migration as m
    from zj.terms28 import context
    from multi_lab import environment
    t=time.perf_counter(); audio=release_audio or (media(bv,p,FAST) if fast else media(bv,p)); download=time.perf_counter()-t
    folder=release_dir or speed.folder_for(FAST if fast else EXPERIMENT if trial else HOME,bv,p); folder.mkdir(parents=True,exist_ok=True)
    t=time.perf_counter(); wav=folder/'source.wav'
    # Extract the independent Bilibili audio track.
    dur,pcm,pcm_check=pcm230.decode(audio,wav,p,bv,m.convert,k.wav_info)
    prepare=time.perf_counter()-t
    ref=dict(key=a.key({'bvid':bv},p),start=0,end=dur,pcm_hash=pcm)
    event=release_event or dict(bvid=bv,bilibili=dict(title=view['title']))
    job=folder/'asr.json'
    official_sec=0.
    payload=dict(wav=str(wav),ref=ref,event=event)
    cmd=[sys.executable,str(ROOT/'k221.py'),'asr',str(job)]
    if fast:
        payload.update(batch=4,profile='fast227',official_requested=False,official=[])
        cmd=[sys.executable,str(ROOT/'speed225.py'),str(job)]
    elif trial:
        meta=trial['meta']
        raw=a.read(a.D/'source'/(bv+'.json'),{})
        cs=raw.get('collections') or []
        _,typ,host=a.C.get(str(cs[0]),(None,None,None)) if cs else (None,None,None)
        event['live']=dict(date=meta.get('date'),title=meta.get('title'),type=typ,host=host)
        t=time.perf_counter()
        off=m.official(event,p) if trial['official'] else []
        official_sec=time.perf_counter()-t
        payload.update(batch=trial['batch'],official_requested=trial['official'],official=off)
        cmd=[sys.executable,str(ROOT/'speed225.py'),str(job)]
    payload['prompt']=context(event,p,m.CONTEXT)
    if release_dir is not None:
        from exchange231 import prompt, TERMS
        payload['prompt']=prompt(payload['prompt'])
        cfg_file=ROOT/'config'/'hotwords.json'
        print('Qwen 热词文件',cfg_file if cfg_file.is_file() else '缺失，使用内置提示词',flush=True)
        print('本 P 转写热词',payload['prompt'],flush=True)
    k.save(job,payload)
    if not trial and not fast and (folder/'chunks').exists():shutil.rmtree(folder/'chunks')
    t=time.perf_counter()
    if cmd[1].endswith('speed225.py'):
        from qwen_memory import execute
        execute(cmd)
    else:
        subprocess.run(cmd,check=True)
    asr=time.perf_counter()-t
    asr_out=a.read(job.with_suffix('.out'))
    ref['rows']=asr_out['rows']
    t=time.perf_counter(); raw=folder/'nem.json'
    subprocess.run(environment('nemotron')+[str(ROOT/'multi_model_worker.py'),'nemotron',str(wav),str(raw)],check=True)
    nem=time.perf_counter()-t
    task=folder/'voice.json'; k.save(task,[dict(wav=str(wav),ref=ref,raw=a.read(raw),full_only=True)])
    use_camera=release_dir is not None and '摄像头' in allowed
    bank_path=bank230.seven() if use_camera else k.BANK
    labels=k.LABELS+(['摄像头'] if use_camera else [])
    t=time.perf_counter(); subprocess.run([sys.executable,str(ROOT/'k219.py'),'worker',str(task)],check=True,env=dict(os.environ,JXMN_CAMERA_WORKER='1' if use_camera else '0',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1'))
    data=a.read(task.with_suffix('.out')); voice=time.perf_counter()-t
    if data['bank']!=bank or digest(bank_path)!=bank or data['labels']!=labels:raise ValueError('声纹库发生变化')
    lane=data['sources'][0]['lanes']['full']; t=time.perf_counter()
    if release_dir is not None:
        if data['sources'][0]['key']!=ref['key']:
            raise ValueError('分 P 声纹结果与输入不符')
        return dict(duration=dur,pcm_hash=pcm,pcm_check=pcm_check,lane=lane,asr_rows=asr_out['rows'],
                    asr_detail=dict(asr_out.get('detail') or {},asr_terms=TERMS),timing=dict(download=download,
                    prepare=prepare,asr=asr,nemotron=nem,voice=voice))
    decisions=speed.predict(lane,allowed); mode='On' if guest else 'Off'; rows=[]
    for r,d in zip(lane['rows'],decisions,strict=True):
        label=d[mode]; scores=dict(zip(k.LABELS,r['cos'])); rows.append(dict(start_sec=r['start'],end_sec=r['end'],content=r['text'],speaker_name=label,speaker_conf={n:scores.get(n) for n in label.split('+')},score_type='cosine',reason=d[mode+'_reason'],auto=d['Auto'],guard=d['Guard'],legacy=r.get('legacy')))
    rules=time.perf_counter()-t
    timing=dict(download=download,prepare=prepare,asr=asr,nemotron=nem,voice=voice,rules=rules,recognition=nem+voice+rules,total=prepare+asr+nem+voice+rules)
    print('每小时录播折算', '  '.join(f'{title} {timing[n]*60/dur:.2f} 分' for title,n in zip(speed.TITLES,speed.STAGES)))
    return dict(**p,duration=dur,rows=rows,timing=timing,official_fetch_sec=official_sec,
                asr_detail=asr_out.get('detail'),bands=speed.scores(rows))

def run():
    HOME.mkdir(parents=True,exist_ok=True); bank=digest(k.BANK)
    # Validate all five metadata entries before downloading anything.
    meta={bv:metadata(bv) for bv in BVS}
    for bv in BVS:
        try:
            m,allowed,guest=meta[bv]; view,ps=parts(bv); started=time.perf_counter(); result=[]
            for p in ps:
                print(bv,'P',p['page'],allowed,'On' if guest else 'Off',flush=True)
                result.append(run_part(bv,view,p,allowed,guest,bank))
            timing={key:sum(p['timing'][key] for p in result) for key in result[0]['timing']}
            doc=dict(bvid=bv,title=view['title'],metadata=m,allowed=allowed,mode='On' if guest else 'Off',algorithm='2.23',bank=bank,parts=result,duration=sum(p['duration'] for p in result),timing=timing,wall_seconds=time.perf_counter()-started)
            k.save(HOME/f'{bv}.json',doc); print(bv,'处理秒数',round(timing['total'],2),flush=True)
        except Exception as e:
            print(bv,'失败:',e,flush=True)
            if 'HTTP 412' in str(e):
                print('停止后续请求，避免连续触发风控。',flush=True)
                break
    print(json.dumps(summary(),ensure_ascii=False,indent=2)); serve()

def trial():
    global HOME
    original=HOME
    print('单个分 P 重新转写和声纹测试，写入独立目录，原整场结果保留。')
    doc,part,_=speed.pick(list(speed.available(original,BVS)))
    bv=doc['bvid']
    opt=input('Qwen 批量 1 / 2 [1] > ').strip() or '1'
    if opt not in ('1','2'):return
    use=input('尝试融合 B 站字幕？需要已有缓存或 cookies.txt，y 开启 [n] > ').strip().lower()=='y'
    meta,allowed,guest=metadata(bv)
    view,ps=parts(bv)
    p=next(x for x in ps if x['cid']==part['cid'] and x['page']==part['page'])
    stamp=digest(k.BANK)
    started=time.perf_counter()
    result=run_part(bv,view,p,allowed,guest,stamp,dict(batch=int(opt),official=use,meta=meta))
    trial_doc=dict(bvid=bv,title=view['title'],metadata=meta,allowed=allowed,mode='On' if guest else 'Off',
                   algorithm='2.25',bank=stamp,parts=[result],duration=result['duration'],timing=result['timing'],
                   wall_seconds=time.perf_counter()-started)
    k.save(EXPERIMENT/f'{bv}.json',trial_doc)
    speed.diagnose(original,BVS,enhanced=dict(bvid=bv,page=p['page'],timing=result['timing'],
        asr=result['asr_detail'],official_fetch_sec=result['official_fetch_sec'],bands=result['bands'],
        duration=result['duration'],lines=len(result['rows']),same_bank=stamp==doc['bank']))
    HOME=EXPERIMENT
    serve()



def fast_scene(bv):
    """Process all pages of one reviewed BV. F1 and N outputs remain read-only."""
    import fast227
    meta,allowed,guest=metadata(bv)
    view,ps=parts(bv)
    if not ps:raise ValueError('找不到分 P')
    bank=digest(k.BANK)
    old_doc=a.read(HOME/f'{bv}.json') or {}
    results=[]
    reports=[]
    started=time.perf_counter()
    for p in ps:
        print(bv,'P',p['page'],'四块优先',allowed,'On' if guest else 'Off',flush=True)
        item=run_part(bv,view,p,allowed,guest,bank,fast=True)
        results.append(item)
        folder=speed.folder_for(FAST,bv,p)
        old=speed.folder_for(HOME,bv,p)
        original=next((v for v in old_doc.get('parts',[]) if v['page']==p['page'] and v['cid']==p['cid']),None)
        metrics,clips=dict(status='no_baseline'),[]
        if original:
            try:metrics,clips=fast227.review(old,folder)
            except (ValueError,KeyError,TypeError,OSError,IndexError) as ex:
                print('旧缓存无法对照，保留新结果',ex)
                metrics=dict(status='invalid_cache')
        item['comparison_status']=metrics['status']
        item['review_clips']=clips
        row=dict(page=p['page'],cid=p['cid'],duration=item['duration'],timing=item['timing'],
                 lines=len(item['rows']),asr=item['asr_detail'],comparison=metrics)
        if metrics['status']=='matched':
            row.update(original_timing=original['timing'],original_lines=len(original['rows']),
                       same_bank=bank==old_doc['bank'],same_roster=allowed==old_doc['allowed']
                       and old_doc['mode']==('On' if guest else 'Off'))
            print('单块对照，正文相同 %d/%d 块，编辑距离合计 %d，原单块正文 %d 字'%
                  (metrics['normalized_equal'],metrics['chunks'],metrics['edits'],metrics['baseline_chars']))
        else:print('本 P 没有可比的单块缓存',metrics['status'])
        reports.append(row)
    timing={key:sum(p['timing'][key] for p in results) for key in results[0]['timing']}
    doc=dict(bvid=bv,title=view['title'],metadata=meta,allowed=allowed,mode='On' if guest else 'Off',
             algorithm='2.27',bank=bank,parts=results,duration=sum(p['duration'] for p in results),
             timing=timing,wall_seconds=time.perf_counter()-started)
    report=dict(version='2.27',bvid=bv,parts=reports,**speed.timing_summary([doc]))
    if all('original_timing' in r for r in reports):
        report['total_speedup']=sum(r['original_timing']['total'] for r in reports)/timing['total']
        report['asr_speedup']=sum(r['original_timing']['asr'] for r in reports)/timing['asr']
        print('历史单块 / 本次快速版  转写 %.2f 倍  全流程 %.2f 倍'%(report['asr_speedup'],report['total_speedup']))
    k.save(FAST/f'{bv}.json',doc)
    k.save(FAST/bv/'summary.json',report)
    print('每小时录播 %.2f 分钟，不含下载'%report['minutes_per_hour'])
    return report


def browse_fast(first=None):
    global HOME,BVS
    bvs=sorted(p.stem for p in FAST.glob('BV*.json') if re.fullmatch(a.BV,p.stem))
    if not bvs:
        print('请先运行 F → 8')
        return
    if first in bvs:bvs.insert(0,bvs.pop(bvs.index(first)))
    HOME=FAST
    BVS=tuple(bvs)
    serve()


def fast_menu():
    # Prefer the two previously sampled recordings for a direct comparison.
    docs=speed.load_docs(HOME,BVS)
    pair=('BV16e836CEGH','BV16G8H6zETA')
    ids=[d['bvid'] for d in docs]
    for i,d in enumerate(docs,1):
        print(i,d['bvid'],len(d['parts']),'P',d['title'])
    print('可输入一个已在 H 审核的 BV 号，或上面的序号。一次跑完整场所有分 P。')
    default=all(b in ids for b in pair)
    choice=input(('直接回车跑上次测速的两场，' if default else '')+'Q 返回 > ').strip()
    if choice.lower()=='q':return
    if not choice and default:todo=list(pair)
    elif choice.isdecimal() and 1<=int(choice)<=len(ids):todo=[ids[int(choice)-1]]
    elif re.fullmatch(a.BV,choice):todo=[choice]
    else:
        print('没有选择可用视频')
        return
    out=dict(version='2.27',requested=todo,items=[],failed=[])
    path=a.D/'tests'/'jxmn227_result.json'
    for bv in todo:
        try:out['items'].append(fast_scene(bv))
        except Exception as ex:
            import traceback
            traceback.print_exc()
            out['failed'].append(dict(bvid=bv,error=type(ex).__name__))
            print('本次失败，未完成的场次不替换上次结果',bv)
            if 'HTTP 412' in str(ex):
                k.save(path,out)
                break
        k.save(path,out)
    if out['items']:
        print('本次完成',len(out['items']),'场，按时长折算 %.2f 分钟/小时'%
              (60*sum(r['processing_sec'] for r in out['items'])/sum(r['duration_sec'] for r in out['items'])))
        print('回传文件',path)
        browse_fast(out['items'][0]['bvid'])
    else:print('本次没有完成的录播。请检查上方报错。')


def summary():
    items=[]
    for bv in BVS:
        path=HOME/f'{bv}.json'
        if HOME==a.D/'lines_229':
            idx=HOME/'index'/path.name
            info=a.read(idx,{})
            if path.is_file() and info.get('mtime')==path.stat().st_mtime_ns:
                items.append(info['summary'])
                continue
        doc=a.read(path)
        if doc:
            items.append({key:doc[key] for key in ('bvid','title','duration','timing','wall_seconds','mode','bank')})
    n=len(items); total=sum(d['timing']['total'] for d in items); dur=sum(d['duration'] for d in items)
    return dict(items=items,completed=n,expected=n if HOME in (EXPERIMENT,FAST,a.D/'lines_229') else 5,average_seconds=total/n if n else None,minutes_per_hour=total/dur*60 if dur else None,average_timing={key:sum(d['timing'][key] for d in items)/n for key in items[0]['timing']} if n else {})

class Handler(BaseHTTPRequestHandler):
    def send(self,data,typ='application/json; charset=utf-8'):
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        path=urlsplit(self.path).path
        try:
            if path=='/':return self.send((ROOT/'full_scene.html').read_bytes(),'text/html; charset=utf-8')
            if path=='/favicon.ico':
                self.send_response(204);self.end_headers();return
            if path=='/summary':return self.send(summary())
            match=re.fullmatch(r'/result/(BV\w+)',path)
            if match and match[1] in BVS:return self.send((HOME/f'{match[1]}.json').read_bytes())
            return self.send_error(404)
        except (BrokenPipeError,ConnectionResetError):pass
        except FileNotFoundError:self.send_error(404)

def serve():
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        url=f'http://127.0.0.1:{server.server_port}/';print(url,'Ctrl+C 关闭');webbrowser.open(url)
        try:server.serve_forever()
        except KeyboardInterrupt:pass

if __name__=='__main__':
    print('1 原版五场重新计时    2 浏览原结果    3 已有整场耗时诊断（免推理）')
    print('4 Qwen 单块 / 双块测速    5 独立单 P 增强测试    6 浏览增强结果')
    print('7 密集对白测速（单块 / 双块 / 四块）')
    print('8 正式整场 2.31（与 10 共用）    9 浏览正式结果')
    print('B 旧 2.27 快速测速    D 浏览旧版差异    Q 返回')
    choice=input('选择 > ').strip().lower()
    if choice=='1':run()
    elif choice=='2':serve()
    elif choice=='3':speed.diagnose(HOME,BVS)
    elif choice=='4':speed.micro(HOME,BVS)
    elif choice=='5':trial()
    elif choice=='7':
        import speed226
        speed226.run(HOME,BVS)
    elif choice in ('8','9'):
        import pipeline229
        pipeline229.preview(sys.modules[__name__],choice=='8')
    elif choice=='b':fast_menu()
    elif choice=='d':browse_fast()
    elif choice=='6':
        HOME=EXPERIMENT
        serve()
