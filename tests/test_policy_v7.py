"""Contracts for the revised v7 routing policy."""
import _bootstrap  # noqa: F401
import sys
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import _hostcase
import ladder
from performance import Engine
from test_policy_v5 import CLAUDE, CODEX, OLD_CLAUDE, SESSION, V4, V5, V6, V7, V4Ledger, V5Base


class RegistryTests(unittest.TestCase):
    def test_current_version_is_v7(self):
        self.assertEqual(ladder.POLICY_VERSION, "optimal-ultra-ladder-v7")

    def test_site_routing_policy_design_tier_matches_current_policy(self):
        text = (Path(__file__).resolve().parents[1]
                / "site/content/docs/routing-policy.md").read_text(encoding="utf-8")
        self.assertNotIn("exists under v5 and v6 only", text)
        self.assertIn("`design` tier exists from v5 onward", text)
        self.assertIn("gives Design its own rung indices", text)

    def test_site_prepare_sample_uses_current_codex_executor_indices(self):
        text = (Path(__file__).resolve().parents[1]
                / "site/content/docs/ledger-and-controller.md").read_text(encoding="utf-8")
        samples = []
        for match in re.finditer(r"`(\{[^`]+\})`", text):
            try:
                samples.append(json.loads(match.group(1)))
            except ValueError:
                continue
        matches = [sample for sample in samples
                   if sample.get("platform") == "codex"
                   and sample.get("role") == "executor"
                   and sample.get("tier") == "low"
                   and "available_steps" in sample]
        self.assertEqual(len(matches), 1)
        sample = matches[0]
        expected = list(range(len(ladder.track_ladder(
            ladder.POLICY_VERSION, sample["platform"], sample["role"], sample["tier"]))))
        self.assertEqual(sample["available_steps"], expected)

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

    def test_pending_migrations_match_staged_adoption(self):

        cases = [
            (V4, 'claude', 'high', 5, OLD_CLAUDE, CLAUDE, 6, 9, ('opus', 'xhigh')),
            (V4, 'codex', 'business_doc', 5, CODEX, CODEX, 4, 3, ('sol', 'high')),
            (V5, 'codex', 'business_doc', 5, CODEX, CODEX, 4, 3, ('sol', 'high')),
        ]
        for version, host, old_tier, old_step, old_models, models, v6_step, size, pair in cases:
            with self.subTest(version=version, host=host), tempfile.TemporaryDirectory() as root:
                engine = Engine(root, 'actual-user')
                tier = 'design' if old_tier == 'business_doc' else old_tier
                ledger = V4Ledger(engine, version)
                source = ledger.track(host, 'executor', old_tier, old_step, old_models, [old_step])
                ledger.write()
                args = dict(session=SESSION, platform=host, role='executor', tier=tier,
                            models=models, available_steps=list(range(size)))
                direct = engine.prepare(**args)

                engine.path.unlink()  # Rebuild the fixture with the intermediate v6 transition.
                while ledger.version != V6:
                    target = ladder.NEXT_POLICY[ledger.version]
                    engine._append(ledger.rows, 'policy_adoption', dict(
                        from_policy_version=ledger.version, to_policy_version=target))
                    ledger.version = target
                staged_track = engine._transition_payload(
                    host, 'executor', tier, v6_step, models, list(range(8 if host == 'claude' else 7)),
                    'policy_migrated', source, V6, 'medium', 'staged')
                engine._append(ledger.rows, 'transition', staged_track)
                ledger.write()
                staged = engine.prepare(**args)
                self.assertEqual((staged['family'], staged['effort']), pair)
                self.assertEqual((direct['step'], direct['family'], direct['effort']),
                                 (staged['step'], *pair))


