#!/usr/bin/env python3
"""List-price token cost of a Claude Code transcript, and the observation sidecar.

Pure and stdlib only. Costs are the list-price equivalent of the tokens a transcript
recorded under PRICE_TABLE_VERSION; they are not a bill. Missing or unattributable
data yields status "unknown" with cost_usd None, never a zero cost.
"""
import errno
import json
import math
import os
from pathlib import Path
import re
import stat

PRICE_TABLE_VERSION = "anthropic-2026-12-04"
# USD per 1M tokens. Per model: (max prompt tokens, rates) tiers checked in order; None = no
# upper bound. A request's prompt is input + cache write + cache read tokens, and the tier is
# decided per request. Rate order: input / 5m cache write / 1h cache write / cache read / output.
PRICES = {
    "claude-opus-5-5": [(None, {"input": 4.0, "cw5m": 5.0, "cw1h": 8.0, "cr": 0.20, "out": 20.0})],
    "claude-fable-5-2": [(None, {"input": 8.0, "cw5m": 10.0, "cw1h": 16.0, "cr": 0.20, "out": 40.0})],
    "claude-sonnet-5-5": [(None, {"input": 2.0, "cw5m": 2.50, "cw1h": 4.0, "cr": 0.10, "out": 10.0})],
    "claude-haiku-5-5": [
        (100000, {"input": 0.10, "cw5m": 0.125, "cw1h": 0.20, "cr": 0.01, "out": 0.50}),
        (None, {"input": 0.50, "cw5m": 0.625, "cw1h": 1.0, "cr": 0.05, "out": 2.50}),
    ],
}
SCHEMA = "observation-1"
DEFAULT_MAX_BYTES = 64 * 1024 * 1024
SYNTHETIC_MODEL = "<synthetic>"
TOKEN_NAMES = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
_RATE_KEY = {"input": "input", "cache_write_5m": "cw5m", "cache_write_1h": "cw1h",
             "cache_read": "cr", "output": "out"}
_DATE_SUFFIX = re.compile(r"-\d{8}$")


def normalize_model(name):
    n = (name or "unknown").strip().replace("[1m]", "")
    return _DATE_SUFFIX.sub("", n)


def price_key(norm):
    """The price table key of a normalised model id: an exact match only, so claude-opus-5-50 is not Opus 5.5."""
    return norm if norm in PRICES else None


def _zero_tokens():
    return {name: 0 for name in TOKEN_NAMES}


