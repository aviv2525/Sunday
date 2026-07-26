import math
from decimal import Decimal


def to_dynamo(value):
    """Recursively convert a Python value into a DynamoDB-safe representation.

    float -> Decimal (finite values only; NaN/Infinity are rejected).
    bool/int/str/None pass through unchanged (bool is checked before float/int
    so it is never mistaken for a number).
    dict/list/tuple are converted element-wise, preserving their container type.
    """
    if isinstance(value, bool):
        return value

    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(
                f"Cannot serialize non-finite float for DynamoDB: {value!r}"
            )
        return Decimal(str(value))

    if isinstance(value, dict):
        return {key: to_dynamo(item) for key, item in value.items()}

    if isinstance(value, list):
        return [to_dynamo(item) for item in value]

    if isinstance(value, tuple):
        return tuple(to_dynamo(item) for item in value)

    return value


def from_dynamo(value):
    """Recursively convert a DynamoDB item back into JSON-compatible Python values.

    Decimal -> int when the value is whole, float otherwise (non-finite Decimals
    are rejected, mirroring to_dynamo's guard).
    bool/str/None pass through unchanged (bool is checked before Decimal so it is
    never mistaken for a number).
    dict/list/tuple are converted element-wise, preserving their container type.
    """
    if isinstance(value, bool):
        return value

    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Cannot deserialize non-finite Decimal: {value!r}")
        if value % 1 == 0:
            return int(value)
        return float(value)

    if isinstance(value, dict):
        return {key: from_dynamo(item) for key, item in value.items()}

    if isinstance(value, list):
        return [from_dynamo(item) for item in value]

    if isinstance(value, tuple):
        return tuple(from_dynamo(item) for item in value)

    return value
