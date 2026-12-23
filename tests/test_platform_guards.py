"""Platform guards: a test must skip, adapt or prove itself on a host that is not POSIX, never error and never pass vacuously.

Two parts. The simulations run each affected test alone, once under a Windows-like host (the host check reports "nt", no
symbolic link can be made, the production code prints the Windows command form) and once under a host where the fake `git`
cannot be started (a negative assertion that nothing ran must then not pass, because its positive control has to fail).
The static checks walk every test file for the same class of assumption, because a simulation cannot reach a test that
starts a child process or reads os.name at import time.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import ast
import builtins
import importlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# Other lanes own these files; the checks below do not read them.
OTHER_LANES = ("test_path_identity.py", "test_stack_hosts.py", "test_stack_toml.py")
OTHER_LANE_PREFIX = "\0"  # no prefix is skipped: test_stack_install/cli/probe/runtime are checked


def hostcase():
    return sys.modules.get("_hostcase") or importlib.import_module("_hostcase") if (HERE / "_hostcase.py").exists() else None


def run_isolated(module, cls, method, windows=False, git_fails=False, no_git=False, long_path=False,
                 spaced_checkout=False):
    """Run one test alone. windows: Windows-like host. git_fails: starting `git` raises OSError.

    no_git: `shutil.which` finds no git. long_path: creating a path over 260 characters raises
    winerror 206 (a Windows host without long-path support), and the target module's `os.name`
    reads "nt" so its own winerror branch is the one taken; the rest of the harness keeps the
    real host flavour (pathlib chose it at import), as on the real Windows path.
    spaced_checkout: `activation.__file__` reads as a path whose folder holds a space, read at
    call time by the production code, so printed script paths are single quoted words with a
    space inside; the folders above it keep the real names, so `Path(__file__).parents[2]` still
    finds the real sibling trees (the writer runtime) exactly as in a really spaced checkout.
    """
    mod = importlib.import_module(module)
    case = getattr(mod, cls)(method)
    result = unittest.TestResult()
    patches = []
    helper = hostcase()
    real_popen = subprocess.Popen
    real_which = shutil.which
    real_mkdir = Path.mkdir

    def refuse_git(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        if isinstance(argv, (list, tuple)) and argv and os.path.basename(str(argv[0])) in ("git", "git.exe"):
            raise OSError("git cannot be started")
        return real_popen(*args, **kwargs)

    def refuse_link(*args, **kwargs):
        raise OSError("symlinks unavailable")

    def refuse_git_lookup(name, *args, **kwargs):
        return None if name in ("git", "git.exe") else real_which(name, *args, **kwargs)

    def refuse_long_mkdir(self, *args, **kwargs):
        if len(str(self)) > 260:
            error = OSError("The filename or extension is too long.")
            error.winerror = 206
            raise error
        return real_mkdir(self, *args, **kwargs)

    if windows:
        if helper is not None:
            patches.append(mock.patch.object(helper, "is_windows", return_value=True))
        patches.append(mock.patch.object(os, "symlink", refuse_link))
        patches.append(mock.patch.object(Path, "symlink_to", refuse_link))
        patches.append(mock.patch.object(importlib.import_module("test_activation").activation, "_WINDOWS", True))
    if git_fails:
        patches.append(mock.patch.object(subprocess, "Popen", refuse_git))
    if no_git:
        patches.append(mock.patch.object(shutil, "which", refuse_git_lookup))
    if spaced_checkout:
        # No file operations: the patch only changes the string printed paths are built from.
        activation_module = importlib.import_module("test_activation").activation
        spaced_file = (Path(activation_module.__file__).resolve().parents[2]
                       / "spaced checkout" / "scripts" / "activation.py")
        patches.append(mock.patch.object(activation_module, "__file__", str(spaced_file)))
    if long_path:
        patches.append(mock.patch.object(Path, "mkdir", refuse_long_mkdir))
        if hasattr(mod, "os"):
            fake_os = types.SimpleNamespace(**vars(os))
            fake_os.name = "nt"
            patches.append(mock.patch.object(mod, "os", fake_os))
    for patch in patches:
        patch.start()
    try:
        unittest.TestSuite([case]).run(result)  # a suite also runs setUpClass
    finally:
        for patch in reversed(patches):
            patch.stop()
    return result


def outcome(result):
    if result.errors:
        return "error: " + result.errors[0][1].strip().splitlines()[-1]
    if result.failures:
        return "failure: " + result.failures[0][1].strip().splitlines()[-1]
    if result.skipped:
        return "skipped"
    return "passed"


# --- tests that need a POSIX shell script as the fake git (skipped on Windows)
FAKE_GIT = (
    ("test_activation_user", "DetectedUserTests", "test_git_github_user_is_a_candidate_and_matches_an_existing_ledger"),
    ("test_activation_user", "DetectedUserTests", "test_the_guard_form_never_starts_git"),
    ("test_activation_user", "DetectedUserTests", "test_glab_is_the_last_candidate_and_ineligible_after_a_git_timeout"),
    ("test_activation_user", "HookUserTests", "test_the_source_is_named_in_plain_words"),
    ("test_activation_user", "HookUserTests",
     "test_nothing_is_resolved_and_no_process_starts_when_the_hook_has_nothing_to_say"),
    ("test_activation_user", "HookUserTests", "test_a_slow_git_costs_the_hook_at_most_its_half_second_budget"),
    ("test_activation_user", "HookUserTests", "test_git_is_still_consulted_for_matching_when_gh_names_a_user"),
    ("test_identity", "DetectTests", "test_order_is_gh_active_then_other_gh_accounts_then_git_then_glab"),
    ("test_identity", "DetectTests", "test_the_same_id_from_two_sources_is_listed_once_case_insensitively"),
    ("test_identity", "DetectTests", "test_git_is_the_fallback_when_gh_has_no_user"),
    ("test_dispatch_guard", "UserIdHintTests", "test_the_guard_never_starts_a_process_to_find_an_id"),
)
# --- tests that run a POSIX shell or a shell-script fixture, or make a path Windows forbids (skipped on Windows)
POSIX_ONLY = (
    ("test_activation", "StackManifestCrossCheckTests", "test_a_manifest_written_by_the_runtime_is_accepted_by_the_hook"),
    ("test_activation", "ReleaseFixTests", "test_status_command_is_shell_safe_for_a_hostile_root"),
    ("test_activation", "HookOutputTests", "test_control_character_root_path_uses_placeholder"),
    ("test_activation", "ReviewFixTests", "test_gitignore_mode_preserved_on_append"),
    ("test_dispatch_guard", "ClaudeUnscoredTests", "test_quoting_survives_hostile_paths"),
    ("test_dispatch_guard", "CloudBranchGuardTests", "test_command_quotes_user_session_and_root"),
    ("test_dispatch_guard", "PlatformAndSelfTestTests", "test_selftest_names_the_running_side_install_not_the_environment"),
    ("test_performance_controller", "TemplateTests", "test_a_filled_template_runs_as_written_in_a_shell"),
    ("test_performance_user", "OneLineJsonTemplatesTests", "test_a_filled_json_template_runs_as_written"),
    ("test_doc_commands", "SessionPolicySnippetTests",
     "test_the_session_policy_example_is_a_shell_block_that_runs_isolated_without_bytecode"),
)
# --- tests that make a symbolic link (skipped when none can be made)
SYMLINKS = (
    ("test_activation", "InvalidPrefTests", "test_symlink_pref_to_outside_is_not_followed_for_missing_target"),
    ("test_activation", "TeamTests", "test_symlinked_team_file_or_directory_has_no_effect"),
    ("test_activation", "PrimaryRootTests", "test_non_repo_falls_back_to_resolved_path"),
    ("test_activation", "ReviewFixTests", "test_symlinked_or_non_directory_project_dir_refused"),
    ("test_activation", "ReviewFixTests", "test_gitignore_warning_when_line_cannot_be_ensured"),
    ("test_activation", "ReviewFixTests", "test_check_target_validates_without_writing"),
    ("test_activation", "SecondRoundTests", "test_symlinked_git_optimax_refused"),
    ("test_activation", "LedgerAncestorTests", "test_target_inside_own_ledger_directory_is_refused_even_through_alias"),
    ("test_activation_user", "SessionHolderUserTests", "test_neither_holder_scan_follows_a_directory_or_ledger_link"),
    ("test_instruction_audit", "InstructionAuditTests", "test_symlink_candidate_is_not_read"),
    ("test_instruction_audit", "InstructionAuditTests",
     "test_p3_c2r1_02_a_symlinked_claude_directory_is_followed_like_the_working_directory"),
    ("test_instruction_audit", "InstructionAuditTests",
     "test_p3_c2r1_02_a_symlinked_codex_directory_is_followed_like_the_working_directory"),
    ("test_instruction_audit", "InstructionAuditTests",
     "test_p3_c2r1_02_a_symlinked_candidate_file_is_refused_with_a_plain_gap"),
    ("test_instruction_audit", "InstructionAuditTests", "test_no_nofollow_never_reads_replaced_symlink_target"),
    ("test_instruction_audit", "InstructionAuditTests", "test_parent_directory_replacement_never_reads_outside"),
    ("test_instruction_audit", "InstructionAuditTests", "test_leaf_replaced_after_stat_is_not_followed"),
    ("test_ledger_sync", "LedgerSyncTests", "test_uncommitted_modified_symlinked_or_invalid_team_json_is_refused"),
    ("test_optimax_packaging", "OptimaxPackagingTests", "test_review_ladder_unsafe_or_missing_sources_fail_before_publication"),
    ("test_optimax_packaging", "OptimaxPackagingTests", "test_context_stack_unsafe_or_missing_sources_fail_before_publication"),
    ("test_performance", "PerformanceTests", "test_unsafe_user_and_symlink_paths_rejected_without_external_writes"),
    ("test_performance", "PerformanceTests", "test_ledger_symlink_rejected"),
    ("test_performance", "PerformanceTests", "test_first_publication_preserves_competing_regular_file_and_symlink"),
    ("test_performance_activation", "ActivationControllerTests", "test_bad_target_fails_before_any_ledger_write"),
    ("test_performance_activation", "ActivationControllerTests", "test_gitignore_warning_reaches_response"),
    ("test_performance_controller", "UserSelectionTests", "test_file_contains_finds_a_needle_split_across_chunks_and_ignores_symlinks"),
    ("test_performance_controller", "AbandonTests", "test_claude_abandon_refuses_missing_or_ambiguous_evidence_and_accepts_no_helper"),
    ("test_performance_controller", "DoctorLines", "test_a_symlinked_model_perf_directory_says_symlinks_are_not_allowed"),
    ("test_performance_controller", "NoFollowWithoutOnofollow", "test_reading_a_symlinked_ledger_is_refused"),
    ("test_performance_controller", "NoFollowWithoutOnofollow", "test_scanning_a_symlinked_file_for_a_needle_is_refused"),
    ("test_release_safety", "ReleaseSafetyTests", "test_legacy_asset_blocks_build_and_preserves_output"),
    ("test_release_safety", "ReleaseSafetyTests", "test_destination_symlink_is_rejected_without_following_it"),
    ("test_release_safety", "ReleaseSafetyTests", "test_output_parent_alias_is_canonicalized"),
    ("test_release_safety", "ReleaseSafetyTests", "test_output_directory_leaf_symlink_is_rejected"),
)
# --- tests whose expected text is the command the production code prints for this host (double quotes on Windows)
# QB0 adds the seven remaining class-B' targets here (the eighth is already listed): each finds a path word in
# printed command text by its characters, so the Windows simulation below fails seven of them today.
HOST_QUOTING = (
    ("test_activation", "HookOutputTests", "test_startup_and_clear_default_on"),
    ("test_activation", "HookOutputTests", "test_codex_hook_uses_payload_cwd_not_inherited_claude_project_dir"),
    ("test_activation", "HookOutputTests", "test_claude_hook_keeps_claude_project_dir_first"),
    ("test_activation", "HookOutputTests", "test_unknown_host_keeps_project_dir_first_and_falls_back_to_cwd"),
    ("test_activation", "HookOutputTests", "test_root_from_linked_worktree_is_primary"),
    ("test_activation", "HookOutputTests", "test_unknown_user_gets_one_ready_on_command_and_is_told_what_the_id_is"),
    ("test_activation", "ReleaseFixTests", "test_cwd_project_is_used_when_the_env_project_has_no_default_or_ledger"),
    ("test_activation", "ReleaseFixTests", "test_cwd_ledger_is_used_when_the_env_project_has_no_default_or_ledger"),
    ("test_activation", "ReleaseFixTests", "test_env_project_with_a_default_wins_over_the_cwd_project"),
    ("test_activation", "ReleaseFixTests", "test_env_and_cwd_naming_one_project_report_it_once"),
    ("test_activation", "SecondRoundTests", "test_stale_project_pref_emits_fixed_line_on_startup"),
    ("test_activation_user", "ContextBoundTests", "test_long_paths_never_push_the_text_past_the_bound"),
    ("test_activation_user", "HostDetectionTests", "test_a_transcript_under_a_custom_codex_home_is_codex"),
    ("test_activation_user", "HostDetectionTests", "test_a_transcript_under_a_custom_claude_config_dir_is_claude"),
    ("test_activation_user", "HostDetectionTests",
     "test_a_null_transcript_on_a_codex_payload_does_not_let_the_claude_project_dir_win"),
    ("test_activation_user", "HostDetectionTests", "test_a_turn_id_marks_a_codex_payload"),
    ("test_activation_user", "HostDetectionTests", "test_a_null_transcript_with_an_unusable_cwd_may_still_use_the_project_dir"),
    ("test_activation_user", "HostDetectionTests", "test_a_payload_without_a_transcript_key_keeps_the_claude_project_dir_first"),
    ("test_activation_user", "UnusableCodexCwdTests", "test_px02_unusable_codex_cwd_uses_the_inherited_project_dir_as_the_only_base"),
    ("test_activation_user", "UnusableCodexCwdTests", "test_px02_a_usable_codex_cwd_still_wins_over_the_inherited_dir"),
    ("test_activation_user", "HookUserTests", "test_a_detected_id_is_stated_and_used_in_the_commands"),
    ("test_activation_user", "HookUserTests", "test_no_id_asks_once_with_one_ready_command"),
    ("test_activation_user", "StandingDefaultUserTests", "test_the_status_command_names_the_default_user_when_the_pin_differs"),
    ("test_activation_user", "StandingDefaultUserTests",
     "test_the_status_command_has_no_user_when_the_pin_is_the_default_user_so_the_session_ledger_applies"),
    ("test_activation_user", "NoDefaultNoOnCommandTests", "test_a_known_id_status_command_has_no_user"),
    ("test_performance_user", "DashSessionCommandTests", "test_ready_command"),
    ("test_performance_controller", "TemplateTests",
     "test_status_prints_no_prepare_or_receipt_templates_for_a_recorded_legacy_session"),
    ("test_performance_user", "DashSessionCommandTests", "test_the_printed_commands_parse_with_performance_py"),
    ("test_platform_guards", "StaticPlatformChecks", "test_printed_commands_returns_one_argv_per_printed_command"),
)

# --- context-stack tests that need a symlink, a POSIX shell child, POSIX permission bits or a POSIX quoting rule
STACK_SKIPS = (
    ("test_stack_install", "ServiceTests", "test_launchd_plist_uses_stable_non_cellar_node"),
    ("test_stack_install", "BatchThreeInstallTests", "test_cl024_a_symlinked_env_backup_is_replaced_not_followed"),
    ("test_stack_install", "ProjectFilesTests", "test_refuses_symlink_and_non_regular_gitignore"),
    ("test_stack_install", "SymlinkedTargetTests", "test_atomic_write_keeps_the_symlink_and_updates_the_target"),
    ("test_stack_install", "SymlinkedTargetTests", "test_agentmemory_env_symlink_is_kept"),
    ("test_stack_install", "ConsentTests", "test_store_is_private_atomic_json_under_home"),
    ("test_stack_install", "VerifyToolTests", "test_explicit_command_for_context_mode_wrapper"),
    ("test_stack_install", "NodeProvisionTests", "test_wrapper_execs_provisioned_node_on_the_bundle"),
    ("test_stack_cli", "RelativePathAndStateDirTests", "test_rebase_env_expands_and_resolves_every_override_before_judging_it"),
    ("test_stack_cli", "ByteExactAndHomeIsolationTests", "test_a_non_utf8_symlinked_claude_md_is_restored_byte_for_byte"),
    ("test_stack_cli", "TomlRefusalBeforeSideEffectsTests", "test_the_rerun_is_shell_quoted"),
    ("test_stack_cli", "InstallTests", "test_install_records_consent_and_runs"),
    ("test_stack_probe", "ToolVersionsTests", "test_collects_each_tool_version_from_path"),
    ("test_stack_probe", "CwdLookupTests", "test_relative_and_empty_path_entries_never_find_a_cwd_file"),
    ("test_stack_probe", "RtkIdentityTests", "test_uses_real_subprocess_with_fake_executable_on_path"),
    ("test_stack_runtime", "PlanManifestTests", "test_symlinked_entrypoint_alias_is_accepted"),
    ("test_stack_runtime", "WriteManifestTests", "test_written_bytes_modes_and_roundtrip"),
    ("test_stack_runtime", "BatchThreeRuntimeTests", "test_p4b_r1_11_a_state_folder_created_by_the_write_is_private"),
)


def label(target):
    return "%s.%s.%s" % target


def fixture_hazards(source):
    hazards = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else ''
        if name == 'write_text' and node.args and isinstance(node.args[0], ast.Constant):
            value = node.args[0].value
            safe = any(k.arg == 'newline' and isinstance(k.value, ast.Constant) and k.value.value == '' for k in node.keywords)
            if isinstance(value, str) and '\r\n' in value and not safe:
                hazards.append(ast.get_source_segment(source, node))
        if name.startswith('assert'):
            has_path_str = any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == 'str' and c.args and isinstance(c.args[0], ast.Call) and isinstance(c.args[0].func, ast.Name) and c.args[0].func.id == 'Path' for c in ast.walk(node))
            absolute = any(isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value.startswith('/') for arg in node.args for c in ([arg] if isinstance(arg, ast.Constant) else []))
            if has_path_str and absolute:
                hazards.append(ast.get_source_segment(source, node))
    return hazards


# --- printed-path scan (next to PrintedRootScanTests) -----------------------
# A pattern argument is weak for a path when it matches a word by its characters
# (`\S`, `[^ ]` or `[^\s]`) right after a path-bearing flag, or right before an
# escaped file name. A quoted spaced path is one shell word, so such a pattern
# stops at the space inside it. Flags for values that never hold a space
# (--since, --user, --session, --platform, --scope, --task-name, ...) are not
# path flags and are never flagged; that keeps the --user/--since assertions in
# test_activation_user.py and test_dispatch_guard.py clean.
PATH_FLAGS = ("--root", "--home", "--project", "--projects-dir", "--sessions-dir",
              "--session-file", "--gateway-log")
WEAK_PATH_TOKENS = (r"\S", "[^ ]", r"[^\s]")
_REGEX_CALLS = ("assertRegex", "assertNotRegex", "assertRegexpMatches", "assertNotRegexpMatches")


def _weak_at(pattern, index):
    return any(pattern.startswith(token, index) for token in WEAK_PATH_TOKENS)


def _skip_separator(pattern, index):
    end = len(pattern)
    while index < end:
        char = pattern[index]
        if char in " \t\"'=(":
            if pattern.startswith("(?:", index):
                index += 3
                continue
            if pattern.startswith("(?P<", index):
                close = pattern.find(">", index)
                if close == -1:
                    break
                index = close + 1
                continue
            if pattern.startswith("(?", index):
                close = index + 2
                while close < end and pattern[close] not in ":)":
                    close += 1
                if close >= end:
                    break
                index = close + 1
                continue
            index += 1
            continue
        if pattern.startswith((r"\s", r"\t", r"\n", r"\r"), index):
            index += 2
            if index < end and pattern[index] in "*+?":
                index += 1
            if index < end and pattern[index] == "?":
                index += 1
            continue
        if char == "{":
            close = pattern.find("}", index)
            if close == -1:
                break
            index = close + 1
            continue
        break
    return index


def _skip_quantifier(pattern, index):
    end = len(pattern)
    if index < end and pattern[index] in "*+?":
        index += 1
        if index < end and pattern[index] == "?":
            index += 1
    elif index < end and pattern[index] == "{":
        close = pattern.find("}", index)
        if close != -1:
            index = close + 1
    return index


def _weak_after_path_flag(pattern):
    for flag in PATH_FLAGS:
        start = 0
        while True:
            index = pattern.find(flag, start)
            if index == -1:
                break
            start = index + 1
            after = index + len(flag)
            if after < len(pattern) and (pattern[after].isalnum() or pattern[after] in "_-"):
                continue
            if _weak_at(pattern, _skip_separator(pattern, after)):
                return flag
    return None


def _weak_before_escaped_py(pattern):
    for token in WEAK_PATH_TOKENS:
        start = 0
        while True:
            index = pattern.find(token, start)
            if index == -1:
                break
            start = index + 1
            rest = _skip_quantifier(pattern, index + len(token))
            if rest < len(pattern) and pattern[rest] in "\"'":
                rest += 1
            if pattern.startswith(r"\.py", rest):
                return token
            if pattern.startswith(r"\w", rest):
                if pattern.startswith(r"\.py", _skip_quantifier(pattern, rest + 2)):
                    return token
                continue
            if rest < len(pattern) and pattern[rest] == "[":
                close = pattern.find("]", rest)
                if close == -1:
                    continue
                closing = _skip_quantifier(pattern, close + 1)
                while closing < len(pattern) and (pattern[closing].isalnum() or pattern[closing] in "_-."):
                    closing += 1
                if pattern.startswith(r"\.py", closing):
                    return token
                continue
            closing = rest
            while closing < len(pattern) and (pattern[closing].isalnum() or pattern[closing] in "_-."):
                closing += 1
            if closing > rest and pattern.startswith(r"\.py", closing):
                return token
    return None


def _pattern_argument(node):
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in _REGEX_CALLS:
        return node.args[1] if len(node.args) >= 2 else None
    return node.args[0] if node.args else None


def _is_regex_pattern_call(node):
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    func = node.func
    if func.attr in _REGEX_CALLS:
        return True
    return (isinstance(func.value, ast.Name) and func.value.id == "re"
            and func.attr not in ("escape",))


def _all_literal(node):
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _all_literal(node.left) and _all_literal(node.right)
    if isinstance(node, ast.JoinedStr):
        return all(_all_literal(part) for part in node.values)
    if isinstance(node, ast.FormattedValue):
        return _all_literal(node.value)
    return False


def _uses_quoted_word(node):
    for child in ast.walk(node):
        if not (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)):
            continue
        owner = child.func.value
        if (child.func.attr in ("quote", "expected_root")
                and isinstance(owner, ast.Name) and owner.id == "_hostcase"):
            return True
    return False


def printed_path_findings(filename, source):
    """(file:line) for each regex argument that matches a path word by its characters."""
    findings = []
    for node in ast.walk(ast.parse(source)):
        if not _is_regex_pattern_call(node):
            continue
        argument = _pattern_argument(node)
        if argument is None:
            continue
        constants = [child for child in ast.walk(argument)
                     if isinstance(child, ast.Constant) and isinstance(child.value, str)]
        constants.sort(key=lambda child: (getattr(child, "lineno", 0), getattr(child, "col_offset", 0)))
        values = [child.value for child in constants]
        # Each literal on its own, plus the joined literals of a constant
        # concatenation (adjacent literals / `+` of literals) only when every
        # term is a literal: a term built by a call (aside from `_hostcase.quote`
        # / `expected_root`, which supply the exact quoted word) is not read, so
        # `re.escape("--root ") + r"\S+"` is not reconstructed as one pattern.
        candidates = list(values)
        if len(values) > 1 and _all_literal(argument) and not _uses_quoted_word(argument):
            candidates.append("".join(values))
        for candidate in candidates:
            flag = _weak_after_path_flag(candidate)
            token = _weak_before_escaped_py(candidate)
            if flag is not None or token is not None:
                findings.append("%s:%s" % (filename, node.lineno))
                break
    return findings


def dialect_mix_findings(filename, source):
    """Return "file:line function" for each fixed-dialect text parsed as the host dialect."""
    posix_word = re.compile(r"'[^'\n]*[ /][^'\n]*'")
    found = []
    if "_hostcase" not in source and "run_command" not in source:
        return found
    tree = ast.parse(source, filename=filename)
    lines = source.splitlines()
    def _segment(node):
        return "\n".join(lines[node.lineno - 1:node.end_lineno]) if node.lineno and node.end_lineno else ""
    for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        deco = " ".join(_segment(d) for d in function.decorator_list)
        if "posix_only" in deco or "needs_posix_shell" in deco:
            continue
        body = _segment(function)
        if "_hostcase" not in body and "run_command" not in body:
            continue
        if "is_windows" in body and "patch" in body:
            continue
        nodes = list(ast.walk(function))
        has_host_call = False
        for call in nodes:
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                if call.func.attr in ("split", "printed_commands") and isinstance(call.func.value, ast.Name) and call.func.value.id == "_hostcase":
                    has_host_call = True
                if call.func.attr == "run_command":
                    has_host_call = True
        if not has_host_call:
            continue
        patch_mix = ("_WINDOWS" in body or "sys.platform" in body) and "patch" in body
        for node in nodes:
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and posix_word.search(node.value):
                found.append("%s:%d %s" % (filename, node.lineno, function.name))
            if isinstance(node, ast.Call):
                if any(k.arg == "windows" for k in node.keywords):
                    found.append("%s:%d %s" % (filename, node.lineno, function.name))
                if patch_mix:
                    segment = ast.get_source_segment(source, node) or ""
                    if ("_WINDOWS" in segment or "sys.platform" in segment) and "patch" in segment:
                        found.append("%s:%d %s" % (filename, node.lineno, function.name))
    return found



# Class 2b (printer dialect): a test that reads a product child's output must parse it in the child's dialect.
_CHILD_FLAG = re.compile(r"--(?:root|user|session|session-id|parent-thread|run-id|agent-id)(?:[ \t]+|=)(?=(\S*))")
_CHILD_HOLE = re.compile(r"%[sdr]|\{[^{}]*\}")
# `_decide` is the guard in-process at its default (host) dialect, as the child would print.
_CHILD_READERS = ("cli", "ok", "run_guard", "denial", "stop_reason", "block", "_decide")
_CHILD_SCRIPTS = ("SCRIPT", "GUARD", "PERFORMANCE")
_CHILD_BRANCHES = ("child_split", "child_is_windows")
_CHILD_HOST_WORDS = ("quote", "expected_root", "child_split")
_CHILD_SKIPS = ("posix_only", "needs_posix_shell")
# Fail closed: each entry names one function (file, name) and why its literal is the same on both hosts.
# An entry whose function is gone or no longer offends fails the scan test (stale).
_CHILD_DIALECT_ALLOWED = {
    ("test_performance_controller.py", "test_cli_refuses_then_allows_with_the_override_flag"):
        "the second-user rerun hint prints --user raw on both hosts (performance.py, never quoted)",
    ("test_performance_controller.py", "test_printed_repair_command_runs_under_a_case_variant_user"):
        "_script_command prints --user raw on both hosts (performance.py:1363)",
    ("test_performance_controller.py", "test_no_id_gives_one_ready_command_and_says_what_the_id_is"):
        "'--user auto found no user id' is error prose, not a printed value",
    ("test_performance_controller.py", "test_claude_abandon_refuses_conflicting_or_invalid_identity"):
        "argv words passed in; --agent-id appears only in error prose the controller prints back "
        "(performance.py:3256, performance.py:3286, and receipt.py:98 via performance.py:3272)",
    ("test_performance_controller.py", "test_codex_abandon_accepts_a_labeled_task_name_with_the_reservation_token"):
        "argv words passed in; --agent-id appears only in error prose printed at performance.py:3261",
    ("test_performance_controller.py", "test_status_prints_no_prepare_or_receipt_templates_for_a_recorded_legacy_session"):
        "the parse dialect is chosen from the printed text itself (the Windows-only `--json --%` token)",
    ("test_performance_controller.py", "test_off_refusal_for_a_case_variant_ledger_prints_the_owner_repair_command"):
        "_script_command prints --user raw on both hosts (performance.py:1363)",
    ("test_performance_controller.py", "test_off_names_bob_for_alices_legacy_id_on_healthy_and_damaged_ledgers"):
        "the second-user rerun hint prints --user raw on both hosts",
    ("test_performance_controller.py", "test_the_cli_names_it_too_and_that_command_works"):
        "the abandon hint prints --user raw on both hosts",
    ("test_performance_controller.py", "test_sync_and_reconcile_from_a_subdirectory_quote_the_primary_root"):
        "'--root set to' is detail prose; the path word is checked by _assert_quoted_path_word",
    ("test_performance_controller.py", "test_root_not_primary_and_worktree_notes_keep_the_hostile_root"):
        "'--root set to' is detail prose; the hostile path after it is checked through _posix_words (child_split)",
    ("test_performance_controller.py", "test_the_refusal_names_both_users_and_prints_both_ways_forward"):
        "activation prints --user raw on both hosts; the root and session words come from _hostcase.quote",
    ("test_performance_controller.py", "test_status_on_and_prepare_name_the_owner_and_the_rerun"):
        "the owner rerun hint prints --user raw on both hosts",
    ("test_performance_controller.py", "test_doctor_names_the_owner_instead_of_moving_the_file_aside"):
        "the owner rerun hint prints --user raw on both hosts",
    ("test_performance_controller.py", "test_status_names_the_damage_and_the_owner_not_nothing_is_wrong"):
        "the owner rerun hint prints --user raw on both hosts",
    ("test_performance_controller.py", "test_doctor_reports_the_damage_row_and_still_names_the_owner"):
        "the owner rerun hint prints --user raw on both hosts",
    ("test_performance_controller.py", "test_a_ledger_that_is_only_spelled_differently_still_gets_the_plain_remedy"):
        "the owner rerun hint prints --user raw on both hosts",
    ("test_activation.py", "test_hook_end_to_end_under_isolated_mode"):
        "activation prints --session/--user raw on both hosts (activation.py:1465, :1800); child activation.py hook text",
    ("test_activation.py", "test_hook_answers_at_once_when_the_pipe_stays_open_after_a_full_object"):
        "activation prints --session raw on both hosts (activation.py:1465); child activation.py hook text",
    ("test_activation_user.py", "test_case_mismatched_env_id_names_the_holder_spelling_in_the_printed_status"):
        "activation prints --session/--user raw (activation.py:1465, :1815); in-process hook text",
    ("test_activation_user.py", "test_case_mismatched_env_default_id_names_the_holder_spelling_without_the_source_flag"):
        "activation prints --session/--user raw (activation.py:1465, :1815); in-process hook text",
    ("test_activation_user.py", "test_without_a_holder_the_printed_commands_name_the_default_user"):
        "activation prints --session/--user raw (activation.py:1465, :1800, :1815); in-process hook text",
    ("test_activation_user.py", "test_two_ledgers_holding_the_session_are_reported_instead_of_using_the_default_owner"):
        "activation prints --user raw on both hosts (activation.py:1815); in-process hook text",
    ("test_performance_user.py", "test_no_id_is_one_error_line_that_asks_once_and_gives_the_ready_command"):
        "error prose, performance.py:4141",
    ("test_performance_user.py", "test_a_lone_foreign_ledger_with_a_github_id_is_one_continuity_question"):
        "error prose, performance.py:4141; on --user bob/alice --platform codex is raw (performance.py:4119)",
    ("test_performance_user.py", "assert_continuity"):
        "error prose, performance.py:4141",
    ("test_performance_user.py", "test_with_team_sync_on_the_detected_id_is_used_and_teammate_ledgers_stay_untouched"):
        "error prose, performance.py:4141",
    ("test_performance_user.py", "test_auto_in_any_letter_case_asks_when_nothing_is_known"):
        "error prose, performance.py:4141",
    ("test_performance_user.py", "test_ready_command"):
        "activation._WINDOWS and is_windows patched together over both values; --user me is raw on both hosts and the session word uses a _hostcase.quote hole",
    ("test_performance_user.py", "check_printed_commands_parse_with_performance_py"):
        "in-process _ready_command text parsed with _hostcase.quote/split, and the windows=False template parsed under an is_windows=False patch; --user bob is raw on both hosts",
    ("test_performance_user.py", "test_receipt_expectations_under_windows_formatting"):
        "printer pinned with windows=True and is_windows patched",
    ("test_performance_user.py", "test_the_printed_receipt_forms_are_accepted_by_receipt_py_for_an_id_with_a_leading_dash"):
        "argv word after a host-aware split of child output",
    ("test_platform_guards.py", "test_scan_rejects_a_weak_path_match"):
        "synthetic source fed to printed_path_findings",
    ("test_platform_guards.py", "test_scan_ignores_a_weak_match_for_a_non_path_flag"):
        "synthetic source fed to printed_path_findings",
}


def _child_call_name(call):
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return None


def _hostcase_call(node, names):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in names
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "_hostcase")


def _child_hole_is_host_aware(constant, parents, offset):
    """Whether the format hole at `offset` of `constant` is filled by a host-aware word (`_hostcase.quote` and kin)."""
    index = len(_CHILD_HOLE.findall(constant.value[:offset]))
    parent = parents.get(id(constant))
    if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Mod) and parent.left is constant:
        args = parent.right.elts if isinstance(parent.right, ast.Tuple) else [parent.right]
    elif isinstance(parent, ast.Attribute) and parent.attr == "format" and isinstance(parents.get(id(parent)), ast.Call):
        args = parents[id(parent)].args
        token = _CHILD_HOLE.match(constant.value[offset:]).group(0)
        if token[1:-1].isdigit():
            index = int(token[1:-1])
    else:
        return False
    return index < len(args) and any(_hostcase_call(node, _CHILD_HOST_WORDS) for node in ast.walk(args[index]))


def child_dialect_findings(filename, source, allowed=None):
    """Return "file:line function" for each child-output expectation pinned to one dialect.

    Two offences, read only through the AST (never a substring of the body):
    - a parse pinned to POSIX (the `_posix_words` shape): `is_windows` patched to False around `_hostcase.split`,
      unless the function pins the product side too (a `windows=` keyword or a win32/nt/_WINDOWS patch);
    - in a function that reads a product child's output, a string constant with a
      --root/--user/--session/--session-id/--parent-thread/--run-id/--agent-id flag followed by an unquoted literal value
      (a `%s`/`{}` hole filled by `_hostcase.quote`/`expected_root`/`child_split` is not literal), unless the
      function itself branches on the child's dialect (it calls `child_split`/`child_is_windows`; a helper that does
      is not enough, since the literal is still in this function). A Windows-skip decorator (`posix_only`, `needs_posix_shell`) takes a function out of scope.
    Reach. A function reads child output when it calls a reader (`cli`, `ok`, `run_guard`, `denial`, `stop_reason`,
    `block`, the in-process `_decide`), or `subprocess.run`/`Popen`/`check_output` whatever the first argument is
    (a literal list, a name, an attribute or a call), or `subprocess.check_call`/`call` naming SCRIPT/GUARD/PERFORMANCE.
    In-scope status then spreads from such a function to every same-file function that calls it, transitively, through
    `self`-calls (the enclosing class's methods and its same-file ancestors'), module-level helpers and nested helpers.
    A bare name bound only by a nested def (not reassigned, not a parameter) resolves to that def, and a string
    constant passed only as a keyword of a `subTest(...)` call is a label, never an expectation. A call target
    the scan cannot resolve (a bare name that is no same-file function, import, builtin or module-level
    alias, a name bound to a variable, a subscript or call used as the callable, or a reader-named method on a
    computed receiver) likewise puts its caller in scope: unreachable evidence fails closed. Other attribute calls
    resolve through the same graph (or not at all); they are never in scope by themselves, since the receiver's type
    is not evidence that the child ran. `allowed` maps (file, function) to a reason (default `_CHILD_DIALECT_ALLOWED`)."""
    allowed = _CHILD_DIALECT_ALLOWED if allowed is None else allowed
    tree = ast.parse(source, filename=filename)
    # Same-file call graph. `functions` keeps walk order for a stable report; class membership and
    # same-file bases resolve `self`/`super()` calls without guessing across files.
    functions = []
    func_class = {}
    class_by_name = {}

    def visit(node, stack):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                class_by_name.setdefault(child.name, []).append(child)
                visit(child, stack + (child,))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(child)
                func_class[id(child)] = stack[-1] if stack else None
                visit(child, stack)
            else:
                visit(child, stack)

    visit(tree, ())

    # Nested-def bindings: `nested_of` maps each function to the defs bound directly in its own scope
    # (a def inside a nested class binds in the class, not the function), and `enclosing_of` chains a
    # nested def to the function scope that binds its name, so a recursive or sibling call resolves
    # the same way Python's enclosing scope does. A name that is a parameter, stored or deleted in
    # its own scope, a class bound there, or declared global/nonlocal is opaque instead.
    nested_of = {id(f): {} for f in functions}
    enclosing_of = {}
    _scope_stack = []

    def _collect_scopes(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                enclosing = None
                for scope in reversed(_scope_stack):
                    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        enclosing = scope
                        break
                enclosing_of[id(child)] = enclosing
                if _scope_stack and isinstance(_scope_stack[-1], (ast.FunctionDef, ast.AsyncFunctionDef)):
                    nested_of[id(_scope_stack[-1])].setdefault(child.name, []).append(child)
                _scope_stack.append(child)
                _collect_scopes(child)
                _scope_stack.pop()
            elif isinstance(child, ast.ClassDef):
                _scope_stack.append(child)
                _collect_scopes(child)
                _scope_stack.pop()
            else:
                _collect_scopes(child)

    _collect_scopes(tree)

    # `calls_of` attributes a nested helper's calls to every enclosing function (ast.walk), so the
    # scope a bare call resolves in is the innermost function containing it, not the attributed one.
    call_owner = {}

    def _collect_calls(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack = stack + (node,)
        elif isinstance(node, ast.Call) and stack:
            call_owner[id(node)] = stack[-1]
        for child in ast.iter_child_nodes(node):
            _collect_calls(child, stack)

    _collect_calls(tree, ())

    def _parameter_names(function):
        names = set()
        arguments = function.args
        for argument in list(arguments.posonlyargs) + list(arguments.args) + list(arguments.kwonlyargs):
            names.add(argument.arg)
        if arguments.vararg:
            names.add(arguments.vararg.arg)
        if arguments.kwarg:
            names.add(arguments.kwarg.arg)
        return names

    params_of = {id(f): _parameter_names(f) for f in functions}
    stores_of = {}
    class_names_of = {}
    declared_of = {}
    for function in functions:
        stores = set()
        classes = set()
        declared = set()

        def _walk_own(node, stores=stores, classes=classes, declared=declared):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for part in (list(node.decorator_list) + list(node.args.defaults)
                             + [d for d in node.args.kw_defaults if d is not None]):
                    _walk_own(part, stores, classes, declared)
                return
            if isinstance(node, ast.ClassDef):
                classes.add(node.name)
                for part in (list(node.decorator_list) + list(node.bases)
                             + [k.value for k in node.keywords]):
                    _walk_own(part, stores, classes, declared)
                return
            if isinstance(node, ast.Lambda):
                for part in (list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]):
                    _walk_own(part, stores, classes, declared)
                return
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                stores.add(node.id)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                declared.update(node.names)
            for child in ast.iter_child_nodes(node):
                _walk_own(child, stores, classes, declared)

        for stmt in function.body:
            _walk_own(stmt)
        stores_of[id(function)] = stores
        class_names_of[id(function)] = classes
        declared_of[id(function)] = declared

    def nested_defs_for(function, name):
        # The nested defs `name` resolves to in `function`'s scope chain, [] when no enclosing scope
        # binds it by a def alone, or None when some scope binds it opaquely (fail closed).
        scope = function
        while scope is not None:
            if (name in params_of[id(scope)] or name in stores_of[id(scope)]
                    or name in class_names_of[id(scope)] or name in declared_of[id(scope)]):
                return None
            if name in nested_of[id(scope)]:
                return list(nested_of[id(scope)][name])
            scope = enclosing_of.get(id(scope))
        return []

    def ancestors(class_node):
        seen = []
        seen_ids = set()

        def bases_of(node):
            found = []
            for base in node.bases:
                name = base.attr if isinstance(base, ast.Attribute) else (base.id if isinstance(base, ast.Name) else None)
                if name:
                    found.extend(class_by_name.get(name, []))
            return found

        frontier = bases_of(class_node) if class_node is not None else []
        while frontier:
            following = []
            for candidate in frontier:
                if id(candidate) in seen_ids:
                    continue
                seen_ids.add(id(candidate))
                seen.append(candidate)
                following.extend(bases_of(candidate))
            frontier = following
        return seen

    ancestor_ids = {}

    def inherited_ids(class_node):
        if class_node is None:
            return set()
        if id(class_node) not in ancestor_ids:
            ancestor_ids[id(class_node)] = {id(item) for item in ancestors(class_node)}
        return ancestor_ids[id(class_node)]

    methods = {}
    module_functions = {}
    all_by_name = {}
    for function in functions:
        all_by_name.setdefault(function.name, []).append(function)
        owner = func_class[id(function)]
        if owner is None:
            module_functions.setdefault(function.name, []).append(function)
        else:
            methods.setdefault((id(owner), function.name), []).append(function)
    skipped = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            marks = {part.attr if isinstance(part, ast.Attribute) else part.id
                     for decorator in node.decorator_list for part in ast.walk(decorator)
                     if isinstance(part, (ast.Attribute, ast.Name))}
            if marks & set(_CHILD_SKIPS):
                skipped.update(id(item) for item in ast.walk(node))
    calls_of = {id(f): [n for n in ast.walk(f) if isinstance(n, ast.Call)] for f in functions}
    branching = {id(f) for f in functions if any(_child_call_name(c) in _CHILD_BRANCHES for c in calls_of[id(f)])}
    imported = set()
    assigned = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for part in ast.walk(target):
                    if isinstance(part, ast.Name):
                        assigned.add(part.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            assigned.add(node.target.id)

    def local_names(function):
        names = set()
        arguments = function.args
        for argument in list(arguments.posonlyargs) + list(arguments.args) + list(arguments.kwonlyargs):
            names.add(argument.arg)
        if arguments.vararg:
            names.add(arguments.vararg.arg)
        if arguments.kwarg:
            names.add(arguments.kwarg.arg)
        for node in ast.walk(function):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not function:
                names.add(node.name)
        return names

    def self_names(function):
        names = {"self", "cls"}
        positional = list(function.args.posonlyargs) + list(function.args.args)
        if positional:
            names.add(positional[0].arg)
        return names

    def resolve(call, function, locals_):
        # Same-file callees one call edge away. An empty result means "no same-file target found";
        # `unresolvable` below decides, separately, whether that empty result fails closed.
        target = call.func
        owner = func_class[id(function)]
        if isinstance(target, ast.Name):
            nested = nested_defs_for(call_owner.get(id(call), function), target.id)
            if nested:
                return list(nested)
            if nested is None or target.id in locals_:
                return []
            found = list(module_functions.get(target.id, []))
            for candidate in all_by_name.get(target.id, []):
                if func_class[id(candidate)] is None and candidate not in found:
                    found.append(candidate)
            return found
        if isinstance(target, ast.Attribute):
            if isinstance(target.value, ast.Name) and target.value.id in self_names(function):
                if owner is None:
                    return list(all_by_name.get(target.attr, []))
                found = list(methods.get((id(owner), target.attr), []))
                for ancestor_id in inherited_ids(owner):
                    found.extend(methods.get((ancestor_id, target.attr), []))
                return found
            if (isinstance(target.value, ast.Call) and isinstance(target.value.func, ast.Name)
                    and target.value.func.id == "super" and owner is not None):
                found = []
                for ancestor_id in inherited_ids(owner):
                    found.extend(methods.get((ancestor_id, target.attr), []))
                return found
        return []

    def unresolvable(call, function, locals_):
        # Fail closed only where the target is a bare name the file does not bind to a same-file
        # function, an import, a builtin or a module-level alias, or where the callable itself is
        # computed (a variable, a subscript, a call result). A plain attribute call is resolved by
        # name through the graph above and never seeds scope on its own: the receiver's type is
        # not evidence that the in-process printer ran. A `super()` receiver resolves to the
        # same-file ancestors above.
        target = call.func
        if isinstance(target, ast.Name):
            nested = nested_defs_for(call_owner.get(id(call), function), target.id)
            if nested:
                return False
            if nested is None or target.id in locals_:
                return True
            return (target.id not in module_functions and target.id not in imported
                    and target.id not in assigned and target.id not in dir(builtins))
        if isinstance(target, ast.Attribute):
            if isinstance(target.value, (ast.Subscript, ast.Call)):
                if (isinstance(target.value, ast.Call) and isinstance(target.value.func, ast.Name)
                        and target.value.func.id == "super"):
                    return False
                # A computed receiver (`make().cli()`) whose method carries a reader name cannot be
                # cleared; a chained ordinary call (`text.replace(...)`, `w[3].endswith(...)`) is not
                # evidence the child ran, so it never seeds scope by itself.
                return target.attr in _CHILD_READERS
            return False
        return isinstance(target, (ast.Subscript, ast.Call))

    seeds = set()
    callees = {id(f): set() for f in functions}
    for function in functions:
        locals_ = local_names(function)
        for call in calls_of[id(function)]:
            for target in resolve(call, function, locals_):
                if target is not function:
                    callees[id(function)].add(id(target))
            subprocess_call = (isinstance(call.func, ast.Attribute)
                               and isinstance(call.func.value, ast.Name) and call.func.value.id == "subprocess")
            if _child_call_name(call) in _CHILD_READERS:
                seeds.add(id(function))
            elif subprocess_call and call.func.attr in ("run", "Popen", "check_output"):
                seeds.add(id(function))
            elif (subprocess_call and call.func.attr in ("check_call", "call")
                    and any(isinstance(n, ast.Name) and n.id in _CHILD_SCRIPTS for n in ast.walk(call))):
                seeds.add(id(function))
            if unresolvable(call, function, locals_):
                seeds.add(id(function))
    # Spread in-scope the way the docstring promises: from a child-reading helper to its callers.
    callers = {id(f): set() for f in functions}
    for caller_id, targets in callees.items():
        for target_id in targets:
            callers[target_id].add(caller_id)
    in_scope = set(seeds)
    frontier = list(seeds)
    while frontier:
        following = []
        for target_id in frontier:
            for caller_id in callers.get(target_id, ()):
                if caller_id not in in_scope:
                    in_scope.add(caller_id)
                    following.append(caller_id)
        frontier = following
    found = []
    for function in functions:
        if id(function) in skipped or (filename, function.name) in allowed:
            continue
        calls = calls_of[id(function)]
        product_pinned = any(any(k.arg == "windows" for k in c.keywords) for c in calls) or any(
            "patch" in ast.dump(c.func) and {n.value for n in ast.walk(c) if isinstance(n, ast.Constant)
                                             and isinstance(n.value, str)} & {"win32", "nt", "_WINDOWS"} for c in calls)
        pins = [c for c in calls if "patch" in ast.dump(c.func)
                and any(isinstance(n, ast.Constant) and n.value == "is_windows" for n in c.args)
                and any(k.arg == "return_value" and isinstance(k.value, ast.Constant) and k.value.value is False
                        for k in c.keywords)]
        if pins and not product_pinned and any(_hostcase_call(c, ("split",)) for c in calls):
            found.extend("%s:%d %s" % (filename, c.lineno, function.name) for c in pins)
        if id(function) not in in_scope or id(function) in branching:
            continue
        nodes = list(ast.walk(function))
        parents = {id(child): node for node in nodes for child in ast.iter_child_nodes(node)}
        first = function.body[0] if function.body else None
        doc = first.value if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) else None
        for node in nodes:
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or node is doc:
                continue
            parent = parents.get(id(node))
            if (isinstance(parent, ast.keyword) and isinstance(parents.get(id(parent)), ast.Call)
                    and _child_call_name(parents[id(parent)]) == "subTest"):
                continue
            for match in _CHILD_FLAG.finditer(node.value):
                value = match.group(1)
                if value[:1] in ("", '"', "'", "<"):
                    continue
                if _CHILD_HOLE.match(value) and _child_hole_is_host_aware(node, parents, match.start(1)):
                    continue
                found.append("%s:%d %s" % (filename, node.lineno, function.name))
                break
    return found


class PrintedPathScanTests(unittest.TestCase):
    r"""No printed-command pattern may find a path word by its characters.

    A quoted path with a space is one shell word, so `\S`, `[^ ]` or `[^\s]` right after a
    path-bearing flag, or right before an escaped file name, stops at the space inside it.
    Parse the words instead (`_hostcase.split` / `_hostcase.printed_commands`) or match the
    exact quoted word (`_hostcase.quote` / `_hostcase.expected_root`).
    """

    def violations(self, filename, source):
        helper = globals().get("printed_path_findings")
        self.assertIsNotNone(helper, "printed_path_findings must exist next to PrintedRootScanTests")
        return helper(filename, source)

    def test_scan_rejects_a_weak_path_match(self):
        bad = (
            'self.assertRegex(text, r"performance\\.py --root \\S+ --session sess-123 status")',
            'self.assertRegex(text, r"--root (\\S+)")',
            'self.assertRegex(text, r"--root [^\\s]+ --home [^ ]+")',
            'self.assertRegex(text, r"--projects-dir=\\S+")',
            'self.assertRegex(text, r"--gateway-log (\\S+)")',
            'self.assertRegex(text, r"python3 -I -B \\S*activation\\.py clear-default")',
            'self.assertRegex(text, r"\\S*[\\w.-]+\\.py")',
            're.findall(r"--session-file \\S+", text)',
            're.search(r"--home \\S+", text)',
            'pattern = re.compile(r"--project \\S+")',
        )
        for snippet in bad:
            with self.subTest(snippet=snippet):
                self.assertTrue(self.violations("example.py", "def t(self):\n    %s\n" % snippet), snippet)

    def test_scan_ignores_a_weak_match_for_a_non_path_flag(self):
        good = (
            'self.assertNotRegex(text, r"--user \\S+ --session sess-123 status")',
            're.sub(r" --since \\S+$", "", line)',
            'self.assertRegex(text, r"--session \\S+ --platform \\S+")',
            'self.assertRegex(text, r"--scope \\S+ --task-name \\S+")',
            're.compile(r"python3((?:\\s+-[A-Za-z]+)*)\\s+(-m\\s+unittest|(?:\\S*/)?build_release\\.py)")',
            're.compile(r\'python3((?:\\s+-\\w+)*)\\s+"?[^\\s"]*/scripts/[\\w.-]+\\.py\\b\')',
            'self.assertRegex(text, r"--project-root <project-root>")',
            'self.assertNotRegex(text, re.escape("--root ") + r"\\S+")',
        )
        for snippet in good:
            with self.subTest(snippet=snippet):
                self.assertEqual(self.violations("example.py", "def t(self):\n    %s\n" % snippet), [], snippet)

    def test_regex_constants_do_not_match_a_path_by_its_characters(self):
        violations = []
        for path in sorted(HERE.glob("test_*.py")):
            violations.extend(self.violations(path.name, path.read_text(encoding="utf-8")))
        self.assertEqual(violations, [])


class PrintedRootScanTests(unittest.TestCase):
    def test_printed_command_assertions_use_expected_root(self):
        # Reviewed exceptions are keyed by file and line, with a reason.
        allowlist = {('test_performance_controller.py', '"git", "-C", str(self.root)'):
                     'Git restore prints a literal working directory, not a guard/controller root.'}
        violations = []
        for path in HERE.glob('test_*.py'):
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr.startswith('assert')):
                    continue
                text = ast.get_source_segment(source, node)
                if not any(x in text for x in ('str(self.root)', 'str(root)')):
                    continue
                if not any(x in text for x in ('argv', 'command', 'reason', '_hostcase.split', '_hostcase.quote',
                                                 '_hostcase.expected_root', '_hostcase.printed_commands')):
                    continue
                if not any(name == path.name and fragment in text for name, fragment in allowlist):
                    violations.append('%s:%s' % (path.name, node.lineno))
        self.assertEqual(violations, [])


class BomRewriteScanTests(unittest.TestCase):
    # Reviewed publication sites: generated state, byte-exact copies/restores,
    # or transformations that retain the BOM as part of their lossless text.
    ALLOWLIST = {
        ("stack_hosts.py", "record_receipts", "_atomic_write"): "generated receipt state",
        ("stack_hosts.py", "_atomic_write", "atomic_write"): "atomic writer delegation",
        ("stack_hosts.py", "backup_corrupt_receipts", "replace_contained"): "byte-exact rename",
        ("stack_install.py", "_save", "_atomic_write"): "generated consent state",
        ("stack_install.py", "write_wrapper", "_atomic_write"): "generated wrapper",
        ("stack_install.py", "write_file", "_atomic_write"): "generated service file",
        ("stack_install.py", "spawn_background", "_atomic_write"): "generated pid",
        ("stack_install.py", "record_install", "_atomic_write"): "generated install state",
        ("stack_install.py", "_load_for_update", "_atomic_write"): "byte-exact corrupt backup",
        ("stack_install.py", "_load_for_update", "replace_contained"): "byte-exact corrupt backup rename",
        ("stack_install.py", "_run_service_file_plan", "_atomic_write"): "byte-exact backup and restore",
        ("stack_install.py", "provision_node", "replace_contained"): "publish downloaded binary",
        ("stack_install.py", "apply_agentmemory_env", "backup_file"): "byte-exact backup",
        ("stack_install.py", "apply_agentmemory_env", "_atomic_write"): "lossless decoding retains BOM",
        ("stack_install.py", "apply_project_gitignore", "_atomic_write"): "lossless decoding retains BOM",
        ("stack.py", "save_post_install", "atomic_write"): "generated state",
        ("stack.py", "run_leanctx_config", "atomic_write"): "generated receipt",
        ("stack.py", "run_leanctx_config", "backup_file"): "byte-exact backup",
        ("stack.py", "rollback", "atomic_write"): "byte-exact LeanCTX config restore under its authorized root",
        ("stack.py", "save_tool_snapshot", "atomic_write"): "byte-exact snapshot",
        ("stack.py", "restore_instruction_files", "atomic_write"): "byte-exact restore",
        ("stack_runtime.py", "write_manifest", "atomic_write"): "generated manifest",
        ("stack_probe.py", "ask", "atomic_write"): "temporary probe fixture",
        ("stack_write.py", "backup_file", "atomic_write"): "byte-exact backup",
        ("stack_write.py", "atomic_write", "os.replace"): "atomic publication primitive",
        ("stack_write.py", "replace_contained", "os.replace"): "byte-exact rename primitive",
    }

    def violations(self, filename, source):
        tree = ast.parse(source)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        failures = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name == "replace":
                if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "os"):
                    continue
                name = "os.replace"
            if name not in ("write_text", "write_bytes", "atomic_write", "_atomic_write", "backup_file", "replace_contained", "os.replace"):
                continue
            parent = node
            while parent in parents and not isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
                parent = parents[parent]
            key = (filename, getattr(parent, "name", "<module>"), name)
            # A rewritten value must explicitly pass through the shared helper.
            guarded = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                          and n.func.attr == "preserve_bom" for arg in node.args for n in ast.walk(arg))
            byte_copy = (key == ("stack_hosts.py", "apply", "_atomic_write") and len(node.args) > 1
                         and isinstance(node.args[1], ast.Name) and node.args[1].id == "original")
            if not guarded and not byte_copy and not self.ALLOWLIST.get(key):
                failures.append("%s:%s %s" % (filename, node.lineno, key))
        return failures

    def test_context_stack_rewrites_are_reviewed_and_guarded(self):
        scripts = HERE.parent / "skills/context-stack/scripts"
        violations = []
        for path in sorted(scripts.glob("*.py")):
            violations.extend(self.violations(path.name, path.read_text(encoding="utf-8")))
        self.assertEqual(violations, [])

    def test_sweep_rejects_deliberate_unguarded_write(self):
        self.assertTrue(self.violations("example.py", "def rewrite(p, text):\n    p.write_text(text)\n"))


class DiffMaskingScanTests(unittest.TestCase):
    # Only unified() may call the raw diff builder; it masks every emitted line.
    ALLOWLIST = {("stack.py", "unified", "unified_diff"): "masked by mask_secrets before return"}

    def test_context_stack_diff_builders_use_shared_masking(self):
        scripts = HERE.parent / "skills/context-stack/scripts"
        seen = set()
        for path in sorted(scripts.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for func in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                calls = [n for n in ast.walk(func) if isinstance(n, ast.Call)]
                names = [n.func.id if isinstance(n.func, ast.Name) else
                         n.func.attr if isinstance(n.func, ast.Attribute) else "" for n in calls]
                for call, name in zip(calls, names):
                    if name == "unified_diff":
                        key = (path.name, func.name, name)
                        self.assertIn(key, self.ALLOWLIST)
                        self.assertTrue(self.ALLOWLIST[key])
                        self.assertIn("mask_secrets", names)
                        seen.add(key)
                    elif name == "service_file_diff":
                        self.assertEqual(path.name, "stack.py")
                    elif name == "unified":
                        self.assertEqual(path.name, "stack.py")
                if path.name == "stack.py" and func.name == "service_file_diff":
                    self.assertIn("mask_args", names)
                    self.assertIn("unified", names)
                # Direct rendering of file reads must be explicitly reviewed.
                if any(name in ("print", "write") for name in names) and "read_text" in names:
                    self.fail("review direct file output: %s:%s" % (path.name, func.name))
        self.assertEqual(seen, set(self.ALLOWLIST))


class FixturePortabilityScanTests(unittest.TestCase):
    ALLOWLIST = {}

    def test_path_length_padding_is_not_fragile(self):
        # Entries: (path, function, explanation of why the count stays positive).
        allowlist = (
            ('tests/test_dispatch_guard.py', 'test_a_payload_exactly_at_the_cap_is_judged_as_before',
             'The cap is raised above the JSON envelope length before subtracting it.'),
        )
        hits = []
        for path in sorted(HERE.rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                padding = set()
                for node in ast.walk(function):
                    if isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Sub):
                        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'len' for n in ast.walk(node.value)):
                            padding.update(t.id for t in node.targets if isinstance(t, ast.Name))
                    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
                        for string, count in ((node.left, node.right), (node.right, node.left)):
                            if (isinstance(string, ast.Constant) and isinstance(string.value, str)
                                    and isinstance(count, ast.BinOp) and isinstance(count.op, ast.Sub)
                                    and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'len' for n in ast.walk(count))):
                                hits.append((path.relative_to(HERE.parent).as_posix(), function.name, node.lineno))
                for node in ast.walk(function):
                    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                            and node.func.attr in ('assertGreater', 'assertTrue')
                            and any(isinstance(n, ast.Name) and n.id in padding for n in ast.walk(node))):
                        hits.append((path.relative_to(HERE.parent).as_posix(), function.name, node.lineno))
        hits = [hit for hit in hits if not any(hit[:2] == entry[:2] and entry[2] for entry in allowlist)]
        self.assertEqual(hits, [], 'fragile path-length padding: %s' % (hits,))

    def test_signal_zero_probes_are_posix_guarded_or_reviewed(self):
        # Entries are (relative path, enclosing function, reason).
        allowlist = (
            ('skills/context-stack/scripts/stack_install.py', '_pid_alive',
             'Windows returns through the native process query before the POSIX probe.'),
            ('tests/test_stack_probe.py', '_process_alive',
             'Windows skips before reaching the POSIX probe.'),
        )
        root = HERE.parent
        paths = list(HERE.rglob('*.py')) + list((root / 'skills').glob('**/scripts/**/*.py'))
        unsafe = []
        for path in sorted(paths):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == 'os'
                        and node.func.attr == 'kill' and len(node.args) >= 2
                        and isinstance(node.args[1], ast.Constant) and node.args[1].value == 0):
                    continue
                ancestor = node
                function = '<module>'
                guarded = False
                while ancestor in parents:
                    child, ancestor = ancestor, parents[ancestor]
                    if isinstance(ancestor, (ast.FunctionDef, ast.AsyncFunctionDef)) and function == '<module>':
                        function = ancestor.name
                    if isinstance(ancestor, ast.If) and child in ancestor.body:
                        test = ancestor.test
                        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Attribute)
                                and isinstance(test.left.value, ast.Name) and test.left.value.id == 'os'
                                and test.left.attr == 'name' and len(test.ops) == 1
                                and isinstance(test.ops[0], ast.Eq) and len(test.comparators) == 1
                                and isinstance(test.comparators[0], ast.Constant)
                                and test.comparators[0].value == 'posix'):
                            guarded = True
                relative = path.relative_to(root).as_posix()
                if not guarded and not any(p == relative and f == function and reason for p, f, reason in allowlist):
                    unsafe.append('%s:%s:%s' % (relative, function, node.lineno))
        self.assertEqual(unsafe, [])

    def test_scan_detects_portability_hazards(self):
        source = '''\npath.write_text("a\\r\\nb")\nself.assertEqual(str(Path("/a/b")), "/a/b")\n'''
        self.assertEqual(len(fixture_hazards(source)), 2)
        self.assertEqual(fixture_hazards('path.write_text("a\\\\r\\\\nb", newline="")'), [])

    def test_test_fixtures_are_portable_or_reviewed(self):
        unsafe = []
        for path in sorted(HERE.glob('*.py')):
            for site in fixture_hazards(path.read_text(encoding='utf-8')):
                key = path.name + ':' + site
                if key not in self.ALLOWLIST:
                    unsafe.append(key)
        self.assertEqual(unsafe, [])


class LogDiagnosticScanTests(unittest.TestCase):
    # Gateway scan returns parsed model/effort fields, not raw log lines.
    ALLOWLIST = {'receipt.py:_gateway_scan:open(path, encoding="utf-8", errors="replace")':
                 "Gateway records are parsed into model and effort fields for receipts."}


def diagnostic_flows(source, filename):
    """Conservative local data-flow check, with explicit boundaries for repo-specific I/O helpers.

    Labels name the function containing the unsanitised flow, not the eventual CLI renderer.
    Returned protocol/data values are reviewed separately from diagnostics in the allowlist.
    """
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    tree = ast.parse(source)
    found = set()

    def walk(node):
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, scopes):
                yield from walk(child)

    def name(expr):
        return expr.attr if isinstance(expr, ast.Attribute) else getattr(expr, "id", "")

    def root(expr):
        while isinstance(expr, (ast.Subscript, ast.Attribute)):
            expr = expr.value
        return name(expr)

    def stream(expr):
        return (isinstance(expr, ast.Attribute) and name(expr.value) == "sys"
                and expr.attr in ("stdout", "stderr"))

    def log_path(expr):
        for node in ast.walk(expr):
            value = node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else name(node)
            if any(word in value.lower() for word in ("log", "server_output", "serveroutput")):
                return True
        return False

    for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.Module, *scopes[:2]))):
        fn_name = getattr(fn, "name", "<module>")
        nodes = list(walk(fn))
        tainted = {}
        log_paths, destinations = set(), set()

        def values(items):
            return set().union(*(sources(item) for item in items))

        def sources(node):
            if node is None:
                return set()
            if isinstance(node, ast.Call):
                called = name(node.func)
                recv = node.func.value if isinstance(node.func, ast.Attribute) else None
                if ((name(recv) == "stack_redact" and called in ("safe_diagnostic", "mask_log_line"))
                        or (filename, called) in {("stack_probe.py", "_error_text"),
                                                   ("performance.py", "_git_diagnostic")}):
                    return set()
                if called in ("communicate", "stderr_text", "stdout_text", "log_tail_lines", "_read_back", "ask", "runner"):
                    return {called}
                if called == "text" and filename == "performance.py":
                    return {"stdout"}  # _GitResult.text()
                if called in ("response", "probe_mcp", "mcp_handshake") and filename in ("stack.py", "stack_probe.py"):
                    return {"mcp_response"}
                if called in ("_default_opener", "_agentmemory_get") and filename == "stack_probe.py":
                    return {"http_body"}
                if called in ("open", "read_text", "readlines", "read"):
                    paths = ([recv] if recv else []) + node.args[:1]
                    mode = next((kw.value for kw in node.keywords if kw.arg == "mode"),
                                node.args[1] if len(node.args) > 1 else None)
                    if (called == "open" and isinstance(mode, ast.Constant) and isinstance(mode.value, str)
                            and not any(flag in mode.value for flag in "r+")):
                        return set()
                    if (any(log_path(path) or root(path) in log_paths for path in paths)
                            or filename == "receipt.py" and fn_name == "_gateway_scan" and called == "open"
                            or filename == "stack.py" and fn_name == "log_tail_lines" and called == "read_text"):
                        return {called} | sources(recv)
                if called in ("len", "bool", "any", "all", "isinstance", "issubclass", "hasattr", "sum",
                              "startswith", "endswith", "is_file", "exists", "same_path", "_hint"):
                    return set()
                return values([recv, *node.args, *node.keywords])
            if isinstance(node, ast.Attribute) and node.attr in ("stdout", "stderr", "output"):
                return set() if stream(node) or name(node.value) == "subprocess" else {node.attr}
            if isinstance(node, ast.Name):
                return tainted.get(node.id, set())
            if isinstance(node, ast.IfExp):
                return values((node.body, node.orelse))
            if isinstance(node, (ast.Compare, ast.UnaryOp)) and (
                    isinstance(node, ast.Compare) or isinstance(node.op, ast.Not)):
                return set()
            if isinstance(node, ast.comprehension):
                return set()  # items are propagated to the loop target below, not to the result directly
            return values(ast.iter_child_nodes(node))

        def bind(target, value, labels):
            if isinstance(target, (ast.Tuple, ast.List)):
                if isinstance(value, (ast.Tuple, ast.List)) and len(target.elts) == len(value.elts):
                    for part, item in zip(target.elts, value.elts):
                        bind(part, item, sources(item))
                else:
                    for index, part in enumerate(target.elts):
                        # These runners return (exit status, stdout, stderr), not three strings.
                        if index == 0 and isinstance(value, ast.Call) and name(value.func) in ("runner", "ask"):
                            continue
                        bind(part, value, labels)
                return
            key = root(target)
            if not key or key == "_":
                return
            tainted.setdefault(key, set()).update(labels)
            if isinstance(target, ast.Name) and value is not None:
                if log_path(value) or root(value) in log_paths or "open" in labels:
                    log_paths.add(key)
                if stream(value) or root(value) in destinations:
                    destinations.add(key)

        def diagnostic_labels(value):
            # Report only the value passed to a message/result sink, not its destination or condition.
            for label in sources(value):
                found.add(f"{filename}:{fn_name}:{label}")

        def writing_to_stream(recv):
            return recv is not None and (stream(recv) or name(recv) in destinations
                                        or name(recv) in ("out", "err") and filename == "stack.py")

        previous = None
        while True:
            state = ({k: frozenset(v) for k, v in tainted.items()}, frozenset(log_paths), frozenset(destinations))
            if state == previous:
                break
            previous = state
            for node in nodes:
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    for target in node.targets if isinstance(node, ast.Assign) else (node.target,):
                        bind(target, node.value, sources(node.value))
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                    bind(node.target, node.iter, sources(node.iter))
                elif isinstance(node, ast.withitem) and node.optional_vars:
                    bind(node.optional_vars, node.context_expr, sources(node.context_expr))
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
                        "append", "extend", "update", "add", "setdefault", "insert"):
                    bind(node.func.value, None, values([*node.args, *node.keywords]))

        for node in nodes:
            if isinstance(node, ast.Return):
                diagnostic_labels(node.value)
            elif isinstance(node, ast.Raise):
                diagnostic_labels(node.exc)
            elif isinstance(node, ast.Call):
                called = name(node.func)
                recv = node.func.value if isinstance(node.func, ast.Attribute) else None
                if (called in ("print", "say", "dump", "_fail", "fail", "refuse")
                        or called in ("write", "writelines") and writing_to_stream(recv)
                        or filename == "stack.py" and fn_name == "run_verify" and called == "add" and recv is None
                        or filename == "stack_install.py" and fn_name == "run_one" and called == "update"
                        and name(recv) == "entry"):
                    for value in [*node.args, *(kw.value for kw in node.keywords if kw.arg not in ("file", "flush"))]:
                        diagnostic_labels(value)
    return sorted(found)


class LogDiagnosticScanTests(unittest.TestCase):
    def test_scanner_flags_indirect_subprocess_and_log_output(self):
        source = '''\ndef leak(result, log_path):\n    text = result.stderr\n    print("failed: " + text)\n    content = log_path.read_text()\n    return {"error": content}\n'''
        self.assertEqual(set(diagnostic_flows(source, "sample.py")),
                         {"sample.py:leak:stderr", "sample.py:leak:read_text"})

    def test_scanner_tracks_message_values_not_control_flow_or_stream_destinations(self):
        source = '''
import json, sys

def report(proc, log_path):
    out, err = proc.communicate()
    data = {"status": "failed" if out else "empty"}
    data["error"] = err
    sys.stdout.write(json.dumps(data))
    with open(log_path) as stream:
        for line in stream:
            print(line, file=sys.stderr)

def other(proc, server_output):
    if proc.stderr:
        print("failed", file=sys.stderr)
    contents = server_output.read_text()
    print(len(contents))
    return stack_redact.safe_diagnostic(proc.stderr)

def status_only(ctx):
    rc, stdout, stderr = ctx.runner(["tool"])
    return {"rc": rc}

def streamed(log_path):
    alias = log_path
    handle = open(alias)
    return handle.readlines()

def update(result, failed):
    report = {}
    report.update(error=failed.output)
    sys.stderr.write(json.dumps(report))

print(result.stderr)
'''
        self.assertEqual(set(diagnostic_flows(source, "sample.py")), {
            "sample.py:report:communicate", "sample.py:report:open", "sample.py:update:output",
            "sample.py:streamed:open", "sample.py:streamed:readlines", "sample.py:<module>:stderr",
        })

    ALLOWLIST = {
        "stack.py:build_wire:mcp_response": "Structured MCP tool IDs are needed for disabled_tools and review of unknown capabilities.",
        "stack.py:log_tail_lines:read_text": "Internal line reader; the diagnostic caller masks lines and uses raw lines only to select a fixed hint.",
        "stack.py:run_verify:mcp_response": "Structured MCP tool IDs identify collisions and exposed capabilities; errors and serverInfo are sanitised.",
        "stack_install.py:node_version:ask": "Returns a numeric version tuple, never command output.",
        "stack_install.py:resolve_rtk_tag:ask": "The returned tag is restricted to vX.Y.Z.",
        "stack_probe.py:_default_runner:_read_back": "Internal subprocess adapter; consumers of ask/runner are scanned separately.",
        "stack_probe.py:agentmemory_health:http_body": "Health CLI prints HTTP status and fixed endpoint, never the body returned to API callers.",
        "stack_probe.py:ask:runner": "Internal subprocess adapter; consumers of ask/runner are scanned separately.",
        "stack_probe.py:mcp_handshake:mcp_response": "Internal parsed JSON-RPC data; CLI display of structured fields is reviewed separately.",
        "stack_probe.py:rtk_identity:ask": "Success returns a parsed version; failure text is sanitised.",
        "stack_probe.py:tool_versions:ask": "Success returns a parsed version; failure text is sanitised.",
        "identity.py:git_github_user:communicate": "Returns a git config username to the identity resolver, which validates it as a user ID.",
        "performance.py:_git:stderr": "Internal git result; consumers of stderr are scanned separately.",
        "performance.py:_git:stdout": "Internal git result; consumers of stdout are scanned separately.",
        "performance.py:_hooks_overridden:stdout": "Reported scope is restricted to the literal command and global values.",
        "performance.py:_index_entry:stdout": "Raw binary index entry is private rollback data consumed by git update-index.",
        "performance.py:_read_ledger_csv:communicate": "Internal CSV parser transport; payload is parsed and checked, not a diagnostic.",
        "performance.py:_ref_ledger:stdout": "Internal git blob bytes go to the ledger parser, not a diagnostic.",
        "performance.py:_remote_default:stdout": "Extracts a branch name from a symbolic HEAD ref, not git failure text.",
        "performance.py:_repository:stdout": "Exposes symbolic branch identifiers; does not expose the raw command output or toplevel.",
        "performance.py:_sync_merge:stdout": "Git blob bytes go into the ledger parser; ref comparisons control only fixed messages.",
        "performance.py:sync:stdout": "The commit field accepts only validated SHA-1/SHA-256 object IDs; failure streams are sanitised.",
        "performance.py:text:stdout": "Internal GitResult decoder; consumers of text() are scanned separately.",
        "receipt.py:_gateway_scan:open": "Log records are parsed into receipt model/effort fields; only fixed tags appear in errors.",
    }

    def test_subprocess_and_log_diagnostic_flows_are_reviewed(self):
        sites = set()
        root = HERE.parent / "skills"
        for folder in (root / "context-stack/scripts", root / "optimax/scripts"):
            for path in sorted(folder.glob("*.py")):
                sites.update(diagnostic_flows(path.read_text(encoding="utf-8"), path.name))
        self.assertFalse(sites - self.ALLOWLIST.keys(), "Unreviewed diagnostic flows: " +
                         repr(sorted(sites - self.ALLOWLIST.keys())))
        self.assertFalse(self.ALLOWLIST.keys() - sites, "Stale diagnostic allowlist entries: " +
                         repr(sorted(self.ALLOWLIST.keys() - sites)))



class WindowsLikeHostTests(unittest.TestCase):
    def test_activation_write_failure_runs_without_symlinks(self):
        result = run_isolated('test_performance_activation', 'ActivationControllerTests',
                              'test_default_write_failure_after_commit_is_reported_not_fatal', windows=True)
        self.assertEqual(outcome(result), 'passed')

    def test_stack_apply_entry_points_without_symlinks(self):
        for method, expected in (
            ('test_symlink_outside_home_is_refused_and_inside_is_preserved', 'skipped'),
            ('test_repo_wide_class_guard', 'passed'),
        ):
            with self.subTest(method=method):
                result = run_isolated('test_stack_hosts', 'ApplyTests', method, windows=True)
                self.assertEqual(outcome(result), expected)

    """Each affected test, alone, on a host that looks like Windows."""

    def check(self, targets, allowed):
        for target in targets:
            with self.subTest(test=label(target)):
                found = outcome(run_isolated(*target, windows=True))
                self.assertIn(found, allowed, "%s on a Windows-like host: %s" % (label(target), found))

    def test_fake_git_tests_skip(self):
        self.check(FAKE_GIT, ("skipped",))

    def test_posix_only_tests_skip(self):
        self.check(POSIX_ONLY, ("skipped",))

    def test_symlink_tests_skip_when_no_link_can_be_made(self):
        self.check(SYMLINKS, ("skipped",))

    def test_context_stack_tests_skip(self):
        self.check(STACK_SKIPS, ("skipped",))

    def test_tests_expecting_the_printed_command_expect_the_host_form_and_pass(self):
        self.check(HOST_QUOTING, ("passed",))


class SpacedTemporaryPathTests(unittest.TestCase):
    SPACED_TARGETS = (
        ("test_dispatch_guard", "UserIdHintTests", "test_the_guard_never_starts_a_process_to_find_an_id"),
        ("test_activation_user", "HookUserTests", "test_nothing_is_resolved_and_no_process_starts_when_the_hook_has_nothing_to_say"),
        ("test_ledger_sync", "LedgerSyncTests", "test_retry_classifier_ignores_hook_output_rejections_and_client_errors"),
        ("test_identity", "GitGithubUserTests", "test_it_runs_exactly_one_global_config_read_from_the_home_directory"),
        ("test_identity", "GitGithubUserTests", "test_no_home_means_no_command"),
    )

    # The eight class-B' targets (QB0): each asserts over printed command text with a pattern that
    # finds a path word by its characters. A spaced checkout breaks the script word in seven of
    # them; ReleaseFixTests matches only the --root word (a temporary path), so it passes here
    # and fails only under a spaced temporary parent.
    SPACED_CHECKOUT_TARGETS = (
        ("test_activation", "HookOutputTests", "test_unknown_user_gets_one_ready_on_command_and_is_told_what_the_id_is"),
        ("test_activation", "SecondRoundTests", "test_stale_project_pref_emits_fixed_line_on_startup"),
        ("test_activation", "ReleaseFixTests", "test_env_and_cwd_naming_one_project_report_it_once"),
        ("test_activation_user", "HookUserTests", "test_a_detected_id_is_stated_and_used_in_the_commands"),
        ("test_activation_user", "HookUserTests", "test_no_id_asks_once_with_one_ready_command"),
        ("test_activation_user", "StandingDefaultUserTests", "test_the_status_command_names_the_default_user_when_the_pin_differs"),
        ("test_activation_user", "StandingDefaultUserTests",
         "test_the_status_command_has_no_user_when_the_pin_is_the_default_user_so_the_session_ledger_applies"),
        ("test_activation_user", "NoDefaultNoOnCommandTests", "test_a_known_id_status_command_has_no_user"),
    )

    def check_fake_scripts_work_under_spaced_temporary_parent(self):
        # Positive control for FakeGitCannotRunTests, not a ("passed",) guard list:
        # where a target cannot run on this host (Windows: the fake git is a POSIX
        # shell script; no git on PATH for a git-gated target; a long-path host) it
        # skips with that host-limit reason instead of failing this control.
        targets = self.SPACED_TARGETS
        with tempfile.TemporaryDirectory(prefix="spaced parent ") as parent:
            with mock.patch.object(tempfile, "tempdir", parent):
                for target in targets:
                    with self.subTest(test=label(target)):
                        found = run_isolated(*target)
                        if found.skipped:
                            self.skipTest("host cannot run %s: %s" % (label(target), found.skipped[0][1]))
                        self.assertEqual(outcome(found), "passed")

    def test_must_pass_targets_pass_under_a_spaced_temporary_parent(self):
        # QB0 trigger 2: every must-pass target also passes when the temporary parent holds a
        # space, so a quoted spaced root is one shell word to each of them.
        with tempfile.TemporaryDirectory(prefix="spaced parent ") as parent:
            with mock.patch.object(tempfile, "tempdir", parent):
                for target in must_pass_targets():
                    with self.subTest(test=label(target)):
                        found = outcome(run_isolated(*target))
                        self.assertEqual(found, "passed", "%s under a spaced temporary parent: %s"
                                         % (label(target), found))

    def test_spaced_checkout_targets_pass_with_a_spaced_script_path(self):
        # QB0 trigger 3: the eight class-B' targets also pass when the checkout path holds a
        # space, so a quoted spaced script path is one shell word to each of them.
        for target in self.SPACED_CHECKOUT_TARGETS:
            with self.subTest(test=label(target)):
                found = outcome(run_isolated(*target, spaced_checkout=True))
                self.assertEqual(found, "passed", "%s with a spaced checkout path: %s"
                                 % (label(target), found))


# Every target the guards below require to pass: a skip there would make the check pass
# vacuously on that host, so none of them may reach a skip on any supported host.
# The SpacedTemporaryPath targets are not here: they are the positive control for
# FakeGitCannotRunTests, a list where a skip with a host-limit reason is allowed
# (B3), unlike a ("passed",) guard list. Their skip behaviour is pinned by
# FakeGitCannotRunTests.test_positive_control_skips_when_its_targets_cannot_run_on_this_host.
def must_pass_targets():
    targets = list(HOST_QUOTING)
    targets.append(('test_performance_activation', 'ActivationControllerTests',
                    'test_default_write_failure_after_commit_is_reported_not_fatal'))
    targets.append(('test_stack_hosts', 'ApplyTests', 'test_repo_wide_class_guard'))
    return tuple(targets)


def _module_classes(module):
    """AST class nodes of one test module, plus simple `from x import y` / `import x as y` links."""
    path = HERE / (module + ".py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return tree, {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}


def _base_class(module, klass, classes, seen):
    for base in klass.bases:
        name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
        if name in seen:
            continue
        seen.add(name)
        if name in classes:
            yield classes[name]
        elif isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id in ("base", "test_activation"):
            yield from _base_class("test_activation", name, _module_classes("test_activation")[1], seen)


def _hierarchy(module, cls):
    _, classes = _module_classes(module)
    seen = {cls}
    klass = classes.get(cls)
    if klass is None:
        return []
    chain = [klass]
    chain.extend(_base_class(module, klass, classes, seen))
    return chain


def _own_methods(klass):
    return {node.name: node for node in klass.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _reachable_methods(module, cls, method):
    """(owner, node) for the target method, its same-module helpers and its setUp/setUpClass chain."""
    chain = _hierarchy(module, cls)
    found = []
    seen = set()

    def add(owner, node):
        key = (owner.name, node.name, node.lineno)
        if key not in seen:
            seen.add(key)
            found.append((owner, node))

    def expand(owner, node, depth):
        add(owner, node)
        if depth <= 0:
            return
        for call in [n for n in ast.walk(node) if isinstance(n, ast.Call)]:
            func = call.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "self":
                wanted = func.attr
            elif isinstance(func, ast.Name):
                wanted = func.id
            else:
                continue
            for candidate in chain:
                methods = _own_methods(candidate)
                if wanted in methods:
                    key = (candidate.name, wanted, methods[wanted].lineno)
                    if key not in seen:
                        expand(candidate, methods[wanted], depth - 1)
                    break

    for owner in chain:
        methods = _own_methods(owner)
        if method in methods:
            expand(owner, methods[method], 4)
            break
    for owner in chain:
        for hook in ("setUpClass", "setUp"):
            methods = _own_methods(owner)
            if hook in methods:
                add(owner, methods[hook])
    return found


def _skip_reasons(module, cls, method):
    """Why a must-pass target might skip: reachable skip calls, skip decorators, _hostcase helpers."""
    path = HERE / (module + ".py")
    source = path.read_text(encoding="utf-8")
    tree, classes = _module_classes(module)
    reasons = []
    for owner in _hierarchy(module, cls):
        for deco in owner.decorator_list:
            segment = ast.get_source_segment(source, deco) or ""
            if "skip" in segment:
                reasons.append("%s class decorator %s" % (owner.name, segment))
    hostcase = (HERE / "_hostcase.py").read_text(encoding="utf-8")
    hostcase_tree = ast.parse(hostcase)
    hostcase_funcs = {node.name: node for node in hostcase_tree.body
                      if isinstance(node, ast.FunctionDef)}
    for owner, node in _reachable_methods(module, cls, method):
        for deco in node.decorator_list:
            segment = ast.get_source_segment(source, deco) or ""
            if "skip" in segment or "needs_" in segment or "posix_only" in segment:
                reasons.append("%s.%s decorator %s" % (owner.name, node.name, segment))
        for call in [n for n in ast.walk(node) if isinstance(n, ast.Call)]:
            func = call.func
            # self.skipTest("...") / unittest.SkipTest(...) / skipTest(...) called from base.TestCase
            spelling = ""
            if isinstance(func, ast.Attribute):
                spelling = func.attr
            elif isinstance(func, ast.Name):
                spelling = func.id
            if spelling in ("skipTest", "SkipTest", "skip"):
                segment = ast.get_source_segment(source, call) or spelling
                reasons.append("%s.%s line %s: %s" % (owner.name, node.name, call.lineno, segment[:120]))
            # _hostcase.require_* / needs_* helpers, and their own bodies
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "_hostcase":
                helper = hostcase_funcs.get(func.attr)
                if helper is not None:
                    for inner in ast.walk(helper):
                        if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute) \
                                and inner.func.attr == "skipTest":
                            reasons.append("%s.%s line %s: _hostcase.%s" % (owner.name, node.name, call.lineno, func.attr))
                            break
    return reasons


class MustPassNeverSkipsTests(unittest.TestCase):
    """B0 class closure: no must-pass guard target may reach a skip, statically or on a simulated host."""

    def test_no_must_pass_target_can_skip_statically(self):
        failures = []
        for target in must_pass_targets():
            with self.subTest(test=label(target)):
                reasons = _skip_reasons(*target)
                if reasons:
                    failures.append("%s: %s" % (label(target), "; ".join(reasons)))
        self.assertEqual(failures, [], "must-pass targets that can skip:\n" + "\n".join(failures))

    def test_no_must_pass_target_skips_on_a_long_path_host(self):
        for target in must_pass_targets():
            with self.subTest(test=label(target)):
                found = outcome(run_isolated(*target, long_path=True))
                self.assertEqual(found, "passed", "%s on a long-path host: %s" % (label(target), found))

    def test_no_must_pass_target_skips_without_git(self):
        for target in must_pass_targets():
            with self.subTest(test=label(target)):
                found = outcome(run_isolated(*target, no_git=True))
                self.assertEqual(found, "passed", "%s without git: %s" % (label(target), found))


class FakeGitCannotRunTests(unittest.TestCase):
    """Where the fake git cannot be started, a test about git must fail or skip: it never passes by seeing nothing."""

    def run_positive_control_on_this_host(self):
        SpacedTemporaryPathTests().check_fake_scripts_work_under_spaced_temporary_parent()
        for target in FAKE_GIT:
            with self.subTest(test=label(target)):
                found = outcome(run_isolated(*target, git_fails=True))
                self.assertTrue(found.startswith(("failure", "skipped")), "%s passed vacuously: %s" % (label(target), found))

    def test_no_fake_git_test_passes_when_git_cannot_start(self):
        self.run_positive_control_on_this_host()

    def test_positive_control_skips_when_its_targets_cannot_run_on_this_host(self):
        # B3: the positive control above (SpacedTemporaryPathTests at :736, run here as
        # its control) asserts "passed" for its targets. Where a target cannot run on
        # this host (Windows: the fake git is a POSIX shell script; no git on PATH for
        # a git-gated target; a long-path host), the control must skip with a host-limit
        # reason, never fail. A ("passed",) guard list may not accept that skip.
        def skipped_targets(module, cls, method, **kwargs):
            fake = unittest.TestResult()
            fake.skipped.append((unittest.TestCase(), "host cannot run %s: the fake git is a POSIX shell script"
                                 % label((module, cls, method))))
            return fake

        def located_control():
            case = FakeGitCannotRunTests("run_positive_control_on_this_host")
            result = unittest.TestResult()
            unittest.TestSuite([case]).run(result)
            return result

        # A spaced target that cannot run here surfaces as "skipped" from run_isolated.
        with mock.patch.object(sys.modules[__name__], "run_isolated", skipped_targets):
            found = located_control()
        reason = "; ".join(text for _, text in found.skipped)
        self.assertEqual(outcome(found), "skipped",
                         "positive control on a host where its targets skip: %s" % outcome(found))
        self.assertIn("host cannot run", reason)
        self.assertIn("POSIX shell script", reason)


# ---------------------------------------------------------------------------------------------------------------- static
def test_files():
    return sorted(path for path in HERE.glob("test_*.py")
                  if path.name not in OTHER_LANES and not path.name.startswith(OTHER_LANE_PREFIX)
                  and path.name != "test_platform_guards.py")


def functions(path):
    """(class name, function node, decorator text, class decorator text, source) for every def in a test file."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    tree = ast.parse(text)
    for cls in [node for node in tree.body if isinstance(node, ast.ClassDef)]:
        cls_deco = " ".join(ast.get_source_segment(text, d) or "" for d in cls.decorator_list)
        for node in ast.walk(cls):
            if isinstance(node, ast.FunctionDef):
                deco = " ".join(ast.get_source_segment(text, d) or "" for d in node.decorator_list)
                yield cls.name, node, deco, cls_deco, "\n".join(lines[node.lineno - 1:node.end_lineno])