def _int(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _non_finite(usage):
    """True when a usage value (or a cache_creation value) is an infinite or NaN number: the counts are unusable."""
    values = list(usage.values())
    if isinstance(usage.get("cache_creation"), dict):
        values += list(usage["cache_creation"].values())
    return any(isinstance(value, float) and not math.isfinite(value) for value in values)


def _token_count(usage, field):
    value = usage.get(field, 0)
    if type(value) not in (int, float) or value < 0:
        raise ValueError(f"{field} is not a non-negative token count")
    return int(value)


def _tokens_from_usage(usage):
    total_write = _token_count(usage, "cache_creation_input_tokens")
    split = usage.get("cache_creation")
    if isinstance(split, dict):
        w5 = _token_count(split, "ephemeral_5m_input_tokens")
        w1 = _token_count(split, "ephemeral_1h_input_tokens")
        w5 += max(0, total_write - w5 - w1)    # unattributed remainder is the 5m default
    else:
        w5, w1 = total_write, 0
    return {"input": _token_count(usage, "input_tokens"), "cache_write_5m": w5, "cache_write_1h": w1,
            "cache_read": _token_count(usage, "cache_read_input_tokens"),
            "output": _token_count(usage, "output_tokens")}


def _request_cost(key, tokens):
    """USD for one request of a known price key; the tier is decided by this request alone."""
    prompt = tokens["input"] + tokens["cache_write_5m"] + tokens["cache_write_1h"] + tokens["cache_read"]
    tiers = PRICES[key]
    rates = tiers[-1][1]
    for limit, tier_rates in tiers:
        if limit is None or prompt <= limit:
            rates = tier_rates
            break
    return sum(tokens[name] * rates[_RATE_KEY[name]] for name in TOKEN_NAMES) / 1e6


def _unknown(reason, tokens=None, requests=0, models=None):
    return {"status": "unknown", "reason": reason, "tokens": tokens or _zero_tokens(),
            "requests": requests, "models": models or {}, "cost_usd": None,
            "price_table": PRICE_TABLE_VERSION}


def _is_prompt(record):
    """A user record that starts a prompt segment (same rule as receipt.py)."""
    if record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary"):
        return False
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        return any(not (isinstance(item, dict) and item.get("type") == "tool_result") for item in content)
    return True


def _read_records(path, max_bytes):
    """(records, error). A malformed line is skipped; a truncated tail is expected."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(max_bytes + 1)
    except OSError as exc:
        return None, f"cannot read transcript: {exc.__class__.__name__}"
    if len(data) > max_bytes:
        return None, f"transcript is larger than {max_bytes} bytes"
    records = []
    for line in data.decode("utf-8", errors="replace").split("\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records, None


def summarize_claude_transcript(path, max_bytes=DEFAULT_MAX_BYTES):
    records, error = _read_records(path, max_bytes)
    if error:
        return _unknown(error)
    if any(r.get("type") == "user" and r.get("message") is not None and not isinstance(r.get("message"), dict)
           for r in records):
        return _unknown("a user record has no readable message")
    if sum(1 for r in records if _is_prompt(r)) > 1:
        return _unknown("resumed: the transcript holds more than one prompt segment")

    totals = _zero_tokens()
    models = {}
    seen = set()
    requests = 0
    for record in records:
        if record.get("type") != "assistant" or record.get("isApiErrorMessage"):
            continue
        message = record.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
            continue
        if message.get("model") == SYNTHETIC_MODEL:
            continue
        message_id = message.get("id")
        if message_id is not None:
            if message_id in seen:
                continue
            seen.add(message_id)
        usage = message["usage"]
        if "input_tokens" not in usage and "output_tokens" not in usage:
            return _unknown("a usage record has neither input_tokens nor output_tokens")
        if _non_finite(usage):
            return _unknown("a usage value is not a finite number")
        norm = normalize_model(message.get("model") if isinstance(message.get("model"), str) else None)
        try:
            tokens = _tokens_from_usage(usage)
        except ValueError as error:
            return _unknown(str(error))
        key = price_key(norm)
        entry = models.setdefault(norm, {"requests": 0, "tokens": _zero_tokens(),
                                         "cost_usd": 0.0 if key else None})
        entry["requests"] += 1
        requests += 1
        for name in TOKEN_NAMES:
            entry["tokens"][name] += tokens[name]
            totals[name] += tokens[name]
        if key:
            entry["cost_usd"] += _request_cost(key, tokens)
    if requests == 0:
        return _unknown("no usage records in the transcript")
    for entry in models.values():
        if entry["cost_usd"] is not None:
            entry["cost_usd"] = round(entry["cost_usd"], 9)
    if any(entry["cost_usd"] is None for entry in models.values()):
        return _unknown("a model is not in the price table: " + ", ".join(
            sorted(m for m, e in models.items() if e["cost_usd"] is None)),
            tokens=totals, requests=requests, models=models)
    return {"status": "ok", "reason": None, "tokens": totals, "requests": requests, "models": models,
            "cost_usd": round(sum(e["cost_usd"] for e in models.values()), 9),
            "price_table": PRICE_TABLE_VERSION}


_MEASURED = ("schema", "run_id", "tokens", "requests", "cost_usd", "price_table", "status", "reason")


def observation_record(run_id, summary, **context):
    """One sidecar line. `context` (platform, role, tier, budgets, ...) adds fields; it never replaces a
    measured one. With context the summary's `reason` is kept too."""
    record = {"schema": SCHEMA, "run_id": run_id, "tokens": summary["tokens"],
              "requests": summary["requests"], "cost_usd": summary["cost_usd"],
              "price_table": summary["price_table"], "status": summary["status"]}
    if context:
        clash = sorted(set(context) & set(_MEASURED))
        if clash:
            raise ValueError("observation context must not set " + ", ".join(clash))
        record["reason"] = summary.get("reason")
        record.update(context)
    return record


# Token mix assumed when pricing a token budget before the run (an estimate, never a bill): agent runs
# are mostly cache reads. A model with prompt tiers is priced at its top tier, so the estimate errs high.
ESTIMATE_MIX = {"input": 0.02, "cache_write_5m": 0.05, "cache_write_1h": 0.0, "cache_read": 0.90, "output": 0.03}


def estimate_cost(model_id, total_tokens):
    """List-price-equivalent USD of `total_tokens` spread by ESTIMATE_MIX, or None for a model with no price."""
    key = price_key(normalize_model(model_id if isinstance(model_id, str) else None))
    if key is None:
        return None
    rates = PRICES[key][-1][1]
    return round(sum(total_tokens * share * rates[_RATE_KEY[name]] for name, share in ESTIMATE_MIX.items())
                 / 1e6, 6)


_PI_TOKENS = {"input": "input", "cacheWrite": "cache_write_5m", "cacheRead": "cache_read", "output": "output"}
PI_REASON = "pi lane: tokens from the Pi session file; a gateway run has no list price"
CODEX_REASON = "codex lane: the receipt exposes no token counts, and codex usage is never priced"


def summarize_pi_session(path, max_bytes=DEFAULT_MAX_BYTES):
    """Tokens of a Pi session file (per assistant turn `usage`). Never priced: status stays unknown."""
    records, error = _read_records(path, max_bytes)
    if error:
        return _unknown(error)
    messages = [r["message"] for r in records if r.get("type") == "message" and isinstance(r.get("message"), dict)]
    if sum(1 for m in messages if m.get("role") == "user") > 1:
        return _unknown("resumed: the Pi session holds more than one user prompt")
    totals = _zero_tokens()
    requests = 0
    for message in messages:
        usage = message.get("usage")
        if message.get("role") != "assistant" or not isinstance(usage, dict) or not usage:
            continue
        requests += 1
        for field, name in _PI_TOKENS.items():
            totals[name] += _int(usage.get(field))
    if requests == 0:
        return _unknown("no usage records in the Pi session")
    return _unknown(PI_REASON, tokens=totals, requests=requests)


def _first_record(path):
    try:
        with open(path, "rb") as fh:
            line = fh.readline(1 << 20)
        record = json.loads(line.decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def summarize_usage_file(path, platform):
    """The usage summary of a run's receipt file, with `source` (claude, pi or codex). A Pi session is
    recognised by its first record; a codex lane is never priced and its receipt carries no tokens."""
    first = _first_record(path)
    if first is not None and first.get("type") == "session":
        return dict(summarize_pi_session(path), source="pi")
    if platform == "codex":
        return dict(_unknown(CODEX_REASON), source="codex")
    return dict(summarize_claude_transcript(path), source="claude")


def append_sidecar(path, record):
    """Append one JSON line with a single write, then fsync. A new sidecar is created private (0o600). A symbolic
    link (or any non-regular file) at `path` is refused with OSError: O_NOFOLLOW where the system has it, and an
    lstat check before the open elsewhere."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
    if os.path.islink(path):
        raise OSError(errno.ELOOP, "the usage sidecar must not be a symbolic link", str(path))
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_BINARY", 0), 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "the usage sidecar must be a regular file", str(path))
        if info.st_size:
            os.lseek(fd, info.st_size - 1, os.SEEK_SET)
            if os.read(fd, 1) != b"\n":      # a crashed earlier write left a partial line
                line = "\n" + line
        os.write(fd, line.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def latest_observations(records):
    """Keep the last observation per run_id, in sidecar order (records without a string ID are left alone)."""
    seen = set()
    latest = []
    for record in reversed(records):
        run_id = record.get("run_id")
        if isinstance(run_id, str):
            if run_id in seen:
                continue
            seen.add(run_id)
        latest.append(record)
    latest.reverse()
    return latest


def read_sidecar(path):
    """Latest parsed observations in order; unparsable lines (e.g. a truncated tail) are skipped."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    records = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return latest_observations(records)
