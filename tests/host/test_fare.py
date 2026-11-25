# F3 計費（T06、T07）
from core.fare import calculate_fare, FareError
from helpers import Settings, raises

FT = Settings.FARE_TABLE


def test_regular_one_segment():
    assert calculate_fare(0, 1, "regular", FT) == 15


def test_regular_three_segments():
    # A→D：15 + 5×2
    assert calculate_fare(0, 3, "regular", FT) == 25


def test_student_uses_own_table():
    # T07：相同站數、不同票種
    assert calculate_fare(0, 3, "student", FT) == 12 + 4 * 2
    assert calculate_fare(0, 3, "student", FT) != calculate_fare(0, 3, "regular", FT)


def test_same_stop_rejected():
    raises(FareError, calculate_fare, 2, 2, "regular", FT)


def test_reverse_rejected():
    raises(FareError, calculate_fare, 3, 1, "regular", FT)


def test_out_of_range_rejected():
    raises(FareError, calculate_fare, 0, 5, "regular", FT, 5)
    raises(FareError, calculate_fare, -1, 2, "regular", FT)


def test_unknown_type_rejected():
    raises(FareError, calculate_fare, 0, 1, "senior", FT)


def test_bool_index_rejected():
    raises(FareError, calculate_fare, False, True, "regular", FT)


def test_result_is_int():
    assert isinstance(calculate_fare(1, 4, "regular", FT), int)
