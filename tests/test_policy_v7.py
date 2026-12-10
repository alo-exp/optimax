"""Contracts for the revised v7 routing policy."""
import _bootstrap  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import ladder


class RegistryTests(unittest.TestCase):
    def test_current_version_is_v7(self):
        self.assertEqual(ladder.POLICY_VERSION, "optimal-ultra-ladder-v7")

    def test_ladders_and_frozen_v6(self):
        ladders, floors = ladder.policy()
        self.assertEqual(ladders['claude', 'executor'], (('haiku','high'), ('haiku','xhigh'), ('haiku','max'), ('sonnet','high'), ('opus','medium'), ('opus','high'), ('fable','medium'), ('opus','xhigh'), ('fable','high')))
        self.assertEqual(ladders['codex', 'executor'], (('terra','low'), ('terra','medium'), ('terra','high'), ('sol','medium'), ('sol','high'), ('sol','max')))
        self.assertEqual(ladders['claude', 'advisor'], (('opus','high'), ('fable','medium'), ('opus','xhigh'), ('fable','high')))
        self.assertEqual(ladders['codex', 'advisor'], (('sol','high'), ('sol','max'), ('astra','xhigh')))
        self.assertEqual(ladder.track_ladder(ladder.POLICY_VERSION, 'claude', 'executor', 'design'), ladders['claude', 'advisor'])
        self.assertEqual(ladder.track_ladder(ladder.POLICY_VERSION, 'codex', 'executor', 'design'), (('sol','high'), ('sol','max'), ('astra','max')))
        self.assertEqual(floors['claude'], {'low': 0, 'medium': 2, 'high': 3, 'design': 0})
        self.assertEqual(floors['codex'], {'low': 0, 'medium': 1, 'high': 2, 'design': 0})
        old, oldfloors = ladder.policy('optimal-ultra-ladder-v6')
        self.assertEqual(old['claude', 'executor'][4:6], (('opus','medium'), ('fable','medium')))
        self.assertEqual(old['codex', 'advisor'], (('sol','xhigh'), ('sol','max'), ('astra','max')))
        self.assertEqual(oldfloors['claude']['design'], 4)


class MigrationTests(unittest.TestCase):
    def test_mapped_tracks(self):
        from test_policy_v5 import V4Ledger, CLAUDE, CODEX, SESSION
        from performance import Engine
        import tempfile
        cases = [('claude','executor','high',4,('opus','medium')), ('claude','executor','design',4,('opus','high')), ('claude','advisor',None,0,('opus','high')), ('claude','advisor',None,1,('fable','medium')), ('claude','advisor',None,2,('opus','xhigh')), ('claude','advisor',None,3,('fable','high')), ('codex','executor','high',5,('sol','max')), ('codex','executor','design',5,('sol','max')), ('codex','executor','design',4,('sol','high')), ('codex','advisor',None,0,('sol','max')), ('codex','advisor',None,1,('sol','max')), ('codex','advisor',None,2,('astra','xhigh'))]
        for platform, role, tier, old, expected in cases:
            with self.subTest(platform=platform, role=role, tier=tier, old=old), tempfile.TemporaryDirectory() as root:
                engine = Engine(root, 'actual-user')
                ledger = V4Ledger(engine, 'optimal-ultra-ladder-v6')
                models = CLAUDE if platform == 'claude' else CODEX
                ledger.track(platform, role, tier, old, models, [old], epoch='old')
                ledger.write()
                size = 4 if role == 'advisor' and platform == 'claude' else 3 if role == 'advisor' or tier == 'design' and platform == 'codex' else 4 if tier == 'design' else 9 if platform == 'claude' else 6
                args = dict(session=SESSION, platform=platform, role=role, models=models, available_steps=list(range(size)))
                if tier is not None: args['tier'] = tier
                result = engine.prepare(**args)
                self.assertEqual((result['family'], result['effort']), expected)
                self.assertEqual(result['reason'], 'policy_migrated')
                self.assertNotEqual(result['epoch'], 'old')
                again = engine.prepare(**args)
                self.assertEqual((again['family'], again['effort'], again['epoch']), (*expected, result['epoch']))
