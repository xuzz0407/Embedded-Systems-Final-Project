# 熱點備援判斷（連不上熱點一段時間後改開 AP）
from drivers.netpolicy import FallbackPolicy, ap_password_ok
from drivers.display import idle_lines, MAX_COLS
from helpers import make_service


def test_fallback_after_timeout_once():
    p = FallbackPolicy(after_ms=30000)
    assert not p.update(False, 0)
    assert not p.update(False, 29999)
    assert p.update(False, 30000)
    assert not p.update(False, 60000)     # 只觸發一次
    assert p.fallen


def test_connection_resets_timer():
    p = FallbackPolicy(after_ms=30000)
    p.update(False, 0)
    p.update(True, 20000)                 # 中途連上
    assert not p.update(False, 40000)
    assert not p.update(False, 69999)
    assert p.update(False, 70000)


def test_disabled_without_password():
    p = FallbackPolicy(after_ms=1000, enabled=False)
    assert not p.update(False, 0) and not p.update(False, 999999)
    assert not ap_password_ok("") and not ap_password_ok("1234567") and not ap_password_ok(None)
    assert ap_password_ok("12345678")


def test_oled_shows_ap_ip():
    lines = idle_lines(make_service().status(), "AP 192.168.4.1")
    assert "AP 192.168.4.1" in lines and all(len(x) <= MAX_COLS for x in lines)
