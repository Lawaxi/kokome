"""Rule loader and apply_domain_corrections adapted from zhijiang-database
1675aa7 normalizer.py. See LICENSE.zhijiang. Local Qwen context adapted from
build_qwen3_member_context, never used to limit speaker candidates.
"""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Tuple,Set,List,Optional,Dict
import re,json
ROOT=Path(__file__).resolve().parents[1]
DEFAULT_RULES_PATH=ROOT/'config'/'correction_rules.json'

@dataclass(frozen=True)
class CompiledReplaceRule:
    rule_id: str
    tier: int
    target: str
    regex: re.Pattern[str]
    fts_probes: Tuple[str, ...]
    up_names: Optional[frozenset[str]]
    min_pub_date: Optional[str] = None
    max_pub_date: Optional[str] = None


@dataclass(frozen=True)
class RulesBundle:
    replace_rules: Tuple[CompiledReplaceRule, ...]
    fuzzy_groups: Tuple[Tuple[str, ...], ...]
    fuzzy_lookup: Dict[str, Tuple[str, ...]]


@lru_cache(maxsize=8)
def _load_rules_cached(path_str: str, mtime_ns: int, size: int) -> RulesBundle:
    del mtime_ns, size
    rules_path = Path(path_str)
    if not rules_path.exists():
        return RulesBundle(replace_rules=(), fuzzy_groups=(), fuzzy_lookup={})
    raw = json.loads(rules_path.read_text(encoding="utf-8-sig"))

    compiled: List[CompiledReplaceRule] = []
    for item in raw.get("replace_rules", []):
        flags = re.IGNORECASE if item.get("ignore_case") else 0
        up_list = item.get("up_names")
        compiled.append(
            CompiledReplaceRule(
                rule_id=str(item["id"]),
                tier=int(item.get("tier", 1)),
                target=str(item["target"]),
                regex=re.compile(str(item["pattern"]), flags),
                fts_probes=tuple(str(p) for p in item.get("fts_probes", []) if p),
                up_names=frozenset(up_list) if up_list else None,
                min_pub_date=str(item["min_pub_date"]).strip() if item.get("min_pub_date") else None,
                max_pub_date=str(item["max_pub_date"]).strip() if item.get("max_pub_date") else None,
            )
        )

    groups: List[Tuple[str, ...]] = []
    lookup: Dict[str, Set[str]] = {}
    for grp in raw.get("fuzzy_groups", []):
        cleaned_grp = tuple(str(x).strip() for x in grp if str(x).strip())
        if len(cleaned_grp) < 2:
            continue
        groups.append(cleaned_grp)
        for member in cleaned_grp:
            key = member.lower()
            bucket = lookup.setdefault(key, set())
            bucket.update(cleaned_grp)

    final_lookup = {k: tuple(sorted(v)) for k, v in lookup.items()}
    return RulesBundle(
        replace_rules=tuple(compiled),
        fuzzy_groups=tuple(groups),
        fuzzy_lookup=final_lookup,
    )


def load_rules(rules_path: Path = DEFAULT_RULES_PATH) -> RulesBundle:
    """加载纠错规则并按文件 mtime/size 自动缓存热重载（修改 JSON 无需重启服务）."""
    p = Path(rules_path)
    if not p.exists():
        return RulesBundle(replace_rules=(), fuzzy_groups=(), fuzzy_lookup={})
    st = p.stat()
    return _load_rules_cached(str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))


load_rules.cache_clear = _load_rules_cached.cache_clear  # type: ignore[attr-defined]


def apply_domain_corrections(
    text: str,
    *,
    up_name: Optional[str] = None,
    pub_date: Optional[str] = None,
    rules_path: Path = DEFAULT_RULES_PATH,
) -> str:
    """对单条字幕正文执行枝江专有名词 Tier 1 & Tier 2 纠错（支持按 UP 主与日期范围约束，幂等安全）."""
    if not text:
        return text
    bundle = load_rules(rules_path)
    out = text
    for rule in bundle.replace_rules:
        if rule.up_names is not None:
            if not up_name or up_name not in rule.up_names:
                continue
        if rule.min_pub_date is not None:
            if not pub_date or pub_date < rule.min_pub_date:
                continue
        if rule.max_pub_date is not None:
            if not pub_date or pub_date > rule.max_pub_date:
                continue
        if rule.regex.search(out):
            out = rule.regex.sub(rule.target, out)
    return out



def context(event, part, fallback, path=ROOT/'config'/'hotwords.json'):
    if not path.exists():return fallback
    cfg=json.loads(path.read_text('utf-8-sig'))
    info=event.get('live') or {}
    host=info.get('host')
    title=' '.join(str(x or '') for x in [event.get('bilibili',{}).get('title'),
                        info.get('title'),part.get('part_title'),*(info.get('special_events') or [])])
    terms=[]
    def add(group):
        if not isinstance(group,list) or not all(isinstance(x,str) for x in group):
            raise ValueError("hotwords.json 词条必须为字符串数组")
        for token in group:
            x=token.strip()
            if x and x not in terms:terms.append(x)
    members=cfg.get('members',{})
    add(members.get(host,[]))
    for k,group in members.items():
        if k!=host and any(t and t in title for t in group): add(group)
    for rule in cfg.get('title_rules',[]):
        if any(t and t in title for t in rule['contains']):add(rule['terms'])
    for rule in cfg.get('date_rules',[]):
        if info.get('date') and rule.get('from','')<=info['date']<=rule.get('to','9999-12-31'):
            add(rule['terms'])
    add(cfg.get('types',{}).get(info.get('type'),[]))
    add(cfg['common'])
    if not terms: raise ValueError("热词表为空")
    return '、'.join(terms)+'。'


def correct_rows(rows,event):
    from enrollment import NAMES
    live=event.get('live') or {}
    out=[]
    for r in rows:
        text=apply_domain_corrections(r['content'],up_name=NAMES.get(live.get('host')),
                                      pub_date=live.get('date'))
        if text and text.strip():
            out.append(dict(r,content=text,**({'raw_content':r['content']} if text!=r['content'] else {})))
        else:
            out.append(dict(r))
    return out