SKIP_TOKENS = ("except (OSError, NotImplementedError)", "skipIf", "skipUnless", "skipTest", "require_symlinks", "require_posix_shell", "_symlink_or_skip",
               "symlinks unavailable", "is_windows", 'os.name', "needs_symlinks", "needs_posix_shell", "posix_only")


def guarded(deco, cls_deco, source):
    return any(token in deco + cls_deco + source for token in SKIP_TOKENS)


STACK = "skills/context-stack/scripts/"
OPTIMAX = "skills/optimax/scripts/"
ALLOWLIST = {
    STACK + "stack_write.py:atomic_write:tempfile.mkstemp": "Exclusive staging beside the checked destination.",
    STACK + "stack_write.py:atomic_write:os.fdopen": "Writes only through the exclusive staging descriptor.",
    STACK + "stack_write.py:atomic_write:os.replace": "Publishes to the rechecked destination without following the leaf.",
    STACK + "stack_write.py:replace_contained:os.replace": "Resolves and checks both parents before replacing an entry.",
    STACK + "stack_write.py:open_append:open": "Opens only the resolved, checked path.",
    STACK + "stack_install.py:_consent_lock:os.open": "Windows lock name resolves through contained_path before opening.",
    STACK + "stack_install.py:provision_node:tar.extractall": "Extracts validated members only into a private mkdtemp directory.",
    OPTIMAX + "performance.py:_commit:tempfile.mkstemp": "Exclusive staging in model-perf after _safe_paths and _check_access.",
    OPTIMAX + "performance.py:_commit:os.open": "Exclusive staging relative to the _check_access-bound directory.",
    OPTIMAX + "performance.py:_commit:os.fdopen": "Writes only to the exclusive staging descriptor.",
    OPTIMAX + "performance.py:_commit:os.link": "No-replace publication relative to the _check_access-bound directory.",
    OPTIMAX + "performance.py:_commit:os.rename": "Windows no-replace publication after _safe_paths and _check_access.",
    OPTIMAX + "performance.py:_replace_file:os.replace": "Ledger publication after _safe_paths and _check_access in its callers.",
    OPTIMAX + "performance.py:_replace_ledger_bytes:tempfile.mkstemp": "Exclusive staging in model-perf after _safe_paths and _check_access.",
    OPTIMAX + "performance.py:_replace_ledger_bytes:os.open": "Exclusive staging relative to the _check_access-bound directory.",
    OPTIMAX + "performance.py:_replace_ledger_bytes:os.fdopen": "Writes only to the exclusive staging descriptor.",
    OPTIMAX + "performance.py:_write_backup:os.open": "Creates a new model-perf backup exclusively under the existing ledger transaction.",
    OPTIMAX + "performance.py:_write_backup:os.fdopen": "Writes only to the exclusive backup descriptor.",
}

