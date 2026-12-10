#!/usr/bin/env python3
"""Build reproducible, allowlisted Optimax release archives."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import zipfile

# The documented form is `python3 -I -B build_release.py`. -I leaves this folder off sys.path, and a plain run would write
# bytecode for release_validation next to the source, so set both before the sibling import (as the other entry scripts do).
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_validation import READ_CHUNK_BYTES, _validate_skill_frontmatter, validate_entries  # noqa: E402

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / 'skills' / 'optimax'
FILES = (
    'SKILL.md', 'agents/openai.yaml',
    'references/calculator.md', 'references/native-modes.md',
    'references/platforms.md', 'references/policy.md', 'references/parallel-execution.md',
    # Topic files: the SKILL.md core and each reference index point at these, read on demand.
    'references/rules/acceptance.md', 'references/rules/activation.md', 'references/rules/advisor-ladder.md',
    'references/rules/delegate.md', 'references/rules/dispatch-claude.md', 'references/rules/dispatch-codex.md',
    'references/rules/execution-boundary.md', 'references/rules/executor-ladder.md',
    'references/rules/ledger-and-controller.md', 'references/rules/performance-loop.md',
    'references/rules/recommendation-and-audit.md', 'references/rules/setup-steps.md',
    'references/calculator/assess.md', 'references/calculator/calculator-request.md',
    'references/calculator/commands.md', 'references/calculator/contract-and-limits.md',
    'references/calculator/controller-codex.md', 'references/calculator/controller-identity.md',
    'references/calculator/controller-input.md', 'references/calculator/controller-internals.md',
    'references/calculator/decision-helpers.md', 'references/calculator/guard-codex-review.md',
    'references/calculator/guard-scope.md', 'references/calculator/guard.md',
    'references/calculator/instruction-audit.md', 'references/calculator/ledger-reconcile.md',
    'references/calculator/ledger-sync.md', 'references/calculator/prepare.md', 'references/calculator/relocation.md',
    'references/calculator/usage-budgets.md', 'references/policy/activation.md', 'references/policy/decision.md',
    'references/policy/design-tier.md', 'references/policy/hooks.md', 'references/policy/identity.md',
    'references/policy/ledger-sync.md', 'references/policy/rubric-and-ownership.md', 'references/policy/sources.md',
    'references/policy/versions.md', 'references/platforms/claude-helpers.md', 'references/platforms/claude-hooks.md',
    'references/platforms/claude-markers.md', 'references/platforms/codex-guard.md',
    'references/platforms/codex-models.md', 'references/platforms/codex-trust.md', 'references/platforms/gateways.md',
    'references/platforms/receipts.md', 'references/platforms/shared.md',
    'references/parallel-execution/breakdown.md', 'references/parallel-execution/ownership.md',
    'references/parallel-execution/root-work.md', 'references/native-modes/boundary.md',
    'references/native-modes/hosts.md', 'references/native-modes/ownership-and-bridge.md',
    'scripts/ladder.py', 'scripts/performance.py',
    'scripts/session_policy.py', 'scripts/native_dispatch.py', 'scripts/work_breakdown.py',
    'scripts/instruction_audit.py', 'scripts/activation.py', 'scripts/identity.py', 'scripts/dispatch_guard.py',
    'scripts/receipt.py', 'scripts/usage_cost.py', 'scripts/settings_check.py',
)
REVIEW_LADDER_FILES = (
    'SKILL.md', 'agents/openai.yaml', 'references/report-template.md',
    'references/sweep/contract.md', 'references/sweep/delivery.md', 'references/sweep/launch-rules.md',
    'references/sweep/modes.md', 'references/sweep/partition.md', 'references/sweep/run-tools.md', 'references/sweep/progression.md', 'references/sweep/reviewer-briefs.md',
    'references/sweep/triage.md', 'scripts/review_run.py',
)
CONTEXT_STACK_FILES = (
    'SKILL.md', 'agents/openai.yaml', 'references/routing.md',
    'references/stack/cli-surface.md', 'references/stack/commands.md', 'references/stack/consent.md',
    'references/stack/ensure.md', 'references/stack/first-run.md', 'references/stack/host-facts.md',
    'references/stack/manifest.md', 'references/routing/rules.md', 'references/routing/table.md',
    'scripts/__init__.py', 'scripts/stack.py', 'scripts/stack_runtime.py', 'scripts/stack_toml.py',
    'scripts/stack_hosts.py', 'scripts/stack_probe.py', 'scripts/stack_install.py', 'scripts/stack_redact.py',
    'scripts/stack_pins.py', 'scripts/stack_cli_surface.py', 'scripts/stack_ensure.py', 'scripts/stack_knowledge.py',
)
# Explicit-only (`disable-model-invocation: true`): the slash command `/optimax:impact-brief`, not wired into any other skill.
IMPACT_BRIEF_FILES = ('SKILL.md', 'agents/openai.yaml', 'scripts/impact_brief.py')
# Never add a root `plugin.json` (the agent-plugins.org portable manifest). Codex prefers a root
# plugin.json over `.codex-plugin/plugin.json` and then ignores both hooks/hooks.json and the hooks
# field, so the SessionStart hook never loads (confirmed on Codex CLI 0.172.0).
MANIFESTS = ('.codex-plugin/plugin.json', '.claude-plugin/plugin.json')
# Other root-level release entries (auto-discovered by the hosts; not referenced from manifests).
ROOT_FILES = ('hooks/hooks.json',)
# The Optimax role agents: Claude Code auto-discovers `agents/` at the plugin root, beside `.claude-plugin/`. The dispatch
# guard looks for these files next to `skills/` before it steers a prepared helper to them.
AGENT_FILES = tuple('agents/%s.md' % name for name in (
    'optimax-executor', 'optimax-executor-haiku', 'optimax-reviewer', 'optimax-reviewer-haiku', 'optimax-advisor'))


def read_safe(root, relative):
    path = root / relative
    if any(part.is_symlink() for part in (path, *path.parents) if part != root.parent):
        raise ValueError(f'symlink in release path: {relative}')
    if not path.is_file():
        raise ValueError(f'missing release file: {relative}')
    return path.read_bytes()


def validate_staged_archive(path, expected):
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        names = [member.filename for member in members]
        if len(names) != len(expected) or set(names) != set(expected):
            raise ValueError(f'unexpected staged archive members: {path.name}')
        for member in members:
            data = expected[member.filename]
            if not stat.S_ISREG(member.external_attr >> 16) or member.file_size != len(data):
                raise ValueError(f'invalid staged archive member: {member.filename}')
            offset = 0
            with archive.open(member) as stream:
                while chunk := stream.read(READ_CHUNK_BYTES):
                    if chunk != data[offset:offset + len(chunk)]:
                        raise ValueError(f'invalid staged archive payload: {member.filename}')
                    offset += len(chunk)
            if offset != len(data):
                raise ValueError(f'invalid staged archive payload: {member.filename}')


def _identity(path):
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return None
    return metadata.st_dev, metadata.st_ino


def _fingerprint(path):
    """Identity plus content digest; identity alone is unsafe because inodes are reused."""
    identity = _identity(path)
    if identity is None:
        return None
    return identity, hashlib.sha256(path.read_bytes()).hexdigest()


def build(output):
    output = Path(output).absolute()
    if output.is_symlink():
        raise ValueError(f'symlink in output path: {output}')
    # Parent aliases are caller path semantics; never follow an output leaf link.
    output = output.parent.resolve() / output.name
    legacy = output / 'optimax-skill.zip'
    if os.path.lexists(legacy):
        raise ValueError(f'obsolete release asset {legacy}; remove it before building')
    destinations = [output / name for name in ('optimax-plugin.zip',)]
    for destination in destinations:
        if destination.is_symlink() or (destination.exists() and not stat.S_ISREG(destination.stat().st_mode)):
            raise ValueError(f'output destination is not a regular file: {destination}')
    if os.path.lexists(ROOT / 'plugin.json'):
        raise ValueError('root plugin.json must not exist: Codex would prefer it and ignore the plugin hook')
    runtime = {name: read_safe(RUNTIME, name) for name in FILES}
    _validate_skill_frontmatter(runtime['SKILL.md'].decode('utf-8'))
    review_ladder = {'skills/review-ladder/' + name: read_safe(ROOT, 'skills/review-ladder/' + name)
                     for name in REVIEW_LADDER_FILES}
    _validate_skill_frontmatter(review_ladder['skills/review-ladder/SKILL.md'].decode('utf-8'), 'review-ladder')
    context_stack = {'skills/context-stack/' + name: read_safe(ROOT, 'skills/context-stack/' + name)
                     for name in CONTEXT_STACK_FILES}
    _validate_skill_frontmatter(context_stack['skills/context-stack/SKILL.md'].decode('utf-8'), 'context-stack')
    impact_brief = {'skills/impact-brief/' + name: read_safe(ROOT, 'skills/impact-brief/' + name)
                    for name in IMPACT_BRIEF_FILES}
    _validate_skill_frontmatter(impact_brief['skills/impact-brief/SKILL.md'].decode('utf-8'), 'impact-brief',
                                require_explicit_only=True)
    license_data = read_safe(ROOT, 'LICENSE')
    manifests = {name: read_safe(ROOT, name) for name in MANIFESTS}
    root_files = {name: read_safe(ROOT, name) for name in (*ROOT_FILES, *AGENT_FILES)}
    for data in manifests.values():
        if json.loads(data)['name'] != 'optimax':
            raise ValueError('invalid manifest name')
    validate_entries({'LICENSE': license_data, **manifests, **root_files, **review_ladder, **context_stack,
                      **impact_brief, **{'skills/optimax/' + name: data for name, data in runtime.items()}})
    output.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.optimax-release-', dir=output))
    retain_recovery = False
    try:
        archives = {
            'optimax-plugin.zip': {'LICENSE': license_data, **manifests, **root_files, **review_ladder, **context_stack, **impact_brief, **{'skills/optimax/' + name: data for name, data in runtime.items()}},
        }
        for archive, entries in archives.items():
            with zipfile.ZipFile(staging / archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
                for name, data in sorted(entries.items()):
                    info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = 0o100644 << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    z.writestr(info, data, compresslevel=9)
        for archive, entries in archives.items():
            validate_staged_archive(staging / archive, entries)
        backups = {}
        for destination in destinations:
            if destination.exists():
                backup = staging / (destination.name + '.previous')
                shutil.copy2(destination, backup)
                backups[destination] = backup
        originals = {destination: _fingerprint(destination) for destination in destinations}
        staged_fingerprints = {destination: _fingerprint(staging / destination.name) for destination in destinations}
        attempts = []
        # Keep recovery files even if rollback itself is interrupted.
        retain_recovery = True
        try:
            for destination in destinations:
                staged = staging / destination.name
                attempts.append((destination, staged_fingerprints[destination]))
                os.replace(staged, destination)
        except BaseException as promotion_error:
            # Promotion is atomic; recover if a wrapper raises after the rename.
            rollback_errors = []
            for destination, staged_fingerprint in reversed(attempts):
                try:
                    current = _fingerprint(destination)
                    if current == originals[destination]:
                        continue
                    if current != staged_fingerprint:
                        raise OSError(f'unexpected replacement at {destination}')
                    if destination in backups:
                        os.replace(backups[destination], destination)
                    else:
                        destination.unlink()
                except BaseException as error:
                    rollback_errors.append(error)
            if rollback_errors:
                details = '; '.join(str(error) or type(error).__name__ for error in rollback_errors)
                raise OSError(f'release rollback failed ({details}); recovery files retained at {staging}') from promotion_error
            retain_recovery = False
            raise
        retain_recovery = False
    finally:
        if not retain_recovery:
            shutil.rmtree(staging)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    build(args.output)


if __name__ == '__main__':
    main()
