"""Loopback review for the three guest cases. Serve only a fixed set of files."""
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def validate(marks, count, allowed):
    if not isinstance(marks,dict): raise ValueError('无效标注')
    for idx,label in marks.items():
        if not idx.isascii() or not idx.isdecimal() or str(int(idx))!=idx or int(idx)>=count:
            raise ValueError('无效行号')
        if label is None: continue  # explicitly undecided
        if not isinstance(label,str): raise ValueError('无效成员')
        parts = label.split('+')
        if len(parts)>2 or len(set(parts))!=len(parts) or not set(parts)<=set(allowed):
            raise ValueError('可选一至两人')
    return marks


def server(k):
    docs = k.load_docs()
    report = k.publish(docs,False)
    clips = []
    audio = []
    paths = []
    for doc,out in zip(docs,report['sources'],strict=True):
        if doc['group']!='guest': continue
        file = k.HOME/'cache'/doc['bvid']/doc.get('audio','source.wav')
        try:
            valid = file.is_file() and k.wav_info(file)[1]==doc['pcm_hash']
        except (ValueError,OSError,EOFError,k.wave.Error):
            valid = False
        if not valid:
            print('本地音频缺失或校验不符，仍可用 B 站视频复核',doc['bvid'])
            file = None
        lane = 'holdout' if 'holdout' in out['lanes'] else 'full'
        rows = [dict(start=r['start'],end=r['end'],text=r['text'],pred=r['pred'],
                     reason=r['reason'],overlap=r['overlap'],audit=r.get('audit'),
                     exp=r['experiment223'],guard=r['guard224'],test=r['experiment228']) for r in out['lanes'][lane]['rows']]
        for r in rows:
            p=r['exp']
            r['flag_diff']=k.members(p['Off'])!=k.members(p['On'])
            r['auto_diff']=k.members(p['Auto'])!=k.members(p['On'])
        # Deterministic control sample. Keep the same IDs when reviews are added.
        same=[i for i,r in enumerate(rows) if not r['flag_diff']]
        for i in sorted(same,key=lambda n:k.fingerprint(['223',out['review_id'],n]))[:12]:
            rows[i]['flag_control']=True
        clips.append(dict(bv=doc['bvid'],videoKey=doc['key'],hasAudio=file is not None,offset=doc['offset'],allowed=doc['allowed'],rows=rows,
                          lane=lane,marks=k.marks(doc),revision=0))
        paths.append(k.HOME/'reviews'/(out['review_id']+'.json'))
        audio.append(file)
    if not clips: raise ValueError('请先运行 N → 1、2 或 6，准备有其他人的录播。')
    token = '/'+secrets.token_hex(16)+'/'
    lock = threading.Lock()
    index = k.active()
    labels = k.LABELS+[k.OTHER]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,body,kind='application/json',status=200):
            data = body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if self.path==token:
                return self.reply(Path(__file__).with_suffix('.html').read_bytes(),'text/html;charset=utf-8')
            if self.path==token+'data':
                with lock: return self.reply(dict(clips=clips,labels=labels))
            for i,file in enumerate(audio):
                if file is not None and self.path==token+f'audio{i}': return self.reply(file.read_bytes(),'audio/wav')
            self.send_error(404)
        def do_POST(self):
            if self.path!=token+'save' or self.headers.get_content_type()!='application/json':
                return self.send_error(404)
            try:
                length = int(self.headers['Content-Length'])
                if not 0<length<=250000: raise ValueError('请求大小异常')
                data = json.loads(self.rfile.read(length))
                i = data['i']
                if type(i) is not int or not 0<=i<len(clips): raise ValueError('编号无效')
                with lock:
                    clip = clips[i]
                    if data['revision']!=clip['revision'] or k.active()!=index or k.a.read(paths[i],{})!=clip['marks']:
                        raise ValueError('记录已更新，请刷新页面')
                    m = validate(data['marks'],len(clip['rows']),labels)
                    k.save(paths[i],m)
                    clip['marks'] = m
                    clip['revision']+=1
                    k.publish(docs,False)
                    self.reply(dict(revision=clip['revision']))
            except Exception as ex:
                self.reply(dict(error=str(ex)),status=409)
    srv = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    return srv,f'http://127.0.0.1:{srv.server_port}'+token


def serve(k):
    srv,url = server(k)
    print('复核地址',url,'\n已保存后可按 Ctrl+C 返回菜单。结果文件',k.RESULT,flush=True)
    webbrowser.open(url)
    with srv:
        try: srv.serve_forever()
        except KeyboardInterrupt: pass