# Only the imports/adapters actually wired to stack_write may accept root=.
# A similarly named helper in a new file is not automatically trusted.
CONTAINED_CALLS = {
    STACK + "stack.py": {"si.atomic_write", "rt.backup_file"},
    STACK + "stack_hosts.py": {"_atomic_write", "rt.atomic_write", "rt.replace_contained"},
    STACK + "stack_install.py": {"_atomic_write", "rt.atomic_write", "rt.open_append", "rt.backup_file", "rt.replace_contained"},
    STACK + "stack_probe.py": {"stack_runtime.atomic_write"},
    STACK + "stack_runtime.py": {"atomic_write", "open_append"},
    STACK + "stack_write.py": {"atomic_write"},
    OPTIMAX + "activation.py": {"_atomic_write", "_writer_runtime().atomic_write"},
    OPTIMAX + "performance.py": {"activation._writer_runtime().open_append"},
}


def script_write_sites():
    raw_names = {"write_text", "write_bytes", "touch", "atomic_write", "_atomic_write",
                 "open_append", "backup_file", "replace_contained", "rename", "extractall"}
    raw_calls = {"os.replace", "os.rename", "os.link", "os.symlink", "tempfile.mkstemp",
                 "tempfile.NamedTemporaryFile", "shutil.move", "shutil.copy", "shutil.copyfile",
                 "shutil.copy2", "shutil.copytree", "shutil.copyfileobj", "shutil.copymode", "shutil.copystat"}
    for path in sorted((HERE.parent / "skills").glob("**/scripts/*.py")):
        file = path.relative_to(HERE.parent).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        aliases = {}
        flag_assignments = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                aliases.update((item.asname, item.name) for item in node.names if item.asname)
            elif isinstance(node, ast.ImportFrom):
                aliases.update((item.asname or item.name, (node.module or "") + "." + item.name) for item in node.names)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        if isinstance(node.value, (ast.Name, ast.Attribute)):
                            aliases[target.id] = ast.unparse(node.value)
                        if {"O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC"} & set(re.findall(r"\w+", ast.unparse(node.value))):
                            scope = parents.get(node)
                            while scope is not None and not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                scope = parents.get(scope)
                            flag_assignments.setdefault(scope, set()).add(target.id)

        def resolve(qualified):
            seen = set()
            while qualified.split(".", 1)[0] in aliases and qualified not in seen:
                seen.add(qualified)
                head, dot, tail = qualified.partition(".")
                replacement = aliases[head]
                qualified = replacement + dot + tail
                if replacement.split(".", 1)[0] == head:
                    break
            return qualified

        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            function = parents.get(call)
            while function is not None and not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function = parents.get(function)
            spelling = ast.unparse(call.func)
            qualified = resolve(spelling)
            name = qualified.rsplit(".", 1)[-1]
            is_write = name in raw_names or qualified in raw_calls
            if name == "replace" and qualified not in raw_calls:
                is_write = len(call.args) == 1 or any(kw.arg == "target" for kw in call.keywords)
            if qualified == "os.open":
                flags = list(call.args[1:2]) + [kw.value for kw in call.keywords if kw.arg == "flags"]
                tokens = set(re.findall(r"\w+", " ".join(ast.unparse(flag) for flag in flags)))
                write_flags = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC"}
                is_write = bool(tokens & (write_flags | flag_assignments.get(function, set()) |
                                         flag_assignments.get(None, set())))
            elif name in ("open", "fdopen"):
                # Builtin/io opens take a file first; Path.open takes the mode first.
                method = isinstance(call.func, ast.Attribute) and qualified not in {
                    "io.open", "builtins.open", "os.fdopen", "tarfile.open"}
                index = 0 if method else 1
                modes = list(call.args[index:index + 1]) + [kw.value for kw in call.keywords if kw.arg == "mode"]
                is_write = any(not isinstance(mode, ast.Constant) or
                               (isinstance(mode.value, str) and any(flag in mode.value for flag in "wax+"))
                               for mode in modes)
            if not is_write:
                continue
            if spelling in CONTAINED_CALLS.get(file, ()) and any(kw.arg == "root" for kw in call.keywords):
                continue
            yield "%s:%s:%s" % (file, function.name if function else "<module>", spelling)


