"""Offline fixtures. Network requests go only to the loopback test server."""

import contextlib, functools, http.server, tempfile, threading, unittest, subprocess
from pathlib import Path
from unittest.mock import patch
import archive as a
import unattended as u


class Download(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        stack.enter_context(patch.object(a, "D", root / "data"))
        self.b = "BV1apoVBPEec"
        self.raw = dict(
            collections=["8454333"],
            view=dict(
                bvid=self.b,
                owner=dict(mid=a.cfg["uid"], name="UP"),
                aid=1,
                title="测试(2026-04-23)（出席：云姬）",
                pubdate=1780000000,
                pages=[
                    dict(page=i, cid=100 + i, part=str(i), duration=i + 1)
                    for i in (1, 2)
                ],
            ),
        )
        a.save(a.D / "source" / (self.b + ".json"), self.raw)
        self.event = a.event(self.raw)
        stack.enter_context(patch.object(u.time, "sleep", return_value=None))
        stack.enter_context(patch.object(a, "catalog", return_value=[self.event]))
        self.listing = stack.enter_context(
            patch.object(
                a, "listing", side_effect=lambda c: [self.b] if c == "8454333" else []
            )
        )
        self.f1, self.f2 = [a.audio(self.event, p) for p in self.event["parts"]]
        self.f1.parent.mkdir(parents=True)

    def test_auto(self):
        calls = []

        def transfer(e, p):
            calls.append(p["page"])
            if len(calls) == 1:
                raise OSError("test")
            return "downloaded"

        with patch.object(a, "download", side_effect=transfer):
            self.assertTrue(u.auto())
        self.assertEqual(calls, [1, 2, 1])
        self.assertEqual(self.listing.call_count, 6)
        self.assertEqual(a.read(a.D / "auto_status.json")["download_errors"], {})

    def test_scan_failure_uses_cache(self):
        self.listing.side_effect = lambda c: (
            (_ for _ in ()).throw(RuntimeError("test")) if c == "8454333" else []
        )
        with patch.object(a, "download", return_value="cached") as transfer:
            self.assertFalse(u.auto())
            self.assertEqual(transfer.call_count, 2)
            self.assertIn("8454333", a.read(a.D / "auto_status.json")["scan_errors"])

    def test_loopback(self):
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=str(self.root)
        )
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as srv:
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                for p in self.event["parts"]:
                    sub = self.root / str(p["page"])
                    sub.mkdir()
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-v",
                            "error",
                            "-f",
                            "lavfi",
                            "-i",
                            f"sine=frequency=500:duration={p['duration_sec']}",
                            "-c:a",
                            "aac",
                            "-f",
                            "dash",
                            str(sub / "test.mpd"),
                        ],
                        check=True,
                    )
                    p["url"] = (
                        f"http://127.0.0.1:{srv.server_port}/{p['page']}/test.mpd"
                    )
                u.trial()
                self.assertTrue(self.f1.exists())
                self.assertFalse(self.f2.exists())
                self.f2.write_bytes(b"corrupt")
                self.assertTrue(u.auto())
                self.assertTrue(self.f2.exists())
                self.assertEqual(a.read(a.D / "auto_status.json")["cached"], 1)
                self.assertTrue(u.auto())
                self.assertEqual(a.read(a.D / "auto_status.json")["cached"], 2)
            finally:
                srv.shutdown()


if __name__ == "__main__":
    unittest.main()
