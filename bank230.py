"""The seven-label model lives alongside the original six-label experiments."""
import os
from pathlib import Path
import subprocess
import sys
import archive as a
from setup_dual import digest

def seven():
    return a.D/'private'/'seven'/'jxmn_dual.npz'

def camera_inputs():
    root=a.D/'private'/'camera'
    doc=a.read(root/'index.json',{})
    labels=a.read(root/'labels.json',{})
    selected=[]
    seen=set()
    for group in doc.get('groups',[]):
        for row in group['rows']:
            if labels.get(row['clip'])!='camera':continue
            if row.get('parent_clip') and labels.get(row['parent_clip'])=='camera':
                raise ValueError('摄像头原片与剪辑被同时确认，请在 I 中只保留一份')
            wav=root/'clips'/row['clip']
            if wav.resolve().parent!=(root/'clips').resolve() or not wav.is_file():
                raise ValueError('缺少已确认摄像头录音 '+str(wav))
            sig=digest(wav)
            if sig in seen:continue
            seen.add(sig)
            selected.append(('camera',row['bvid'],wav,sig))
    return selected

def build():
    import numpy as np
    import migration as m
    import dual_worker as dw
    clips=camera_inputs()
    print('独立审核已确认的摄像头片段',len(clips),'条，来自',len({v[1] for v in clips}),'场')
    if 0<len(clips)<3:
        raise ValueError('摄像头还不足 3 条不同录音，请用 I → 2 继续确认。原库保留。')
    if not clips:
        if seven().exists():raise ValueError('当前没有已确认的摄像头录音，保留现有两套库，请先检查 I')
        return m.build()
    _,sig=dw.inputs()
    reuse=False
    if dw.BANK.exists():
        with np.load(dw.BANK,allow_pickle=False) as z:
            reuse=(str(z['signature'])==sig and list(z['members'])==list(dw.VOICEPRINT_MEMBERS))
    if reuse:
        print('六人资料未变，保留原库')
        from setup_dual import prepare
        prepare()
    else:
        m.build()
    subprocess.run([sys.executable,str(m.WORKER),'build'],check=True,
                   env=dict(os.environ,JXMN_CAMERA_WORKER='1'))