# Exceptions are keyed by relative file, enclosing function, and read expression.
BOM_READ_ALLOWLIST = {
    'skills/context-stack/scripts/stack_hosts.py:_validate_written:Path(path).read_bytes()':
        'Byte-exact comparison of a file just written; TOML BOM is stripped before parsing.',
    'skills/context-stack/scripts/stack_install.py:_load_for_update:path.read_bytes()':
        'Byte-exact backup copy of the consent file before a lossy save; parsing uses read_utf8.',
    'skills/context-stack/scripts/stack_hosts.py:apply:target.read_bytes()':
        'Preimage bytes are preserved for backup and BOM-safe decoded separately.',
    "skills/optimax/scripts/ladder.py:main:Path(arguments[0]).read_text(encoding='utf-8-sig')":
        'Isolated standalone entry point already decodes the BOM.',
    "skills/optimax/scripts/native_dispatch.py:main:Path(argv[0]).read_text(encoding='utf-8-sig')":
        'Isolated standalone entry point already decodes the BOM.',
    'skills/optimax/scripts/performance.py:_read_ledger_csv:stream.buffer.read()':
        'Byte read checks the ledger CSV preimage, not the JSON fields parsed later.',
    'skills/optimax/scripts/receipt.py:_read_jsonl:Path(path).read_bytes()':
        'JSONL must retain individual invalid UTF-8 lines; the leading BOM is removed in bytes.',
    "skills/optimax/scripts/receipt.py:_claude_completion:meta_path.read_text(encoding='utf-8-sig')":
        'Standalone receipt script already decodes the BOM.',
    "skills/optimax/scripts/receipt.py:_load_models:Path(path).read_text(encoding='utf-8-sig')":
        'Standalone receipt script already decodes the BOM.',
    'skills/optimax/scripts/work_breakdown.py:main:sys.stdin.buffer.read()':
        'Standard input is not a file path and is already decoded with utf-8-sig.',
}


