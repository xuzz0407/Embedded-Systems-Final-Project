# 乘客帳戶與 UID 處理（F1）。
# 乘客資料以 dict 表示：{"id", "uid", "type", "balance"}，balance 為整數。

PASSENGER_TYPES = ("regular", "student")


def normalize_uid(raw):
    """把讀卡器回傳的 UID 轉為大寫十六進位字串。

    接受 bytes / bytearray / int 清單（每個元素 0–255）或十六進位字串。
    保留前導零與完整長度，不假設 UID 一定是 4 位元組。
    """
    if isinstance(raw, str):
        s = raw.strip().replace(":", "").replace(" ", "").upper()
        if not s or len(s) % 2 != 0:
            raise ValueError("invalid uid string")
        for ch in s:
            if ch not in "0123456789ABCDEF":
                raise ValueError("invalid uid string")
        return s
    if not raw:
        raise ValueError("empty uid")
    parts = []
    for b in raw:
        if not isinstance(b, int) or b < 0 or b > 255:
            raise ValueError("invalid uid byte")
        parts.append("%02X" % b)
    return "".join(parts)


def mask_uid(uid):
    """對外顯示時只露出最後 4 個十六進位字元，也不透露 UID 長度。"""
    return "****" + uid[-4:]


def validate_seed(seed_list):
    """檢查設定檔中的種子乘客，回傳 {id: passenger}。"""
    passengers = {}
    seen_uid = {}
    for item in seed_list:
        pid = item["id"]
        uid = normalize_uid(item["uid"])
        ptype = item["type"]
        balance = item["balance"]
        if pid in passengers:
            raise ValueError("duplicate passenger id " + pid)
        if uid in seen_uid:
            raise ValueError("duplicate uid " + uid)
        if ptype not in PASSENGER_TYPES:
            raise ValueError("unknown passenger type " + str(ptype))
        if not isinstance(balance, int) or isinstance(balance, bool) or balance < 0:
            raise ValueError("balance must be non-negative int")
        passengers[pid] = {"id": pid, "uid": uid, "type": ptype, "balance": balance}
        seen_uid[uid] = pid
    return passengers


def find_by_uid(passengers, uid):
    for p in passengers.values():
        if p["uid"] == uid:
            return p
    return None
