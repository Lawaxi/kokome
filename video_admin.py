import datetime as dt, json, re, subprocess, threading, webbrowser, math, wave, hashlib
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs
import archive as a
import review234 as review
import sys
HOME=a.D/'video_admin'; META=HOME/'metadata.json'; CAM=HOME/'camera'; STATE=CAM/'annotations.json'
NAMES=['千千','茉莉','阿花','等等','血姬','臣在','摄像头']; IDS=dict(zip(NAMES,['qianqian','moli','ahua','dengdeng','xueji','chenzai','camera']))
CAMERA=[dict(bvid='BV1eHVz6BErV',page=1,start=2240,end=2610),dict(bvid='BV1e7RdBDEic',page=1,start=1330,end=1801)]
TESTS=[dict(bvid='BV1f2N76aE6r',page=1,start=1866,end=2773,participants=['ahua'],has_other=True),dict(bvid='BV1eHVz6BErV',page=1,start=2240,end=2610,participants=['moli'],has_other=True),dict(bvid='BV1cd826jEfL',page=1,start=0,end=821,participants=['qianqian','moli','ahua','dengdeng','xueji'],has_other=True)]
LOCK=threading.RLock(); STATUS={}
def catalog():
    from exchange231 import title_time, clock
    result=[]; saved=a.read(META,{})
    for e in a.catalog():
        live=e['live']; title=e['bilibili']['title']; m=re.search(r'《([^》]+)》',title)
        default=dict(date=live.get('date') or '',participants=[k for k in (live.get('participants') or []) if k in IDS.values()],title=m.group(1) if m else '',has_other=None,reviewed=False)
        info=dict(default,**saved.get(e['bvid'],{}))
        info.setdefault('start_time',clock(live.get('start_time') or title_time(title)))
        result.append(dict(bvid=e['bvid'],original_title=title,parts=e['parts'],type=live.get('type'),collections=e['collections'],**info))
    return result

def review_catalog():
    with LOCK:
        rows=catalog()
        saved=a.read(META,{})
        audit=review.Review()
        for row in rows:
            bv=row['bvid']
            row['audit']=audit.inspect(bv,saved.get(bv,{}))
        return rows


def update(bv,d,details=False):
    if not re.fullmatch(a.BV,bv) or not (a.D/'source'/f'{bv}.json').exists():raise ValueError('未知视频')
    date=dt.date.fromisoformat(d['date']).isoformat(); participants=d['participants']; other=d['has_other']
    if not isinstance(participants,list) or any(k not in IDS.values() for k in participants) or type(other) is not bool:raise ValueError('请核对成员和其他人设置')
    title=d['title'];
    if not isinstance(title,str):raise ValueError('标题无效')
    with LOCK:
        from exchange231 import clock
        rows=a.read(META,{})
        before=rows.get(bv,{})
        row=rows[bv]=dict(before)
        if 'start_time' in d:
            row['start_time']=clock(d['start_time'])
        row.update(date=date,participants=list(dict.fromkeys(participants)),title=title.strip(),has_other=other,reviewed=True)
        if set(row['participants'])==set(before.get('participants') or []) and 'participants' in before:
            row['participants']=before['participants']
        backup=review.protect(bv,before,row,d.get('token'))
        a.save(META,rows)
        if details:
            return dict(row,backup=backup,audit=review.Review(bv).inspect(bv,row))
    return rows[bv]

def prepare(i):
    try:
        s=CAMERA[i]; bv=s['bvid']; raw=a.read(a.D/'source'/f'{bv}.json'); x=raw['view'] if raw else a.get('web-interface/view',bvid=bv)
        p=next(p for p in x['pages'] if p['page']==s['page']); end=min(s['end'],p['duration']); start=s['start']
        if end<=start or (i==0 and end<s['end']-1):raise ValueError('P1 时长不足，请核对分P')
        part=dict(page=p['page'],cid=p['cid'],duration_sec=p['duration'],url=f'https://www.bilibili.com/video/{bv}?p={p["page"]}')
        folder=CAM/bv;folder.mkdir(parents=True,exist_ok=True); wav=folder/'source.wav'; f=folder/'full.m4a'
        if not wav.exists():
            if raw:
                e=a.event(raw); existing=a.audio(e,part)
                if existing.exists():a.validate_audio(existing,part);f=existing
            if not f.exists():a.download(None,part,destination=f)
            tmp=folder/'source.tmp.wav';subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-ss',str(start),'-i',str(f),'-t',str(end-start),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(tmp)],check=True);tmp.replace(wav)
        with wave.open(str(wav),'rb') as w: duration=w.getnframes()/w.getframerate()
        STATUS[i]=dict(state='ready',duration=duration)
    except Exception as e:STATUS[i]=dict(state='error',message=str(e))

