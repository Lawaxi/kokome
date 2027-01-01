import os, json, subprocess, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import qwen_memory as qm
import release233 as flow
import exchange231 as x
import test_229
import archive as a


class Tests(unittest.TestCase):
    def test_scope(self):
        rows = [dict(bvid=f"BV{i:010d}", collections=["8454480"]) for i in range(3)]
        self.assertEqual(flow.select("", rows), rows)
        self.assertEqual(flow.select("8454480", rows), rows)
        self.assertEqual(flow.select("1，" + rows[2]["bvid"], rows), [rows[0], rows[2]])
        with self.assertRaises(ValueError):
            flow.select("9", rows)

    def test_retry(self):
        cmd = ["asr"]
        with patch.dict(os.environ, {"JXMN_SMALL_SHARDS": "0"}):
            with patch.object(
                subprocess, "run", side_effect=[subprocess.CalledProcessError(55, cmd), None]
            ) as f:
                qm.execute(cmd)
                self.assertEqual(f.call_count, 2)
                self.assertEqual(f.call_args.kwargs["env"]["JXMN_SMALL_SHARDS"], "1")
            with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(55, cmd)):
                with self.assertRaisesRegex(RuntimeError, "Windows 1455"):
                    qm.execute(cmd)
            with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, cmd)) as f:
                with self.assertRaises(subprocess.CalledProcessError):
                    qm.execute(cmd)
                self.assertEqual(f.call_count, 1)

    def test_stream_copy(self):
        try:
            import numpy as np
            from safetensors.numpy import save_file, load_file
        except ImportError:
            self.skipTest("optional safetensors")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "small"
            weights = {f"param{i}": np.arange(120 + i, dtype=np.float32) for i in range(5)}
            save_file(weights, base / "model.safetensors", metadata={"format": "pt"})
            qm.repack(base, out, limit=600)
            loaded = {}
            for path in out.glob("*.safetensors"):
                loaded.update(load_file(path))
            self.assertEqual(set(weights), set(loaded))
            for k, v in weights.items():
                self.assertEqual(v.tobytes(), loaded[k].tobytes())

    def test_split_sets(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(x, "BUNDLE_LIMIT", 175):
            rows = [dict(set_id=str(i), text="测试" * 10) for i in range(6)]
            x.write_bundle(Path(tmp) / "subtitles.json", iter(rows))
            paths = sorted(Path(tmp).glob("*.json"))
            self.assertGreater(len(paths), 1)
            self.assertEqual([r for p in paths for r in a.read(p)["subtitle_sets"]], rows)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        test_229.Pipeline.setUp(self)

    def worker(self, *args, **kwargs):
        return test_229.Pipeline.worker(self, *args, **kwargs)

    def test_release(self):
        with patch("builtins.input", return_value=""), patch.object(x.admin, "META", test_229.f.META):
            doc = a.read(flow.main("j"))
            self.assertEqual([i["duration_sec"] for i in doc["videos"][0]["parts"]], [10, 10])
            flow.main("10")
            with patch.object(test_229.f, "serve") as show:
                flow.main("f")
                show.assert_called_once()
            self.assertEqual(len(self.calls), 6)
            self.assertEqual(len(a.read(flow.main("u"))["subtitle_sets"]), 1)
            self.assertTrue(flow.main("e").is_dir())

    def test_inbox(self):
        with patch.object(flow, "INBOX", self.home / "exchange" / "inbox" / "videos.json"), patch(
            "builtins.input", side_effect=[""]
        ), patch.object(x.admin, "META", test_229.f.META):
            a.save(flow.INBOX, x.video_list())
            with patch.object(x, "run_jobs") as run:
                flow.main("r")
                self.assertEqual(run.call_args.kwargs["selection"][0]["bvid"], self.bv)

    def test_halt(self):
        import pipeline229 as prod

        with patch.object(prod, "process", side_effect=RuntimeError(qm.MESSAGE)):
            self.assertFalse(
                prod.batch(
                    self.items + [(dict(self.event, bvid="BV0000000001"), self.event["parts"][0])]
                )
            )
        self.assertEqual(a.read(a.D / "batch229_status.json")["pending"], ["BV0000000001"])
