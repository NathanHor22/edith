"""Strict JSON parsing shared by the CLI and structured profile adapter."""

import json


def strict_json(raw):
    def unique_object(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("Invalid JSON constant")

    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
