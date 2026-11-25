# 測試共用工具；同時支援 CPython + pytest 與 MicroPython unix port（run_mp.py）。
import json
import os
import time

from core.transaction import TicketingService


class Settings:
    ROUTE_ID = "R1"
    STOP_IDS = ["A", "B", "C", "D", "E"]
    FARE_TABLE = {
        "regular": {"first_segment": 15, "per_extra_segment": 5},
        "student": {"first_segment": 12, "per_extra_segment": 4},
    }
    MIN_BOARDING_BALANCE = 0
    SETTLE_PENDING_ON_TOPUP = True
    MAX_TOPUP_AMOUNT = 1000
    MAX_BALANCE = 10000
    MAX_TRANSACTIONS = 300
    MAX_REQUEST_IDS = 100
    SEED_PASSENGERS = [
        {"id": "P001", "uid": "04A1B2C3", "type": "regular", "balance": 100},
        {"id": "P002", "uid": "04112233445566", "type": "student", "balance": 100},
        {"id": "P003", "uid": "0A0B0C0D", "type": "regular", "balance": 20},
    ]


UID1 = "04A1B2C3"
UID2 = "04112233445566"  # 7 位元組 UID
UID3 = "0A0B0C0D"


class MemoryRepo:
    """記憶體版 repository；fail=True 時模擬保存失敗（T13）。"""

    def __init__(self, data=None):
        self.data = json.loads(json.dumps(data)) if data is not None else None
        self.fail = False
        self.saves = 0

    def load(self):
        return json.loads(json.dumps(self.data)) if self.data is not None else None

    def save(self, state):
        if self.fail:
            raise OSError("simulated flash write failure")
        self.data = json.loads(json.dumps(state))
        self.saves += 1


def make_service(repo=None, **overrides):
    s = Settings()
    for k in overrides:
        setattr(s, k, overrides[k])
    return TicketingService(repo or MemoryRepo(), s)


def advance_to(svc, index):
    while svc.status()["current_stop_index"] < index:
        assert svc.advance_stop()["ok"]


def raises(exc_type, fn, *args):
    try:
        fn(*args)
    except exc_type:
        return True
    raise AssertionError("expected %s" % exc_type)


_counter = [0]


def make_tmpdir():
    _counter[0] += 1
    base = "/tmp/bus_test_%d_%d" % (time.time(), _counter[0])
    try:
        import random
        base += "_%d" % random.getrandbits(16)
    except Exception:
        pass
    os.mkdir(base)
    return base


def rm_tree(path):
    try:
        names = os.listdir(path)
    except OSError:
        return
    for n in names:
        p = path + "/" + n
        try:
            os.remove(p)
        except OSError:
            rm_tree(p)
    os.rmdir(path)
