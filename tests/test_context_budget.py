"""Context budget: the skill text a host loads must stay small.

Every SKILL.md is loaded whenever its skill is active, and it is re-read on every model call, so these files carry a
hard byte budget. Reference files load on demand only, one topic at a time, so each one carries a smaller per-file cap
that keeps a single lookup cheap. A link from one skill file to another must resolve, heading anchor included, so that
moving text between topic files can never leave a reader with a dead pointer.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"

# Always-loaded core files, in bytes.
SKILL_BUDGETS = {
    "optimax": 10 * 1024,
    "review-ladder": 5 * 1024,
    "context-stack": 5 * 1024,
}
ALWAYS_LOADED_TOTAL = 15 * 1024
# Explicit-only skills (`disable-model-invocation: true`): nothing loads until the user invokes them, so they are
# outside the always-loaded total but still capped.
EXPLICIT_ONLY_BUDGETS = {
    "impact-brief": 2 * 1024,
}
# A reference topic file is loaded whole when a step needs it.
REFERENCE_FILE_BUDGET = 8 * 1024

LINK = re.compile(r"\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$", re.M)


def slug(heading):
    """The GitHub-style anchor of a heading."""
    text = re.sub(r"[`*_~]|<[^>]+>", "", heading.strip().lower())
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path):
    seen, result = {}, set()
    for match in HEADING.finditer(path.read_text(encoding="utf-8")):
        base = slug(match.group(1))
        count = seen.get(base, 0)
        seen[base] = count + 1
        result.add(base if count == 0 else f"{base}-{count}")
    return result


def skill_markdown():
    return sorted(SKILLS.rglob("*.md"))


class SkillBudgetTests(unittest.TestCase):
    def test_every_skill_has_a_budget(self):
        shipped = {path.parent.name for path in SKILLS.glob("*/SKILL.md")}
        self.assertEqual(shipped, set(SKILL_BUDGETS) | set(EXPLICIT_ONLY_BUDGETS),
                         "every shipped SKILL.md needs an entry in SKILL_BUDGETS or EXPLICIT_ONLY_BUDGETS")

    def test_explicit_only_skills_fit_and_never_load_on_their_own(self):
        for name, budget in EXPLICIT_ONLY_BUDGETS.items():
            with self.subTest(skill=name):
                text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertLessEqual(len(text.encode("utf-8")), budget)
                front = text.split("---", 2)[1]
                self.assertRegex(front, r"(?m)^disable-model-invocation:\s*true\s*$")

    def test_each_skill_core_fits_its_budget(self):
        for name, budget in SKILL_BUDGETS.items():
            with self.subTest(skill=name):
                size = (SKILLS / name / "SKILL.md").stat().st_size
                self.assertLessEqual(size, budget, f"skills/{name}/SKILL.md is {size} bytes, over its {budget}-byte budget")

    def test_always_loaded_total_fits(self):
        total = sum((SKILLS / name / "SKILL.md").stat().st_size for name in SKILL_BUDGETS)
        self.assertLessEqual(total, ALWAYS_LOADED_TOTAL,
                             f"the SKILL.md files total {total} bytes, over the {ALWAYS_LOADED_TOTAL}-byte budget")

    def test_each_reference_file_fits_the_topic_budget(self):
        references = sorted(SKILLS.glob("*/references/**/*.md"))
        self.assertTrue(references, "no reference files found")
        for path in references:
            with self.subTest(file=str(path.relative_to(ROOT))):
                size = path.stat().st_size
                self.assertLessEqual(size, REFERENCE_FILE_BUDGET,
                                     f"{path.relative_to(ROOT)} is {size} bytes, over the {REFERENCE_FILE_BUDGET}-byte topic budget")


class SkillLinkTests(unittest.TestCase):
    def test_every_relative_link_and_anchor_in_the_skills_resolves(self):
        broken = []
        for path in skill_markdown():
            for target in LINK.findall(path.read_text(encoding="utf-8")):
                if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
                    continue
                file_part, _, anchor = target.partition("#")
                destination = (path.parent / file_part).resolve() if file_part else path
                if not destination.is_file():
                    broken.append(f"{path.relative_to(ROOT)}: {target} (no such file)")
                elif anchor and destination.suffix == ".md" and anchor not in anchors(destination):
                    broken.append(f"{path.relative_to(ROOT)}: {target} (no such heading)")
        self.assertEqual(broken, [], "broken links:\n" + "\n".join(broken))


if __name__ == "__main__":
    unittest.main()
