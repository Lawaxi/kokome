import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace as T
import sqlite3
import numpy as np
import archive as a
import dual_worker as d
import migration as m
import recognize as r
from zj.engine import (
    VoiceprintEngine,
    fit_calibrated_classifier,
    VOICEPRINT_MEMBERS,
    NON_MEMBER_LABEL,
    active_candidates_for_video,
)
from zj.fusion import fuse_qwen3_and_official_subtitles


def row(b, e, text):
    return dict(start_sec=b, end_sec=e, content=text)


class DualTests(unittest.TestCase):
    def test_candidates(self):
        data = active_candidates_for_video(
            scene_type="solo",
            up_name="ahua",
            candidates=["ahua"],
            extra_meta={"participants": ["yunquan"]},
        )
        self.assertEqual(
            set(data), {"ahua", "chenzai", "moli", "qianqian", "dengdeng", "xueji"}
        )

    def test_real_classifier(self):
        engine = object.__new__(VoiceprintEngine)
        engine.members = list(VOICEPRINT_MEMBERS)
        engine.reject_cos_th = 0.36
        engine.idx_map = {k: i for i, k in enumerate(engine.members)}
        y = np.arange(6).repeat(3)
        c, w = np.eye(192, dtype=np.float32)[y], np.eye(256, dtype=np.float32)[y]
        W, b = fit_calibrated_classifier(c, w, y, steps=150)
        self.assertEqual(W.shape, (448, 6))
        engine.set_classifier(c, y, W, b)
        for i, k in enumerate(VOICEPRINT_MEMBERS):
            pair = d._l2_norm(np.r_[c[i * 3] * 0.75, w[i * 3] * 0.25])
            self.assertEqual(engine.score_window(c[i * 3], pair, engine.members)[0], k)
        self.assertEqual(
            engine.score_window(np.zeros(192), np.zeros(448), engine.members)[0],
            NON_MEMBER_LABEL,
        )
        self.assertIn(
            "+",
            engine.score_window(
                0.5 * (c[0] + c[3]),
                d._l2_norm(np.r_[0.75 * (c[0] + c[3]), 0.25 * (w[0] + w[3])]),
                engine.members,
            )[0],
        )

    def test_votes_fallback_smoothing(self):
        engine = object.__new__(VoiceprintEngine)
        engine.device = "cpu"
        engine.extract_spans_batch = lambda f, spans, *a, **kw: [(0, 0) for _ in spans]
        ok = ("ahua", ["ahua"], False, 0.83, 0.94)
        no = (NON_MEMBER_LABEL, [], False, 0.22, 0.26)
        engine.score_window = Mock(
            side_effect=[ok, ("moli", ["moli"], False, 0.42, 0.51), ok, no, no, ok]
        )
        out = engine.identify_part(
            np.ones(9 * 16000),
            16000,
            [(0, 0, 1, "一"), (1, 1, 1.5, "二"), (2, 1.5, 2.5, "三"), (3, 4, 6, "四")],
            up_name="",
            pub_date="",
            scene_type="group",
        )
        self.assertEqual([x[1] for x in out], ["ahua"] * 4)
        self.assertEqual(engine.reasons[1], "smooth")
        self.assertEqual(engine.reasons[3], "fallback")

    def test_mixed_vote(self):
        engine = object.__new__(VoiceprintEngine)
        engine.device = "cpu"
        engine.extract_spans_batch = lambda f, spans, *a, **kw: [(0, 0) for _ in spans]
        engine.score_window = Mock(
            side_effect=[(k, [k], False, 0.8, 0.86) for k in ("moli", "ahua")]
        )
        out = engine.identify_part(
            np.ones(9 * 16000),
            16000,
            [(3, 4, 6, "一起")],
            up_name="",
            pub_date="",
            scene_type="group",
        )
        self.assertEqual(out[0][1], "moli+ahua")

    def test_private(self):
        engine = T(
            identify_part_from_wav=lambda *a, **kw: [
                (0, "ahua+chenzai", 0.82),
                (1, "chenzai", 0.95),
                (2, "moli+ahua", 0.93),
            ],
            reasons={i: "vote" for i in range(3)},
        )
        rows = d.tag(engine, "x", [row(i, i + 1, "你好") for i in range(3)], 0)
        self.assertEqual(rows[0]["speaker_name"], "阿花+臣在")
        with tempfile.TemporaryDirectory() as tmp, patch.object(r, "D", Path(tmp)):
            p = dict(page=1, cid=23, part_title="test", duration_sec=4)
            e = dict(
                bvid="BV1234567890",
                collections=["8454333"],
                bilibili=dict(
                    title="现场", owner=dict(name="UP", mid=1), pub_ts=1780000000
                ),
                live=dict(type="rehearsal", participants=["yunquan"]),
                parts=[p],
            )
            a.save(Path(tmp) / "lines" / (a.key(e, p) + ".json"), rows)
            root = r.export([e])
            db = sqlite3.connect(root / "jxmn.sqlite")
            self.assertEqual(
                db.execute("SELECT speaker_name FROM subtitles ORDER BY id").fetchall(),
                [("阿花",), ("其他/原声",), ("茉莉+阿花",)],
            )
            db.close()
            for f in root.rglob("*"):
                if f.is_file():
                    for word in ("臣在", "chenzai", "speaker_ids"):
                        self.assertNotIn(word.encode(), f.read_bytes())

    def test_lyrics_filter_and_fill(self):
        q = [row(0, 2, "今天练什么？")]
        o = [
            row(0, 2, "今天练什么"),
            row(6, 8, "大家一起去吧"),
            row(10, 12, "♪ some words in english ♪"),
        ]
        merged, _ = fuse_qwen3_and_official_subtitles(q, o)
        self.assertEqual(
            [s["content"] for s in merged], ["今天练什么？", "大家一起去吧"]
        )
        self.assertEqual(
            fuse_qwen3_and_official_subtitles(q, [])[0][0]["source"], "asr_qwen3"
        )

    def test_alignment(self):
        model = Mock()
        model.transcribe.return_value = [
            T(
                text="阿花，你好。",
                time_stamps=T(
                    items=[
                        T(text=x, start_time=i * 0.25, end_time=(i + 1) * 0.25)
                        for i, x in enumerate("阿花你好")
                    ]
                ),
            )
        ]
        rows = m.infer(model, np.zeros(32000), 3441, 3443)
        self.assertEqual("".join(r["content"] for r in rows), "阿花，你好。")
        self.assertEqual(rows[0]["start_sec"], 3441)
        self.assertEqual(
            m.clip_rows([row(1, 5, "甲"), row(5, 6, "乙")], 3, 5), [row(3, 5, "甲")]
        )

    def test_official_cache(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(a, "D", Path(temp)),
            patch.object(a, "ROOT", Path(temp)),
        ):
            e, p = dict(bvid="BV1234567890"), dict(page=1, cid=11)
            self.assertFalse(m.official(e, p))
            (Path(temp) / "cookies.txt").touch()
            nav = {
                "wbi_img": {
                    "img_url": "a/" + "a" * 32 + ".jpg",
                    "sub_url": "a/" + "b" * 32 + ".jpg",
                }
            }
            reply = {
                "subtitle": {
                    "subtitles": [{"lan": "ai-zh", "subtitle_url": "//i0.hdslb.com/x"}]
                }
            }
            with (
                patch.object(a, "get", side_effect=[nav, reply]),
                patch("requests.get") as get,
            ):
                get.return_value.json.return_value = {
                    "body": [{"from": 3, "to": 4, "content": "测试"}]
                }
                self.assertEqual(m.official(e, p), [row(3, 4, "测试")])
                self.assertEqual(m.official(e, p), [row(3, 4, "测试")])
                self.assertEqual(get.call_count, 1)
                self.assertNotIn("cookies", get.call_args.kwargs)
