"""Explicit protocol choices; a passing profile is not another contract's pass."""

from .client import CALL_SECONDS, RUN_SECONDS


DEFAULT_PROFILE = "text-v1"
PROFILE_SETTINGS = {
    "text-v1": {
        "run_seconds": RUN_SECONDS,
        "call_seconds": CALL_SECONDS,
        "description": "The optional-text YAML suite with fifteen cases, including five shared robustness checks.",
    },
    "companion-survey-v1": {
        "run_seconds": 120,
        "call_seconds": 20,
        "description": (
            "The companion's observed survey image/video and fixed audio protocol. "
            "This profile does not establish optional-text YAML conformance."
        ),
    },
}


def cases_for_profile(profile):
    if profile == "text-v1":
        from .cases import CASES
        return CASES
    if profile == "companion-survey-v1":
        from .companion_cases import COMPANION_CASES
        return COMPANION_CASES
    raise ValueError("Unknown tester profile.")
