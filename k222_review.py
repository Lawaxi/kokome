"""Review only historical dual labels. No model loading, downloads, or edits to original truth."""
import json
import secrets
import tempfile
import threading
import wave
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def audio_file(k,doc):
    folder=k.HOME/'cache'/doc['bvid']
    path=folder/doc.get('audio','fixed.wav')
    if path.is_file() and k.wav_info(path)[1]==doc['pcm_hash']:
        return path
    if doc['group']!='fixed':
        raise ValueError('找不到对应的实验 WAV')
    from tools28 import original_pcm
    folder.mkdir(parents=True,exist_ok=True)
    ref=next(r for r in k.refs() if r['key']==doc['key'] and r['pcm_hash']==doc['pcm_hash'])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        pcm=original_pcm(ref,Path(tmp))
        test=Path(tmp)/'clip.wav'
        with wave.open(str(test),'wb') as f:
            f.setparams((1,2,16000,0,'NONE',''))
            f.writeframes(pcm)
        if k.wav_info(test)[1]!=doc['pcm_hash']:
            raise ValueError('原音指纹不匹配')
        test.replace(path)
    return path


def make_role(truth,choice):
    parts=truth.split('+')
    if len(parts)!=2 or len(set(parts))!=2:
        raise ValueError('当前不是双人标注')
    if choice=='clear': return None
    kind={'1':'brief','2':'brief','3':'handoff','4':'overlap','0':'uncertain'}[choice]
    return dict(truth=truth,kind=kind,primary=parts[int(choice)-1] if kind=='brief' else None)


def server(k):
    docs=k.load_docs()
    report=k.publish(docs,False)
    state=k.active()
    queue=[]
    files={}
    sources={}
    marks={}
    roles={}
    for doc,out in zip(docs,report['sources'],strict=True):
        bv=doc['bvid']
        rows=out['lanes']['full']['rows']
        doubles=[(i,r) for i,r in enumerate(rows) if '+' in (r['truth'] or '')]
        sources[bv]=doc
        marks[bv]=k.marks(doc)
        roles[bv]=k.a.read(k.role_path(doc),{})
        for i,r in doubles:
            queue.append(dict(bv=bv,videoKey=doc['key'],index=str(i),text=r['text'],truth=r['truth'],offset=doc['offset'],
                              start=r['start'],end=r['end'],role=r.get('dual_role'),group=doc['group']))
    if not queue: raise ValueError('还没有双人标注。先用 N → 3 审核。')
    queue.sort(key=lambda r:r['group']!='guest')
    prefix='/'+secrets.token_hex(16)+'/'
    lock=threading.Lock()
    version=0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,body,kind='application/json',status=200):
            raw=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            if self.path==prefix:
                return self.reply(Path(__file__).with_suffix('.html').read_bytes(),'text/html;charset=utf-8')
            if self.path==prefix+'data':
                with lock: return self.reply(dict(queue=queue,version=version))
            if self.path.startswith(prefix+'wav/'):
                bv=self.path.split('/')[-1]
                if bv in sources:
                    try:
                        with lock:
                            if bv not in files: files[bv]=audio_file(k,sources[bv])
                        return self.reply(files[bv].read_bytes(),'audio/wav')
                    except (ConnectionResetError,BrokenPipeError): return
                    except Exception as ex: return self.reply(dict(error=str(ex)),status=409)
            self.send_error(404)

        def do_POST(self):
            nonlocal version
            if self.path!=prefix+'role' or self.headers.get_content_type()!='application/json':
                return self.send_error(404)
            try:
                n=int(self.headers['Content-Length'])
                if not 0<n<=2048: raise ValueError('请求无效')
                body=json.loads(self.rfile.read(n))
                with lock:
                    idx=body['idx']
                    if type(idx)!=int or not 0<=idx<len(queue): raise ValueError('行号无效')
                    r=queue[idx]
                    bv=r['bv']
                    doc=sources[bv]
                    path=k.role_path(doc)
                    if (version!=body['version'] or k.active()!=state
                            or any(marks[id_]!=k.marks(src) or roles[id_]!=k.a.read(k.role_path(src),{})
                                   for id_,src in sources.items())):
                        raise ValueError('标注有变动，请刷新或重启 N → 8')
                    role=make_role(r['truth'],body['choice'])
                    new=dict(roles[bv])
                    if role: new[r['index']]=role
                    else: new.pop(r['index'],None)
                    k.save(path,new)
                    roles[bv]=new
                    r['role']=role
                    version+=1
                    # The original labels and acoustic scores did not change. Recompute only
                    # policy metrics on the same reports, without repeating model decisions.
                    owner=next(o for o in report['sources'] if o['bvid']==bv)
                    for lane,block in owner['lanes'].items():
                        row=block['rows'][int(r['index'])]
                        if role: row['dual_role']=role
                        else: row.pop('dual_role',None)
                        block['comparison_222']=k.k222.summarize(block['rows'])
                        key='/'.join((owner['group'],lane,owner['bank']))
                        rows=[v for o in report['sources'] if o['group']==owner['group']
                              and o['bank']==owner['bank'] and lane in o['lanes']
                              for v in o['lanes'][lane]['rows']]
                        report['comparison_222'][key]=k.k222.summarize(rows)
                    k.k223.refresh(report)
                    k.k224.refresh(report)
                    k.k228.refresh(report)
                    k.save(k.RESULT,report)
                    self.reply(dict(role=role,version=version))
            except Exception as ex:
                return self.reply(dict(error=str(ex)),status=409)

    srv=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    return srv,'http://127.0.0.1:'+str(srv.server_port)+prefix


def serve(k):
    http,url=server(k)
    print('双人类型补标',url,'\n仅改附加标记。保存完成后按 Ctrl+C 返回。',flush=True)
    webbrowser.open(url)
    with http:
        try: http.serve_forever()
        except KeyboardInterrupt: pass
