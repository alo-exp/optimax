import _bootstrap  # noqa: F401
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/optimax/scripts'))
import activation
from performance import Engine


class LegacyConsentTests(unittest.TestCase):
    def test_auto_owner_requires_reconfirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            env = {'HOME': str(root), 'USERPROFILE': str(root), 'GIT_CEILING_DIRECTORIES': str(root.parent)}
            with patch.dict(os.environ, env, clear=True):
                record = activation.write_default(root, 'project', 'owner', True, env=env, home=root)
                record = {key: value for key, value in record.items() if not key.endswith('_warning')}
                record['user_id'] = 'Auto'
                (root / '.optimax' / activation.PROJECT_PREFS).write_text(json.dumps(record), encoding='utf-8')
                state = activation.resolve(root)
                output = activation.hook_output({'cwd': str(root), 'session_id': 'session',
                                                 'source': 'startup'}, env=env, home=root)
                with self.assertRaisesRegex(ValueError, 'reconfirm'):
                    Engine(root, 'owner').set_enabled('session', True, source='auto:project')
            self.assertEqual(state['default'], 'unset')
            self.assertEqual(state['reconfirm_scopes'], ['project'])
            self.assertIn('on --scope project', str(output))
            self.assertNotIn('--user Auto', str(output))


class SessionProjectTests(unittest.TestCase):
    def test_active_payload_project_beats_inherited_default(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            inherited, cwd = base / 'inherited', base / 'cwd'
            inherited.mkdir()
            cwd.mkdir()
            env = {'HOME': str(base), 'USERPROFILE': str(base), 'GIT_CEILING_DIRECTORIES': str(base),
                   'CLAUDE_PROJECT_DIR': str(inherited)}
            with patch.dict(os.environ, env, clear=True):
                activation.write_default(inherited, 'project', 'owner', True, env=env, home=base)
                engine = Engine(cwd, 'owner')
                engine.set_enabled('current', True)
                payload = {'cwd': str(cwd), 'session_id': 'current', 'source': 'startup'}
                def context():
                    return activation.hook_output(payload, env=env, home=base)['hookSpecificOutput']['additionalContext']

                self.assertIn(str(cwd), context())
                self.assertNotIn('standing default is ON', context())
                engine.set_enabled('current', False)
                self.assertIn(str(cwd), context())
                self.assertNotIn('standing default is ON', context())


class EnumerationBudgetTests(unittest.TestCase):
    def test_directory_probes_stop_enumerating_when_time_expires(self):
        from contextlib import contextmanager
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ledger_dir = root / 'model-perf'
            ledger_dir.mkdir()
            for probe, expected in (
                (lambda: activation.session_holders(root, 'current', with_incomplete=True), ([], True)),
                (lambda: activation._has_ledger(ledger_dir), False),
                (lambda: activation._ledger_ids(root), []),
            ):
                visited = []

                def names():
                    for index in range(100):
                        visited.append(index)
                        yield 'noise-%d' % index

                @contextmanager
                def scandir(_):
                    yield (SimpleNamespace(name=name) for name in names())

                env = {'HOME': str(root.resolve()), 'USERPROFILE': str(root.resolve())}
                with patch.dict(os.environ, env, clear=True), patch.object(os, 'scandir', scandir), \
                        patch.object(os, 'listdir', lambda _: list(names())), \
                        patch.object(activation.time, 'monotonic', lambda: float(len(visited))):
                    actual = probe()
                self.assertLessEqual(len(visited), 4)
                self.assertEqual(actual, expected)