class TemplateTests(unittest.TestCase):
    def test_templates_do_not_reuse_indices_across_policy_or_ladder_boundaries(self):

        with tempfile.TemporaryDirectory() as root:
            engine = Engine(root, 'actual-user')
            ledger = V4Ledger(engine, V6)
            ledger.launch(ledger.track('codex', 'executor', 'low', 0, CODEX, list(range(7))), 'old-exec')
            ledger.launch(ledger.track('codex', 'advisor', None, 0, CODEX, [0, 1, 2]), 'old-advisor')
            ledger.write()
            engine.adopt_policy()

            def check(role, expected):
                status = engine.status(SESSION, platform='codex')
                suffix = '_advisor' if role == 'advisor' else ''
                for form in ('', '_json'):
                    with self.subTest(role=role, form=form, expected=expected):
                        command = status['prepare' + suffix + form + '_template']
                        body = _hostcase.split(command)[-1] if form else command.splitlines()[1]
                        self.assertIn('"available_steps":' + expected, body)

            check('executor', '[<supported rung indices>]')
            check('advisor', '[<supported rung indices>]')
            args = dict(session=SESSION, platform='codex', role='executor', models=CODEX)
            engine.prepare(tier='design', available_steps=[0, 2], **args)
            check('executor', '[<supported rung indices>]')
            engine.prepare(tier='low', available_steps=[0, 5], **args)
            engine.prepare(tier='design', available_steps=[0, 2], **args)
            check('executor', '[0,5]')
            self.assertIn('"tier":"<low|medium|high>"', engine.status(SESSION)['prepare_template'])
            engine.prepare(SESSION, 'codex', 'advisor', models=CODEX, available_steps=[0, 1, 2])
            check('advisor', '[0,1,2]')


class DesignBoundsTests(unittest.TestCase):
    def test_design_bounds_follow_the_track_even_for_a_copied_registry(self):
        from unittest.mock import patch

        version = ladder.POLICY_VERSION
        ladders, floors = ladder.policy(version)
        executor = dict(platform='codex', role='executor', tier='low', step=0, model_id='m', epoch='e')
        design = dict(executor, tier='design', step=3)
        request = dict(track=executor, available_steps=[0], assessments=[design], policy_version=version)
        with patch.object(ladder, 'policy', return_value=(dict(ladders), floors)):
            with self.assertRaisesRegex(ValueError, 'step is outside its ladder'):
                ladder.recommend(request)
            with self.assertRaisesRegex(ValueError, 'available_steps must contain integer indices'):
                ladder.recommend(dict(request, track=dict(design, step=0), available_steps=[0, 3], assessments=[]))


class CapabilityTests(unittest.TestCase):
    def test_astra_is_validated_on_its_own_tracks(self):

        with tempfile.TemporaryDirectory() as root:
            engine = Engine(root, 'actual-user')
            engine.set_enabled(SESSION, True)
            for role, tier, effort in [('executor', 'design', 'max'), ('advisor', None, 'xhigh')]:
                with self.subTest(role=role):
                    before = engine.path.read_bytes()
                    args = dict(session=SESSION, platform='codex', role=role, tier=tier, available_steps=[2])
                    with self.assertRaisesRegex(ValueError, 'missing: astra'):
                        engine.prepare(models={k: v for k, v in CODEX.items() if k != 'astra'}, **args)
                    self.assertEqual(engine.path.read_bytes(), before)
                    run = engine.prepare(models=CODEX, **args)
                    self.assertEqual((run['family'], run['effort']), ('astra', effort))

    def test_migration_capability_fallback_only_moves_up(self):

        with tempfile.TemporaryDirectory() as root:
            engine = Engine(root, 'actual-user')
            ledger = V4Ledger(engine, V6)
            ledger.track('codex', 'executor', 'design', 5, CODEX, [5])
            before = ledger.write()
            args = dict(session=SESSION, platform='codex', role='executor', tier='design', models=CODEX)
            with self.assertRaisesRegex(ValueError, 'no supported higher rung'):
                engine.prepare(available_steps=[0], **args)
            self.assertEqual(engine.path.read_bytes(), before)
            run = engine.prepare(available_steps=[0, 2], **args)
            self.assertEqual((run['family'], run['effort'], run['reason']), ('astra', 'max', 'policy_migrated'))


