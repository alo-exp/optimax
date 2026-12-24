"""BOM documentation contracts and corresponding context-stack writer fixtures."""
import _bootstrap  # noqa: F401
import re
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/context-stack/scripts'))
import stack_hosts as hosts
import stack_install as install
import stack_runtime as runtime

# None: the stack delegates changes to an external command, not its own writer.
PRESERVES = {'claude config': True, 'codex config': True, 'instruction': True,
             '.gitignore': True, 'manifest': False, 'lean-ctx config': None}
# Unrelated ledger and request/receipt claims do not describe these writers.
ALLOWLIST = {'ledger': 'ledger recovery has a separate writer',
             'stdin': 'input readers are not context-stack writers',
             'transcripts': 'receipt readers are not context-stack writers',
             'agentmemory `.env`': 'environment file has a separate writer',
             '`.env`': 'environment file has a separate writer'}
BOM = b'\xef\xbb\xbf'


class BomDocsTests(unittest.TestCase):
    def test_bom_claims_match_writer_table(self):
        paths = [ROOT / 'CHANGELOG.md', ROOT / 'README.md', ROOT / 'INSTALL.md']
        paths += sorted((ROOT / 'skills').rglob('*.md'))
        paths += sorted((ROOT / 'site/content/docs').glob('*.md'))
        paths += sorted((ROOT / 'site/content/help').glob('*.md'))
        found = 0
        for path in paths:
            text = path.read_text(encoding='utf-8')
            if path.name == 'CHANGELOG.md':
                text = text.split('## 0.7.6', 1)[1].split('## 0.7.5', 1)[0]
            for paragraph in re.split(r'\n\s*\n|\n(?=- )', text):
                if not re.search(r'byte order mark|\bBOM\b', paragraph, re.I):
                    continue
                if any(key in paragraph.lower() for key in ALLOWLIST):
                    continue
                found += 1
                # Pronouns inherit kinds from the paragraph; explicit subjects narrow them.
                kinds = {'claude config': r'claude|host', 'codex config': r'codex|host',
                         'instruction': r'instruction|leanctx instruction',
                         '.gitignore': r'\.gitignore', 'manifest': r'manifest',
                         'lean-ctx config': r'lean-ctx config'}
                inherited = {k for k, pattern in kinds.items() if re.search(pattern, paragraph, re.I)}
                sentences = re.split(r'(?<=[!?])\s+|(?<!\w\.)(?<=\.)\s+(?=[A-Z])', paragraph)
                for sentence in sentences:
                    explicit = {k for k, pattern in kinds.items() if re.search(pattern, sentence, re.I)}
                    relevant = explicit or inherited
                    drops = re.search(r'\b(?:drops?|discard\w*|strips?|removes?)\b[^.]*\b(?:mark|bom)\b', sentence, re.I)
                    preserves = re.search(r'\b(?:preserv\w*|retain\w*|keeps?)\b[^.]*\b(?:mark|bom)\b', sentence, re.I)
                    for kind in relevant:
                        if (drops and PRESERVES[kind] is True) or (preserves and PRESERVES[kind] is False):
                            self.fail('{}: contradictory {} BOM claim: {}'.format(path.relative_to(ROOT), kind, sentence))
        self.assertGreater(found, 0)

    def test_writer_table_with_bom_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / 'home'
            home.mkdir()
            env = {'HOME': str(home), 'OPTIMAX_STACK_HOME': str(root / 'state')}
            for kind, filename, body in [('claude config', '.claude.json', '{}\n'),
                                         ('codex config', '.codex/config.toml', 'x = 1\n'),
                                         ('instruction', '.claude/CLAUDE.md', '# before\n')]:
                path = home / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(BOM + body.encode())
                after = '{"changed": true}\n' if kind == 'claude config' else body + '# changed\n'
                change = hosts.Change(path, 'fixture', body, after)
                # Python 3.9 lacks tomllib; isolate the byte-writing path from TOML validation.
                if kind == 'codex config' and sys.version_info < (3, 11):
                    with mock.patch.object(hosts, '_validate_written'):
                        result = hosts.apply([change], env, home)
                else:
                    result = hosts.apply([change], env, home)
                self.assertTrue(result.ok, result.errors)
                self.assertEqual(path.read_bytes().startswith(BOM), PRESERVES[kind], kind)
            path = root / '.gitignore'
            path.write_bytes(BOM + b'old\n')
            plan = install.plan_gitignore_block(root)
            # The same text is passed to the atomic writer by apply_project_gitignore.
            runtime.atomic_write(path, plan['text'], root=root)
            self.assertEqual(path.read_bytes().startswith(BOM), PRESERVES['.gitignore'])
            path = root / 'manifest.json'
            payload, _ = runtime.plan_manifest(env, home)
            path.write_bytes(BOM + runtime._encode(payload).encode())
            runtime.write_manifest(payload, runtime.manifest_hash(path=path), env, home, path=path)
            self.assertEqual(path.read_bytes().startswith(BOM), PRESERVES['manifest'])
            self.assertIsNone(PRESERVES['lean-ctx config'])
            self.assertIn('kind="command"', __import__('inspect').getsource(hosts.plan_leanctx_config))