def camera_save(i,segments):
    if STATUS.get(i,{}).get('state')!='ready':raise ValueError('请先准备音频')
    s=CAMERA[i]; folder=CAM/s['bvid']; duration=STATUS[i]['duration']; clean=[]
    for pair in segments:
        l,r=map(float,pair)
        if not math.isfinite(l+r) or not 0<=l<r<=duration or r-l<0.5:raise ValueError('片段无效（至少0.5秒）')
        clean.append([l,r])
    clean.sort()
    if any(x[1]>y[0] for x,y in zip(clean,clean[1:])):raise ValueError('选取片段不能重叠')
    with LOCK:
        clips=folder/'clips';clips.mkdir(exist_ok=True); manifest=[]
        with wave.open(str(folder/'source.wav'),'rb') as src:
            for l,r in clean:
                start,end=round(l*16000),round(r*16000);name=f'{start}_{end}.wav';src.setpos(start);pcm=src.readframes(end-start)
                with wave.open(str(clips/name),'wb') as dst:dst.setparams(src.getparams());dst.writeframes(pcm)
                manifest.append(dict(file=str((clips/name).relative_to(CAM)),bvid=s['bvid'],page=s['page'],start=s['start']+l,end=s['start']+r,speaker='camera',sha256=hashlib.sha256(pcm).hexdigest(),excluded_from_current_bank=True))
        state=a.read(STATE,{}) ;state[s['bvid']]=dict(segments=clean,clips=manifest);a.save(STATE,state)
        for p in clips.glob('*.wav'):
            if not any(Path(m['file']).name==p.name for m in manifest):p.unlink()
    return manifest

class Handler(BaseHTTPRequestHandler):
    def send(self,obj,typ='application/json; charset=utf-8',code=200):
        data=obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
    def do_GET(self):
        path=urlsplit(self.path).path
        try:
            if path=='/':return self.send(Path(__file__).with_name('video_admin.html').read_bytes(),'text/html; charset=utf-8')
            if path=='/videos.json':
                from exchange231 import video_list
                data=json.dumps(video_list(),ensure_ascii=False,indent=2).encode()
                self.send_response(200)
                self.send_header('Content-Type','application/json; charset=utf-8')
                self.send_header('Content-Disposition','attachment; filename="videos.json"')
                self.send_header('Content-Length',str(len(data)))
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                return self.wfile.write(data)
            if path=='/review/history':
                with LOCK:
                    bv=parse_qs(urlsplit(self.path).query)['bvid'][0]
                    return self.send(review.history(bv))
            if path=='/review':return self.send(dict(rows=review_catalog(),names=IDS))
            if path=='/catalog':return self.send(dict(rows=catalog(),names=IDS))
            if path=='/camera':return self.send(dict(items=CAMERA,status=STATUS,saved=a.read(STATE,{})))
            if path=='/export':return self.send(dict(schema_version=1,videos=[r for r in catalog() if r['reviewed']]))
            if path.startswith('/audio/'):
                i=int(path.split('/')[-1]);f=CAM/CAMERA[i]['bvid']/'source.wav';size=f.stat().st_size;lo,hi=0,size-1;header=self.headers.get('Range');m=re.fullmatch(r'bytes=(\d+)-(\d*)',header or '')
                if header:
                    if not m: return self.send_error(416)
                    lo=int(m[1]);hi=min(hi,int(m[2])) if m[2] else hi
                    if lo>hi:return self.send_error(416)
                self.send_response(206 if header else 200);self.send_header('Content-Type','audio/wav');self.send_header('Accept-Ranges','bytes');self.send_header('Content-Length',str(hi-lo+1))
                if header:self.send_header('Content-Range',f'bytes {lo}-{hi}/{size}')
                self.end_headers()
                with f.open('rb') as stream:
                    stream.seek(lo);left=hi-lo+1
                    while left:
                        b=stream.read(min(left,65536));self.wfile.write(b);left-=len(b)
                return
            self.send_error(404)
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:self.send(dict(error=str(e)),code=400)
    def do_POST(self):
        try:
            d=json.loads(self.rfile.read(int(self.headers['Content-Length'])));path=urlsplit(self.path).path
            if path in ('/save','/review/save'):
                return self.send(update(d['bvid'],d,details=path=='/review/save'))
            if path=='/confirm':
                with LOCK:
                    bv=review.checked(d['bvid'])
                    return self.send(review.confirm(bv,a.read(META,{}).get(bv,{}),d['token']))
            i=int(d['index']);assert 0<=i<len(CAMERA)
            if path=='/prepare':
                with LOCK:
                    if STATUS.get(i,{}).get('state') not in ('ready','running'):
                        STATUS[i]=dict(state='running');threading.Thread(target=prepare,args=(i,),daemon=True).start()
                return self.send(STATUS[i])
            if path=='/camera/save':return self.send(camera_save(i,d['segments']))
            self.send_error(404)
        except Exception as e:self.send(dict(error=str(e)),code=400)

def main():
    a.save(a.D/'tests'/'open_set_cases.json',dict(cases=TESTS,default_has_other=False,attendance_filter=False,excluded_labels=['camera'],note='仅测试计划；算法接入留待后续。'))
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);url=f'http://127.0.0.1:{server.server_port}/'
    if '--issues' in sys.argv:url+='?review=1'
    print(url,'关闭请按 Ctrl+C');webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