class AdoptionTests(V5Base):
    historical = False

    def test_migration_rejects_reusing_a_retired_epoch_from_another_tier(self):

        with tempfile.TemporaryDirectory() as root:
            engine = Engine(root, 'actual-user')
            ledger = V4Ledger(engine, V5)
            source = ledger.track('codex', 'executor', 'business_doc', 5, CODEX, [5])
            for version in (ladder.SIXTH_POLICY_VERSION, ladder.POLICY_VERSION):
                engine._append(ledger.rows, 'policy_adoption', dict(
                    from_policy_version=ledger.version, to_policy_version=version))
                ledger.version = version
            forged = engine._transition_payload('codex', 'executor', 'design', 0, CODEX, [0, 1, 2],
                                                'policy_migrated', source, ledger.version, 'medium', source['epoch'])
            engine._append(ledger.rows, 'transition', forged)
            before = ledger.write()
            with self.assertRaisesRegex(ValueError, 'transition epoch is not fresh'):
                engine.status(SESSION)
            self.assertEqual(engine.path.read_bytes(), before)

    def test_adoption_appends_only_and_late_v6_receipt_cannot_feed_the_new_window(self):
        ledger = V4Ledger(self.engine, V6)
        track = ledger.track('codex', 'executor', 'high', 5, CODEX, [5], epoch='old')
        ledger.assess(ledger.launch(track, 'scored'), 4, 'old-execution')
        pending = ledger.launch(track, 'late')
        before = ledger.write()
        self.assertEqual(self.engine.status(SESSION)['tracks'][0]['eligible_count'], 1)
        self.assertEqual(self.engine.adopt_policy(), dict(changed=True, policy_version=V7))
        adopted = self.engine.path.read_bytes()
        self.assertTrue(adopted.startswith(before))
        self.assertEqual(self.events()[-1]['event_type'], 'policy_adoption')
        self.assertEqual(len(self.events()), len(ledger.rows) + 1)
        self.assertEqual(self.engine.adopt_policy(), dict(changed=False, policy_version=V7))
        self.assertEqual(self.engine.path.read_bytes(), adopted)

        run = self.prepare('codex', tier='high')
        self.assertEqual((run['step'], run['family'], run['effort'], run['reason'], run['previous_epoch']),
                         (5, 'sol', 'max', 'policy_migrated', 'old'))
        self.assertNotEqual(run['epoch'], 'old')
        result = self.assess(pending)
        self.assertEqual((result['eligible'], result['exclusions'], result['transition']),
                         (False, ['policy_changed'], None))
        record = self.events()[-1]['data']
        self.assertEqual((record['request']['run_id'], record['attribution']['policy_version'],
                          record['attribution']['step']), ('late', V6, 5))
        self.assertEqual(self.assess(pending), result)
        current = Engine(self.root, 'actual-user').status(SESSION)['tracks'][0]
        self.assertEqual((current['epoch'], current['eligible_count'], current['window_run_ids'], current['average']),
                         (run['epoch'], 0, [], None))

    def test_five_scores_promote_to_the_next_v7_executor_pair(self):
        for host, expected in [('claude', ('opus', 'high')), ('codex', ('sol', 'max'))]:
            with self.subTest(host=host), tempfile.TemporaryDirectory() as root:
                self.engine = Engine(root, 'actual-user')
                ledger = V4Ledger(self.engine, V6)
                step = 4
                ledger.track(host, 'executor', 'high', step, CLAUDE if host == 'claude' else CODEX, [step])
                ledger.write()
                for _ in range(5):
                    self.assess(self.prepare(host))
                promoted = self.prepare(host)
                self.assertEqual((promoted['family'], promoted['effort']), expected)
                self.assertEqual(promoted['reason'], 'low_performance')

    def test_frozen_075_replays_pre_adoption_history_but_rejects_v7_adoption(self):
        ledger = V4Ledger(self.engine, V6)
        ledger.track('codex', 'executor', 'high', 5, CODEX, [5])
        ledger.write()
        # Use the released reader's CSV parser and replay directly: its filesystem
        # wrapper uses Path.stat(follow_symlinks=...), which needs Python 3.10.
        script = """
import json
import sys
sys.path.insert(0, sys.argv[1])
from performance import Engine, _read_ledger_csv
engine = Engine(sys.argv[2], 'actual-user')
with engine.path.open(encoding='utf-8', newline='') as stream:
    rows, _ = engine._validate_rows(*_read_ledger_csv(stream))
state = engine._state(rows)
track = state['tracks'][('codex', 'executor', 'high')]
print(state['policy_version'], track['family'], track['effort'])
"""
        fixture = Path(__file__).resolve().parent / 'fixtures' / 'controller' / 'v075'
        command = [sys.executable, '-I', '-B', '-c', script, str(fixture), str(self.root)]
        before = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertEqual(before.stdout.strip(), V6 + ' sol xhigh')
        self.engine.adopt_policy()
        after = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(after.returncode, 0)
        self.assertIn('invalid policy adoption', after.stderr)


