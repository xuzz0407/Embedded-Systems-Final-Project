# 架構約定：core/、storage/、web/api.py 不得 import 裝置專用模組，才能在電腦端測試。
import os

FORBIDDEN = ("import machine", "from machine", "import network", "from network", "import framebuf")


def _firmware_dir():
    import core
    f = core.__file__
    return f[:f.rfind("/core/")] if "/core/" in f else f.rsplit("/", 2)[0]


def _check(path):
    with open(path) as fh:
        lines = fh.read().split("\n")
    for line in lines:
        code = line.strip()
        for bad in FORBIDDEN:
            assert not code.startswith(bad), "%s contains %r" % (path, bad)


def test_core_storage_web_api_are_hardware_free():
    base = _firmware_dir()
    for sub in ("core", "storage"):
        for name in os.listdir(base + "/" + sub):
            if name.endswith(".py"):
                _check(base + "/" + sub + "/" + name)
    _check(base + "/web/api.py")