def parser_read_sites(source, filename):
    """Conservatively inventory reads in functions that parse JSON or TOML."""
    tree = ast.parse(source, filename=filename)
    sites = []
    for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        calls = [n for n in ast.walk(function) if isinstance(n, ast.Call)]
        parses = any(isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name)
                     and c.func.value.id in ('json', 'tomllib', 'stack_toml')
                     and c.func.attr in ('load', 'loads', 'check', 'list_servers', 'get_server') for c in calls)
        if not parses:
            continue
        for call in calls:
            if (isinstance(call.func, ast.Attribute) and call.func.attr in ('read_text', 'read_bytes', 'read')
                    or isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
                    and call.func.value.id in ('json', 'tomllib') and call.func.attr == 'load'):
                sites.append('%s:%s:%s' % (filename, function.name, ast.unparse(call)))
    return sites


class BomParserReadTests(unittest.TestCase):
    def test_sweep_detects_synthetic_unsafe_read(self):
        source = 'def parse(path):\n    return json.loads(path.read_text())\n'
        self.assertEqual(parser_read_sites(source, 'example.py'),
                         ['example.py:parse:path.read_text()'])

    def test_jsonl_reader_accepts_leading_bom(self):
        import tempfile
        sys.path.insert(0, str(HERE.parent / 'skills/optimax/scripts'))
        try:
            receipt = importlib.import_module('receipt')
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'events.jsonl'
                path.write_bytes(b'\xef\xbb\xbf{"type":"event"}\n')
                self.assertEqual(receipt._read_jsonl(path), ([{'type': 'event'}], False))
        finally:
            sys.path.pop(0)

    def test_parser_reads_use_shared_bom_reader(self):
        sites = []
        root = HERE.parent
        for path in sorted((root / 'skills').glob('**/scripts/*.py')):
            sites.extend(parser_read_sites(path.read_text(encoding='utf-8'), path.relative_to(root).as_posix()))
        self.assertEqual([site for site in sites if site not in BOM_READ_ALLOWLIST], [])


