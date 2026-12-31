from pathlib import Path
import os
import config


def option(key, default):
    return getattr(config, key, os.getenv(key, default))


ROOT = config.ROOT
SOURCE = Path(option("STREAM_REC_ROOT", "/opt/records")).resolve()
ZONE = option("STREAM_REC_TZ", "Europe/Paris")
URL = option("STREAM_REC_URL", "http://127.0.0.1:12555/api").rstrip("/")
USER = option("STREAM_REC_USERNAME", "")
PASSWORD = option("STREAM_REC_PASSWORD", "")
WORK = ROOT / "recording_data"
OUTPUT = WORK / "output"
JOBS = WORK / "jobs"
COOKIES = Path(option("BILI_COOKIE_FILE", WORK / "cookies.json"))
AD = option(
    "BILI_AD",
    "https://live.douyin.com/724571326119\nQQ群：816590005\n微博：@见习魔女_kokome @粟原次元-office\n奇谷米APP（克拉直播）关注：@见习魔女kokome",
)
BILI_SOURCE = option("BILI_SOURCE", "https://live.douyin.com/44289664278")
