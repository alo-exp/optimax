"""Contracts for context-stack consent descriptions in shipped documentation."""
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RepairConsentDocsTests(unittest.TestCase):
    def test_consent_recording_commands_and_repair_claims(self):
        skill = (ROOT / 'skills/context-stack/SKILL.md').read_text(encoding='utf-8')
        # record_consent is called by cmd_install (install/update) and cmd_wire
        # (wire/repair). Each row must disclose the capability it records.
        allowlist = {
            'install': ('install consent', 'Install and update share a table row.'),
            'update': ('install consent', 'Updates record the install capability.'),
            'wire': ('wire consent', 'Wiring records the wire capability.'),
            'repair': ('wire', 'Repair records wire and may record install consent.'),
        }
        for command, (phrase, reason) in allowlist.items():
            with self.subTest(command=command, reason=reason):
                row = next(line for line in skill.splitlines()
                           if line.startswith('| `') and ('`' + command + '`') in line.split('|')[1])
                self.assertIn(phrase, row.lower())
                if command == 'repair':
                    for required in ('--yes', 'install', 'consent', 'missing', 're-verif'):
                        self.assertIn(required, row.lower())
        paths = [ROOT / 'README.md', ROOT / 'INSTALL.md', ROOT / 'CHANGELOG.md']
        paths += list((ROOT / 'skills').rglob('*.md'))
        paths += list((ROOT / 'site/content').rglob('*.md'))
        incorrect = re.compile(r're-?converges? under (?:the )?(?:consent already recorded|already recorded consent|existing consent)', re.I)
        claims = []
        for path in paths:
            for line in path.read_text(encoding='utf-8').splitlines():
                if incorrect.search(line):
                    claims.append('%s: %s' % (path.relative_to(ROOT), line.strip()))
        self.assertEqual(claims, [])