SHELL_INTERPOLATION_ALLOWLIST = {
    'test_stack_cli.py:write_exe:body': 'Python source is intentionally inserted as the program body.',
    'test_stack_install.py:exe:body': 'Caller supplies the complete shell program body.',
    'test_stack_install.py:test_explicit_command_for_context_mode_wrapper:pkg / "cli.bundle.mjs"': 'Fixture metadata is in a shell comment.',
    'test_stack_probe.py:exe:output': 'All callers supply fixed version literals.',
    'test_stack_probe.py:test_context_mode_wrapper_version_is_read_from_package_next_to_entry:pkg / "cli.bundle.mjs"': 'Fixture metadata is in a shell comment.',
    'test_stack_probe.py:test_p4b_r1_10_a_wrapper_entry_path_with_a_space_resolves_whole:entry': 'Fixture metadata is in a shell comment.',
}


# Session-wide reporting and diagnostics intentionally include runs from both platforms.
RESERVATION_SESSION_ALLOWLIST = {
    'dispatch_guard.py:data.get("session") == holder.session': 'Follow-up diagnostics need all session launches.',
    'dispatch_guard.py:data.get("session") == session': 'Dispatch diagnostics and foreign-platform rejection need all launches.',
    'dispatch_guard.py:data.get("session") == holder.session and run_id not in scan.assessed and _RUN_ID.fullmatch(run_id) and (generation is None or data.get("session_generation") == generation)': 'Stop reports pending runs on either platform.',
    'performance.py:run["session"] == session and run_id not in state["assessments"] and (latest is not None) and (run["session_generation"] != latest["generation"])': 'Status reports stale runs on either platform.',
    'performance.py:run["session"] == session and run_id in state["assessments"] and ((data := state["assessments"][run_id])["request"]["verified"] is False) and (abandoned_target(data["request"]["execution_id"], run_id, run["platform"]) is None)': 'Status reports unverified runs on either platform.',
    'performance.py:run["session"] == session': 'Template inference finds the latest platform for the session.',
    'performance.py:item["session"] == session': 'Assessment guidance infers the latest platform for the session.',
}


def reservation_session_filters(source, filename):
    def field(node):
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and isinstance(node.slice, ast.Constant)):
            return node.value.id, node.slice.value
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'get' and isinstance(node.func.value, ast.Name)
                and node.args and isinstance(node.args[0], ast.Constant)):
            return node.func.value.id, node.args[0].value
        return None

    for node in ast.walk(ast.parse(source, filename=filename)):
        if isinstance(node, ast.comprehension):
            conditions = node.ifs
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == 'filter' and node.args and isinstance(node.args[0], ast.Lambda)):
            conditions = [node.args[0].body]
        else:
            continue
        for condition in conditions:
            comparisons = [n for n in ast.walk(condition) if isinstance(n, ast.Compare)]
            sessions = {f[0] for c in comparisons for n in [c.left] + c.comparators
                        if (f := field(n)) and f[1] == 'session'}
            platforms = {f[0] for c in comparisons for n in [c.left] + c.comparators
                         if (f := field(n)) and f[1] == 'platform'}
            if sessions:
                key = filename + ':' + ast.unparse(condition).replace("'", '"')
                yield key, sessions <= platforms


CONFIG_COMMAND_ALLOWLIST = {
    STACK + 'stack.py:install_entries': 'Only previews installer plans without executing commands.',
    STACK + 'stack.py:cmd_install': 'Runs installer plans rather than LeanCTX config repairs.',
    STACK + 'stack.py:execute_wire': 'Runs post-install, service and index plans, not config-set plans.',
    STACK + 'stack.py:cmd_wire': 'Runs project index plans rather than config-set plans.',
    STACK + 'stack_install.py:_default_spawn': 'Generic detached service launcher receives dynamic argv.',
    STACK + 'stack_probe.py:_default_runner': 'Generic runner receives dynamic argv; config repairs are backed up by their caller.',
    STACK + 'stack_probe.py:mcp_handshake': 'Starts a dynamic MCP server argv for a handshake, not a config command.',
    OPTIMAX + 'identity.py:git_github_user': 'Dynamic git arguments are the fixed global config read query.',
    OPTIMAX + 'performance.py:_git': 'Generic git runner handles ledger operations, not user config mutations.',
    OPTIMAX + 'performance.py:_read_ledger_csv': 'Starts an isolated CSV parser with a dynamic field limit.',
}


def config_command_sites(source, filename):
    tree = ast.parse(source)
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    def calls_in(function):
        # Nested definitions are not executed merely by defining them.
        def walk(node):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                if isinstance(child, ast.Call):
                    yield child
                yield from walk(child)
        return sorted(walk(function), key=lambda n: (n.lineno, n.col_offset))
    calls = {f.name: calls_in(f) for f in functions}
    helpers = set()
    while True:
        found = {name for name, nodes in calls.items() if any(
            ast.unparse(c.func) in {'rt.backup_file', 'stack_write.backup_file'} | helpers for c in nodes)}
        if found <= helpers:
            break
        helpers |= found
    for function in functions:
        backed = False
        for call in calls_in(function):
            name = ast.unparse(call.func)
            if name in {'rt.backup_file', 'stack_write.backup_file'} | helpers:
                backed = True
            if name == 'run_plan_preserving_instructions':
                mutates = True
            elif name in ('subprocess.run', 'subprocess.Popen', 'subprocess.call', 'subprocess.check_call', 'subprocess.check_output'):
                argv = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == 'args'), None)
                literals = {n.value for n in ast.walk(argv) if isinstance(n, ast.Constant) and isinstance(n.value, str)} if argv else set()
                fixed = isinstance(argv, (ast.List, ast.Tuple)) and all(isinstance(n, ast.Constant) for n in argv.elts)
                mutates = not fixed or {'config', 'set'} <= literals
            else:
                mutates = False
            if mutates and not backed:
                yield filename + ':' + function.name
                break


# Reviewed patches whose tests explicitly skip when the attribute is absent.
PLATFORM_PATCH_ALLOWLIST = {
    ("test_activation.py", "test_foreign_owner_rejected_for_project_pref_only", "os", "getuid"):
        "The test skips when os.getuid is absent.",
    ("test_activation_user.py", "test_a_file_owned_by_another_user_is_ignored", "os", "getuid"):
        "The test skips on Windows, where POSIX uids are unavailable.",
}


def platform_patch_violations(source, filename):
    optional = {
        "os": {"getuid", "geteuid", "getgid", "O_NOFOLLOW", "O_CLOEXEC",
               "fchmod", "getpgid", "killpg", "setsid"},
        "signal": {"SIGKILL", "SIGHUP"},
        "fcntl": {"flock", "fcntl", "lockf"},
    }
    tree = ast.parse(source, filename=filename)
    violations = []
    # Scan module-level calls too; assign each call its innermost function.
    scopes = [(tree, "<module>")]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scopes.append((node, node.name))
    owners = {}
    for scope, scope_name in scopes:
        for call in ast.walk(scope):
            if isinstance(call, ast.Call):
                owners[call] = scope_name
    for scope, scope_name in scopes:
        for call in ast.walk(scope):
            if owners.get(call) != scope_name:
                continue
            if not isinstance(call, ast.Call) or not call.args:
                continue
            func = call.func
            module = name = None
            if (isinstance(func, ast.Attribute) and func.attr == "object"
                    and ((isinstance(func.value, ast.Name) and func.value.id == "patch")
                         or (isinstance(func.value, ast.Attribute) and func.value.attr == "patch"))
                    and len(call.args) >= 2 and isinstance(call.args[1], ast.Constant)):
                target = call.args[0]
                module = target.id if isinstance(target, ast.Name) else (target.attr if isinstance(target, ast.Attribute) else None)
                name = call.args[1].value
            elif ((isinstance(func, ast.Name) and func.id == "patch")
                  or (isinstance(func, ast.Attribute) and func.attr == "patch")) and isinstance(call.args[0], ast.Constant):
                target = call.args[0].value
                if isinstance(target, str) and "." in target:
                    module, name = target.rsplit(".", 1)
            if name not in optional.get(module, set()):
                continue
            if any(k.arg == "create" and isinstance(k.value, ast.Constant) and k.value.value is True for k in call.keywords):
                continue
            key = (filename, scope_name, module, name)
            if key not in PLATFORM_PATCH_ALLOWLIST:
                violations.append((filename, call.lineno, module, name))
    return violations


