import os

NAMES = {
    "ahua": "阿花",
    "dengdeng": "等等",
    "moli": "茉莉",
    "qianqian": "千千",
    "xueji": "血姬",
    "chenzai": "臣在",
}
if os.getenv("JXMN_CAMERA_WORKER") == "1":
    NAMES["camera"] = "摄像头"
LOCAL = {"camera", "chenzai"}
