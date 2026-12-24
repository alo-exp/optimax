"""Prepare calls; never invoke tools or change orchestrator configuration.

Python API: prepare_dispatch(reservation, brief, route, capabilities).
CLI: python3 -I -B scripts/native_dispatch.py request.json, where request contains those
four named values. Prints one dispatch object; invalid input exits 2.

Capabilities must be copied from the actual installed tool schema and contain
schema_verified=True, tool, allowed_arguments, required_arguments, argument_map
(model/effort/prompt plus fork for Codex), supported_models, supported_efforts.
Optional model_aliases map exact requested IDs to supported Claude aliases. Without an alias,
the reservation's stored model id is matched to a supported model ignoring case, vendor
prefix and surrounding whitespace, and the supported member that matched is emitted.
Optional static_arguments supply other required fields. The reservation's own markers
are used, never invented: a Claude prompt starts with its brief_marker line (the
dispatch guard reads it there), and a Codex spawn carries its task_name_marker as
task_name (static task_name may only add an optional _label to it).
Direct routes require supported requested model/effort controls, not post-run
effective-setting evidence. Optional effective_model_id/effective_effort assertions
must not conflict with the reservation; the legacy effective_settings_verified
flag is accepted but does not attest execution. Preparation always records
effective_settings_verified=False and invents no effective identity. Independent
native evidence is still required for a learning receipt. Workflow stage
integration is not implemented.
"""
import copy
import json
from pathlib import Path
import re
import sys
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir; this runs too late for this module's own bytecode on import, so importers need -B first

try:
    from .run_identity import model_key, normalize_effort
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from run_identity import model_key, normalize_effort

TASK_MARKER = re.compile(r"ox_[0-9a-f]{12}")  # the dispatch guard's task token: ox_ plus 12 lowercase hex characters
TASK_LABEL = r"_[A-Za-z0-9_-]{1,64}"
RUN_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")  # the dispatch guard's run id grammar (dispatch_guard.py _RUN_ID)


def _error(message):
    return ValueError(message + "; use a supported direct-agent route with explicit model and effort")


def _string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise _error(label + " must be a nonempty string")
    return value


def _strings(value, label):
    if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
        raise _error(label + " must be a list of nonempty strings")
    if len(value) != len(set(value)):
        raise _error(label + " must contain distinct values")
    return set(value)


def _identity(reservation):
    if not isinstance(reservation, dict):
        raise _error("reservation must be an object")
    fields = ("run_id", "epoch", "platform", "role", "family", "model_id", "effort", "mode")
    result = {key: _string(reservation.get(key), key) for key in fields}
    if RUN_ID.fullmatch(result["run_id"]) is None:
        raise _error("run_id must be 1 to 64 letters, digits, underscores, dots or dashes")
    if result["platform"] not in ("codex", "claude"):
        raise _error("unsupported platform")
    if result["role"] not in ("executor", "advisor"):
        raise _error("unsupported role")
    modes = {"codex": ("direct", "codex-ultra"), "claude": ("direct", "claude-ultracode")}
    if result["mode"] not in modes[result["platform"]]:
        raise _error("unsupported mode for platform")
    return result


def _argument_schema(route, capabilities):
    if not isinstance(capabilities, dict) or capabilities.get("schema_verified") is not True:
        raise _error("a verified actual tool schema is required")
    tool = _string(capabilities.get("tool"), "tool")
    allowed = _strings(capabilities.get("allowed_arguments"), "allowed_arguments")
    required = _strings(capabilities.get("required_arguments"), "required_arguments")
    if not required <= allowed:
        raise _error("required_arguments must be allowed by the schema")
    mapping = capabilities.get("argument_map")
    if not isinstance(mapping, dict):
        raise _error("argument_map must explicitly map model, effort and prompt")
    semantics = {"model", "effort", "prompt", "fork"} if route == "codex-spawn" else {"model", "effort", "prompt"}
    if set(mapping) != semantics:
        raise _error("argument_map must explicitly map model, effort, prompt and any required fork")
    for semantic, argument in mapping.items():
        _string(argument, semantic + " argument")
    if len(set(mapping.values())) != len(mapping):
        raise _error("argument_map fields must be distinct")
    for semantic, argument in mapping.items():
        if argument not in allowed:
            raise _error(semantic + " argument is not supported by the actual schema")
    if route == "codex-spawn" and mapping != dict(model="model", effort="reasoning_effort", prompt="message", fork="fork_turns"):
        raise _error("Codex requires exact model/reasoning_effort/message/fork_turns arguments")
    if route == "codex-spawn" and "task_name" not in allowed:
        raise _error("Codex requires a task_name argument in the actual schema, which carries the task_name_marker")
    return tool, allowed, required, mapping


