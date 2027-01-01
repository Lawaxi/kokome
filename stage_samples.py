"""Continuous human speaker annotation for the four stage-summary recordings."""
import hashlib, json, subprocess, webbrowser, wave, math, re
from http.server import ThreadingHTTPServer
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
import archive as a
import enrollment as en
from local_samples import BASE

FOLDER = BASE / '舞台总结'
KEYS = ('ahua','dengdeng','moli','qianqian','xueji','chenzai')
CACHE = a.D / 'tmp' / 'stage_samples'
STATE = en.HOME / 'stage_annotations.json'

def sources():
    CACHE.mkdir(parents=True, exist_ok=True)
    result=[]
    for p in sorted(FOLDER.glob('*'),key=lambda p:p.name.casefold()):
        if not p.is_file() or p.suffix.lower()!='.mp4': continue
        key='local_'+hashlib.sha256(str(p.resolve()).casefold().encode()).hexdigest()[:20]
        st=p.stat(); stamp=f'{st.st_size}_{st.st_mtime_ns}'
        f=CACHE/f'{key}_{stamp}.wav'
        if not f.exists():
            tmp=f.with_suffix('.partial.wav')
            try:
                subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(p),'-map','0:a:0','-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',str(tmp)],check=True)
                tmp.replace(f)
            finally: tmp.unlink(missing_ok=True)
        with wave.open(str(f),'rb') as w: duration=w.getnframes()/16000
        result.append(dict(key=key,stamp=stamp,name=p.name,duration=duration,file=f))
    if not result: raise ValueError(f'没有找到 MP4：{FOLDER}')
    print('舞台总结：',len(result),'个视频')
    return result

def intervals(marks,duration):
    clean=[]
    for t,k in marks:
        t=float(t)
        if not math.isfinite(t) or not 0<=t<=duration or k not in (*KEYS,'skip'): raise ValueError('无效标注')
        clean.append((t,k))
    clean.sort(key=lambda x:x[0]); merged=[]
    for t,k in clean:
        if merged and merged[-1][0]==t: merged.pop()
        if not merged or merged[-1][1]!=k: merged.append((t,k))
    for i,(t,k) in enumerate(merged):
        end=merged[i+1][0] if i+1<len(merged) else duration
        if k=='skip' or end-t<6: continue
        # Long embeddings, not the normal short sampling. Balance chunks to avoid tiny tails.
        n=math.ceil((end-t)/30)
        for j in range(n): yield t+(end-t)*j/n,t+(end-t)*(j+1)/n,k

def commit(items,state):
    doc,labels=en.load(); clips=en.HOME/'clips'; clips.mkdir(exist_ok=True)
    group=next((g for g in doc['groups'] if g.get('speaker')=='mixed'),None)
    if group is None: group=dict(title='多人素材',speaker='mixed',rows=[]);doc['groups'].append(group)
    existing={r['clip'] for g in doc['groups'] for r in g['rows']}; count=0
    for s in items:
        entry=state.get(s['key'],{})
        if entry.get('stamp')!=s['stamp'] or not entry.get('done'): continue
        desired=set()
        for l,r,k in intervals(entry['marks'],s['duration']):
            start,end=round(l*16000),round(r*16000)
            ident=hashlib.sha256(f"{s['key']}:{s['stamp']}:{start}:{end}".encode()).hexdigest()
            name='stage_'+ident[:32]+'.wav'
            desired.add(name)
            if name in existing:
                labels[name]=k
                continue
            with wave.open(str(s['file']),'rb') as src:
                src.setpos(start); pcm=src.readframes(end-start)
            with wave.open(str(clips/name),'wb') as dst:
                dst.setparams((1,2,16000,0,'NONE','not compressed'));dst.writeframes(pcm)
            group['rows'].append(dict(clip=name,digest=hashlib.sha256(pcm).hexdigest(),bvid=s['key'],page=1,start=l,end=r,time=(l+r)/2,block=s['key'],stage_long=True))
            labels[name]=k;existing.add(name);count+=1
        for g in doc['groups']:
            obsolete={r['clip'] for r in g['rows'] if r.get('stage_long') and r.get('bvid')==s['key'] and r['clip'] not in desired}
            g['rows']=[r for r in g['rows'] if r['clip'] not in obsolete]
            for name in obsolete: labels.pop(name,None)
    a.save(en.HOME/'index.json',doc);a.save(en.HOME/'labels.json',labels)
    return count

def main():
    en.load() # never initialize or replace an existing bank
    items=sources(); state=a.read(STATE,{}) or {}
    for s in items:
        if state.get(s['key'],{}).get('stamp')!=s['stamp']: state[s['key']]=dict(stamp=s['stamp'],marks=[],done=False)
    class Handler(BaseHTTPRequestHandler):
        def send(self,data,typ='application/json'):
            if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def audio(self, path, head=False):
            size=path.stat().st_size
            start,end=0,size-1
            header=self.headers.get('Range')
            if header:
                match=re.fullmatch(r'bytes=(\d*)-(\d*)',header.strip())
                if match and any(match.groups()):
                    left,right=match.groups()
                    if left:
                        start=int(left);end=min(int(right),size-1) if right else size-1
                    else:
                        start=max(0,size-int(right))
                else: start=size
                if start>=size or start>end:
                    self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.send_header('Content-Length','0');self.end_headers();return
            self.send_response(206 if header else 200)
            self.send_header('Content-Type','audio/wav')
            self.send_header('Accept-Ranges','bytes')
            self.send_header('Content-Length',str(end-start+1))
            if header:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            if head:return
            try:
                with path.open('rb') as f:
                    f.seek(start);remaining=end-start+1
                    while remaining:
                        chunk=f.read(min(65536,remaining))
                        if not chunk:break
                        self.wfile.write(chunk);remaining-=len(chunk)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        def do_HEAD(self):
            self.do_GET(head=True)
        def do_GET(self,head=False):
            if self.path=='/': self.send(Path(__file__).with_name('stage_samples.html').read_bytes(),'text/html; charset=utf-8')
            elif self.path=='/data':self.send(dict(items=[{k:v for k,v in s.items() if k!='file'} for s in items],state=state))
            elif self.path.startswith('/audio/'):
                key=self.path.split('/')[-1];s=next((s for s in items if s['key']==key),None)
                if s:self.audio(s['file'],head)
                else:self.send_error(404)
            else:self.send_error(404)
        def do_POST(self):
            try:
                if self.path=='/save':
                    d=json.loads(self.rfile.read(int(self.headers['Content-Length'])));s=next(s for s in items if s['key']==d['key']);list(intervals(d['marks'],s['duration']))
                    state[s['key']]=dict(stamp=s['stamp'],marks=d['marks'],done=bool(d['done']));a.save(STATE,state);self.send({'ok':True})
                elif self.path=='/commit':
                    n=commit(items,state);self.send({'ok':True,'count':n});print('新增长声纹',n,'条；请运行 8 建库。')
                else:self.send_error(404)
            except Exception as e:self.send({'ok':False,'error':str(e)})
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);url=f'http://127.0.0.1:{server.server_port}/';print(url,'完成后关闭网页，控制台 Ctrl+C 返回。');webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
