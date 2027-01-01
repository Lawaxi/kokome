import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
import dual_worker as d
import recognize
from playback import page
from zj.refine import decide, supported, analysis_windows


class RefineTests(unittest.TestCase):
    def setUp(self):
        self.keys = ["ahua", "ahua", "chenzai", "chenzai", "ahua", ""]
        self.rows = [
            dict(
                start_sec=8 * i,
                end_sec=8 * i + 2,
                content="在说什么呀",
                speaker_ids=[k] if k else [],
                speaker_conf=0.7,
            )
            for i, k in enumerate(self.keys)
        ]
        self.ws = [
            np.array([[1.0, 0.0]]) if k == "ahua" else np.array([[0.0, 1.0]])
            for k in self.keys
        ]

    def result(self):
        return decide(self.rows, self.ws)[-1]

    def test_recovery(self):
        self.assertEqual(self.result()["pick"], "chenzai")
        self.rows[-1]["content"] = "哈哈哈哈！"
        self.assertIsNone(self.result()["pick"])

    def test_dual(self):
        self.rows[-1].update(speaker_ids=["ahua", "chenzai"])
        self.assertEqual(self.result()["reason"], "consensus")
        self.ws[-1] = np.array([[1.0, 0.0], [0.7, 0.7], [0.0, 1.0]])
        self.assertEqual(self.result()["ends"], ["ahua", "chenzai"])
        self.assertIsNone(self.result()["pick"])

    def test_no_reference(self):
        self.rows[3]["methods"] = ["smooth"]
        self.assertFalse(supported(self.rows))
        self.assertIsNone(self.result()["pick"])
        del self.rows[3]["methods"]
        self.rows[-1].update(start_sec=800, end_sec=802)
        self.assertIsNone(self.result()["pick"])

    def test_no_overwrite(self):
        self.rows[-1]["speaker_ids"] = ["ahua"]
        self.assertIsNone(self.result()["pick"])
        self.rows[-1]["speaker_conf"] = 0.41
        self.assertEqual(self.result()["reason"], "reassigned")
        self.rows[-1]["speaker_ids"] = ["moli"]
        self.assertIsNone(self.result()["pick"])

    def test_clip(self):
        ts = analysis_windows(
            [
                dict(start_sec=3441, end_sec=3441.2),
                dict(start_sec=3697.89, end_sec=3698),
            ],
            3441,
            257,
        )
        self.assertEqual([x.item() for x in ts], [0.75, 256.25])

    def test_full(self):
        engine = SimpleNamespace(
            identify_part_from_wav=lambda *args, **kw: [
                (i, k or d.NON_MEMBER_LABEL, 0.7) for i, k in enumerate(self.keys)
            ],
            reasons=["vote"] * 6,
        )
        with (
            patch.dict(os.environ, {"JXMN_REFINE": "1"}),
            patch("zj.refine.vectors", return_value=(None, self.ws)),
        ):
            rows = d.tag(engine, None, self.rows, 0)
        r = rows[-1]
        self.assertEqual(r["speaker_name"], "臣在")
        self.assertEqual(r["member_ids"], [])
        self.assertEqual(r["before_refine"]["speaker_ids"], [])
        public = json.dumps(recognize.public_line(r), ensure_ascii=False)
        for secret in ("臣在", "chenzai", "refine", "methods"):
            self.assertNotIn(secret, public)
        with tempfile.TemporaryDirectory() as tmp, patch("playback.sp.run"):
            html = page(Path(tmp), "test", "src", 0, 55, rows, "测试").read_text("utf8")
        self.assertIn("原判 其他/原声 拒识分", html)
        self.assertIn("同场相似度", html)
