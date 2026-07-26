"""Small shared helpers used by the repository modules.

Deliberately not a base class — repositories compose these plain functions
instead of inheriting shared behavior, since the repositories differ enough
(key schemas, id types) that a base class would add indirection without
removing much real duplication.
"""
from utils.dynamo_serialization import to_dynamo


def build_set_update(fields):
    """Build UpdateExpression/ExpressionAttributeNames/ExpressionAttributeValues
    for a plain SET-only update from a flat dict of fields.
    """
    if not fields:
        raise ValueError("fields must be a non-empty dict")

    update_expression_parts = []
    expression_attribute_names = {}
    expression_attribute_values = {}

    for index, (key, value) in enumerate(fields.items()):
        name_placeholder = f"#f{index}"
        value_placeholder = f":v{index}"
        update_expression_parts.append(f"{name_placeholder} = {value_placeholder}")
        expression_attribute_names[name_placeholder] = key
        expression_attribute_values[value_placeholder] = to_dynamo(value)

    update_expression = "SET " + ", ".join(update_expression_parts)
    return update_expression, expression_attribute_names, expression_attribute_values