def _brief_marker(reservation, identity):
    """The exact marker line that the dispatch guard reads from a Claude brief for this run."""
    expected = "optimax-run: " + identity["run_id"]
    if reservation.get("brief_marker") != expected:
        raise _error("reservation brief_marker must be the exact marker line for its own run")
    return expected


def _task_name(reservation, identity, static):
    """The Codex task name: the reservation's task_name_marker, optionally followed by one _label."""
    marker = "ox_" + identity["run_id"][:12]
    if reservation.get("task_name_marker") != marker or not TASK_MARKER.fullmatch(marker):
        raise _error("reservation task_name_marker must be ox_ plus the first 12 hex characters of its run ID")
    if "task_name" not in static:
        return marker
    name = static["task_name"]
    if not isinstance(name, str) or not re.fullmatch(re.escape(marker) + "(?:" + TASK_LABEL + ")?", name):
        raise _error("static task_name must be the reservation task_name_marker, optionally followed by a _label")
    return name


def _selected_model(identity, route, capabilities):
    aliases = capabilities.get("model_aliases", {})
    if not isinstance(aliases, dict):
        raise _error("model_aliases must be an object")
    for exact, alias in aliases.items():
        _string(exact, "exact model ID")
        _string(alias, "model alias")
    if route == "codex-spawn" and aliases:
        raise _error("Codex model aliases are unsupported; exact model override is required")
    supported = _strings(capabilities.get("supported_models"), "supported_models")
    if identity["model_id"] in aliases:
        selected = aliases[identity["model_id"]]
        if selected not in supported:
            raise _error("requested model is not declared supported by the actual schema")
    elif identity["model_id"] in supported:
        selected = identity["model_id"]
    else:
        matched = [member for member in supported if model_key(member) == model_key(identity["model_id"])]
        if len(matched) != 1:
            raise _error("requested model is not declared supported by the actual schema")
        selected = matched[0]
    if identity["effort"] not in _strings(capabilities.get("supported_efforts"), "supported_efforts"):
        raise _error("requested effort is not declared supported by the actual schema")
    return selected


