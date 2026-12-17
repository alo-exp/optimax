"""Audit marker/header comparisons in scripts that handle managed text."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Non-managed git metadata has a strict Git-defined header, not an editable managed block.
ALLOWLIST = {
    ("skills/optimax/scripts/activation.py", "_worktree_primary"): "Git's gitfile format requires an exact gitdir header.",
    ("skills/context-stack/scripts/stack.py", "_set_toml_key"): "TOML text is decoded by read_utf8 before this editor runs.",
    ("skills/optimax/scripts/dispatch_guard.py", "_marker_value"): "Dispatch payload lines use a strict marker grammar, not managed files.",
    ("skills/optimax/scripts/native_dispatch.py", "_task_name"): "Task markers are generated identifiers, not file headers.",
}


def candidates(source):
    tree = ast.parse(source)
    for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        for node in ast.walk(fn):
            if not isinstance(node, (ast.Compare, ast.Call)):
                continue
            # Match marker constants or a literal first-line header check.
            marker = any(isinstance(n, ast.Name) and ("MARKER" in n.id or "BLOCK_OPEN" in n.id or "BLOCK_CLOSE" in n.id or n.id == "GITIGNORE_LINES") for n in ast.walk(node))
            first = (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                     and node.func.attr == "startswith" and isinstance(node.func.value, ast.Subscript)
                     and isinstance(node.func.value.value, ast.Name) and node.func.value.value.id == "lines"
                     and isinstance(node.func.value.slice, ast.Constant) and node.func.value.slice.value == 0)
            regex_header = (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                            and node.func.attr in ("match", "fullmatch")
                            and isinstance(node.func.value, ast.Name)
                            and any(part in node.func.value.id for part in ("MARK", "HEADER", "BEGIN", "END")))
            if (marker and isinstance(node, ast.Compare)) or first or regex_header:
                yield fn, node, ast.get_source_segment(source, node) or ""


class BomMarkerScanTests(unittest.TestCase):
    def test_managed_marker_comparisons_are_bom_aware(self):
        failures = []
        for path in sorted((ROOT / "skills").glob("**/scripts/*.py")):
            rel = path.relative_to(ROOT).as_posix()
            source = path.read_text(encoding="utf-8")
            for fn, node, text in candidates(source):
                if (rel, fn.name) in ALLOWLIST:
                    continue
                body = ast.get_source_segment(source, fn) or ""
                if not any(token in body for token in ("strip_bom", "utf-8-sig", "read_utf8", "removeprefix(\"\\ufeff\")")):
                    failures.append("{}:{}: {}".format(rel, node.lineno, text))
        self.assertEqual(failures, [], "marker comparisons need a BOM-aware input:\n" + "\n".join(failures))
