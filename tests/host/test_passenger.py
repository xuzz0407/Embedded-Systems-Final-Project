# F1 UID 正規化與帳戶
from core.passenger import normalize_uid, mask_uid, validate_seed, find_by_uid
from helpers import Settings, raises


def test_bytes_keep_leading_zero():
    assert normalize_uid(bytes([0x04, 0x0A, 0x00, 0xFF])) == "040A00FF"


def test_seven_byte_uid():
    assert normalize_uid([4, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66]) == "04112233445566"


def test_string_normalized():
    assert normalize_uid("04:a1:b2:c3") == "04A1B2C3"


def test_invalid_uid():
    raises(ValueError, normalize_uid, "XYZ1")
    raises(ValueError, normalize_uid, "ABC")
    raises(ValueError, normalize_uid, b"")
    raises(ValueError, normalize_uid, [256])


def test_mask():
    assert mask_uid("04A1B2C3") == "****B2C3"


def test_seed_validation():
    ps = validate_seed(Settings.SEED_PASSENGERS)
    assert sorted(ps.keys()) == ["P001", "P002", "P003"]
    assert find_by_uid(ps, "04A1B2C3")["id"] == "P001"
    assert find_by_uid(ps, "FFFFFFFF") is None


def test_seed_duplicate_uid():
    raises(ValueError, validate_seed, [
        {"id": "A", "uid": "01", "type": "regular", "balance": 0},
        {"id": "B", "uid": "01", "type": "regular", "balance": 0},
    ])


def test_seed_bad_type():
    raises(ValueError, validate_seed, [{"id": "A", "uid": "01", "type": "vip", "balance": 0}])
