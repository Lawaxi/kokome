"""Test report only. No imports from this module during production recognition."""
import base64
import json
import re
import wave
import archive as a


def canonical(text):
    return re.sub(r"[^a-z0-9一-龥]", "", text.lower())


def evaluate(doc):
    refs = a.read(a.ROOT / "review25.json", {}).get(doc["key"], [])
    cases = []
    for case in refs:
        t = case["time"]
        if not doc["start"] <= t < doc["end"]:
            continue
        matches = {}
        for key, lane in doc["lanes"].items():
            candidates = [i for i, r in enumerate(lane["rows"])
                          if abs(r["start_sec"]-t) <= 5 and canonical(r["content"]) == canonical(case["content"])]
            if len(candidates) == 1:
                matches[key] = candidates[0]
        cases.append(dict(case, matches=matches, hits={}))
    for case in cases:
        if not case["expected"] or len(case["matches"]) != len(doc["lanes"]):
            continue
        if any(sum(c["matches"].get(key) == idx for c in cases) > 1
               for key, idx in case["matches"].items()):
            continue
        for key, idx in case["matches"].items():
            name = doc["lanes"][key]["rows"][idx]["speaker_name"]
            case["hits"][key] = set(name.split("+")) == set(case["expected"].split("+"))
    return cases


def report(target, doc, wav):
    doc["review"] = evaluate(doc)
    a.save(target.with_suffix(".json"), doc)
    template = (a.ROOT / "report25.html").read_text("utf8")
    head, tail = template.split("%%PCM%%")
    path = target.with_suffix(".html")
    temp = path.with_suffix(".html.tmp")
    payload = json.dumps(doc, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    with temp.open("w", encoding="utf8") as out, wave.open(str(wav), "rb") as f:
        if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1,16000,2):
            raise ValueError("试听需要单声道 PCM16 16 kHz")
        out.write(head.replace("%%DATA%%", payload))
        # Each full block has a byte count divisible by 3. No padding inside the stream.
        while block := f.readframes(3*65536):
            out.write(base64.b64encode(block).decode("ascii"))
        out.write(tail)
    temp.replace(path)
    print("本地对照（含音频和工作人员，请勿上传）", path, flush=True)
    return path
