import _bootstrap  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/optimax/scripts'))
import performance
from performance import Engine


class RelocationTests(unittest.TestCase):
    def test_alternate_origin_spelling_reloads(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory).resolve()
            old, new = parent / 'OldProject', parent / 'new-project'
            old.mkdir()
            Engine(old, 'owner').set_enabled('session', True)
            old.rename(new)
            # Model Windows' comparison when the old directory no longer exists.
            with patch.object(performance.activation, 'same_path',
                              side_effect=lambda a, b: str(a).casefold() == str(b).casefold()):
                Engine(new, 'owner').relocate(str(parent / 'oldproject'))
                self.assertTrue(Engine(new, 'owner').status('session')['enabled'])


class LenientCSVTests(unittest.TestCase):
    def test_lenient_parse_never_changes_parent_limit(self):
        import csv

        with tempfile.TemporaryDirectory() as directory:
            engine = Engine(directory, 'owner')
            limit = csv.field_size_limit()
            wide = b'x' * (limit + 1)
            with patch.object(csv, 'field_size_limit', wraps=csv.field_size_limit) as setting:
                good = engine._parse_leniently(b'data\n' + wide + b'\n')
                bad = engine._parse_leniently(b'data\n' + wide + b'\n"torn')
            self.assertEqual(csv.field_size_limit(), limit)
            self.assertEqual(good['rows'][0]['data'], wide.decode())
            self.assertEqual(bad['failure'][:2], (2, 3))
            setting.assert_not_called()


class WideFieldDamageTests(unittest.TestCase):
    def test_later_damage_reports_its_own_location_and_reason(self):
        import csv

        with tempfile.TemporaryDirectory() as directory:
            engine = Engine(directory, 'owner')
            engine.import_history([{'note': 'x' * (csv.field_size_limit() + 1)}])
            original = engine.path.read_bytes()
            line = len(original.splitlines()) + 1
            for tail, reason in ((b'a,b,c,d,e,f,g,h,i,j,k,l,m,n,o,p,q,r,s,t,u,v,w,x,y,z\n',
                                  'unsupported or corrupt ledger event'),
                                 (b'"torn', 'unexpected end of data')):
                with self.subTest(reason=reason):
                    engine.path.write_bytes(original + tail)
                    with self.assertRaises(ValueError) as caught:
                        engine.status('session')
                    message = str(caught.exception)
                    for detail in (str(engine.path), 'sequence 3', 'line %d' % line, reason):
                        self.assertIn(detail, message)
