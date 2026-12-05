"""Shared grammar for helper identities recorded by the controller and read by the guard."""
import re

RUN_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
AGENT_ID = re.compile(r"^[A-Za-z0-9_-]+$")
TASK_NAME = re.compile(r"^[A-Za-z0-9_./-]+$")
TASK_TOKEN = re.compile(r"ox_([0-9a-f]{12})(?:_[A-Za-z0-9_-]{1,64})?")
_MODEL_DATE = re.compile(r"-\d{8}$")


def model_key(model_id):
    """Comparison only: ignore case, vendor prefix, whitespace and a -YYYYMMDD snapshot date."""
    text = model_id.strip().casefold().rsplit("/", 1)[-1].strip()
    return _MODEL_DATE.sub("", text)


def normalize_effort(value):
    text = re.sub(r"[^a-z0-9]", "", value.lower())
    return {"extrahigh": "xhigh", "med": "medium"}.get(text, text)


def valid_agent_id(value):
    return isinstance(value, str) and len(value) <= 128 and AGENT_ID.fullmatch(value) is not None


def valid_task_name(value, run_id):
    return (isinstance(value, str) and len(value) <= 256 and TASK_NAME.fullmatch(value) is not None
            and (token := TASK_TOKEN.fullmatch(value.rsplit("/", 1)[-1])) is not None
            and token[1] == run_id[:12])


def abandoned_target(execution_id, run_id, platform):
    """Return the helper, '' for the legacy sentinel, or None for an ordinary execution ID."""
    if not isinstance(execution_id, str):
        return None
    sentinel, sep, target = execution_id.partition(":")
    if sentinel != "abandoned-" + run_id:
        return None
    if not sep:
        return ""
    if platform == "claude" and valid_agent_id(target) or platform == "codex" and valid_task_name(target, run_id):
        return target
    return None
