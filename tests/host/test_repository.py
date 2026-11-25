# 本地 JSON 快照（T12、T13 的電腦端部分；實際斷電行為需在 Pico 測試）
import json

from storage.repository import JsonRepository, FileOps, SaveError
from helpers import make_tmpdir, rm_tree, raises, make_service, UID1


class FailingOps(FileOps):
    def __init__(self, fail_on):
        self.fail_on = fail_on

    def rename(self, src, dst):
        if self.fail_on == "rename" and src.endswith(".tmp"):
            raise OSError("simulated rename failure")
        FileOps.rename(self, src, dst)

    def write_text(self, path, text):
        if self.fail_on == "write":
            raise OSError("simulated write failure")
        FileOps.write_text(self, path, text)


def test_roundtrip_and_backup():
    d = make_tmpdir()
    try:
        repo = JsonRepository(d + "/data")
        assert repo.load() is None
        repo.save({"a": 1})
        repo.save({"a": 2})
        assert repo.load() == {"a": 2}
        assert repo.last_load_source == "main"
        assert json.loads(FileOps().read_text(repo.bak_path)) == {"a": 1}
    finally:
        rm_tree(d)


def test_fallback_to_backup_when_main_corrupt():
    d = make_tmpdir()
    try:
        repo = JsonRepository(d)
        repo.save({"a": 1})
        repo.save({"a": 2})
        FileOps().write_text(repo.path, "{not json")
        assert repo.load() == {"a": 1}
        assert repo.last_load_source == "backup"
    finally:
        rm_tree(d)


def test_crash_between_renames_recovers_previous():
    # 模擬：舊檔已改名為 .bak，新檔還在 .tmp 就斷電 → 開機讀到前一版
    d = make_tmpdir()
    try:
        repo = JsonRepository(d, fileops=FailingOps("rename"))
        FileOps().write_text(repo.path, json.dumps({"a": 1}))
        raises(SaveError, repo.save, {"a": 2})
        assert repo.load() == {"a": 1}
    finally:
        rm_tree(d)


def test_write_failure_raises():
    d = make_tmpdir()
    try:
        repo = JsonRepository(d, fileops=FailingOps("write"))
        raises(SaveError, repo.save, {"a": 1})
    finally:
        rm_tree(d)


def test_service_with_real_files_survives_restart():
    d = make_tmpdir()
    try:
        repo = JsonRepository(d + "/data")
        svc = make_service(repo)
        svc.tap(UID1)
        svc.advance_stop()
        svc.tap(UID1)
        svc2 = make_service(JsonRepository(d + "/data"))
        assert svc2.passengers()[0]["balance"] == 85
        assert len(svc2.state["transactions"]) == 3
    finally:
        rm_tree(d)


def test_service_reports_failure_when_flash_write_fails():
    d = make_tmpdir()
    try:
        ops = FailingOps(None)
        repo = JsonRepository(d, fileops=ops)
        svc = make_service(repo)
        ops.fail_on = "write"
        r = svc.topup("P001", 10, "x")
        assert r["code"] == "SAVE_FAILED"
        ops.fail_on = None
        svc2 = make_service(JsonRepository(d))
        assert svc2.passengers()[0]["balance"] == 100
    finally:
        rm_tree(d)
