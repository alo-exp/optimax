"""Copy a real host record file into a sanitised receipt fixture.

Usage: python3 -I -B sanitize.py claude|codex SOURCE DEST

Keeps the record structure that tests/test_receipt.py and scripts/receipt.py rely
on (record types, ids, model/effort fields, completion markers) and strips prompts,
tool inputs and outputs, thinking, paths and account identifiers. Unknown record
types are reduced to their type so the parser still sees them as noise.
"""
import json
from pathlib import Path
import sys

REDACTED = "[redacted]"
# Host-written markers that are part of the record format, not user content.
HOST_MARKERS = {"[Request interrupted by user]", "[Request interrupted by user for tool use]"}

CLAUDE_KEYS = (
    "type", "subtype", "uuid", "parentUuid", "isSidechain", "isMeta", "isCompactSummary",
    "isApiErrorMessage", "promptId", "agentId", "sessionId", "timestamp", "version", "origin",
    "effort", "perTurnEffort", "requestedModel", "madeBy", "entrypoint", "userType",
)
CLAUDE_KEEP_TYPES = {"user", "assistant", "system"}


def _claude_content(content):
    if isinstance(content, str):
        return content if content in HOST_MARKERS else REDACTED
    if not isinstance(content, list):
        return REDACTED
    items = []
    for item in content:
        kind = item.get("type") if isinstance(item, dict) else None
        if kind == "text":
            text = item.get("text")
            items.append({"type": "text", "text": text if text in HOST_MARKERS else REDACTED})
        elif kind == "tool_use":
            items.append({"type": "tool_use", "id": item.get("id"), "name": item.get("name"), "input": {}})
        elif kind == "tool_result":
            items.append({"type": "tool_result", "tool_use_id": item.get("tool_use_id"), "content": REDACTED})
        elif kind == "thinking":
            items.append({"type": "thinking", "thinking": "", "signature": ""})
        else:
            items.append({"type": kind})
    return items


def claude_record(record):
    kind = record.get("type")
    if kind not in CLAUDE_KEEP_TYPES:
        return {"type": kind, "sessionId": record.get("sessionId"), "agentId": record.get("agentId")}
    out = {key: record[key] for key in CLAUDE_KEYS if key in record}
    if "cwd" in record:
        out["cwd"] = "/fixture/project"
    message = record.get("message")
    if isinstance(message, dict):
        kept = {key: message[key] for key in ("role", "model", "id", "type", "stop_reason") if key in message}
        kept["content"] = _claude_content(message.get("content"))
        out["message"] = kept
    return out


def claude_meta(meta):
    out = dict(meta)
    if "description" in out:
        out["description"] = REDACTED
    return out


def _subset(mapping, keys):
    return {key: mapping[key] for key in keys if isinstance(mapping, dict) and key in mapping}


def codex_record(record):
    kind = record.get("type")
    payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
    out = _subset(record, ("timestamp", "ordinal", "type"))
    if kind == "session_meta":
        kept = _subset(payload, ("session_id", "id", "parent_thread_id", "timestamp", "originator",
                                 "cli_version", "thread_source", "agent_nickname", "agent_path",
                                 "agent_role", "model_provider", "multi_agent_version"))
        source = payload.get("source")
        if isinstance(source, dict) and isinstance(source.get("subagent"), dict):
            spawn = source["subagent"].get("thread_spawn")
            kept["source"] = {"subagent": {"thread_spawn": _subset(spawn, (
                "parent_thread_id", "depth", "agent_path", "agent_nickname", "agent_role"))}}
        elif source is not None:
            kept["source"] = source if isinstance(source, str) else REDACTED
        kept["cwd"] = "/fixture/project"
        out["payload"] = kept
    elif kind == "turn_context":
        out["payload"] = _subset(payload, ("turn_id", "root_turn_id", "model", "effort", "summary",
                                           "approval_policy", "multi_agent_version"))
    elif kind == "event_msg":
        event = payload.get("type")
        if event == "thread_settings_applied":
            out["payload"] = {"type": event, "thread_id": payload.get("thread_id"),
                              "thread_settings": _subset(payload.get("thread_settings"),
                                                         ("model", "reasoning_effort"))}
        elif event in ("task_started", "task_complete", "turn_aborted"):
            kept = _subset(payload, ("type", "turn_id", "root_turn_id", "started_at", "completed_at", "reason"))
            if "last_agent_message" in payload:
                kept["last_agent_message"] = REDACTED
            out["payload"] = kept
        else:
            out["payload"] = {"type": event}
    else:
        out["payload"] = {"type": payload.get("type")}
    return out


def main(argv):
    kind, source, dest = argv
    source, dest = Path(source), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.name.endswith(".meta.json"):
        dest.write_text(json.dumps(claude_meta(json.loads(source.read_text()))) + "\n")
        return 0
    convert = claude_record if kind == "claude" else codex_record
    lines = []
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.strip():
            lines.append(json.dumps(convert(json.loads(line)), separators=(",", ":")))
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
