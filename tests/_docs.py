"""Read a split skill document as one text, for the documentation locks.

Every SKILL.md is a lean core that points at topic files, and every large reference is an index that points at its own
topic folder. The rules those documents state did not change when the text moved; only where it lives did. The doc
locks therefore read a split document as the core or index followed by its topic files: first in the order the core
links them, then any topic file it does not link, sorted by name.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

SPLITS = {
    "skills/optimax/SKILL.md": "skills/optimax/references/rules",
    "skills/review-ladder/SKILL.md": "skills/review-ladder/references/sweep",
    "skills/context-stack/SKILL.md": "skills/context-stack/references/stack",
    "skills/optimax/references/calculator.md": "skills/optimax/references/calculator",
    "skills/optimax/references/policy.md": "skills/optimax/references/policy",
    "skills/optimax/references/platforms.md": "skills/optimax/references/platforms",
    "skills/optimax/references/parallel-execution.md": "skills/optimax/references/parallel-execution",
    "skills/optimax/references/native-modes.md": "skills/optimax/references/native-modes",
    "skills/context-stack/references/routing.md": "skills/context-stack/references/routing",
}

LINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)")


def _key(path):
    path = Path(path)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:
            return None
    return path.as_posix()


def topic_files(path):
    """The topic files a split document expands to, in reading order; empty for a document that is not split."""
    key = _key(path)
    if key not in SPLITS:
        return []
    source = ROOT / key
    folder = (ROOT / SPLITS[key]).resolve()
    ordered = []
    for target in LINK.findall(source.read_text(encoding="utf-8")):
        resolved = (source.parent / target).resolve()
        if resolved.parent == folder and resolved.is_file() and resolved not in ordered:
            ordered.append(resolved)
    ordered += [p.resolve() for p in sorted(folder.glob("*.md")) if p.resolve() not in ordered]
    return ordered


def full_text(path):
    """A document's text with its topic files appended; the plain text for a document that is not split."""
    key = _key(path)
    source = ROOT / key if key is not None else Path(path)
    parts = [source.read_text(encoding="utf-8")]
    parts += [p.read_text(encoding="utf-8") for p in topic_files(path)]
    return "\n".join(part.rstrip("\n") + "\n" for part in parts)


def all_topic_files():
    """Every topic file of every split document."""
    return sorted({p for key in SPLITS for p in topic_files(key)})


def owner(label):
    """The split document a topic file belongs to, as a root-relative label; the label itself for any other file."""
    parent = Path(label).parent.as_posix()
    for key, folder in SPLITS.items():
        if folder == parent:
            return key
    return label
