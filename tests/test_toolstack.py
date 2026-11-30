"""Behaviour of the Optimax five-tool stack layer (context and memory management)."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/optimax/scripts/toolstack.py'


def load():
    spec = importlib.util.spec_from_file_location('optimax_toolstack', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(path, text, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    path.chmod(mode)
    return path


def executable(path, body='#!/bin/sh\nexit 0\n'):
    return write(path, body, 0o755)


DIRTY_SETTINGS = {
    'permissions': {'deny': ['Grep']},
    'hooks': {
        'PreToolUse': [
            {'matcher': 'Edit|Write', 'hooks': [{'type': 'command', 'command': 'node "/x/agentmemory/pre-tool-use.mjs"'}]},
            {'matcher': 'Bash|bash', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook rewrite'}]},
            {'matcher': 'Read|Grep', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook redirect'}]},
        ],
        'PostToolUse': [
            {'matcher': '.*', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook observe'}]},
            {'matcher': 'Read', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook read-dedup'}]},
        ],
        'SessionEnd': [
            {'matcher': '.*', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook observe'}]},
        ],
    },
    'enabledPlugins': {'context-mode@context-mode': True, 'lean-ctx@lean-ctx': True, 'other@x': True},
    'statusLine': {'type': 'command', 'command': 'x'},
}

DIRTY_CODEX_TOML = '''# user comment kept
model = "gpt-5"

[mcp_servers.leanctx]
command = "/h/.local/bin/lean-ctx"
args = ["mcp"]

[mcp_servers.context-mode]
command = "/opt/homebrew/lib/node_modules/context-mode/cli.bundle.mjs"
args = []

[mcp_servers.node_repl]
command = "/apps/node_repl"
args = []

[mcp_servers.lean-ctx]
command = "/h/.local/bin/lean-ctx"
args = ["mcp"]
startup_timeout_sec = 30

[mcp_servers.lean-ctx.env]
FOO = "bar"

[plugins."optimax@alo-labs-codex"]
enabled = true
'''

DIRTY_CODEX_HOOKS = {
    'hooks': {
        'PreToolUse': [
            {'matcher': 'Edit', 'hooks': [{'type': 'command', 'command': 'node "/x/agentmemory/pre-tool-use.mjs"'}]},
            {'matcher': 'Bash|Read|Grep|Glob', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook codex-pretooluse', 'timeout': 15}]},
        ],
        'SessionStart': [
            {'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook codex-session-start'}]},
            {'hooks': [{'type': 'command', 'command': 'context-mode hook codex sessionstart'}]},
        ],
        'SessionEnd': [
            {'matcher': '.*', 'hooks': [{'type': 'command', 'command': '/h/.local/bin/lean-ctx hook observe'}]},
        ],
    }
}

LEANCTX_TOML = '''shell_allowlist_extra = ["graphify"]
tool_profile = "power"
disabled_tools = ["ctx_shell", "my_extra"]

[telemetry]
last_heartbeat = "2026-11-29"
'''


class Fixture:
    """A fake home with all five tools installed the way this Mac has them."""

    def __init__(self, tmp):
        self.home = Path(tmp) / 'home'
        self.bin = Path(tmp) / 'bin'
        pkg = Path(tmp) / 'lib/node_modules'
        cm_cli = executable(pkg / 'context-mode/cli.mjs')
        am_cli = executable(pkg / '@agentmemory/agentmemory/dist/cli.mjs')
        self.bin.mkdir(parents=True)
        (self.bin / 'context-mode').symlink_to(cm_cli)
        (self.bin / 'agentmemory').symlink_to(am_cli)
        executable(self.bin / 'graphify-mcp')
        executable(self.bin / 'graphify')
        executable(self.bin / 'lean-ctx')
        executable(self.bin / 'rtk')
        self.env = {
            'PATH': str(self.bin),
            'HOME': str(self.home),
            'OPTIMAX_TOOLSTACK_HOME': str(self.home / '.local/state/optimax/toolstack'),
            'AGENTMEMORY_URL': 'http://127.0.0.1:9',
        }

    def dirty(self):
        write(self.home / '.claude/settings.json', json.dumps(DIRTY_SETTINGS, indent=2))
        write(self.home / '.claude.json', json.dumps({
            'numStartups': 7,
            'mcpServers': {
                'context-mode': {'command': '/old/context-mode/cli.bundle.mjs', 'args': []},
                'lean-ctx': {'command': '/h/.local/bin/lean-ctx', 'args': ['mcp'], 'env': {'KEEP': '1'}},
                'browseros': {'type': 'http', 'url': 'http://127.0.0.1:9010/mcp'},
            },
            'projects': {'/p': {'mcpServers': {}}},
        }, indent=2))
        write(self.home / '.codex/config.toml', DIRTY_CODEX_TOML)
        write(self.home / '.codex/hooks.json', json.dumps(DIRTY_CODEX_HOOKS, indent=2))
        write(self.home / '.config/lean-ctx/config.toml', LEANCTX_TOML)
        write(self.home / '.claude/CLAUDE.md', '# mine\n')
        return self


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.ts = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_manifest_records_stable_launchers_not_package_internal_files(self):
        manifest = self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        self.assertTrue(manifest['_result']['validation']['valid'], manifest['_result'])
        tools = manifest['tools']
        # context-mode 2.x removed cli.bundle.mjs; a path inside the package breaks on the next upgrade.
        self.assertEqual(tools['context_mode']['command'], str(self.fx.bin / 'context-mode'))
        self.assertEqual(tools['agentmemory']['command'], str(self.fx.bin / 'agentmemory'))
        path = Path(manifest['_result']['path'])
        self.assertEqual(path, self.fx.home / '.local/state/optimax/toolstack/manifest.json')
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        again = self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        self.assertFalse(again['_result']['changed'])

    def test_stale_context_mode_bundle_path_is_replaced(self):
        legacy = write(Path(self.tmp.name) / 'instances.json', json.dumps({
            'tools': {'context_mode': {'command': '/gone/context-mode/cli.bundle.mjs'}}}))
        manifest = self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home, legacy_manifest_path=legacy)
        self.assertEqual(manifest['tools']['context_mode']['command'], str(self.fx.bin / 'context-mode'))

    def test_host_projection_uses_context_mode_server_subcommand_per_host(self):
        manifest = self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        claude = self.ts.mcp_server_entries(manifest, 'claude')
        codex = self.ts.mcp_server_entries(manifest, 'codex')
        self.assertEqual(claude['context-mode']['args'], ['server', '--agent', 'claude-code'])
        self.assertEqual(codex['context-mode']['args'], ['server', '--agent', 'codex'])
        self.assertEqual(sorted(claude), ['agentmemory', 'context-mode', 'graphify', 'leanctx'])
        self.assertEqual(claude['agentmemory']['env'], {'AGENTMEMORY_URL': 'http://localhost:3111'})
        disabled = claude['leanctx']['env']['LEAN_CTX_DISABLED_TOOLS'].split(',')
        for name in ('ctx_shell', 'ctx_execute', 'ctx_search', 'ctx_knowledge', 'ctx_memory'):
            self.assertIn(name, disabled)
        self.assertEqual(set(claude['graphify']), {'command', 'args'})

    def test_validation_rejects_host_scoped_shim(self):
        manifest = self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        manifest['tools']['rtk']['command'] = str(self.fx.home / '.claude/bin/rtk')
        result = self.ts.validate_manifest(manifest)
        self.assertFalse(result['valid'])
        self.assertTrue(any('rtk' in error for error in result['errors']))


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.ts = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name).dirty()

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, **kwargs):
        return self.ts.apply_stack(env=self.fx.env, home=self.fx.home, services=False, **kwargs)

    def test_claude_hooks_have_one_shell_owner_and_vendor_plugins_disabled(self):
        report = self.apply()
        self.assertTrue(report['ok'], report)
        settings = json.loads((self.fx.home / '.claude/settings.json').read_text())
        bash = [entry for entry in settings['hooks']['PreToolUse'] if 'Bash' in entry.get('matcher', '')]
        self.assertEqual(bash[0]['hooks'][0]['command'], 'rtk hook claude')
        commands = json.dumps(settings['hooks'])
        self.assertNotIn('lean-ctx hook rewrite', commands)
        self.assertNotIn('lean-ctx hook observe', commands)
        self.assertIn('lean-ctx hook redirect', commands)
        self.assertIn('lean-ctx hook read-dedup', commands)
        self.assertIn('agentmemory/pre-tool-use.mjs', commands)
        self.assertNotIn('SessionEnd', settings['hooks'])
        self.assertIs(settings['enabledPlugins']['context-mode@context-mode'], False)
        self.assertIs(settings['enabledPlugins']['lean-ctx@lean-ctx'], False)
        self.assertIs(settings['enabledPlugins']['other@x'], True)
        self.assertEqual(settings['statusLine'], {'type': 'command', 'command': 'x'})

    def test_claude_mcp_servers_are_rendered_from_the_manifest(self):
        self.apply()
        data = json.loads((self.fx.home / '.claude.json').read_text())
        servers = data['mcpServers']
        self.assertNotIn('lean-ctx', servers)
        self.assertEqual(servers['leanctx']['env']['KEEP'], '1')
        self.assertEqual(servers['context-mode']['command'], str(self.fx.bin / 'context-mode'))
        self.assertEqual(servers['browseros'], {'type': 'http', 'url': 'http://127.0.0.1:9010/mcp'})
        self.assertEqual(data['numStartups'], 7)
        self.assertEqual(data['projects'], {'/p': {'mcpServers': {}}})

    def test_claude_mcp_options_survive_and_stale_runtime_keys_are_dropped(self):
        path = self.fx.home / '.claude.json'
        data = json.loads(path.read_text())
        data['mcpServers']['lean-ctx']['alwaysLoad'] = True
        data['mcpServers']['graphify'] = {'command': '/old/graphify-mcp', 'args': [], 'timeout': 30,
                                          'transport': 'stdio', 'identity': {'name': 'graphify'},
                                          'capabilities': ['mcp']}
        path.write_text(json.dumps(data))
        self.apply()
        servers = json.loads(path.read_text())['mcpServers']
        self.assertIs(servers['leanctx']['alwaysLoad'], True)
        self.assertEqual(servers['graphify']['timeout'], 30)
        for key in ('transport', 'identity', 'capabilities'):
            self.assertNotIn(key, servers['graphify'])

    def test_codex_toml_is_reconciled_without_losing_user_tables(self):
        report = self.apply()
        text = (self.fx.home / '.codex/config.toml').read_text()
        parsed = tomllib.loads(text)
        servers = parsed['mcp_servers']
        self.assertNotIn('lean-ctx', servers)
        self.assertEqual(servers['context-mode']['command'], str(self.fx.bin / 'context-mode'))
        self.assertEqual(servers['context-mode']['args'], ['server', '--agent', 'codex'])
        self.assertEqual(servers['agentmemory']['env'], {'AGENTMEMORY_URL': 'http://localhost:3111'})
        self.assertEqual(servers['node_repl']['command'], '/apps/node_repl')
        self.assertTrue(parsed['plugins']['optimax@alo-labs-codex']['enabled'])
        self.assertEqual(parsed['model'], 'gpt-5')
        self.assertIn('# user comment kept', text)
        self.assertIn('codex', report['restart_required'])

    def test_codex_context_mode_wiring_written_by_its_own_setup_is_kept(self):
        # `context-mode setup --agents codex` owns this entry (it also keeps hook trust hashes current);
        # Optimax accepts it instead of re-rendering it, so the two never fight.
        server = Path(self.tmp.name) / 'lib/node_modules/context-mode/server.mjs'
        write(server, '// server\n')
        node = executable(Path(self.tmp.name) / 'node')
        vendor = ('[mcp_servers.context-mode]\nomit_tools_from = ["deferred"]\n'
                  'default_tools_approval_mode = "approve"\ncommand = "{}"\nargs = ["{}", "--agent", "codex"]\n'
                  ).format(node, server)
        text = (self.fx.home / '.codex/config.toml').read_text()
        text = text.replace('[mcp_servers.context-mode]\ncommand = "/opt/homebrew/lib/node_modules/context-mode/cli.bundle.mjs"\nargs = []\n', vendor)
        write(self.fx.home / '.codex/config.toml', text)
        self.apply()
        servers = tomllib.loads((self.fx.home / '.codex/config.toml').read_text())['mcp_servers']
        self.assertEqual(servers['context-mode']['command'], str(node))
        self.assertEqual(servers['context-mode']['args'], [str(server), '--agent', 'codex'])
        report = self.ts.doctor(env=self.fx.env, home=self.fx.home, probe=lambda *a, **k: None)
        self.assertNotIn('codex_mcp_drift', {c['code'] for c in report['checks']}, report)

    def test_stale_context_mode_cache_heal_hook_is_removed_on_claude(self):
        path = self.fx.home / '.claude/settings.json'
        data = json.loads(path.read_text())
        data['hooks']['SessionStart'] = [{'hooks': [{'type': 'command',
                                                     'command': '"/h/.claude/hooks/context-mode-cache-heal.mjs"'}]}]
        path.write_text(json.dumps(data))
        self.apply()
        self.assertNotIn('context-mode-cache-heal', path.read_text())

    def test_codex_hooks_drop_lean_ctx_bash_deniers_and_ask_for_retrust(self):
        report = self.apply()
        hooks = json.loads((self.fx.home / '.codex/hooks.json').read_text())
        text = json.dumps(hooks)
        self.assertNotIn('codex-pretooluse', text)
        self.assertNotIn('codex-session-start', text)
        self.assertNotIn('lean-ctx hook observe', text)
        self.assertIn('agentmemory/pre-tool-use.mjs', text)
        self.assertIn('context-mode hook codex sessionstart', text)
        self.assertTrue(any('/hooks' in note for note in report['notes']))

    def test_lean_ctx_config_disables_overlapping_tools_and_hook_rerendering(self):
        self.apply()
        text = (self.fx.home / '.config/lean-ctx/config.toml').read_text()
        parsed = tomllib.loads(text)
        for name in ('ctx_shell', 'shell', 'ctx_execute', 'ctx_search', 'ctx_index', 'ctx_url_read',
                     'ctx_knowledge', 'ctx_memory', 'my_extra'):
            self.assertIn(name, parsed['disabled_tools'])
        self.assertIn('rtk', parsed['excluded_commands'])
        self.assertIs(parsed['setup']['manage_hooks'], False)
        self.assertEqual(parsed['telemetry']['last_heartbeat'], '2026-11-29')
        self.assertEqual(parsed['shell_allowlist_extra'], ['graphify'])

    def test_apply_is_idempotent_and_backs_up_changed_files_once(self):
        first = self.apply()
        self.assertTrue(first['changed'])
        backup = Path(first['backup_dir'])
        self.assertTrue((backup / '.claude/settings.json').is_file())
        self.assertEqual(json.loads((backup / '.claude/settings.json').read_text()), DIRTY_SETTINGS)
        second = self.apply()
        self.assertFalse(second['changed'], second)
        self.assertIsNone(second['backup_dir'])

    def test_dry_run_changes_nothing(self):
        before = {p: p.read_bytes() for p in self.fx.home.rglob('*') if p.is_file()}
        report = self.apply(dry_run=True)
        self.assertTrue(report['changed'])
        after = {p: p.read_bytes() for p in self.fx.home.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_unparseable_config_is_refused_not_overwritten(self):
        write(self.fx.home / '.claude/settings.json', '{not json')
        report = self.apply()
        self.assertFalse(report['ok'])
        self.assertEqual((self.fx.home / '.claude/settings.json').read_text(), '{not json')
        self.assertTrue(any('settings.json' in error for error in report['errors']))

    def test_instruction_files_are_never_written(self):
        self.apply()
        self.assertEqual((self.fx.home / '.claude/CLAUDE.md').read_text(), '# mine\n')


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.ts = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name).dirty()

    def tearDown(self):
        self.tmp.cleanup()

    def doctor(self):
        return self.ts.doctor(env=self.fx.env, home=self.fx.home, probe=lambda *a, **k: None)

    def test_doctor_names_every_conflict_on_a_dirty_machine(self):
        report = self.doctor()
        self.assertFalse(report['ok'])
        codes = {item['code'] for item in report['checks'] if item['status'] == 'fail'}
        for code in ('manifest_missing', 'claude_shell_owner', 'claude_leanctx_rewrite_hook',
                     'claude_context_mode_plugin_enabled', 'claude_mcp_drift', 'claude_duplicate_mcp',
                     'codex_duplicate_mcp', 'codex_mcp_drift', 'codex_leanctx_bash_hooks',
                     'leanctx_overlap_enabled', 'leanctx_manage_hooks', 'leanctx_shell_wraps_rtk'):
            self.assertIn(code, codes, report)

    def test_doctor_is_clean_after_apply_and_reads_only(self):
        self.ts.apply_stack(env=self.fx.env, home=self.fx.home, services=False)
        before = {p: p.read_bytes() for p in self.fx.home.rglob('*') if p.is_file()}
        report = self.doctor()
        failing = [item for item in report['checks'] if item['status'] == 'fail']
        self.assertEqual(failing, [])
        self.assertTrue(report['ok'])
        after = {p: p.read_bytes() for p in self.fx.home.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_agentmemory_health_failure_is_reported(self):
        self.ts.apply_stack(env=self.fx.env, home=self.fx.home, services=False)
        report = self.ts.doctor(env=self.fx.env, home=self.fx.home, probe=lambda *a, **k: None, health=True)
        codes = {item['code']: item['status'] for item in report['checks']}
        self.assertEqual(codes['agentmemory_health'], 'fail')


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.ts = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name).dirty()

    def tearDown(self):
        self.tmp.cleanup()

    def test_update_plan_uses_each_tools_own_package_manager(self):
        uv_tool = self.fx.home / '.local/share/uv/tools/graphifyy/bin/graphify-mcp'
        executable(uv_tool)
        cellar = Path(self.tmp.name) / 'Cellar/rtk/1.0/bin/rtk'
        executable(cellar)
        (self.fx.bin / 'graphify-mcp').unlink()
        (self.fx.bin / 'graphify-mcp').symlink_to(uv_tool)
        (self.fx.bin / 'rtk').unlink()
        (self.fx.bin / 'rtk').symlink_to(cellar)
        plan = {step['tool']: step['argv'] for step in self.ts.update_plan(env=self.fx.env, home=self.fx.home)}
        self.assertEqual(plan['graphify'], ['uv', 'tool', 'upgrade', 'graphifyy'])
        self.assertEqual(plan['rtk'], ['brew', 'upgrade', 'rtk'])
        self.assertEqual(plan['context_mode'], ['npm', 'install', '-g', 'context-mode@latest'])
        self.assertEqual(plan['agentmemory'], ['npm', 'install', '-g', '@agentmemory/agentmemory@latest'])
        self.assertEqual(plan['leanctx'], ['lean-ctx', 'update', '--skip-rules'])

    def test_update_restores_instruction_files_a_tool_updater_rewrote_then_reapplies(self):
        calls = []
        claude_md = self.fx.home / '.claude/CLAUDE.md'
        agents_md = write(self.fx.home / '.codex/AGENTS.md', '# codex rules\n')
        settings = self.fx.home / '.claude/settings.json'

        def runner(argv, **kwargs):
            calls.append(argv)
            if argv[0] == 'lean-ctx':
                claude_md.write_text('# clobbered by vendor\n')
                agents_md.unlink()
                data = json.loads(settings.read_text())
                data['hooks']['PreToolUse'].append(
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'lean-ctx hook rewrite'}]})
                settings.write_text(json.dumps(data))
            return subprocess.CompletedProcess(argv, 0, '', '')

        report = self.ts.update_stack(env=self.fx.env, home=self.fx.home, runner=runner, services=False)
        self.assertIn(['lean-ctx', 'update', '--skip-rules'], calls)
        self.assertEqual(claude_md.read_text(), '# mine\n')
        self.assertEqual(agents_md.read_text(), '# codex rules\n')
        self.assertEqual(sorted(report['restored']), sorted([str(claude_md), str(agents_md)]))
        self.assertNotIn('lean-ctx hook rewrite', settings.read_text())
        self.assertTrue(report['apply']['ok'])

    def test_failed_tool_update_is_reported_and_others_still_run(self):
        def runner(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1 if argv[0] == 'brew' else 0, '', 'boom')
        rtk = Path(self.tmp.name) / 'Cellar/rtk/1.0/bin/rtk'
        executable(rtk)
        (self.fx.bin / 'rtk').unlink()
        (self.fx.bin / 'rtk').symlink_to(rtk)
        report = self.ts.update_stack(env=self.fx.env, home=self.fx.home, runner=runner, services=False)
        self.assertFalse(report['ok'])
        status = {step['tool']: step['returncode'] for step in report['steps']}
        self.assertEqual(status['rtk'], 1)
        self.assertEqual(status['leanctx'], 0)


class HookTests(unittest.TestCase):
    def setUp(self):
        self.ts = load()
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_hook_emits_routing_contract_only_when_stack_is_installed(self):
        self.assertIsNone(self.ts.hook_output({'source': 'startup'}, env=self.fx.env, home=self.fx.home))
        self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        out = self.ts.hook_output({'source': 'startup'}, env=self.fx.env, home=self.fx.home)
        text = out['hookSpecificOutput']['additionalContext']
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'SessionStart')
        for word in ('RTK', 'LeanCTX', 'Context Mode', 'Graphify', 'agentmemory', 'One compressor per output'):
            self.assertIn(word, text)

    def test_hook_kill_switch_and_never_raises(self):
        self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        env = dict(self.fx.env, OPTIMAX_TOOLSTACK_CONTEXT='0')
        self.assertIsNone(self.ts.hook_output({'source': 'startup'}, env=env, home=self.fx.home))
        self.assertIsNone(self.ts.hook_output('garbage', env=None, home=Path('/nonexistent/x')))

    def test_hook_cli_exits_zero_with_isolated_python(self):
        self.ts.ensure_manifest(env=self.fx.env, home=self.fx.home)
        env = dict(os.environ, **self.fx.env)
        result = subprocess.run([sys.executable, '-I', str(SCRIPT), 'hook'], input='{"source":"startup"}',
                                capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('additionalContext', result.stdout)


if __name__ == '__main__':
    unittest.main()
