from decimal import Decimal

import pytest

from utils.dynamo_serialization import from_dynamo, to_dynamo


# ---------------------------------------------------------------------------
# to_dynamo: Python -> DynamoDB-safe
# ---------------------------------------------------------------------------

def test_simple_float_conversion():
    assert to_dynamo(83.9) == Decimal("83.9")


def test_int_passes_through_unchanged():
    result = to_dynamo(42)
    assert result == 42
    assert isinstance(result, int)


def test_bool_is_not_converted_to_int():
    assert to_dynamo(True) is True
    assert to_dynamo(False) is False
    assert isinstance(to_dynamo(True), bool)


def test_none_and_str_pass_through():
    assert to_dynamo(None) is None
    assert to_dynamo("active") == "active"


def test_nested_dict_conversion():
    data = {"score": 83.9, "meta": {"confidence": 0.95, "active": True}}
    result = to_dynamo(data)

    assert result == {
        "score": Decimal("83.9"),
        "meta": {"confidence": Decimal("0.95"), "active": True},
    }
    assert isinstance(result["meta"]["active"], bool)


def test_nested_list_conversion():
    data = [1, 2.5, "x", True, None]
    result = to_dynamo(data)

    assert result == [1, Decimal("2.5"), "x", True, None]
    assert isinstance(result[0], int)
    assert isinstance(result[3], bool)


def test_tuple_conversion_preserves_tuple_type():
    result = to_dynamo((1.5, 2.5))

    assert isinstance(result, tuple)
    assert result == (Decimal("1.5"), Decimal("2.5"))


def test_nan_is_rejected():
    with pytest.raises(ValueError):
        to_dynamo(float("nan"))


def test_infinity_is_rejected():
    with pytest.raises(ValueError):
        to_dynamo(float("inf"))
    with pytest.raises(ValueError):
        to_dynamo(float("-inf"))


def test_nan_nested_in_dict_is_rejected():
    with pytest.raises(ValueError):
        to_dynamo({"score": float("nan")})


# ---------------------------------------------------------------------------
# from_dynamo: DynamoDB -> JSON-compatible Python
# ---------------------------------------------------------------------------

def test_whole_decimal_becomes_int():
    result = from_dynamo(Decimal("84"))
    assert result == 84
    assert isinstance(result, int)


def test_fractional_decimal_becomes_float():
    result = from_dynamo(Decimal("83.9"))
    assert result == pytest.approx(83.9)
    assert isinstance(result, float)


def test_bool_passes_through_on_read():
    assert from_dynamo(True) is True
    assert isinstance(from_dynamo(True), bool)


def test_none_and_str_pass_through_on_read():
    assert from_dynamo(None) is None
    assert from_dynamo("active") == "active"


def test_nested_structures_from_dynamo():
    data = {"scores": [Decimal("1"), Decimal("2.5")], "active": True, "name": "Lior"}
    result = from_dynamo(data)

    assert result == {"scores": [1, 2.5], "active": True, "name": "Lior"}
    assert isinstance(result["scores"][0], int)
    assert isinstance(result["scores"][1], float)


# ---------------------------------------------------------------------------
# Round trip
# ---------------------------------------------------------------------------

def test_round_trip_digital_twin_item():
    original = {
        "employee_id": 101,
        "full_name": "Lior Klein",
        "status": "active",
        "is_manager": True,
        "sales_readiness_score": 83.9,
        "customer_service_score": 85.1,
        "overall_twin_score": 84.4,
        "profile_confidence": 0.95,
        "completed_shifts_total": 101,
        "category_scores": {
            "reliability": 82.8,
            "teamwork": 79.5,
        },
        "recent_question_ids": ["Q01", "Q02", "Q03"],
        "notes": None,
    }

    written = to_dynamo(original)
    read_back = from_dynamo(written)

    assert read_back["employee_id"] == 101
    assert isinstance(read_back["employee_id"], int)

    assert read_back["full_name"] == "Lior Klein"
    assert read_back["is_manager"] is True

    assert read_back["sales_readiness_score"] == pytest.approx(83.9)
    assert isinstance(read_back["sales_readiness_score"], float)

    assert read_back["category_scores"]["reliability"] == pytest.approx(82.8)
    assert isinstance(read_back["category_scores"]["teamwork"], float)

    assert read_back["recent_question_ids"] == ["Q01", "Q02", "Q03"]
    assert read_back["notes"] is None
