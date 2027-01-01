from html import escape
from pathlib import Path
import subprocess as sp


def page(root, stem, src, start, length, rows, title):
    root.mkdir(parents=True, exist_ok=True)
    mp3 = root / (stem + ".mp3")
    sp.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            str(start),
            "-i",
            str(src),
            "-t",
            str(length),
            "-ac",
            "1",
            "-ar",
            "24000",
            "-b:a",
            "80k",
            str(mp3),
        ],
        check=True,
    )
    body = []
    reasons = {
        "recovered": "同场补认",
        "reassigned": "同场改判",
        "consensus": "双人改为单人",
        "possible_change": "疑似换人或声纹冲突，保留原标注",
        "smooth": "短句平滑",
        "vote": "句内滑窗",
        "single": "短句匹配",
        "fallback": "整句复核",
        "overlap": "重叠",
        "short": "短句",
        "uncertain": "声纹不确定",
        "cluster_match": "同组复核",
        "cluster_short": "短句补认",
        "bridge": "小间隙",
        "gap": "时间未对齐",
        "direct": "直接匹配",
        "change": "换人边界",
    }
    totals = {"all": len(rows), "extra": 0, "review": 0}
    for r in rows:
        t = r["start_sec"]
        who = (
            r["speaker_name"]
            if "speaker_ids" in r
            else ("重叠" if r["overlap"] else r["speaker_name"])
        )
        methods = r.get("methods", [])
        kind = (
            "review"
            if "possible_change" in methods
            or not (r.get("speaker_ids") or r.get("speaker_id"))
            or r.get("overlap")
            else "extra"
            if "before_refine" in r
            or any(
                m in ("cluster_match", "cluster_short", "bridge", "smooth", "fallback")
                for m in methods
            )
            else "direct"
        )
        if kind in totals:
            totals[kind] += 1
        reason = "、".join(reasons.get(m, "") for m in methods)

        if "before_refine" in r:
            initial = r["before_refine"]
            reason += f" · 原判 {initial['speaker_name']} {initial['score_type']} {initial['speaker_conf']:.3f}"
            if r["refine"].get("ends"):
                from enrollment import NAMES

                reason += " · 首尾候选 " + " → ".join(
                    NAMES[x] for x in r["refine"]["ends"]
                )
        reason += " · " + r.get("score_type", "分类分")
        body.append(f"""<button data-kind="{kind}" data-b="{max(t - start - 0.2, 0)}" data-e="{r["end_sec"] - start + 0.25}">
        <small>▶ {int(t // 60):02}:{t % 60:05.2f}</small><b>{escape(who)}</b><span>{escape(r["content"])}<small style="display:block">{escape(reason)}</small></span><small>{r["speaker_conf"]:.3f}</small></button>""")
    controls = "".join(
        f'<label style="margin-right:12px"><input type="radio" name="mode" value="{key}" {"checked" if key == "all" else ""}>{title_} {totals[key]}</label>'
        for key, title_ in [
            ("all", "全部"),
            ("extra", "含辅助判断"),
            (
                "review",
                "其他、双人及疑似换人"
                if any("speaker_ids" in x for x in rows)
                else "未定及重叠",
            ),
        ]
    )
    f = root / (stem + ".html")
    f.write_text(
        """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>见习魔女 · 联合试听</title>
<style>body{max-width:920px;margin:auto;padding:0 4%;font:16px/1.6 system-ui;color:#282138;background:#f8f7fc}header{position:sticky;top:0;background:#f8f7fc;padding:20px 0}h1{font-size:20px;margin:8px 0}small,b{color:#705495}audio{width:100%}button{border:0;border-bottom:1px solid #eee;background:white;padding:15px 10px;width:100%;display:grid;grid-template-columns:6em 6em 1fr 3em;gap:8px;text-align:left;color:inherit;font:inherit;cursor:pointer}button:hover,.on{background:#eae2fa}span{overflow-wrap:anywhere}button[hidden]{display:none}button[data-kind=extra] small{color:#11685c}button[data-kind=review] small{color:#98530b}</style>
<header><small>JXMN　 /　 联合试听　 ·　 点击字幕回放，右侧分数按行标明含义，均非正确率</small><h1>"""
        + escape(title)
        + '</h1><audio controls src="'
        + mp3.name
        + '"></audio><div>'
        + controls
        + "</div></header>"
        + ("".join(body) or "此段无识别结果")
        + """
<script>const a=document.querySelector('audio'),bs=[...document.querySelectorAll('button')];let end=Infinity;
for(const mode of document.querySelectorAll('input[name=mode]'))mode.onchange=()=>{a.pause();end=Infinity;for(const b of bs)b.hidden=mode.value!=="all" && b.dataset.kind!==mode.value};
for(const b of bs)b.onclick=()=>{end=+b.dataset.e;a.currentTime=+b.dataset.b;a.play()};
a.onplay=()=>{if(a.currentTime>=end)end=Infinity};
a.ontimeupdate=()=>{if(a.currentTime>=end){a.pause();end=Infinity}for(const b of bs)b.classList.toggle('on',a.currentTime>=+b.dataset.b&&a.currentTime<+b.dataset.e)}
</script></html>""",
        "utf8",
    )
    print("打开本地试听页", f)
    return f
