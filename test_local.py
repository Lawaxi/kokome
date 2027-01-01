import tempfile, unittest, sqlite3, subprocess
from pathlib import Path
from unittest.mock import patch
import archive as a, recognize as r, voice as v


class Migration(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.d = Path(root.name)
        for mod, k, val in [
            (a, "D", self.d),
            (r, "D", self.d),
            (v, "V", self.d),
            (v, "BANK", self.d / "bank.json"),
        ]:
            p = patch.object(mod, k, val)
            p.start()
            self.addCleanup(p.stop)
        self.b = "BV1234567890"
        self.raw = dict(
            collections=["8454333"],
            view=dict(
                bvid=self.b,
                title="见习魔女kokome直播(2026-04-23) 【magic茉表演】（千茉等）",
                owner=dict(name="UP", mid=a.cfg["uid"]),
                aid=1,
                desc="简介\nMC：测试\n其他",
                pubdate=1780000000,
                pages=[
                    dict(page=i, cid=i + 20, duration=30, part=str(i)) for i in [1, 2]
                ],
            ),
        )

    def test_title(self):
        m = a.event(self.raw)["live"]
        self.assertEqual(
            [m["participants"], m["special_events"], m["date"], m["mc_topic"]],
            [["qianqian", "moli", "dengdeng"], ["magic茉表演"], "2026-04-23", "测试"],
        )
        self.assertIsNone(m["start_time"])
        self.assertEqual(
            a.parse("（云姬）", "", "8552325")["participants"], ["yunquan", "xueji"]
        )
        self.assertIsNone(a.parse("", "", "8454333")["mc_topic"])
        self.assertEqual(a.parse("", "", "8454480")["host"], "ahua")

    def test_attendance_contains(self):
        for note, expected in [
            ("出席：千茉等", ["qianqian", "moli", "dengdeng"]),
            ("茉等在", ["moli", "dengdeng"]),
            ("等在", ["dengdeng"]),
            ("在头", None),
            ("云", ["yunquan"]),
            ("出席：茉云云姬在", ["moli", "yunquan", "xueji"]),
            ("千千、阿花和血姬，等等在", ["qianqian", "ahua", "xueji", "dengdeng"]),
            ("其他字花千花", ["ahua", "qianqian"]),
        ]:
            with self.subTest(note=note):
                meta = a.parse(
                    "见习魔女(2026-04-23)【magic茉表演】（" + note + "）", "", "8454333"
                )
                self.assertEqual(meta["participants"], expected)
                self.assertEqual(meta["warnings"], [])
        self.assertEqual(
            a.parse("（茉在）", "", "8454480")["participants"], ["ahua", "moli"]
        )

    def test_refresh(self):
        with patch.object(a, "get", return_value=self.raw["view"]):
            a.register(self.b, "8454333")
            a.save(self.d / "edits" / f"{self.b}.json", dict(mc_topic="校对"))
            e = a.register(self.b, "8552325", True)
            self.assertEqual(e["live"]["mc_topic"], "校对")
            self.assertEqual(len(a.catalog()), 1)

    def test_pages(self):
        with patch.object(
            a,
            "get",
            side_effect=[
                dict(page=dict(total=2), archives=[dict(bvid=i)]) for i in "ab"
            ],
        ):
            self.assertEqual(list(a.listing("8454333")), ["a", "b"])

    def test_split(self):
        turns = [
            dict(
                start=i,
                end=i + 1,
                label=str(i),
                overlap=i == 2,
                speaker_id=k,
                score=0.8,
            )
            for i, k in enumerate(["ahua", "moli", "moli"])
        ]
        lines = r.sentences(
            [dict(words=[[0, 1, "一"], [1, 2, "二"], [2, 3, "三"]])], turns
        )
        self.assertEqual([x["speaker_name"] for x in lines], ["阿花", "茉莉", "未知"])

    def test_bank(self):
        vectors = {"moli": [1, 0], "ahua": [0, 1]}
        self.assertIsNone(v.identify([1, 1], vectors)[0])
        self.assertEqual(v.identify([1, 0], vectors)[0], "moli")

    def test_sqlite(self):
        e = a.event(self.raw)
        for p in e["parts"]:
            a.save(
                self.d / "lines" / (a.key(e, p) + ".json"),
                [
                    dict(
                        start_sec=1.2,
                        end_sec=3,
                        content="魔女排练",
                        speaker_name="茉莉",
                        speaker_conf=0.8,
                    )
                ],
            )
        root = r.export([e])
        db = sqlite3.connect(root / "jxmn.sqlite")
        self.assertEqual(
            db.execute(
                "SELECT count(*) FROM subtitles_fts WHERE subtitles_fts MATCH '魔 女'"
            ).fetchone()[0],
            2,
        )
        self.assertEqual(
            db.execute("SELECT sum(line_count) FROM videos").fetchone()[0], 2
        )
        db.close()

    def test_joint(self):
        from playback import page

        f = self.d / "temp.m4a"
        subprocess.check_call(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=340:duration=2",
                str(f),
            ]
        )
        rows = r.sentences([dict(words=[[1, 1.5, "<测试>"]])], [])
        text = page(self.d, "play", f, 1, 1, rows, "mock").read_text("utf8")
        self.assertIn("&lt;测试&gt;", text)
        self.assertTrue((self.d / "play.mp3").stat().st_size > 100)

    def test_audio(self):
        f = self.d / "temp.m4a"
        subprocess.check_call(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=340:duration=2",
                str(f),
            ]
        )
        a.validate_audio(f, dict(duration_sec=2))
        self.assertEqual(len(a.pcm(f, 0.5, 1)), 16000)


if __name__ == "__main__":
    unittest.main()
