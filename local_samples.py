"""Local recording enrollment; temporary audio, stable source IDs, original timeline."""
import hashlib
import subprocess
from pathlib import Path
import archive as a
import enrollment as en

BASE = Path(r'C:\见习魔女\录播')
DEFAULTS = [
    (BASE / '1221.mp4', 4290, 5003),
    (BASE / '1223.mp4', 4306, 4720),
    (BASE / '新建文件夹' / '1223 血姬.mp4', 0, None),
    (BASE / '1225.mp4', 0, 873),
    (BASE / '1228 奇古米.mp4', 0, 60),
    (BASE / '1228 奇古米.mp4', 4275, 5550),
]

VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.mov', '.avi', '.flv', '.webm', '.m4v', '.ts', '.mts', '.m2ts', '.wmv', '.mpg', '.mpeg', '.rmvb', '.3gp'}
DEFAULT_FOLDERS = []

def folder_sources(folder):
    if not folder.is_dir():
        print('跳过不存在的目录：', folder)
        return []
    files = sorted((p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS), key=lambda p: str(p).casefold())
    print('目录素材', folder, '共', len(files), '个视频（全长）')
    return [(p, 0, None) for p in files]

def duration(path):
    return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(path)]))

def seconds(s):
    parts=s.strip().replace('：',':').split(':')
    if not 1<=len(parts)<=3 or not all(x.isdecimal() for x in parts) or any(int(x)>=60 for x in parts[1:]):
        raise ValueError('时间格式错误')
    return sum(int(x)*60**i for i,x in enumerate(reversed(parts)))

def local_jobs():
    if input('是否添加本地素材？ [Y/N，默认 N] > ').strip().lower() not in ('y','yes','是'):
        return []
    sources=list(DEFAULTS)
    for folder in DEFAULT_FOLDERS:
        sources.extend(folder_sources(folder))
    for p,l,r in sources: print(p,l,r if r is not None else '全部')
    if input('使用以上预设本地素材？ [Y/N，默认 Y] > ').strip().lower() in ('n','no','否'):
        sources=[]
    while True:
        raw=input('追加本地视频或目录路径（回车开始） > ').strip().strip('"')
        if not raw: break
        try:
            p=Path(raw).expanduser()
            if p.is_dir():
                sources.extend(folder_sources(p))
                continue
            l=seconds(input('起点 [0] > ') or '0'); end=input('终点 [全部] > ').strip(); r=seconds(end) if end else None
            sources.append((p,l,r))
        except ValueError as exc: print(exc)
    jobs=[]; cache={}; seen=set()
    folder=a.D/'tmp'/'local_samples'; folder.mkdir(parents=True,exist_ok=True)
    for path,l,r in sources:
        path=path.resolve()
        if not path.is_file(): print('跳过不存在的本地视频：',path); continue
        if path not in cache:
            stat=path.stat(); identity=hashlib.sha256(str(path).casefold().encode('utf-8')).hexdigest()[:20]
            key='local_'+identity; stamp=f'{stat.st_size}_{stat.st_mtime_ns}'
            f=folder/f'{key}_{stamp}.wav'
            if not f.is_file():
                tmp=f.with_suffix('.partial.wav')
                try:
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(path),'-map','0:a:0','-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',str(tmp)],check=True)
                    tmp.replace(f)
                finally: tmp.unlink(missing_ok=True)
            cache[path]=(key,stamp,f,duration(f))
        key,stamp,f,sec=cache[path]; end=sec if r is None else min(r,sec)
        if r is not None and r>sec+1: print('终点超出视频长度，跳过：',path,r,sec); continue
        if end-l<3: print('区间太短，跳过：',path); continue
        for start in range(l,int(end),240):
            length=min(240,end-start)
            if length<3 or (key,start,length) in seen: continue
            seen.add((key,start,length))
            jobs.append(dict(file=str(f),bvid=key,key=key,page=1,offset=0,duration=sec,start=start,length=length,enroll=True,mixed=True,dest=str(en.HOME/'clips'/f'mixed_{key}_{stamp}_{start}_{length}.json')))
        print('本地素材',path.name,l,end,key)
    return jobs
