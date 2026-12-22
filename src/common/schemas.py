"""The JSON schema Claude must answer in, built from criteria.yaml.

Used two ways:
- S3 sends it as `output_config.format`, so the API guarantees the shape.
- S6 uses it as the input schema of the agent's `record_verdict` tool.

Structured-output rules (Claude 5.5): every object needs additionalProperties
false; no minimum/maximum, so 0-4 scores are an integer enum; keep every field
required (there is a limit on optional parameters).
"""
from __future__ import annotations

from .config import criterion_names, family_names, subscore_names

VERDICTS = ["met", "not_met", "unclear"]


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props),
            "additionalProperties": False}


def verdict_schema() -> dict:
    inc, exc = criterion_names()
    criterion = _obj({
        "verdict": {"type": "string", "enum": VERDICTS},
        "quote": {"type": "string"},
        "reason": {"type": "string"},
    })
    return _obj({
        "criteria": _obj({name: criterion for name in inc + exc}),
        "knowledge_families": {"type": "array",
                               "items": {"type": "string", "enum": family_names()}},
        "knowledge_types": {"type": "array",
                            "items": {"type": "string", "enum": ["tacit", "explicit", "other"]}},
        "is_literature_review": {"type": "boolean"},
        "is_empirical_case": {"type": "boolean"},
        "subscores": _obj({s: {"type": "integer", "enum": [0, 1, 2, 3, 4]}
                           for s in subscore_names()}),
        "relevance_reason": {"type": "string"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    })


def validate(v: dict) -> list[str]:
    """Light check used on cached/agent answers (the API already enforces the schema)."""
    inc, exc = criterion_names()
    errs = [f"missing criterion {c}" for c in inc + exc if c not in v.get("criteria", {})]
    errs += [f"bad verdict {c}" for c, x in v.get("criteria", {}).items()
             if x.get("verdict") not in VERDICTS]
    errs += [f"bad subscore {s}" for s in subscore_names()
             if v.get("subscores", {}).get(s) not in range(5)]
    return errs
