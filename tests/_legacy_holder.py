"""0.7.5 holder records replayed on any supported interpreter.

The two CSVs were written by the frozen v075 controller's `on` and `off` commands.
Only the fixture binding, user and session are substituted. The frozen writer itself
needs Python 3.10, so don't launch it inside the Python 3.9 regression tests.
"""
import json
from pathlib import Path

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "controller"


def write_legacy_holder(root, user, session, enabled=True):
    template = (_FIXTURES / ("v075-holder-on.csv" if enabled else "v075-holder-off.csv")).read_bytes()
    old_user = b"LEGACYUSER" if enabled else b"AUTO"
    # The placeholder is inside JSON that is itself quoted as a CSV field.
    binding = json.dumps(str(root), ensure_ascii=False)[1:-1].replace('"', '""').encode()
    data = (template.replace(old_user, user.encode()).replace(b"legacy-session", session.encode())
            .replace(b"LEGACYROOT", binding))
    path = root / "model-perf" / (user + "-model-perf.csv")
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path
