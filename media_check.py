"""Read-only site diagnostic. Does not print signed URLs or fragment contents."""

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from app import app
from core import bv, Problem
import media


def check():
    parser = argparse.ArgumentParser(description="检查站内录播取流和三秒切片")
    parser.add_argument("bvid", nargs="?", default="BV1YUyPzwE3p")
    parser.add_argument("page", nargs="?", type=int, default=1)
    parser.add_argument("start", nargs="?", type=int, default=0)
    args = parser.parse_args()
    b = bv(args.bvid)
    for tool in ("ffmpeg", "ffprobe"):
        print(tool, shutil.which(tool) or "未找到")
    with app.app_context(), tempfile.TemporaryDirectory() as tmp:
        info = media.part(b, args.page)
        print(b, "P", args.page, "CID", info.get("cid"), "时长", info.get("duration_sec"), flush=True)
        if media.local(b, args.page).is_file():
            print("使用本地 MP4")
        else:
            for i, track in enumerate(media.sources(b, args.page, info)):
                with media.fetch(track, "bytes=0-63") as r:
                    print(
                        "音轨" if i else "视频",
                        r.status_code,
                        r.headers.get("Content-Range"),
                        flush=True,
                    )
        output = str(Path(tmp) / "probe.mp4")
        media.make_clip(b, args.page, info, max(args.start, 0), output, 3)
        result = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_name",
                    "-of",
                    "json",
                    output,
                ],
                timeout=12,
            )
        )
        print("切片成功", result)


if __name__ == "__main__":
    try:
        check()
    except Problem as exc:
        raise SystemExit(str(exc))
