import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
import playback
import recognize as r
import voice as v


class Context(unittest.TestCase):
    def setUp(self):
        self.bank = dict(
            model="model", vectors=dict(zip(v.NAMES, np.eye(8)[:6].tolist()))
        )
        self.a = [0.8, 0, 0, 0, 0, 0, 0.6, 0]
        self.b = self.bank["vectors"]["moli"]
        self.weak = [0.5, 0, 0, 0, 0, 0, 0.866, 0]

    def group(self, *vecs):
        rows = []
        for i, vec in enumerate(vecs):
            row = dict(
                label="A",
                start=i * 3,
                end=i * 3 + (0.8 if vec is None else 2),
                overlap=False,
            )
            if vec is not None:
                row["vec"] = vec
            rows.append(row)
        return v.attributed(dict(model="model", rows=rows), self.bank)

    def test_interruption(self):
        raw = [(0, 8, "A"), (2, 2.3, "B")]
        self.assertEqual(
            v.split_turns(raw), [(0, 2, "A"), (2, 2.3, None), (2.3, 8, "A")]
        )
        rows = v.extract_turns(raw, np.zeros(8 * 16000), 10, lambda x: self.a)
        turns = v.attributed(dict(model="model", rows=rows), self.bank)
        lines = r.sentences(
            [dict(words=[[10, 11, "前"], [12, 12.2, "插话"], [13, 14, "后"]])], turns
        )
        self.assertEqual([l["speaker_id"] for l in lines], ["ahua", None, "ahua"])
        self.assertEqual([l["overlap"] for l in lines], [False, True, False])

    def test_concurrent(self):
        self.assertEqual(
            v.split_turns([(0, 1, "X"), (0.5, 2, "X"), (2, 3, "Y"), (4, 5, "Z")]),
            [(0, 2, "X"), (2, 3, "Y"), (4, 5, "Z")],
        )
        self.assertEqual(
            v.split_turns([(0, 5, "X"), (2, 3, "Y"), (2, 4, "Z")]),
            [(0, 2, "X"), (2, 4, None), (4, 5, "X")],
        )

    def test_context(self):
        self.assertIsNone(v.identify(self.weak, self.bank["vectors"])[0])
        rows = self.group(self.a, self.weak, None, self.a)
        self.assertEqual([row["speaker_id"] for row in rows], ["ahua"] * 4)
        self.assertEqual(
            [row["method"] for row in rows],
            ["direct", "cluster_match", "cluster_short", "direct"],
        )

    def test_conflict(self):
        rows = self.group(self.a, self.weak, None, self.a, self.b)
        self.assertEqual(
            [row["speaker_id"] for row in rows], ["ahua", None, None, "ahua", "moli"]
        )
        self.assertIsNone(self.group(self.a, None)[-1]["speaker_id"])

    def test_reject(self):
        for bad in (
            [0.22, 0, 0, 0, 0, 0, 0.97, 0],
            [0.50, 0.48, 0, 0, 0, 0, 0.72, 0],
            [0.5, 0, 0, 0, 0, 0, 0, 0.866],
        ):
            self.assertIsNone(self.group(self.a, self.a, bad)[-1]["speaker_id"])

    def test_small_gap(self):
        rows = self.group(self.a, self.a)
        rows[1]["start"] = 2.3
        self.assertEqual(r.word_match(2.05, 2.15, rows)["method"], "bridge")
        rows[1]["start"] = 2.5
        self.assertEqual(r.word_match(2.05, 2.15, rows)["method"], "gap")
        rows[1].update(start=2.3, speaker_id="moli")
        self.assertEqual(r.word_match(2.05, 2.15, rows)["method"], "gap")
        self.assertEqual(r.word_match(1.95, 2.35, rows)["method"], "change")

    def test_review_and_export(self):
        rows = self.group(self.a, self.a, self.weak, self.bank["vectors"]["chenzai"])
        rows[-1]["label"] = "B"
        rows = v.attributed(dict(model="model", rows=rows), self.bank)
        lines = r.sentences(
            [
                dict(
                    words=[
                        [0, 1, "你好"],
                        [6, 7, "测试"],
                        [9, 10, "在吗"],
                        [12, 13, "嗯"],
                    ]
                )
            ],
            rows,
        )
        counts = r.coverage(lines)
        self.assertEqual(
            [counts[k] for k in ["member", "staff", "assisted", "pending"]],
            [2, 1, 1, 1],
        )
        public = [r.public_line(x) for x in lines]
        self.assertEqual(
            [s["speaker_name"] for s in public], ["阿花", "阿花", "未知", "未知"]
        )
        self.assertTrue(all("methods" not in s for s in public))
        with tempfile.TemporaryDirectory() as folder, patch.object(playback.sp, "run"):
            page = playback.page(
                Path(folder), "x", "fake", 0, 15, lines, "test"
            ).read_text("utf8")
            self.assertIn('data-kind="extra"', page)
            self.assertIn("含辅助判断 1", page)
            self.assertIn("未定及重叠 1", page)

    def test_preset(self):
        import menu

        with (
            patch("builtins.input", side_effect=["9", "1", "", "q"]),
            patch.object(menu, "execute") as execute,
            patch.object(Path, "is_file", return_value=True),
        ):
            menu.menu()
            execute.assert_called_once_with(
                "test",
                "BV1jXCPzvEXW",
                "--page",
                "1",
                "--start",
                "3441",
                "--seconds",
                "257", "--profile", "C",
            )

    def test_full_preset_run(self):
        import migration

        event = dict(
            bvid="BV1jXCPzvEXW", collections=["8454333"], bilibili={"title": "多人"}
        )
        part = dict(page=1, cid=44205081231, duration_sec=4974)
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            with (
                patch.object(migration.a, "D", d),
                patch.object(migration, "prepare"),
                patch.object(migration.a, "download"),
                patch.object(migration, "recognize_part", return_value=[]) as worker,
                patch.object(playback, "page") as page,
            ):
                r.run([(event, part)], True, 3441, 257)
            worker.assert_called_once_with(event, part, 3441, 257)
            self.assertEqual(page.call_args.args[3:5], (3441, 257))
            self.assertTrue(
                (
                    d / "tests" / "BV1jXCPzvEXW_P1_44205081231_3441_3698_dual21.json"
                ).exists()
            )
            self.assertFalse((d / "lines").exists())


if __name__ == "__main__":
    unittest.main()