def prepare_dispatch(reservation, brief, route, capabilities):
    """Return route/tool/arguments/provenance, or raise ValueError with fallback.

    This is read-only preparation. schema_verified is a caller assertion about
    installed capabilities, not evidence that any native call has executed.
    """
    identity = _identity(reservation)
    _string(brief, "brief")
    routes = {"codex-spawn": "codex", "claude-agent": "claude", "claude-workflow": "claude"}
    if not isinstance(route, str) or route not in routes:
        raise _error("unsupported route")
    if route == "claude-workflow":
        raise _error("claude-workflow is unsupported: official WorkflowInput uses script, name, scriptPath, args, resumeFromRunId, title and description, not model/effort/prompt; workflow stages require separate verified host integration")
    if routes[route] != identity["platform"]:
        raise _error("route does not match reservation platform")
    tool, allowed, required, mapping = _argument_schema(route, capabilities)
    selected_model = _selected_model(identity, route, capabilities)
    if ("effective_settings_verified" in capabilities
            and type(capabilities["effective_settings_verified"]) is not bool):
        raise _error("effective_settings_verified must be a boolean when provided")
    effective_model = capabilities.get("effective_model_id")
    if effective_model is not None and not (isinstance(effective_model, str)
                                            and model_key(effective_model) == model_key(identity["model_id"])):
        raise _error("effective_model_id conflicts with reservation")
    effective_effort = capabilities.get("effective_effort")
    if effective_effort is not None and not (isinstance(effective_effort, str)
                                             and normalize_effort(effective_effort) == normalize_effort(identity["effort"])):
        raise _error("effective_effort conflicts with reservation")
    provenance = {
        "run_id": identity["run_id"], "epoch": identity["epoch"], "role": identity["role"],
        "requested_model_id": identity["model_id"], "requested_effort": identity["effort"],
        "effective_settings_verified": False,
    }
    fence = ("Root-owned leaf fence: root owns enable/off, Advisor consultation, WBS expansion, "
             "dispatch, and the runtime ledger. Do not let inherited skills trigger their own scheduler. ")
    if identity["role"] == "executor":
        fence += ("Helpers can start helpers on both hosts: reserve each nested run with prepare and pass each helper "
                  "its marker. Do the assigned task; no Advisor consultation; request scope or replan from root.")
    else:
        fence += "Provide read-only advice; no implementation, no mutations, and no recursive Advisor consultation."
    body = ("Execution reservation (preserve for the execution receipt):\n"
            + json.dumps(provenance, sort_keys=True) + "\n\n" + fence + "\n\nTask brief:\n" + brief)
    static = capabilities.get("static_arguments", {})
    if not isinstance(static, dict):
        raise _error("static_arguments must be an object")
    if not set(static) <= allowed:
        raise _error("static_arguments contain unsupported fields")
    if set(static) & set(mapping.values()):
        raise _error("static_arguments cannot override selected model, effort, prompt or fork")
    try:
        json.dumps(static, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise _error("static_arguments must be JSON values") from exc
    arguments = copy.deepcopy(static)
    arguments[mapping["model"]] = selected_model
    arguments[mapping["effort"]] = identity["effort"]
    prompt = body
    if route == "claude-agent":
        # The dispatch guard reads the marker from the first line of a Claude prompt; a Codex brief is encrypted to hooks.
        prompt = _brief_marker(reservation, identity) + "\n" + body
    arguments[mapping["prompt"]] = prompt
    if route == "codex-spawn":
        arguments["fork_turns"] = "none"
        arguments["task_name"] = _task_name(reservation, identity, static)
    if not required <= set(arguments):
        raise _error("required tool arguments are missing: " + ", ".join(sorted(required - set(arguments))))
    return dict(route=route, tool=tool, arguments=arguments, provenance=provenance)


def validate_receipt(reservation, receipt):
    """Check reported identity consistency; this does not authenticate execution.

    The caller must independently establish the effective model, effort and
    execution ID from native evidence. Durable deduplication belongs to the ledger.
    """
    identity = _identity(reservation)
    if not isinstance(receipt, dict):
        raise _error("receipt must be an object")
    expected = {
        "run_id": identity["run_id"], "epoch": identity["epoch"],
        "requested_model_id": identity["model_id"], "requested_effort": identity["effort"],
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            raise _error("receipt " + key + " does not match reservation")
    effective_model = receipt.get("effective_model_id")
    if not (isinstance(effective_model, str)
            and model_key(effective_model) == model_key(identity["model_id"])):
        raise _error("receipt effective_model_id does not match reservation")
    effective_effort = receipt.get("effective_effort")
    if not (isinstance(effective_effort, str)
            and normalize_effort(effective_effort) == normalize_effort(identity["effort"])):
        raise _error("receipt effective_effort does not match reservation")
    _string(receipt.get("execution_id"), "receipt execution_id")
    return copy.deepcopy(receipt)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "-h" in argv or "--help" in argv:
        print("usage: python3 -I -B scripts/native_dispatch.py request.json")
        return 0
    try:
        if len(argv) != 1:
            raise ValueError("usage: native_dispatch.py request.json")
        request = json.loads(Path(argv[0]).read_text(encoding="utf-8-sig"))
        if not isinstance(request, dict) or set(request) != {"reservation", "brief", "route", "capabilities"}:
            raise ValueError("request must contain exactly reservation, brief, route, capabilities")
        print(json.dumps(prepare_dispatch(**request), sort_keys=True, allow_nan=False))
        return 0
    except RecursionError:
        print("error: request is nested too deeply", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