class StaticPlatformChecks(unittest.TestCase):
    def test_write_scanner_self_tests_stay_out_of_the_checkout(self):
        recorded = []
        real = tempfile.TemporaryDirectory

        def recording(*args, **kwargs):
            recorded.append(kwargs.get("dir", args[3] if len(args) > 3 else None))
            return real(*args, **kwargs)

        with mock.patch.object(tempfile, "TemporaryDirectory", recording):
            self.test_write_scanner_catches_aliased_unsafe_helper()
            self.test_write_scanner_catches_path_open_at_module_scope()
        self.assertEqual(recorded, [None, None])

    def test_symlink_sweep_catches_public_helper(self):
        source = 'class Example:\n def helper(self):\n  os.symlink("a", "b")\n def test_example(self):\n  self.helper()\n'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test_example.py'
            path.write_text(source, encoding='utf-8')
            with mock.patch.object(sys.modules[__name__], 'HERE', Path(directory)):
                with self.assertRaises(AssertionError):
                    self.test_symlink_call_graph_is_guarded()

    def test_symlink_call_graph_is_guarded(self):
        violations = []
        allowlist = {
            ('test_activation_user.py', 'test_the_hook_scan_finds_the_same_ledgers_as_the_controller'): 'Optional link is caught; remaining inventory is still checked.',
        }
        for path in sorted(HERE.glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            functions_by_name = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions_by_name.setdefault(node.name, []).append(node)
            def guarded_node(node):
                return any(isinstance(d, ast.Attribute) and d.attr == 'needs_symlinks'
                           for d in node.decorator_list)
            def walk(node, seen):
                if id(node) in seen or guarded_node(node):
                    return False
                seen.add(id(node))
                protected = set()
                for block in (n for n in ast.walk(node) if isinstance(n, ast.Try)):
                    for handler in block.handlers:
                        types = {n.id for n in ast.walk(handler.type) if isinstance(n, ast.Name)} if handler.type else set()
                        if 'OSError' in types and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'skipTest' for n in ast.walk(handler)):
                            for statement in block.body:
                                protected.update(id(n) for n in ast.walk(statement))
                calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
                if any(isinstance(c.func, ast.Attribute) and c.func.attr == 'require_symlinks' for c in calls):
                    return False
                for call in calls:
                    if id(call) in protected:
                        continue
                    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, 'id', '')
                    if name in ('symlink_to', 'hardlink_to') or (name == 'symlink' and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id == 'os'):
                        return True
                    if name in ('require_symlinks', '_symlink_or_skip'):
                        return False
                    if name != '_symlink_or_skip' and any(walk(target, seen) for target in functions_by_name.get(name, ())):
                        return True
                return False
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name.startswith('test_') and (path.name, node.name) not in allowlist and walk(node, set()):
                    violations.append('%s:%s' % (path.name, node.name))
        self.assertEqual(violations, [])


    def test_optional_platform_patches_are_portable(self):
        sample = '''\ndef test_example():\n    patch.object(os, "getuid", None)\n    patch("signal.SIGKILL", 1)\n    patch.object(os, "O_NOFOLLOW", 0, create=True)\n'''
        self.assertEqual(len(platform_patch_violations(sample, "sample.py")), 2)
        violations = []
        for path in HERE.glob("*.py"):
            violations.extend(platform_patch_violations(path.read_text(encoding="utf-8-sig"), path.name))
        self.assertEqual(violations, [])

    def test_config_command_sweep_inventory(self):
        sites = []
        for directory in (STACK, OPTIMAX):
            for path in sorted((HERE.parent / directory).glob('*.py')):
                filename = path.relative_to(HERE.parent).as_posix()
                sites.extend(config_command_sites(path.read_text(encoding='utf-8'), filename))
        self.assertEqual(sorted(set(sites) - set(CONFIG_COMMAND_ALLOWLIST)), [])
        self.assertEqual(sorted(set(CONFIG_COMMAND_ALLOWLIST) - set(sites)), [])

    def test_config_command_sweep_detects_unbacked_commands(self):
        source = 'def repair():\n    subprocess.run(["lean-ctx", "config", "set", "x", "y"])\n'
        self.assertEqual(list(config_command_sites(source, 'example.py')), ['example.py:repair'])
        safe = 'def repair():\n    rt.backup_file(a, b, root=r)\n    subprocess.run(["lean-ctx", "config", "set", "x", "y"])\n'
        self.assertEqual(list(config_command_sites(safe, 'example.py')), [])
        dynamic = 'def repair(argv):\n    subprocess.run(argv)\n'
        self.assertEqual(list(config_command_sites(dynamic, 'example.py')), ['example.py:repair'])
        helper = ('def save():\n    rt.backup_file(a, b, root=r)\n'
                  'def repair():\n    save()\n    subprocess.run(["lean-ctx", "config", "set"])\n')
        self.assertEqual(list(config_command_sites(helper, 'example.py')), [])
        late = ('def repair():\n    subprocess.run(["lean-ctx", "config", "set"])\n'
                '    rt.backup_file(a, b, root=r)\n')
        self.assertEqual(list(config_command_sites(late, 'example.py')), ['example.py:repair'])

    def test_reservation_scanner_finds_filter_calls(self):
        source = 'filter(lambda data: data.get("session") == session, launches)'
        self.assertEqual(list(reservation_session_filters(source, 'example.py')),
                         [('example.py:data.get("session") == session', False)])

    def test_reservation_session_filters_check_platform(self):
        scripts = HERE.parent / 'skills' / 'optimax' / 'scripts'
        sites = [site for path in sorted(scripts.glob('*.py'))
                 for site in reservation_session_filters(path.read_text(encoding='utf-8'), path.name)]
        missing = [key for key, checked in sites if not checked and key not in RESERVATION_SESSION_ALLOWLIST]
        self.assertFalse(missing, '\n'.join(missing))


    def test_write_scanner_catches_aliased_unsafe_helper(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.py"
            path.write_text("alias = atomic_write\ndef unsafe(path):\n    alias(path, 'x')\n    path.write_text('config')\n")
            with mock.patch.object(sys.modules[__name__], 'HERE', Path(folder)):
                with mock.patch.object(Path, "glob", side_effect=lambda pattern: iter([path])):
                    with self.assertRaisesRegex(AssertionError, "synthetic.py:unsafe:alias"):
                        self.test_script_writes_use_containment_checked_writer()
                    self.assertTrue(any(key.endswith(':unsafe:path.write_text') for key in script_write_sites()))

    def test_write_scanner_catches_path_open_at_module_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.py"
            path.write_text("Path('config').open('ab')\n")
            with mock.patch.object(sys.modules[__name__], 'HERE', Path(folder)):
                with mock.patch.object(Path, "glob", return_value=iter([path])):
                    with self.assertRaisesRegex(AssertionError, r"synthetic.py:<module>:Path\('config'\)\.open"):
                        self.test_script_writes_use_containment_checked_writer()

    def test_script_writes_use_containment_checked_writer(self):
        offenders = [key for key in script_write_sites() if key not in ALLOWLIST]
        self.assertEqual(offenders, [], "Write sites without a shared containment-checked writer: " + repr(offenders))

    def test_fcntl_acquisitions_have_non_fcntl_lock_paths(self):
        sites = []
        offenders = []
        for path in sorted((HERE.parent / 'skills').rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for fn in (node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
                calls = [node for node in ast.walk(fn) if isinstance(node, ast.Call)
                         and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                         and node.func.value.id == 'fcntl' and node.func.attr == 'flock'
                         and any(isinstance(arg, ast.Attribute) and arg.attr == 'LOCK_EX'
                                 for part in node.args for arg in ast.walk(part))]
                for call in calls:
                    sites.append((str(path.relative_to(HERE.parent)), call.lineno))
                    text = ast.get_source_segment(path.read_text(encoding='utf-8'), fn)
                    if not ('msvcrt' in text or '_locked_windows' in text):
                        offenders.append(sites[-1])
        self.assertTrue(sites, 'no fcntl acquisitions found')
        self.assertEqual(offenders, [], 'fcntl acquisitions without a fallback: %s' % (offenders,))

    def check_shell_scanner_rejects_unsafe_interpolations(self):
        samples = (
            'p.write_text("#!/bin/sh\\necho %s" % value); p.chmod(0o755)',
            'p.write_text("#!/bin/sh\\necho {}".format(value)); p.chmod(0o755)',
            'p.write_text(f"#!/bin/sh\\necho {value}"); p.chmod(0o755)',
            'subprocess.run("echo %s" % value, shell=True)',
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test_synthetic.py'
            for sample in samples:
                with self.subTest(sample=sample):
                    path.write_text('def example():\n    ' + sample + '\n', encoding='utf-8')
                    with mock.patch(__name__ + '.HERE', Path(tmp)):
                        with self.assertRaises(AssertionError):
                            self.check_shell_script_interpolations_are_quoted()

    def check_shell_script_interpolations_are_quoted(self):
        offenders = []
        for path in sorted(HERE.glob('*.py')):
            text = path.read_text(encoding='utf-8')
            tree = ast.parse(text)
            for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                nodes = list(ast.walk(function))
                assignments = {}
                for node in nodes:
                    if isinstance(node, (ast.Assign, ast.AnnAssign)):
                        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                        for target in targets:
                            if isinstance(target, ast.Name) and node.value is not None:
                                assignments.setdefault(target.id, []).append(node.value)
                executable = set()
                for node in nodes:
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'chmod':
                        executable.add(ast.dump(node.func.value))
                def inspect(expr, seen=()):
                    if isinstance(expr, ast.Name) and expr.id not in seen:
                        for value in assignments.get(expr.id, ()):
                            inspect(value, seen + (expr.id,))
                    elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod):
                        values = expr.right.elts if isinstance(expr.right, ast.Tuple) else [expr.right]
                        for value in values:
                            check(value, expr)
                        inspect(expr.left, seen)
                    elif isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == 'format':
                        for value in list(expr.args) + [k.value for k in expr.keywords]:
                            check(value, expr)
                    elif isinstance(expr, ast.JoinedStr):
                        for value in expr.values:
                            if isinstance(value, ast.FormattedValue):
                                check(value.value, expr)
                    elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
                        inspect(expr.left, seen)
                        inspect(expr.right, seen)
                    elif isinstance(expr, ast.IfExp):
                        inspect(expr.body, seen)
                        inspect(expr.orelse, seen)
                def check(value, expr):
                    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                            and isinstance(value.func.value, ast.Name) and value.func.value.id == 'shlex'
                            and value.func.attr == 'quote'):
                        return
                    snippet = ast.get_source_segment(text, value) or ast.dump(value)
                    key = path.name + ':' + function.name + ':' + snippet
                    if key not in SHELL_INTERPOLATION_ALLOWLIST:
                        offenders.append('%s:%s: %s' % (key, expr.lineno, ast.get_source_segment(text, expr)))
                for node in nodes:
                    if not isinstance(node, ast.Call) or not node.args:
                        continue
                    name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')
                    if name == 'write_text' and isinstance(node.func, ast.Attribute):
                        target = node.func.value
                        target_text = ast.get_source_segment(text, target) or ''
                        if (ast.dump(target) in executable or 'hook' in target_text
                                or '#!/bin/sh' in (ast.get_source_segment(text, node.args[0]) or '')):
                            inspect(node.args[0])
                    if name in ('fake_git', 'write_exe'):
                        inspect(node.args[-1])
                    if any(k.arg == 'shell' and isinstance(k.value, ast.Constant) and k.value.value is True for k in node.keywords):
                        inspect(node.args[0])
                    arg = node.args[0]
                    if isinstance(arg, (ast.List, ast.Tuple)) and len(arg.elts) >= 3:
                        cmd, flag, body = arg.elts[:3]
                        if (isinstance(cmd, ast.Constant) and str(cmd.value).split('/')[-1] in ('sh', 'bash')
                                and isinstance(flag, ast.Constant) and flag.value == '-c'):
                            inspect(body)
        self.maxDiff = None
        self.assertEqual(offenders, [])

    def test_all_stack_plan_calls_use_instruction_preservation(self):
        sites = []
        offenders = []
        for path in sorted((HERE.parent / 'skills/context-stack/scripts').glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'run_plan':
                    sites.append((path.name, node.lineno))
                    enclosing = [fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                                 and fn.lineno <= node.lineno <= fn.end_lineno]
                    if not any(fn.name == 'run_plan_preserving_instructions' for fn in enclosing):
                        offenders.append((path.name, node.lineno))
        self.assertTrue(sites, 'no run_plan calls found')
        self.assertEqual(offenders, [], 'unprotected run_plan sites: %s' % (offenders,))

    def test_fake_shebangs_and_proc_reads_use_safe_sites(self):
        self.check_shell_scanner_rejects_unsafe_interpolations()
        self.check_shell_script_interpolations_are_quoted()
        offenders = []
        sites = []
        for path in sorted(HERE.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr not in ("write_text", "write_bytes", "read_text", "read_bytes"):
                    continue
                for child in ast.walk(node):
                    if not isinstance(child, ast.Constant) or not isinstance(child.value, str):
                        continue
                    value = child.value
                    if node.func.attr.startswith("write") and value.startswith("#!"):
                        sites.append((path.name, node.lineno, "shebang"))
                        if not value.startswith(("#!/bin/sh\n", "#!/usr/bin/env node\n")):
                            offenders.append((path.name, node.lineno, "unsafe shebang"))
                    if node.func.attr.startswith("read") and value.startswith("/proc/"):
                        sites.append((path.name, node.lineno, "proc"))
                        helper = next((item for item in tree.body if isinstance(item, ast.FunctionDef)
                                       and item.name == "_process_alive"), None)
                        if path.name != "test_stack_probe.py" or helper is None or not (helper.lineno <= node.lineno <= helper.end_lineno):
                            offenders.append((path.name, node.lineno, "unshared proc read"))
        self.assertTrue(sites)
        self.assertEqual(offenders, [], sites)

    def test_skill_commonpath_calls_guard_valueerror(self):
        offenders = []
        sites = []
        for path in sorted((HERE.parent / 'skills').glob('**/scripts/*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Try):
                    continue
                guarded = any(isinstance(h.type, ast.Name) and h.type.id == 'ValueError'
                              or isinstance(h.type, ast.Tuple) and any(
                                  isinstance(t, ast.Name) and t.id == 'ValueError' for t in h.type.elts)
                              for h in node.handlers)
                if guarded:
                    sites.extend(n for stmt in node.body for n in ast.walk(stmt))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Attribute)
                        and isinstance(node.func.value.value, ast.Name)
                        and node.func.value.value.id == 'os'
                        and node.func.value.attr == 'path' and node.func.attr == 'commonpath'
                        and node not in sites):
                    offenders.append('{}:{}'.format(path.relative_to(HERE.parent), node.lineno))
        self.assertEqual(offenders, [])

    def offenders(self, wanted, only_tests=True, skip_tokens=SKIP_TOKENS, files=None):
        found = []
        for path in files or test_files():
            for cls, node, deco, cls_deco, source in functions(path):
                if only_tests and not node.name.startswith(("test_", "setUp", "fake_git", "git_returns")):
                    continue
                if wanted(source) and not any(token in deco + cls_deco + source for token in skip_tokens):
                    found.append("%s:%d %s.%s" % (path.name, node.lineno, cls, node.name))
        return found

    def test_every_symlink_is_made_behind_a_skip(self):
        found = self.offenders(lambda s: re.search(r"\.symlink_to\(|os\.symlink\(", s) is not None)
        self.assertEqual([], found)

    def test_every_fake_executable_script_is_behind_a_posix_skip(self):
        # Hooks that git itself runs (git for Windows carries its own sh) are the one exception: test_ledger_sync.py.
        found = self.offenders(lambda s: "#!/bin/sh" in s,
                               files=[p for p in test_files() if p.name != "test_ledger_sync.py"])
        self.assertEqual([], found)

    def test_every_test_that_runs_a_posix_shell_is_behind_a_posix_skip(self):
        found = self.offenders(lambda s: re.search(r'\["(?:bash|/bin/sh)"|"/bin/sh"', s) is not None)
        self.assertEqual([], found)

    def test_no_test_asserts_the_posix_heredoc_form_without_a_skip_or_a_windows_argument(self):
        # A POSIX heredoc needle (or the EOF terminator) only holds on a POSIX host: the test must
        # either sit behind a POSIX skip or request the Windows form explicitly with windows=.
        wanted = lambda s: re.search(r"<<'EOF'|\\nEOF\\n|== \"EOF\"", s) is not None
        found = []
        for path in test_files():
            for cls, node, deco, cls_deco, source in functions(path):
                if not node.name.startswith(("test_", "setUp", "fake_git", "git_returns")):
                    continue
                if wanted(source) and "windows=" not in source and not guarded(deco, cls_deco, source):
                    found.append("%s:%d %s.%s" % (path.name, node.lineno, cls, node.name))
        self.assertEqual([], found)

    def test_a_path_name_windows_forbids_comes_with_a_windows_branch(self):
        wanted = lambda s: re.search(r"""/ (?:"[^"\n]*\\[nt][^"\n]*"|'[^'\n]*"[^'\n]*')""", s) is not None
        self.assertEqual([], self.offenders(wanted, skip_tokens=SKIP_TOKENS))

    def test_permission_bits_are_only_asserted_behind_a_posix_skip(self):
        wanted = lambda s: re.search(r"stat_mode\(|S_IMODE\(", s) is not None
        self.assertEqual([], self.offenders(wanted, skip_tokens=SKIP_TOKENS))

    def test_windows_command_split_handles_embedded_quotes_and_joined_flags(self):
        import _hostcase
        words = [r'C:\Program Files\receipt.py', '--session-id=-dash-1', '{"key":"a b"}']
        command = subprocess.list2cmdline(words)
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            self.assertEqual(words, _hostcase.split(command))
            self.assertEqual(["--session-id=-dash-1"], _hostcase.split('--session-id="-dash-1"'))

    def test_printed_commands_returns_one_argv_per_printed_command(self):
        import _hostcase
        self.assertTrue(hasattr(_hostcase, "printed_commands"), "_hostcase.printed_commands must exist")
        spaced = ("Run `python3 -I -B '/tmp/spaced checkout/scripts/performance.py' --root "
                  "'/tmp/spaced parent/project' --session sess-123 status` now.")
        with mock.patch.object(_hostcase, "is_windows", return_value=False):
            self.assertEqual(_hostcase.printed_commands(spaced),
                             [["python3", "-I", "-B", "/tmp/spaced checkout/scripts/performance.py",
                               "--root", "/tmp/spaced parent/project", "--session", "sess-123", "status"]])
            plain = "Run `python3 -I -B /opt/scripts/performance.py --root /tmp/project --session sess-123 status` now."
            self.assertEqual(_hostcase.printed_commands(plain),
                             [["python3", "-I", "-B", "/opt/scripts/performance.py", "--root", "/tmp/project",
                               "--session", "sess-123", "status"]])
        windows_text = ('Run `python3 -I -B "C:\\Program Files\\scripts\\performance.py" --root '
                        '"C:\\work\\my project" --session sess-123 status` now.')
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            self.assertEqual(_hostcase.printed_commands(windows_text),
                             [["python3", "-I", "-B", r"C:\Program Files\scripts\performance.py",
                               "--root", r"C:\work\my project", "--session", "sess-123", "status"]])
        two = ("Run `python3 -I -B /opt/a.py --root /tmp/p --session s status` then "
               "`python3 -I -B /opt/a.py --root /tmp/p --session s on --user alice`.")
        with mock.patch.object(_hostcase, "is_windows", return_value=False):
            self.assertEqual(len(_hostcase.printed_commands(two)), 2)
            self.assertEqual(_hostcase.printed_commands(two)[1][-1], "alice")
        self.assertEqual(_hostcase.printed_commands("no commands here"), [])

    SHLEX_EXEMPT = {
        "test_activation_user.py": {"test_nothing_is_resolved_and_no_process_starts_when_the_hook_has_nothing_to_say", "test_the_guard_form_never_starts_git", "test_git_is_still_consulted_for_matching_when_gh_names_a_user"},
        "test_dispatch_guard.py": {"test_quote_helper_for_windows_paths", "test_the_guard_never_starts_a_process_to_find_an_id"},
        "test_identity.py": {"test_it_runs_exactly_one_global_config_read_from_the_home_directory", "test_no_home_means_no_command", "git_returns"},
        "test_stack_probe.py": {"test_context_mode_wrapper_version_is_read_from_package_next_to_entry", "test_p4b_r1_10_a_wrapper_entry_path_with_a_space_resolves_whole"},
        "test_ledger_sync.py": {"test_retry_classifier_ignores_hook_output_rejections_and_client_errors"},
        "test_doc_commands.py": {"test_repo_wide_stack_command_contract"},
        "test_stack_cli.py": {"write_exe", "test_the_rerun_is_shell_quoted"},
    }

    def test_printed_commands_use_host_aware_shell_helpers(self):
        # These calls exercise POSIX shell fixtures, a POSIX-specific quote implementation,
        # documentation examples, or stack's separately tested rerun quoting.
        self.assertEqual([], self._shlex_ban_offenders(), "Use _hostcase for printed command expectations and parsing")

    def test_a_printed_command_is_not_compared_with_a_posix_only_quote(self):
        wanted = lambda s: re.search(r"assert(?:Not)?In\([^\n]*shlex\.quote\(", s) is not None
        self.assertEqual([], self.offenders(wanted, skip_tokens=SKIP_TOKENS))

    def test_a_marker_that_proves_nothing_ran_has_a_positive_control(self):
        found = []
        for path in test_files():
            for cls, node, deco, cls_deco, source in functions(path):
                if not node.name.startswith("test_") or "assertFalse(marker.exists())" not in source:
                    continue
                if "assertTrue(marker.exists()" not in source:
                    found.append("%s:%d %s.%s" % (path.name, node.lineno, cls, node.name))
        self.assertEqual([], found)


    def _shlex_ban_offenders(self, files=None):
        found = []
        for path in sorted(HERE.glob("*.py")) if files is None else files:
            if path.name == "_hostcase.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                if function.name in self.SHLEX_EXEMPT.get(path.name, set()):
                    continue
                for call in ast.walk(function):
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                        owner = call.func.value
                        if (call.func.attr in ("quote", "split", "join") and
                            ((isinstance(owner, ast.Name) and owner.id == "shlex") or
                             (isinstance(owner, ast.Attribute) and owner.attr == "shlex"))):
                            found.append("%s:%d %s" % (path.name, call.lineno, function.name))
                    if isinstance(call, ast.ImportFrom) and call.module == "shlex":
                        found.append("%s:%d %s" % (path.name, call.lineno, function.name))
        return found

    def test_shlex_exemptions_still_hold_a_shlex_call(self):
        stale = []
        for path in sorted(HERE.glob("*.py")):
            names = self.SHLEX_EXEMPT.get(path.name)
            if not names:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            by_name = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    by_name.setdefault(node.name, []).append(node)
            for name in sorted(names):
                nodes = by_name.get(name, [])
                holds = False
                for function in nodes:
                    for call in ast.walk(function):
                        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                            owner = call.func.value
                            if call.func.attr in ("quote", "split", "join") and (
                                    (isinstance(owner, ast.Name) and owner.id == "shlex") or
                                    (isinstance(owner, ast.Attribute) and owner.attr == "shlex")):
                                holds = True
                        if isinstance(call, ast.ImportFrom) and call.module == "shlex":
                            holds = True
                if not holds:
                    stale.append("%s:%s" % (path.name, name))
        self.assertEqual([], stale, "Stale shlex exemptions (remove them): %s" % (stale,))

    def test_shlex_ban_catches_join_and_from_import(self):
        # Positive control: the expanded ban flags shlex.join and `from shlex import ...`.
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "test_bad.py"
            bad.write_text("import shlex\n\n"
                           "def check_a():\n    shlex.join(['x'])\n\n"
                           "def check_b():\n    from shlex import quote\n    quote('x')\n",
                           encoding="utf-8")
            found = self._shlex_ban_offenders(files=[bad])
            self.assertEqual(len(found), 2, found)

    def test_no_fixed_dialect_command_is_parsed_as_host_dialect(self):
        found = []
        for path in sorted(HERE.glob("*.py")):
            if path.name == "_hostcase.py":
                continue
            found.extend(dialect_mix_findings(path.name, path.read_text(encoding="utf-8")))
        self.assertEqual([], found, "Fixed-dialect text parsed as host dialect (pin is_windows or mark posix_only): %s" % (found,))

    def test_no_child_output_expectation_is_pinned_to_one_dialect(self):
        # Class 2b: positive controls first, then the repo itself.
        synth = (
            "import _hostcase\n"
            "from unittest.mock import patch\n"
            "class T:\n"
            "    def _posix_words(self, text):\n"
            "        with patch.object(_hostcase, \"is_windows\", return_value=False):\n"
            "            return _hostcase.split(text)\n"
            "    def test_bare_user(self):\n"
            "        reason = self.denial(payload)\n"
            "        self.assertIn(\"--user alice\", reason)\n"
            "    def test_branched(self):\n"
            "        reason = self.denial(payload)\n"
            "        if not _hostcase.child_is_windows():\n"
            "            self.assertIn(\"--user alice\", reason)\n"
            "    def test_mentions_the_helper_in_text_only(self):\n"
            "        reason = self.denial(payload)\n"
            "        note = \"child_split child_is_windows\"\n"
            "        self.assertIn(\"--session %s off\" % SESSION, reason)\n"
            "    @_hostcase.posix_only('posix spelling')\n"
            "    def test_skipped(self):\n"
            "        self.assertIn(\"--user alice\", self.denial(payload))\n"
            "    def test_quoted_hole(self):\n"
            "        self.assertIn(\"--root %s x\" % _hostcase.quote(root), self.cli(root))\n"
            "def via_helper(reason):\n"
            "    return _hostcase.child_split(reason)\n"
            "class U:\n"
            "    def test_through_a_helper(self):\n"
            "        via_helper(self.denial(payload))\n"
            "        self.assertIn(\"--run-id abc\", self.block(payload))\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", synth, allowed={}),
                         ["test_synth.py:5 _posix_words", "test_synth.py:9 test_bare_user",
                          "test_synth.py:17 test_mentions_the_helper_in_text_only",
                          "test_synth.py:28 test_through_a_helper"])
        self.assertEqual(child_dialect_findings("test_synth.py", synth,
                                                allowed={("test_synth.py", "test_bare_user"): "reason"}),
                         ["test_synth.py:5 _posix_words", "test_synth.py:17 test_mentions_the_helper_in_text_only",
                          "test_synth.py:28 test_through_a_helper"])
        sources = {path.name: path.read_text(encoding="utf-8") for path in sorted(HERE.glob("*.py"))
                   if path.name != "_hostcase.py"}
        unreasoned = sorted("%s:%s" % key for key, reason in _CHILD_DIALECT_ALLOWED.items() if not reason.strip())
        stale = sorted("%s:%s" % (filename, name) for filename, name in _CHILD_DIALECT_ALLOWED
                       if filename not in sources or not any(
                           item.endswith(" " + name) for item in child_dialect_findings(filename, sources[filename], {})))
        self.assertEqual([], unreasoned, "Allow-list entries need a reason: %s" % (unreasoned,))
        self.assertEqual([], stale, "Stale child-dialect allow-list entries (remove them): %s" % (stale,))
        found = []
        for name, source in sources.items():
            found.extend(child_dialect_findings(name, source))
        self.assertEqual([], found, "Child-output text checked in one dialect (parse with _hostcase.child_split or "
                                    "branch on _hostcase.child_is_windows): %s" % (found,))

    def test_the_r4_abandon_allow_list_reasons_cite_their_printing_lines(self):
        # Each reason names the line (file:line) that prints the --agent-id prose; these two entries only.
        cited = re.compile(r"\b[a-z_]+\.py:\d+\b")
        keys = (("test_performance_controller.py", "test_claude_abandon_refuses_conflicting_or_invalid_identity"),
                ("test_performance_controller.py",
                 "test_codex_abandon_accepts_a_labeled_task_name_with_the_reservation_token"))
        uncited = ["%s:%s" % key for key in keys if not cited.search(_CHILD_DIALECT_ALLOWED.get(key, ""))]
        self.assertEqual([], uncited, "Allow-list reasons must name the printing line as file:line: %s" % (uncited,))

    def test_child_scan_reaches_through_a_helper_it_calls(self):
        # Reach: in-scope spreads from a child-reading helper to every same-file caller (transitively).
        status_text = (
            "class T:\n"
            "    def cli(self, root):\n"
            "        return 'x'\n"
            "    def status_text(self):\n"
            "        return self.cli(root)\n"
            "    def test_y(self):\n"
            "        text = self.status_text()\n"
            "        self.assertIn(\"--root /tmp/x --user bob\", text)\n"
            "    def mid(self):\n"
            "        return self.status_text()\n"
            "    def test_transitive(self):\n"
            "        self.assertIn(\"--user bob\", self.mid())\n"
            "    def test_branched_through_helper(self):\n"
            "        if not _hostcase.child_is_windows():\n"
            "            self.assertIn(\"--user bob\", self.status_text())\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", status_text, allowed={}),
                         ["test_synth.py:8 test_y", "test_synth.py:12 test_transitive"])
        self.assertEqual(child_dialect_findings("test_synth.py", status_text,
                                                allowed={("test_synth.py", "test_y"): "reason"}),
                         ["test_synth.py:12 test_transitive"])

    def test_child_scan_recognises_variable_argv_subprocess(self):
        # A subprocess.run/Popen/check_output call is a child read whatever its first argument is.
        run_user = (
            "import subprocess\n"
            "class T:\n"
            "    def run_user(self, session):\n"
            "        command = [sys.executable, '-I', '-B', str(SCRIPT)]\n"
            "        return subprocess.run(command, capture_output=True, text=True)\n"
            "    def good(self):\n"
            "        return self.run_user('s1')\n"
            "    def test_z(self):\n"
            "        done = self.run_user('s1')\n"
            "        self.assertIn(\"--user bob\", done.stdout)\n"
            "    def test_via_good(self):\n"
            "        done = self.good()\n"
            "        self.assertIn(\"--session abc\", done.stdout)\n"
            "    def test_attr_argv(self):\n"
            "        done = subprocess.Popen(self.argv)\n"
            "        self.assertIn(\"--user bob\", done.stdout)\n"
            "    def test_call_argv(self):\n"
            "        done = subprocess.check_output(make_argv())\n"
            "        self.assertIn(\"--user bob\", done.stdout)\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", run_user, allowed={}),
                         ["test_synth.py:10 test_z", "test_synth.py:13 test_via_good",
                          "test_synth.py:16 test_attr_argv", "test_synth.py:19 test_call_argv"])

    def test_child_scan_resolves_a_benign_nested_helper(self):
        # N1: a bare name bound only by a nested def resolves to that def; a benign helper does not seed scope.
        nested = (
            "class T:\n"
            "    def test_benign_nested(self):\n"
            "        def inner():\n"
            "            return 'plain text'\n"
            "        text = inner()\n"
            "        self.assertIn(\"--root /tmp/x --user bob\", text)\n"
            "    def test_via_cli_nested(self):\n"
            "        def inner():\n"
            "            return self.cli(root)\n"
            "        text = inner()\n"
            "        self.assertIn(\"--root /tmp/x --user bob\", text)\n"
            "    def test_rebound_nested(self, fn):\n"
            "        def inner():\n"
            "            return 'plain text'\n"
            "        inner = fn\n"
            "        text = inner()\n"
            "        self.assertIn(\"--user bob\", text)\n"
            "    def test_param_shadow(self, inner):\n"
            "        def inner():\n"
            "            return 'plain text'\n"
            "        text = inner()\n"
            "        self.assertIn(\"--user bob\", text)\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", nested, allowed={}),
                         ["test_synth.py:11 test_via_cli_nested", "test_synth.py:17 test_rebound_nested",
                          "test_synth.py:22 test_param_shadow"])

    def test_child_scan_skips_a_subtest_keyword_label(self):
        # N2: a string constant whose direct parent is a keyword of a subTest(...) call is a label only.
        labelled = (
            "class T:\n"
            "    def test_subtest_label(self):\n"
            "        reason = self.cli(root)\n"
            "        with self.subTest(option=\"--user bob\"):\n"
            "            self.assertEqual(reason, \"ok\")\n"
            "    def test_inside_subtest_block(self):\n"
            "        reason = self.cli(root)\n"
            "        with self.subTest(option=\"label\"):\n"
            "            self.assertIn(\"--user bob\", reason)\n"
            "    def test_keyword_not_subtest(self):\n"
            "        reason = self.cli(root)\n"
            "        self.assertIn(member=\"--user bob\", container=reason)\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", labelled, allowed={}),
                         ["test_synth.py:9 test_inside_subtest_block", "test_synth.py:12 test_keyword_not_subtest"])

    def test_child_scan_fails_closed_on_an_unresolvable_call(self):
        # A call target the scan cannot resolve puts its caller in scope (fail closed, never pass).
        opaque = (
            "class T:\n"
            "    def test_unresolvable(self):\n"
            "        text = mystery()\n"
            "        self.assertIn(\"--user bob\", text)\n"
            "    def test_variable(self, fn):\n"
            "        text = fn()\n"
            "        self.assertIn(\"--user bob\", text)\n"
            "    def helper(self):\n"
            "        return mystery()\n"
            "    def test_via_opaque_helper(self):\n"
            "        self.assertIn(\"--user bob\", self.helper())\n"
            "    def test_plain(self):\n"
            "        self.assertIn(\"--user bob\", 'literal')\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", opaque, allowed={}),
                         ["test_synth.py:4 test_unresolvable", "test_synth.py:7 test_variable",
                          "test_synth.py:11 test_via_opaque_helper"])

    def test_child_scan_covers_the_agent_id_flag(self):
        # --agent-id is printed through dispatch_guard._flag, so the Windows child quotes it like the other flags.
        agent = (
            "import _hostcase\n"
            "class T:\n"
            "    def stop_reason(self):\n"
            "        return 'x'\n"
            "    def test_bare_agent_id(self):\n"
            "        self.assertIn(\"--agent-id helper1\", self.stop_reason())\n"
            "    def test_branched_agent_id(self):\n"
            "        if not _hostcase.child_is_windows():\n"
            "            self.assertIn(\"--agent-id helper1\", self.stop_reason())\n"
        )
        self.assertEqual(child_dialect_findings("test_synth.py", agent, allowed={}),
                         ["test_synth.py:6 test_bare_agent_id"])

    def test_dialect_mix_scan_flags_string_patch_targets_and_paths_with_n(self):
        synth = (
            "import _hostcase\n"
            "from unittest import mock\n"
            "class T:\n"
            "    def test_synth_posix_n(self):\n"
            "        _hostcase.split(\"python3 '/tmp/spaced parent/x' status\")\n"
            "    def test_synth_patch_windows(self):\n"
            "        with mock.patch.object(activation, \"_WINDOWS\", True):\n"
            "            self.run_command(['x'])\n"
            "    def test_synth_patch_platform(self):\n"
            "        with mock.patch(\"sys.platform\", \"win32\"):\n"
            "            self.run_command(['x'])\n"
            "    def test_synth_posix_plain(self):\n"
            "        _hostcase.split(\"python3 '/tmp/my repo/x' status\")\n"
        )
        self.assertEqual(dialect_mix_findings("test_synth.py", synth),
                         ["test_synth.py:5 test_synth_posix_n",
                          "test_synth.py:7 test_synth_patch_windows",
                          "test_synth.py:10 test_synth_patch_platform",
                          "test_synth.py:13 test_synth_posix_plain"])

    def test_hostcase_join_round_trips_hostile_words_on_both_dialects(self):
        import _hostcase
        self.assertTrue(hasattr(_hostcase, "join"), "_hostcase.join must exist")
        hostile = ["plain", "a b", "a\tb", 'a"b', "trailing\\", 'a\\"b', "", "it's", "$HOME", "`cmd`", "back\\slash", "C:\\path\\"]
        for windows, oracle in ((False, "posix"), (True, "windows")):
            with mock.patch.object(_hostcase, "is_windows", return_value=windows):
                joined = _hostcase.join(hostile)
                if oracle == "posix":
                    import shlex as _stdlib_shlex
                    expected = _stdlib_shlex.split(joined)
                else:
                    self.assertEqual(hostile, _hostcase.split(joined))
                    continue
                self.assertEqual(hostile, expected)
                self.assertEqual(hostile, _hostcase.split(joined))

    def test_windows_split_matches_documented_c_runtime_examples(self):
        import _hostcase
        cases = [
            ('"a b c" d e', ["a b c", "d", "e"]),
            (r'"ab\"c" "\\" d', ['ab"c', "\\", "d"]),
            (r'a\\\b d"e f"g h', [r"a\\\b", "de fg", "h"]),
            (r'a\\\"b c d', ['a\\"b', "c", "d"]),
            (r'a\\\\"b c" d e', [r"a\\b c", "d", "e"]),
        ]
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            for text, expected in cases:
                with self.subTest(text=text):
                    self.assertEqual(expected, _hostcase.split(text))

    def test_session_holder_targets_pass_on_a_windows_like_host_with_a_spaced_parent(self):
        # W2: SessionHolderUserTests targets that build commands through controller()/run_command
        # must pass under windows=True with a spaced temporary parent. The symlink target skips
        # under the simulation (no symlinks can be made), so it is not required to pass here.
        import test_activation_user as _sau
        methods = [name for name in dir(_sau.SessionHolderUserTests) if name.startswith("test_")
                   and name != "test_neither_holder_scan_follows_a_directory_or_ledger_link"]
        with tempfile.TemporaryDirectory(prefix="spaced parent ") as parent:
            with mock.patch.object(tempfile, "tempdir", parent):
                for method in methods:
                    with self.subTest(test=method):
                        found = outcome(run_isolated("test_activation_user", "SessionHolderUserTests", method, windows=True))
                        self.assertEqual(found, "passed", "%s on a Windows-like host with a spaced parent: %s" % (method, found))


