import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import numpy as np

import archive as a
import enrollment as en
import recognize as r
import voice as v


class SixSpeakers(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        d = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.home = d / "private" / "six"
        for mod, key, x in [
            (a, "D", d),
            (r, "D", d),
            (en, "HOME", self.home),
            (en, "BANK", self.home / "bank.json"),
        ]:
            stack.enter_context(patch.object(mod, key, x))
        self.vec = dict(zip(en.NAMES, np.eye(6).tolist()))

    def test_plan(self):
        for b in list(en.SOURCES) + ["BV1234567890"]:
            f = a.D / "audio" / "排练" / f"{b}_P1_100.m4a"
            f.parent.mkdir(exist_ok=True, parents=True)
            f.touch()
        (f.parent / "BV138WU6nEKJ_P2_3456.m4a").touch()
        with (
            patch.object(en.sp, "check_output", return_value=b"3900.0"),
            patch.object(a, "get", side_effect=AssertionError),
        ):
            plan = en.plan()
        self.assertEqual(len(plan), 17 * 12)
        self.assertEqual(sum(j["length"] for j in plan), 3900 * 12)
        self.assertEqual(set(j["bvid"] for j in plan), set(en.SOURCES))

    def test_slices(self):
        dest = self.home / "clips" / "a.json"
        dest.parent.mkdir(parents=True)
        x = np.random.default_rng(2).normal(0, 0.02, 16000 * 25).astype("float32")
        rows = en.candidates(
            dict(key="x", start=0, dest=str(dest)),
            [(0, 16, "A"), (6, 9, "B"), (18, 23, "B")],
            x,
            lambda x: [1, 0],
        )
        self.assertTrue(rows)
        for row in rows:
            self.assertFalse(row["start"] < 9 and row["end"] > 6)
            self.assertTrue((dest.parent / row["clip"]).is_file())

    def fake_jobs(self):
        jobs = []
        for bv, (k,) in en.SOURCES.items():
            blocks = 1 if k == "chenzai" else 15
            for i in range(blocks):
                dest = self.home / "clips" / (bv + str(i) + ".json")
                dest.parent.mkdir(exist_ok=True, parents=True)
                rows = []
                for t in range(10, 180 if blocks == 1 else 240, 20):
                    name = f"{bv}_P1_{240 * i + t}.wav"
                    (dest.parent / name).touch()
                    rows.append(
                        dict(
                            clip=name,
                            digest=name,
                            vec=self.vec[k],
                            label=str(i % 2),
                            start=240 * i + t,
                            end=240 * i + t + 4,
                        )
                    )
                a.save(dest, dict(model="m", rows=rows))
                jobs.append(
                    dict(
                        dest=str(dest),
                        key=bv,
                        bvid=bv,
                        start=i * 240,
                        page=1,
                        offset=0,
                        duration=180 if blocks == 1 else 3600,
                    )
                )
        return jobs

    def test_distribution_and_reset(self):
        jobs = self.fake_jobs()
        old = {
            r["clip"]: "xueji"
            for j in jobs
            if j["bvid"] == "BV138WU6nEKJ"
            for r in a.read(Path(j["dest"]))["rows"][:1]
        }
        self.assertEqual(len(old), 15)
        old["bad.wav"] = None
        a.save(self.home / "labels.json", old)
        a.save(en.BANK, {"model": "old"})
        en.collect(jobs)
        doc, labels = en.load()
        self.assertEqual(labels, {})
        self.assertEqual(a.read(en.BANK), {"model": "old"})
        self.assertEqual(len(doc["groups"]), 6)
        for g in doc["groups"]:
            rows = g["rows"]
            self.assertEqual(len({r["clip"] for r in rows}), 30)
            if g["speaker"] == "chenzai":
                from collections import Counter

                self.assertEqual(
                    sorted(Counter(r["bvid"] for r in rows).values()), [5] * 6
                )
                self.assertEqual(
                    sorted(Counter(r["bvid"] for r in rows[:15]).values()),
                    [2] * 3 + [3] * 3,
                )
            else:
                self.assertEqual(
                    [int(r["time"] // 240) for r in rows[:15]], list(range(15))
                )
                self.assertEqual(len({int(r["time"] // 120) for r in rows}), 30)
        a.save(self.home / "labels.json", old)
        en.collect(jobs)
        self.assertEqual(en.load(), (doc, {}))

    def test_failed_sampling_keeps_review(self):
        jobs = self.fake_jobs()
        en.collect(jobs)
        a.save(self.home / "labels.json", {"x.wav": "xueji", "y.wav": None})
        before = en.load()
        with self.assertRaises(ValueError):
            en.collect(jobs[:5])
        self.assertEqual(before, en.load())
        save = a.save

        def fail(path, obj):
            if path.name == "labels.json":
                raise OSError("test")
            save(path, obj)

        with patch.object(a, "save", side_effect=fail), self.assertRaises(OSError):
            en.collect(jobs[1:])
        self.assertEqual(before, en.load())

    def test_short_download_is_private(self):
        bv = "BV1mYpb6XEMK"
        view = dict(bvid=bv, pages=[dict(page=1, cid=42, duration=127)])
        with (
            patch.object(a, "get", return_value=view) as api,
            patch.object(a, "download") as dl,
        ):
            files = en.fetch_short(bv)
            en.fetch_short(bv)
            api.assert_called_once()
            self.assertEqual(dl.call_args.kwargs["destination"], files[1])
            self.assertTrue(files[1].is_relative_to(self.home))
            self.assertFalse((a.D / "source").exists())

    def test_cache(self):
        import hashlib

        jobs = self.fake_jobs()
        weights = self.home / "weight.bin"
        weights.write_bytes(b"cache")
        result = Path(jobs[0]["dest"])
        doc = a.read(result)
        doc["model"] = hashlib.sha256(b"cache").hexdigest()
        a.save(result, doc)
        self.assertEqual(en.uncached(jobs[:2], weights), jobs[1:2])
        (result.parent / doc["rows"][0]["clip"]).unlink()
        self.assertEqual(en.uncached(jobs[:2], weights), jobs[:2])

    def test_sparse_short(self):
        videos = {
            str(i): [dict(time=t, clip=f"{i}-{t}") for t in range(2 if i == 0 else 12)]
            for i in range(6)
        }
        rows = en.select(videos, {k: 12 for k in videos})
        self.assertEqual(len({x["clip"] for x in rows}), 30)
        self.assertEqual(len({x["clip"].split("-")[0] for x in rows[:15]}), 6)

    def test_replacement_near_rejected_slot(self):
        en.collect(self.fake_jobs())
        for g in en.load()[0]["groups"][:2]:
            rows = g["rows"]
            labels = {r["clip"]: g["speaker"] for r in rows[:15]}
            labels[rows[14]["clip"]] = None
            _, replacement = next(en.review_order(g, labels, False))
            self.assertEqual(replacement["bvid"], rows[14]["bvid"])
            if g["speaker"] == "xueji":
                self.assertLess(abs(replacement["time"] - rows[14]["time"]), 180)

    def test_review_resume_and_build(self):
        en.collect(self.fake_jobs())
        calls = []
        audio = types.SimpleNamespace(
            PlaySound=lambda *args: calls.append(args),
            SND_FILENAME=1,
            SND_ASYNC=2,
            SND_NODEFAULT=4,
        )
        with patch.dict(sys.modules, {"winsound": audio}):
            with (
                patch("builtins.input", return_value=""),
                patch.object(en, "keypress", side_effect=["n", "y", "q"]),
            ):
                en.review()
            self.assertEqual(list(en.load()[1].values()), [None, "xueji"])
            self.assertEqual(len(calls), 6)
            self.assertEqual(calls[1::2], [(None, 0)] * 3)
            self.assertTrue(all(flags == 7 for _, flags in calls[::2]))
            with (
                patch("builtins.input", return_value=""),
                patch.object(en, "keypress", side_effect=[" "] * 89),
            ):
                en.review()
            self.assertEqual(calls[4], calls[6])
            self.assertEqual(len(calls), 2 * (3 + 89))
            doc, labels = en.load()
            self.assertEqual(len(labels), 91)
            for group in doc["groups"]:
                self.assertEqual(en.confirmed(group, labels), 15)
            en.build()
            bank = a.read(en.BANK)
            self.assertEqual(set(bank["vectors"]), set(self.vec))
            for report in bank["report"].values():
                self.assertEqual(report["correct"], 15)
            with (
                patch("builtins.input", side_effect=["r1"]),
                patch.object(en, "keypress", side_effect=["n", "n", "q"]),
            ):
                en.review()
            self.assertEqual(en.confirmed(doc["groups"][0], en.load()[1]), 14)

    def test_separate_records(self):
        self.assertEqual(
            a.parse("（臣在云）", "", "8454333")["participants"], ["yunquan"]
        )
        self.assertNotIn("yunquan", en.NAMES)
        self.assertNotIn("chenzai", a.members)
        bank = dict(model="m", vectors=self.vec)
        data = dict(
            model="m",
            rows=[
                dict(start=i, end=i + 1, label=str(i), vec=x, overlap=False)
                for i, x in enumerate([self.vec["chenzai"], self.vec["moli"], [1] * 6])
            ],
        )
        lines = r.sentences(
            [dict(words=[[0, 1, "甲"], [1, 2, "乙"], [2, 3, "丙"]])],
            v.attributed(data, bank),
        )
        self.assertEqual([l["speaker_name"] for l in lines], ["臣在", "茉莉", "未知"])
        self.assertIsNone(lines[0]["member_id"])
        self.assertEqual(lines[0]["speaker_id"], "chenzai")
        p = dict(page=1, cid=100, duration_sec=3, part_title="P1")
        e = dict(
            bvid="BV1234567890",
            collections=["8454333"],
            parts=[p],
            live=dict(type="rehearsal", participants=["yunquan"]),
            bilibili=dict(
                title="录播", pub_ts=1780000000, owner=dict(name="UP", mid=1)
            ),
        )
        path = a.D / "lines" / (a.key(e, p) + ".json")
        a.save(path, lines)
        root = r.export([e])
        self.assertEqual(a.read(path), lines)
        out = a.read(root / "events" / "BV1234567890.json")
        self.assertEqual(out["live"]["participants"], ["yunquan"])
        self.assertEqual(
            [x["speaker_name"] for x in out["parts"][0]["subtitles"]],
            ["未知", "茉莉", "未知"],
        )
        db = sqlite3.connect(root / "jxmn.sqlite")
        self.assertEqual(
            db.execute(
                "select content,speaker_name from subtitles order by id"
            ).fetchall(),
            [("甲", "未知"), ("乙", "茉莉"), ("丙", "未知")],
        )
        db.close()
        for file in root.rglob("*"):
            if file.is_file():
                for banned in ["臣在", "chenzai", "speaker_id"]:
                    self.assertNotIn(banned.encode(), file.read_bytes())


if __name__ == "__main__":
    unittest.main()
