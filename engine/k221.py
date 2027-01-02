from pathlib import Path
from k221_rules import OTHER as OTHER
import hashlib, json, wave, tempfile
import archive as a

BANK = a.BASE / "bank" / "six" / "jxmn_dual.npz"
LABELS = ["阿花", "等等", "茉莉", "千千", "血姬", "臣在"]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as f:
        json.dump(value, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    Path(f.name).replace(path)


def wav_info(path):
    with wave.open(str(path), "rb") as f:
        if f.getparams()[:3] != (1, 2, 16000):
            raise ValueError("需要单声道 16 kHz PCM")
        pcm = f.readframes(f.getnframes())
        if len(pcm) != f.getnframes() * 2 or not pcm:
            raise ValueError("缓存音轨不完整")
    return len(pcm) / 32000, hashlib.sha256(pcm).hexdigest()