class MigratedStepBoundsTests(unittest.TestCase):
    """A retired v6 track that cannot map into the v7 ladder is a ValueError, never a
    KeyError/IndexError traceback and never a silently wrapped negative index."""

    def source(self, platform, role, tier, step):
        return dict(platform=platform, role=role, tier=tier, step=step, policy_version=V6)

    def test_valid_retired_track_still_migrates(self):
        from performance import _migrated_step
        self.assertEqual(_migrated_step(self.source('claude', 'executor', 'high', 4), 'high', 3,
                                        list(range(9)), V7, 'medium'), 4)
        self.assertEqual(_migrated_step(self.source('codex', 'executor', 'design', 5), 'design', 0,
                                        list(range(3)), V7, 'medium'), 1)

    def test_below_floor_retired_design_step_is_a_value_error(self):
        from performance import _migrated_step
        for platform, size in (('claude', 4), ('codex', 3)):
            for step in range(4):
                with self.subTest(platform=platform, step=step):
                    with self.assertRaisesRegex(ValueError, 'cannot migrate'):
                        _migrated_step(self.source(platform, 'executor', 'design', step), 'design', 0,
                                       list(range(size)), V7, 'medium')

    def test_out_of_range_retired_step_is_a_value_error(self):
        from performance import _migrated_step
        for platform, role, tier, size in (('codex', 'advisor', None, 3), ('claude', 'executor', 'high', 9)):
            for step in (-1, size, size + 5):
                with self.subTest(platform=platform, role=role, step=step):
                    with self.assertRaisesRegex(ValueError, 'cannot migrate'):
                        _migrated_step(self.source(platform, role, tier, step), tier,
                                       0 if tier == 'design' else 3, list(range(size)), V7, 'medium')

    def test_every_v6_pair_maps_or_is_refused_cleanly(self):
        from performance import _migrated_step
        for platform in ('claude', 'codex'):
            for role in ('executor', 'advisor'):
                tiers = (('low', 'medium', 'high', 'design') if role == 'executor' else (None,))
                for tier in tiers:
                    old = ladder.track_ladder(V6, platform, role, tier)
                    new_size = len(ladder.track_ladder(V7, platform, role, tier))
                    for step in range(len(old)):
                        with self.subTest(platform=platform, role=role, tier=tier, step=step):
                            try:
                                mapped = _migrated_step(self.source(platform, role, tier, step), tier,
                                                        0, list(range(new_size)), V7, 'medium')
                            except ValueError:
                                continue
                            self.assertTrue(0 <= mapped < new_size)
