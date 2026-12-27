"""Optional Responses API request builder with an injected transport."""

from dataclasses import replace
import json

from .compiler import FIELDS, InputError, TOPICS, choices, keys
from .jsonio import strict_json


def openai_transport(model):
    """Construct an SDK transport for an explicitly selected model."""
    from openai import OpenAI

    client = None

    def send(request):
        nonlocal client
        if client is None:
            client = OpenAI(timeout=10.0, max_retries=0)
        return client.responses.create(model=model, **request).output_text

    return send


def adapt_profile(profile, transport):
    """Use the local profile on opt-out, transport failure or invalid evidence."""
    if not profile.enabled or not profile.allow_profile_adapter or not profile.signals["availability"]:
        return profile

    supplied = {field: sorted(profile.signals[field]) for field in FIELDS}
    properties = {
        field: {"type": "array", "items": {"type": "string", "enum": sorted(TOPICS)}}
        for field in FIELDS
    }
    # The caller supplies a model and invokes Responses API through its own
    # transport. This module owns neither credentials nor networking.
    request = {
        "store": False,
        "instructions": (
            "Select event profile signals from each supplied field. Preserve useful "
            "signals in their original field. Return an empty list when no signal applies. "
            "Never infer a signal or move it to a different field."
        ),
        "input": json.dumps(supplied),
        "text": {"format": {
            "type": "json_schema",
            "name": "edith_profile",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": properties,
                "required": list(FIELDS),
                "additionalProperties": False,
            },
        }},
    }
    try:
        raw = transport(request)
        if type(raw) is not str or len(raw) > 8192:
            raise InputError("Invalid structured profile")
        response = strict_json(raw)
        keys(response, set(FIELDS), set(FIELDS))
        extracted = {field: choices(response[field], supplied[field]) for field in FIELDS}
        return replace(profile, signals={**profile.signals, **extracted})
    except Exception:
        # Never emit provider exceptions or responses in an event package.
        return profile
