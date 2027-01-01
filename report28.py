"""Continuous C report. The reviewed labels are only joined after inference."""
from pathlib import Path
import base64,json,wave
import archive as a


def same(one,two):
    return bool(one and two) and set(one.split('+'))==set(two.split('+'))


def present(row,i,label=None):
    original=row.get("before_check",row)
    r={k:row[k] for k in ('start_sec','end_sec','content','speaker_name','speaker_conf',
       'score_type','decision','windows','whole','speaker_evidence','raw_content') if k in row}
    r.update(index=i,method=row["methods"][0],replay=original["speaker_name"],
             replay_score=original["speaker_conf"],truth=None,kind="未审",note="")
    if label:
        if (label['content'],label['start_sec'],label['end_sec'])!=(r['content'],r['start_sec'],r['end_sec']):
            raise ValueError("已审字幕区间不符，停止计分")
        truth=label['truth']
        r.update(truth=truth,kind=('待定' if not truth else '确认' if same(truth,r['speaker_name']) else '纠正'),
                 note=label['note'],historical=label['speaker_name'])
    return r


def write(path,docs,pcm):
    template=(a.ROOT/'review28_template.html').read_text('utf8')
    segments=template.split('%%DATA%%')
    if len(segments)!=2 or len(pcm)!=len(docs) or not 1<=len(pcm)<=2:raise ValueError("复核模板异常")
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.html.tmp')
    with temp.open('w',encoding='utf8') as f:
        f.write(segments[0])
        f.write(json.dumps(docs,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c'))
        tail=segments[1]
        for i,raw in enumerate(pcm):
            slot=f'id="wave{i}">'
            head,tail=tail.split(slot,1)
            f.write(head+slot)
            for start in range(0,len(raw),3*65536):
                f.write(base64.b64encode(raw[start:start+3*65536]).decode('ascii'))
        f.write(tail)
    temp.replace(path)
    print("连续复核页",path,flush=True)


def fresh_report(target,doc,wav,prompt):
    doc["context"]=prompt
    a.save(target.with_suffix('.json'),doc)
    rows=[present(r,i) for i,r in enumerate(doc['lanes']['C']['rows'])]
    if not rows:
        print("未取得字幕，已保存空结果 JSON")
        return
    view=dict(key=doc['key'],start=doc['start'],end=doc['end'],rows=rows)
    with wave.open(str(wav),'rb') as reader:
        write(target.with_suffix('.html'),[view],[reader.readframes(reader.getnframes())])


def measure(rs):
    rs=[r for r in rs if r['truth']]
    before=[same(r['truth'],r['replay']) for r in rs]
    after=[same(r['truth'],r['speaker_name']) for r in rs]
    return {'计分':len(rs),'原版正确':sum(before),'新版正确':sum(after),
            '改对':sum(y and not x for x,y in zip(before,after)),
            '改错':sum(x and not y for x,y in zip(before,after))}
