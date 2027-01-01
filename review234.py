"""Local H/Z review. No model imports and no annotation fields in the exchange schema."""
import datetime as dt
import hashlib
import json
import re
import tempfile
from pathlib import Path

import archive as a

PEOPLE = {"possible_missing_participant", "participant_unheard", "check_other"}
FIELDS = ("participants", "has_other", "title", "date", "start_time")


def key(obj):
    data = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(data).hexdigest()


def fields(meta):
    value = {k: meta.get(k) or None for k in FIELDS}
    value["has_other"] = meta.get("has_other")
    value["participants"] = sorted(meta.get("participants") or [])
    return value


def stale(original, current):
    before, after = fields(original), fields(current)
    keys = FIELDS if "date" in original else [k for k in FIELDS if k in original]
    return bool(current) and any(before[k] != after[k] for k in keys)


def checked(bv):
    if not isinstance(bv, str) or not re.fullmatch(a.BV, bv):
        raise ValueError("BV 号无效")
    return bv


def formal(bv):
    return a.D / "lines_229" / (checked(bv) + ".json")


def note(code, message):
    return dict(code=code, message=message, severity="error")


def scan(path, expected=None):
    """Cache only issues and input metadata. Never send transcript rows to the UI."""
    stat = path.stat()
    stamp = [stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns]
    cache = a.D / "video_admin" / "issue_index_234" / (key(str(path)) + ".json")
    try:
        old = a.read(cache)
        if old and old["stamp"] == stamp:
            return old
    except (ValueError, TypeError, KeyError, OSError):
        pass
    try:
        raw = path.read_bytes()
        doc = json.loads(raw.decode("utf-8-sig"))
        if doc["bvid"] != (expected or path.stem):
            raise ValueError("文件名与字幕 BV 不符")
        issues = doc.get("issues")
        if issues is None and "metadata" in doc:
            from exchange231 import diagnose
            issues = diagnose(doc)
        notes = []
        for obj in [doc, *doc.get("parts", [])]:
            for field, level in (("issues", "warning"), ("warnings", "warning"), ("errors", "error")):
                entries = (issues if obj is doc and field == "issues" else obj.get(field)) or []
                for entry in entries if isinstance(entries, list) else [entries]:
                    n = dict(entry) if isinstance(entry, dict) else {"message": str(entry)}
                    n.setdefault("severity", level)
                    n.setdefault("code", field)
                    if obj is not doc:
                        n.setdefault("page", obj.get("page"))
                    notes.append(n)
        result = dict(stamp=stamp, digest=hashlib.sha256(raw).hexdigest(),
                      created=doc.get("created_at"), status=doc.get("status", "complete"),
                      meta=doc.get("metadata") or doc.get("input") or {}, issues=notes)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        return dict(stamp=stamp, status="error", meta={}, issues=[note("read_error", str(exc))])
    try:
        a.save(cache, result)
    except OSError:
        pass
    return result


def history(bv):
    folder = a.D / "private" / "previous_229" / checked(bv)
    paths = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    return [dict(scan(p, bv), source="历史字幕 · " + p.stem[:10]) for p in paths]


def sources(bv=None):
    files = {}
    pattern = "*/records/" + (checked(bv) if bv else "BV*") + ".json"
    for path in (a.D / "exchange").glob(pattern):
        if re.fullmatch(a.BV, path.stem):
            files.setdefault(path.stem, []).append(path)
    return {b: sorted(ps, key=lambda p: p.stat().st_mtime_ns, reverse=True)
            for b, ps in files.items()}


def batch_errors():
    latest = a.read(a.D / "video_admin" / "last_failures.json", {})
    for item in a.read(a.D / "batch229_status.json", {}).get("failed", []):
        latest[item["bvid"]] = item["error"]
    return latest


def remember_batch(status):
    """10 replaces batch229_status on its next run. Keep unaddressed failures by BV."""
    path = a.D / "video_admin" / "last_failures.json"
    try:
        latest = batch_errors()
        for bv in status["complete"]:
            latest.pop(bv, None)
        for item in status["failed"]:
            latest[item["bvid"]] = item["error"]
        if latest or path.exists():
            a.save(path, latest)
    except (ValueError, OSError, KeyError) as exc:
        print("复核页错误记录未更新", exc)


class Review:
    def __init__(self, bv=None):
        self.records = sources(bv)
        self.failures = batch_errors()
        self.confirmed = a.read(a.D / "video_admin" / "confirmed_234.json", {})

    def inspect(self, bv, saved):
        path = formal(bv)
        reports = []
        if path.is_file():
            reports.append(dict(scan(path), source="10 / F"))
        for record in self.records.get(bv, []):
            reports.append(dict(scan(record), source="R · " + record.parent.parent.name))
        active = reports[0] if reports else {}
        pending = bool(active and active["status"] == "complete" and
                       stale(active["meta"], saved))
        failure = self.failures.get(bv)
        notes = list(active.get("issues", []))
        if failure:
            notes.insert(0, note("batch_failed", failure))
        token = key([bv, saved, active.get("digest"), notes, failure])
        done = self.confirmed.get(bv, {}).get("token") == token
        flags = [n["code"] for n in notes if n["code"] in PEOPLE]
        return dict(token=token, reports=reports, failure=failure, count=len(notes),
                    history=(a.D / "private" / "previous_229" / bv).is_dir(),
                    flags=flags, pending=pending, confirmed=done,
                    failed=bool(failure or active.get("status") in ("failed", "error")),
                    generated=active.get("status") == "complete")


def pending_ids(saved):
    review = Review()
    return {bv for bv, meta in saved.items() if review.inspect(bv, meta)["pending"]}


def verify(state, token):
    if token is not None and token != state["token"]:
        raise ValueError("该场资料或识别结果已更新，请刷新后重新核对")


def confirm(bv, saved, token):
    state = Review(bv).inspect(bv, saved)
    if not token or not state["flags"] or state["pending"]:
        raise ValueError("当前没有待确认的人员提示")
    verify(state, token)
    path = a.D / "video_admin" / "confirmed_234.json"
    records = a.read(path, {})
    records[bv] = dict(token=token, time=dt.datetime.now().isoformat())
    a.save(path, records)
    state["confirmed"] = True
    return state


def protect(bv, before, after, token=None):
    """Fail closed. A 10 failure must leave both the previous result and its backup usable."""
    review = Review(bv)
    state = review.inspect(bv, before)
    verify(state, token)
    if not state["reports"] or fields(before) == fields(after):
        return None
    path = formal(bv)
    if not path.is_file():
        path = review.records[bv][0]
    report = state["reports"][0]
    if report["status"] == "failed":
        return None
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if report.get("digest", digest) != digest:
        raise ValueError("字幕已更新，请刷新重试")
    folder = a.D / "private" / "review_234" / bv / digest
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / "subtitle.json"
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            copy = Path(tmp) / dest.name
            copy.write_bytes(data)
            if copy.read_bytes() != data:
                raise ValueError("字幕备份校验失败，未保存资料")
            copy.replace(dest)
    elif dest.read_bytes() != data:
        raise ValueError("已有备份损坏，未保存资料，请检查 " + str(dest))
    now = dt.datetime.now()
    a.save(folder / (now.strftime("%Y%m%d-%H%M%S-%f") + ".json"),
           dict(before=before, after=after, source=str(path.relative_to(a.D)),
                sha256=digest, time=now.isoformat()))
    return str(dest.relative_to(a.D.parent))
