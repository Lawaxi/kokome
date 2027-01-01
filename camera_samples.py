"""Camera-only listening queue. Do not mix unreviewed samples with menu 6."""
import random
import tempfile
import wave
from pathlib import Path
from contextlib import contextmanager
import archive as a
import enrollment as en
import group_samples as gs

HOME=a.D/'private'/'camera'
SOURCES=[('BV1eHVz6BErV',2240,2610),('BV1e7RdBDEic',1330,1801)]


@contextmanager
def queue():
    old=en.HOME
    en.HOME=HOME
    try:yield
    finally:en.HOME=old


def prepare():
    from voice import run_worker
    from unattended import awake
    weights=a.M/'pyannote-community-1'/'embedding'/'pytorch_model.bin'
    if not weights.is_file(): raise RuntimeError('缺少 Community-1 模型')
    with queue(),awake():
        jobs=gs.plan(SOURCES)
        run_worker(en.uncached(jobs,weights))
        if not (HOME/'index.json').exists():
            a.save(HOME/'index.json',dict(version=2,groups=[]))
        gs.collect(jobs)


def crop_dialog(row):
    import winsound
    flags=winsound.SND_FILENAME|winsound.SND_NODEFAULT
    src=HOME/'clips'/row['clip']
    with wave.open(str(src),'rb') as w:
        seconds=w.getnframes()/w.getframerate()
    chosen=[]
    print(f'当前录音 0–{seconds:.3f} 秒。输入相对起止秒数，如 0.3 2.6，至少 1.5 秒。')
    print('R 重听原音 / U 撤销上段 / S 保存全部 / Q 取消本次剪辑')
    while True:
        cmd=input('剪辑 > ').strip().lower()
        if cmd=='q':return []
        if cmd=='s':
            if chosen:return chosen
            print('请先选择片段')
            continue
        if cmd=='u':
            if chosen:chosen.pop()
            print('已选',len(chosen),'段')
            continue
        if cmd=='r':
            winsound.PlaySound(str(src),flags)
            continue
        try:
            left,right=map(float,cmd.replace('，',' ').replace(',',' ').split())
            child,params,buf=gs.crop_audio(row,left,right)
            if any(child['start']<c['end'] and c['start']<child['end'] for c,*_ in chosen):
                raise ValueError('与已选片段重叠')
        except ValueError as ex:
            print('无效区间',ex)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/'preview.wav'
            with wave.open(str(dest),'wb') as w:
                w.setparams(params)
                w.writeframes(buf)
            while True:
                winsound.PlaySound(str(dest),flags)
                key=en.keypress('1 保留摄像头 / 0 放弃这段 / Enter 重听 / Q 取消全部 > ')
                if key=='q':return []
                if key in ('n','0'):break
                if key=='1':
                    chosen.append((child,params,buf,'camera'))
                    print('已选',len(chosen),'段。继续输入时间或 S 保存')
                    break


def undo(doc,labels,record):
    i,clip,existed,old,children=record
    if existed:labels[clip]=old
    else:labels.pop(clip,None)
    for name in children:labels.pop(name,None)
    a.save(HOME/'labels.json',labels)
    if children:
        for g in doc['groups']:
            g['rows']=[r for r in g['rows'] if r['clip'] not in children]
        a.save(HOME/'index.json',doc)
    return i


def review():
    with queue():
        if not (HOME/'index.json').exists():
            print('请先用 I → 1 提取摄像头候选')
            return
        doc,labels=en.load()
        rows=[r for g in doc['groups'] for r in g['rows']]
        # A split parent is retained for provenance, never replayed as a discarded sample.
        parents={r['parent_clip'] for r in rows if r.get('parent_clip')}
        groups={'1':[],'2':[],'3':[]}
        for r in rows:
            c=r['clip']
            if c in parents:continue
            groups['1' if c not in labels else '3' if labels[c]=='camera' else '2'].append(r)
        print('未审、丢弃、已确认',*(len(v) for v in groups.values()))
        mode=input('1 未审核 / 2 重新审核丢弃 / 3 已确认 / Q 返回 [1] > ').strip() or '1'
        if mode not in groups:return
        pending=groups[mode]
        random.shuffle(pending)
        listen(doc,labels,pending)


def listen(doc,labels,pending):
    import winsound
    i=0
    history=[]
    while True:
        if i==len(pending):
            if history and en.keypress('本组已保存。U 撤销上一条，其他键返回 > ')=='u':
                i=undo(doc,labels,history.pop())
                continue
            return
        r=pending[i]
        c=r['clip']
        print(f'{i+1}/{len(pending)} {r["bvid"]} {r["start"]:.2f}s | 已确认 {sum(v=="camera" for v in labels.values())}')
        try:
            winsound.PlaySound(str(HOME/'clips'/c),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            cmd=en.keypress('1 摄像头 / 0 丢弃 / C 剪辑 / Enter 重听 / U 撤销 / Q 退出 > ')
        finally:winsound.PlaySound(None,0)
        if cmd=='q':return
        if cmd=='u' and history:
            i=undo(doc,labels,history.pop())
            continue
        prior=(i,c,c in labels,labels.get(c))
        if cmd=='c':
            selected=crop_dialog(r)
            if not selected:continue
            children=gs.commit_crop(doc,labels,r,selected)
            history.append((*prior,{v['clip'] for v in children}))
        elif cmd in ('1','0','n'):
            labels[c]='camera' if cmd=='1' else None
            a.save(HOME/'labels.json',labels)
            history.append((*prior,set()))
        else:continue
        i+=1


def main():
    while True:
        k=input('\n摄像头独立语料  1 提取候选  2 随机试听与剪辑  Q 返回 > ').strip().lower()
        if k=='q':return
        try:
            if k=='1':prepare()
            elif k=='2':review()
        except Exception as e:print('失败',e)
if __name__=='__main__':main()
