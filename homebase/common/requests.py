"""Reading what a request sent."""

from flask import request

from homebase.common.errors import ValidationError


def json_object() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    return data