class CliBooleanAdviceScanTests(unittest.TestCase):
    # This note belongs to the Python post-install planning API, not the wire CLI.
    ALLOWLIST = {("stack_install.py", " (rtk init is optional; pass rtk_init=True)"):
                 "post-install planning API exposes rtk_init"}

    def test_context_stack_messages_do_not_advise_python_boolean_keywords(self):
        scripts = HERE.parent / "skills" / "context-stack" / "scripts"
        pattern = re.compile(r"\b[a-zA-Z_]\w*=(?:True|False)\b")
        found = []
        for path in sorted(scripts.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                          if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                          and node.body and isinstance(node.body[0], ast.Expr)
                          and isinstance(node.body[0].value, ast.Constant)
                          and isinstance(node.body[0].value.value, str)}
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and id(node) not in docstrings and pattern.search(node.value)
                        and (path.name, node.value) not in self.ALLOWLIST):
                    found.append("%s:%d: %s" % (path.name, node.lineno, node.value))
        self.assertEqual([], found)



CHILD_CALLS = ("run", "Popen", "check_output", "check_call", "call")


def _is_scrubbed(value):
    """A child env built from nothing: a dict literal with no ** spread, or dict(...) with no base mapping."""
    if isinstance(value, ast.Dict):
        return None not in value.keys
    return (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "dict"
            and not value.args and not any(k.arg is None for k in value.keywords))


def scrubbed_child_envs(source):
    """(function, line) for each subprocess call given a scrubbed env in a function that never names SYSTEMROOT."""
    tree = ast.parse(source)
    hits = []
    for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        text = ast.get_source_segment(source, function) or ""
        if "SYSTEMROOT" in text:
            continue
        built = {t.id for n in ast.walk(function) if isinstance(n, ast.Assign) and _is_scrubbed(n.value)
                 for t in n.targets if isinstance(t, ast.Name)}
        for node in ast.walk(function):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                    and node.func.attr in CHILD_CALLS):
                continue
            for keyword in node.keywords:
                if keyword.arg == "env" and (_is_scrubbed(keyword.value) or
                                             (isinstance(keyword.value, ast.Name) and keyword.value.id in built)):
                    hits.append((function.name, node.lineno))
    return hits


class ChildEnvironmentScanTests(unittest.TestCase):
    def test_scrubbed_child_environments_carry_systemroot(self):
        # F-PXb-3 sweep (C36): a Windows child started with an env that drops SYSTEMROOT cannot initialise
        # Python's random and socket support, so every scrubbed child env in the suite carries it over.
        sample = ("def a():\n subprocess.run(['x'], env={'HOME': h})\n"
                  "def b():\n env = {'PATH': p}\n subprocess.Popen(['x'], env=env)\n"
                  "def c():\n env = {'PATH': p}\n if os.environ.get('SYSTEMROOT'):\n  env['SYSTEMROOT'] = 'r'\n"
                  " subprocess.run(['x'], env=env)\n"
                  "def d():\n subprocess.run(['x'], env=dict(os.environ, A='1'))\n"
                  "def e():\n subprocess.run(['x'], env={**os.environ, 'A': '1'})\n")
        self.assertEqual(scrubbed_child_envs(sample), [("a", 2), ("b", 5)])
        unsafe = ["%s:%s:%s" % (path.name, name, line) for path in sorted(HERE.glob("*.py"))
                  for name, line in scrubbed_child_envs(path.read_text(encoding="utf-8"))]
        self.assertEqual(unsafe, [])

if __name__ == "__main__":
    unittest.main()
