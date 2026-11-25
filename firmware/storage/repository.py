# 本地保存與恢復（F4）。
#
# 單一 JSON 快照，包含帳戶、進行中行程、交易、序號與 request_id 結果。
# 保存流程：
#   1. 以 json.dump 串流寫入 state.json.tmp（不先組出整份字串，降低 RAM 峰值）
#   2. 重新讀回並解析，確認內容可讀且與記憶體狀態相同
#   3. 刪除舊的 state.json.bak，把 state.json 改名為 state.json.bak
#   4. 把 state.json.tmp 改名為 state.json
# 讀取順序：state.json → state.json.bak。.tmp 可能是寫到一半的檔案，不採用。
#
# 注意：規格明訂不可假設 rename() 或 json.dump() 在任意斷電下具原子性。
# 這個流程只是「盡量可恢復」，實際斷電行為必須在 Pico 上以拔電測試驗證（T12、T13），
# 目前尚未實機測試。
#
# 檔案系統操作集中在 FileOps，測試時可替換成會失敗的版本模擬寫入錯誤。

import json
import os


class FileOps:
    """實際檔案系統操作。MicroPython 沒有 os.path，因此用 os.stat 判斷存在。"""

    def write_json(self, path, obj):
        with open(path, "w") as f:
            json.dump(obj, f)

    def read_json(self, path):
        with open(path, "r") as f:
            return json.load(f)

    def exists(self, path):
        try:
            os.stat(path)
            return True
        except OSError:
            return False

    def makedirs(self, path):
        # 只處理一層或多層目錄；MicroPython 沒有 os.makedirs。
        parts = [x for x in path.split("/") if x]
        prefix = "/" if path.startswith("/") else ""
        cur = ""
        for part in parts:
            cur = (cur + "/" + part) if cur else (prefix + part)
            if not self.exists(cur):
                os.mkdir(cur)

    def remove(self, path):
        os.remove(path)

    def rename(self, src, dst):
        os.rename(src, dst)


class SaveError(Exception):
    pass


class JsonRepository:
    def __init__(self, data_dir, name="state.json", fileops=None):
        self.ops = fileops or FileOps()
        self.data_dir = data_dir.rstrip("/") or "/"
        base = self.data_dir + "/" + name if self.data_dir != "/" else "/" + name
        self.path = base
        self.tmp_path = base + ".tmp"
        self.bak_path = base + ".bak"
        self.last_load_source = None

    def _ensure_dir(self):
        if not self.ops.exists(self.data_dir):
            self.ops.makedirs(self.data_dir)

    def _read_json(self, path):
        try:
            data = self.ops.read_json(path)
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        return data

    def load(self):
        """回傳快照 dict；沒有任何可用快照時回傳 None。"""
        for path, source in ((self.path, "main"), (self.bak_path, "backup")):
            if self.ops.exists(path):
                data = self._read_json(path)
                if data is not None:
                    self.last_load_source = source
                    return data
        self.last_load_source = None
        return None

    def save(self, state):
        """失敗時丟出 SaveError；呼叫端不得在失敗時回報交易成功。"""
        try:
            self._ensure_dir()
            self.ops.write_json(self.tmp_path, state)
            check = self._read_json(self.tmp_path)
            if check != state:
                raise SaveError("verify failed")
            check = None  # 盡早釋放讀回的副本
            if self.ops.exists(self.path):
                if self.ops.exists(self.bak_path):
                    self.ops.remove(self.bak_path)
                self.ops.rename(self.path, self.bak_path)
            self.ops.rename(self.tmp_path, self.path)
        except SaveError:
            raise
        except Exception as e:
            raise SaveError(str(e))
