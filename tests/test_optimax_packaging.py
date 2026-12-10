import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
from unittest.mock import patch
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'skills/optimax'


def module_constant(relative, name):
    """A top-level literal of a shipped script, read from its source so that no script has to be imported."""
    tree = ast.parse((ROOT / relative).read_text(encoding='utf-8'), filename=relative)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f'{relative} has no top-level literal {name}')


class OptimaxPackagingTests(unittest.TestCase):
    def test_plugin_only_build_has_no_installer_dependency_or_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns('.git', 'dist', '__pycache__'))
            installer = source / 'skills/optimax/scripts/install_local.py'
            if installer.exists():
                installer.unlink()
            output = Path(tmp) / 'output'
            result = subprocess.run([sys.executable, '-I', '-B', str(source / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([path.name for path in output.iterdir()], ['optimax-plugin.zip'])
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as plugin:
                self.assertIn('skills/optimax/SKILL.md', plugin.namelist())
                self.assertIn('skills/review-ladder/SKILL.md', plugin.namelist())
                self.assertIn('skills/context-stack/SKILL.md', plugin.namelist())
                self.assertIn('skills/context-stack/scripts/stack.py', plugin.namelist())
                self.assertIn('skills/context-stack/scripts/stack_knowledge.py', plugin.namelist())
                self.assertIn('skills/impact-brief/SKILL.md', plugin.namelist())
                self.assertIn('skills/impact-brief/scripts/impact_brief.py', plugin.namelist())
                self.assertFalse(any('install_local' in name for name in plugin.namelist()))

    def test_release_outputs_only_plugin_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', tmp], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(path.name for path in Path(tmp).iterdir()), ['optimax-plugin.zip'])

    def test_the_documented_builder_command_runs_isolated_and_without_bytecode(self):
        # README and the site document `python3 -I -B build_release.py --output <dir>`. -I leaves the script's folder
        # off sys.path, so the builder must still find its sibling module.
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'out'
            result = subprocess.run([sys.executable, '-I', '-B', 'build_release.py', '--output', str(output)],
                                    cwd=ROOT, capture_output=True, text=True, timeout=300)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([path.name for path in output.iterdir()], ['optimax-plugin.zip'])

    def test_a_plain_build_writes_no_bytecode_into_the_source_tree(self):
        # The builder imports release_validation from its own folder, so it must not rely on the caller passing -B.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns('.git', 'dist', '__pycache__'))
            result = subprocess.run([sys.executable, '-I', '-B', str(source / 'build_release.py'), '--output', str(Path(tmp) / 'out')],
                                    capture_output=True, text=True, timeout=300)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(str(path.relative_to(source)) for path in source.rglob('__pycache__')), [])

    def release_fixture(self, root):
        spec = importlib.util.spec_from_file_location('packaging_builder', ROOT / 'build_release.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        review_files = builder.REVIEW_LADDER_FILES
        for relative in ('LICENSE', *builder.MANIFESTS, *builder.ROOT_FILES, *builder.AGENT_FILES,
                         *('skills/optimax/' + name for name in builder.FILES),
                         *('skills/review-ladder/' + name for name in review_files),
                         *('skills/context-stack/' + name for name in builder.CONTEXT_STACK_FILES),
                         *('skills/impact-brief/' + name for name in builder.IMPACT_BRIEF_FILES)):
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        return builder, review_files

    def test_invalid_optimax_frontmatter_preserves_published_archives(self):
        headers = (
            '---\nname: optimax\n---\n# No description\n',
            '---\nname: optimax\ndescription: \n---\n',
            '---\nname: optimax\ndescription: [invalid]\n---\n',
            '---\nname: optimax\ndescription: valid\n',
        )
        for header in headers:
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                output = Path(tmp) / 'output'
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    builder.build(output)
                    names = ('optimax-plugin.zip',)
                    previous = {name: (output / name).read_bytes() for name in names}
                    (root / 'skills/optimax/SKILL.md').write_text(header)
                    with self.assertRaises(ValueError):
                        builder.build(output)
                self.assertEqual({name: (output / name).read_bytes() for name in names}, previous)
                self.assertEqual(sorted(path.name for path in output.iterdir()), sorted(names))

    def test_invalid_review_ladder_frontmatter_preserves_published_archives(self):
        headers = (
            'broken frontmatter\n',
            '---\nname: optimax\ndescription: valid\n---\n',
            '---\nname: review-ladder\n---\n',
            '---\nname: review-ladder\ndescription: [invalid]\n---\n',
            '---\nname: review-ladder\ndescription: valid\n',
        )
        for header in headers:
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                output = Path(tmp) / 'output'
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    builder.build(output)
                    names = ('optimax-plugin.zip',)
                    previous = {name: (output / name).read_bytes() for name in names}
                    (root / 'skills/review-ladder/SKILL.md').write_text(header)
                    with self.assertRaises(ValueError):
                        builder.build(output)
                self.assertEqual({name: (output / name).read_bytes() for name in names}, previous)
                self.assertEqual(sorted(path.name for path in output.iterdir()), sorted(names))

    def test_yaml12_octal_descriptions_preserve_published_archives(self):
        for skill in ('optimax', 'review-ladder'):
            for description in ('0o12', '0o0', '0o07', '0o777'):
                with self.subTest(skill=skill, description=description), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve() / 'source'
                    builder, _ = self.release_fixture(root)
                    output = Path(tmp) / 'output'
                    with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                        builder.build(output)
                        previous = (output / 'optimax-plugin.zip').read_bytes()
                        (root / f'skills/{skill}/SKILL.md').write_text(
                            f'---\nname: {skill}\ndescription: {description}\n---\n')
                        with self.assertRaisesRegex(ValueError, 'nonempty plain description'):
                            builder.build(output)
                    self.assertEqual((output / 'optimax-plugin.zip').read_bytes(), previous)
                    self.assertEqual(sorted(path.name for path in output.iterdir()), ['optimax-plugin.zip'])

    def test_octal_looking_string_descriptions_preserve_plain_scalar_contract(self):
        for skill in ('optimax', 'review-ladder'):
            for description in ('0O12', '+0o12', '-0o12', '0o7_1', '0o_12', '0o128', '0o'):
                with self.subTest(skill=skill, description=description), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve() / 'source'
                    builder, _ = self.release_fixture(root)
                    (root / f'skills/{skill}/SKILL.md').write_text(
                        f'---\nname: {skill}\ndescription: {description}\n---\n')
                    output = Path(tmp) / 'output'
                    with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                        builder.build(output)
                    with zipfile.ZipFile(output / 'optimax-plugin.zip') as plugin:
                        self.assertEqual(plugin.read(f'skills/{skill}/SKILL.md'),
                                         (root / f'skills/{skill}/SKILL.md').read_bytes())

    def test_quoted_numeric_descriptions_remain_outside_plain_scalar_contract(self):
        for skill in ('optimax', 'review-ladder'):
            for description in ('"0o12"', "'0o12'"):
                with self.subTest(skill=skill, description=description), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve() / 'source'
                    builder, _ = self.release_fixture(root)
                    (root / f'skills/{skill}/SKILL.md').write_text(
                        f'---\nname: {skill}\ndescription: {description}\n---\n')
                    with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                        with self.assertRaisesRegex(ValueError, 'nonempty plain description'):
                            builder.build(Path(tmp) / 'output')

    def test_plugin_bundles_review_ladder_exactly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'source'
            builder, review_files = self.release_fixture(root)
            sentinels = ('model-perf/private.json', 'subagent-model-scores.csv',
                         'skills/review-ladder/tests/test_private.py',
                         'skills/review-ladder/__pycache__/secret.pyc',
                         'skills/review-ladder/session-report.md',
                         'skills/review-ladder/references/unlisted.md',
                         'skills/context-stack/tests/test_private.py',
                         'skills/context-stack/__pycache__/secret.pyc',
                         'skills/context-stack/references/unlisted.md',
                         'skills/context-stack/scripts/unlisted.py',
                         'skills/impact-brief/tests/test_private.py',
                         'skills/impact-brief/__pycache__/secret.pyc',
                         'skills/impact-brief/references/unlisted.md',
                         'skills/impact-brief/scripts/unlisted.py')
            for relative in sentinels:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'DISPOSABLE PRIVATE SENTINEL')
            output = Path(tmp) / 'output'
            with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                builder.build(output)
                original = {name: (output / name).read_bytes() for name in ('optimax-plugin.zip',)}
                builder.build(output)
            self.assertEqual(original, {name: (output / name).read_bytes() for name in original})
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as plugin:
                expected_review = {'skills/review-ladder/' + name for name in review_files}
                self.assertEqual({name for name in plugin.namelist() if name.startswith('skills/review-ladder/')}, expected_review)
                expected_context = {'skills/context-stack/' + name for name in builder.CONTEXT_STACK_FILES}
                self.assertEqual({name for name in plugin.namelist() if name.startswith('skills/context-stack/')},
                                 expected_context)
                expected_impact = {'skills/impact-brief/' + name for name in builder.IMPACT_BRIEF_FILES}
                self.assertEqual({name for name in plugin.namelist() if name.startswith('skills/impact-brief/')},
                                 expected_impact)
                expected_plugin = {'LICENSE', *builder.MANIFESTS, *builder.ROOT_FILES, *builder.AGENT_FILES,
                                   *('skills/optimax/' + name for name in builder.FILES), *expected_review,
                                   *expected_context, *expected_impact}
                self.assertEqual(set(plugin.namelist()), expected_plugin)
                for relative in (*expected_review, *expected_context, *expected_impact):
                    self.assertEqual(plugin.read(relative), (root / relative).read_bytes())
                self.assertEqual(json.loads(plugin.read('.codex-plugin/plugin.json'))['skills'], './skills/')
                self.assertIn(b'name: review-ladder', plugin.read('skills/review-ladder/SKILL.md'))
                self.assertFalse(any(b'DISPOSABLE PRIVATE SENTINEL' in plugin.read(name) for name in plugin.namelist()))

    def test_plugin_ships_the_role_agents_at_the_plugin_root(self):
        names = ('optimax-executor', 'optimax-executor-haiku', 'optimax-reviewer', 'optimax-reviewer-haiku',
                 'optimax-advisor')
        expected = tuple('agents/%s.md' % name for name in names)
        builder = ReleaseDocAndListTests.load_builder(self)
        self.assertEqual(tuple(builder.AGENT_FILES), expected)
        with tempfile.TemporaryDirectory() as tmp:
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', tmp],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(Path(tmp) / 'optimax-plugin.zip') as plugin:
                members = set(plugin.namelist())
                self.assertIn('.claude-plugin/plugin.json', members)  # the agents sit beside the manifest's folder
                self.assertEqual({name for name in members if name.startswith('agents/')}, set(expected))
                for relative in expected:
                    self.assertEqual(plugin.read(relative), (ROOT / relative).read_bytes())

    def test_a_missing_role_agent_fails_before_publication(self):
        names = ('optimax-executor', 'optimax-executor-haiku', 'optimax-reviewer', 'optimax-reviewer-haiku',
                 'optimax-advisor')
        for name in names:
            with self.subTest(agent=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                (root / ('agents/%s.md' % name)).unlink()
                output = Path(tmp) / 'output'
                output.mkdir()  # the output exists, so only the missing agent can keep the archive away
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    with self.assertRaisesRegex(ValueError, name):
                        builder.build(output)
                self.assertFalse((output / 'optimax-plugin.zip').exists())

    def test_review_ladder_unsafe_or_missing_sources_fail_before_publication(self):
        for relative in ('skills/review-ladder/SKILL.md', 'skills/review-ladder/agents/openai.yaml',
                         'skills/review-ladder/references/report-template.md', 'skills/review-ladder',
                         'skills/review-ladder/agents', 'skills'):
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                path = root / relative
                target = Path(tmp) / 'foreign'
                path.rename(target)
                path.symlink_to(target, target_is_directory=target.is_dir())
                output = Path(tmp) / 'output'
                output.mkdir()
                for name in ('optimax-plugin.zip',):
                    (output / name).write_bytes(b'previous')
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    with self.assertRaisesRegex(ValueError, 'symlink'):
                        builder.build(output)
                self.assertEqual([(output / name).read_bytes() for name in ('optimax-plugin.zip',)], [b'previous'])
        for kind in ('missing', 'directory'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                path = root / 'skills/review-ladder/agents/openai.yaml'
                path.unlink()
                if kind == 'directory':
                    path.mkdir()
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    with self.assertRaisesRegex(ValueError, 'missing release file'):
                        builder.build(Path(tmp) / 'output')

    def test_invalid_context_stack_frontmatter_preserves_published_archives(self):
        headers = (
            'broken frontmatter\n',
            '---\nname: optimax\ndescription: valid\n---\n',
            '---\nname: context-stack\n---\n',
            '---\nname: context-stack\ndescription: [invalid]\n---\n',
            '---\nname: context-stack\ndescription: valid\n',
        )
        for header in headers:
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                output = Path(tmp) / 'output'
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    builder.build(output)
                    previous = (output / 'optimax-plugin.zip').read_bytes()
                    (root / 'skills/context-stack/SKILL.md').write_text(header)
                    with self.assertRaises(ValueError):
                        builder.build(output)
                self.assertEqual((output / 'optimax-plugin.zip').read_bytes(), previous)

    def test_context_stack_unsafe_or_missing_sources_fail_before_publication(self):
        for relative in ('skills/context-stack/SKILL.md', 'skills/context-stack/scripts/stack.py',
                         'skills/context-stack/scripts', 'skills/context-stack'):
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                path = root / relative
                target = Path(tmp) / 'foreign'
                path.rename(target)
                path.symlink_to(target, target_is_directory=target.is_dir())
                output = Path(tmp) / 'output'
                output.mkdir()
                (output / 'optimax-plugin.zip').write_bytes(b'previous')
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    with self.assertRaisesRegex(ValueError, 'symlink'):
                        builder.build(output)
                self.assertEqual((output / 'optimax-plugin.zip').read_bytes(), b'previous')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'source'
            builder, _ = self.release_fixture(root)
            (root / 'skills/context-stack/references/routing.md').unlink()
            with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                with self.assertRaisesRegex(ValueError, 'missing release file'):
                    builder.build(Path(tmp) / 'output')

    def test_context_stack_file_list_is_exact_and_covers_every_module(self):
        spec = importlib.util.spec_from_file_location('packaging_builder_cs', ROOT / 'build_release.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        self.assertEqual(set(builder.CONTEXT_STACK_FILES), {
            'SKILL.md', 'agents/openai.yaml', 'references/routing.md', 'scripts/__init__.py', 'scripts/stack.py',
            'scripts/stack_runtime.py', 'scripts/stack_toml.py', 'scripts/stack_hosts.py', 'scripts/stack_probe.py',
            'scripts/stack_install.py', 'scripts/stack_redact.py', 'scripts/stack_pins.py',
            'scripts/stack_cli_surface.py', 'scripts/stack_ensure.py', 'scripts/stack_knowledge.py',
            # The topic files the SKILL.md core and the routing index point at, read on demand.
            'references/stack/cli-surface.md', 'references/stack/commands.md', 'references/stack/consent.md',
            'references/stack/ensure.md', 'references/stack/first-run.md', 'references/stack/host-facts.md',
            'references/stack/manifest.md', 'references/routing/rules.md', 'references/routing/table.md'})
        on_disk = {p.relative_to(ROOT / 'skills/context-stack').as_posix()
                   for p in (ROOT / 'skills/context-stack').rglob('*') if p.is_file() and '__pycache__' not in p.parts}
        self.assertEqual(on_disk, set(builder.CONTEXT_STACK_FILES))

    def test_packaged_stack_cli_runs_from_the_extracted_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', tmp], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            extracted = Path(tmp) / 'extracted'
            with zipfile.ZipFile(Path(tmp) / 'optimax-plugin.zip') as plugin:
                plugin.extractall(extracted)
            home = Path(tmp) / 'home'
            home.mkdir()
            result = subprocess.run([sys.executable, '-I', '-B', str(extracted / 'skills/context-stack/scripts/stack.py'),
                                     '--home', str(home), 'status', '--json'], capture_output=True, text=True,
                                    env={'PATH': os.environ.get('PATH', ''), 'HOME': str(home)})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['command'], 'status')

    def test_impact_brief_file_list_is_exact_and_the_packaged_script_runs(self):
        builder = ReleaseDocAndListTests.load_builder(self)
        self.assertEqual(set(builder.IMPACT_BRIEF_FILES),
                         {'SKILL.md', 'agents/openai.yaml', 'scripts/impact_brief.py'})
        on_disk = {p.relative_to(ROOT / 'skills/impact-brief').as_posix()
                   for p in (ROOT / 'skills/impact-brief').rglob('*') if p.is_file() and '__pycache__' not in p.parts}
        self.assertEqual(on_disk, set(builder.IMPACT_BRIEF_FILES))
        with tempfile.TemporaryDirectory() as tmp:
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', tmp],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            extracted = Path(tmp) / 'extracted'
            with zipfile.ZipFile(Path(tmp) / 'optimax-plugin.zip') as plugin:
                plugin.extractall(extracted)
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': tmp, 'GIT_CONFIG_GLOBAL': os.devnull}
            subprocess.run(['git', 'init', '-q', str(repo)], env=env, check=True)
            (repo / 'a.py').write_text('def packaged_function():\n    return 1\n', encoding='utf-8')
            done = subprocess.run([sys.executable, '-I', '-B', str(extracted / 'skills/impact-brief/scripts/impact_brief.py'),
                                   '--mode', 'grep'], cwd=repo, capture_output=True, text=True, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn('a.py:1 packaged_function', done.stdout)

    def test_invalid_impact_brief_frontmatter_preserves_published_archives(self):
        headers = (
            'broken frontmatter\n',
            '---\nname: optimax\ndescription: valid\ndisable-model-invocation: true\n---\n',
            '---\nname: impact-brief\ndescription: valid\n---\n',  # an explicit-only skill must say so
            '---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: false\n---\n',
            '---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: True\n---\n',
            '---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: true\n'
            'disable-model-invocation: true\n---\n',
            '---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: true\nallowed-tools: Bash\n---\n',
            '---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: true \n---\n',
            '---\nname: impact-brief\ndisable-model-invocation: true\n---\n',
        )
        for header in headers:
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                output = Path(tmp) / 'output'
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    builder.build(output)
                    previous = (output / 'optimax-plugin.zip').read_bytes()
                    (root / 'skills/impact-brief/SKILL.md').write_text(header)
                    with self.assertRaises(ValueError):
                        builder.build(output)
                self.assertEqual((output / 'optimax-plugin.zip').read_bytes(), previous)

    def test_frontmatter_allows_only_the_literal_disable_model_invocation_line(self):
        validation = ReleaseDocAndListTests.load_release_validation(self)
        check = validation._validate_skill_frontmatter
        check('---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: true\n---\n', 'impact-brief')
        check('---\nname: impact-brief\ndisable-model-invocation: true\ndescription: valid\n---\n', 'impact-brief')
        check('---\nname: review-ladder\ndescription: valid\n---\n', 'review-ladder')  # the line stays optional
        for extra in ('disable-model-invocation: false', 'disable-model-invocation: yes', 'disable-model-invocation:true',
                      'disable-model-invocation: "true"', 'disable-model-invocation: true # note',
                      'user-invocable: false', 'Disable-Model-Invocation: true'):
            with self.subTest(extra=extra):
                with self.assertRaises(ValueError):
                    check('---\nname: impact-brief\ndescription: valid\n%s\n---\n' % extra, 'impact-brief')
        with self.assertRaises(ValueError):  # at most once
            check('---\nname: impact-brief\ndescription: valid\ndisable-model-invocation: true\n'
                  'disable-model-invocation: true\n---\n', 'impact-brief')
        with self.assertRaises(ValueError):  # a missing required field still fails
            check('---\nname: impact-brief\ndisable-model-invocation: true\n---\n', 'impact-brief')

    def test_impact_brief_unsafe_or_missing_sources_fail_before_publication(self):
        for relative in ('skills/impact-brief/SKILL.md', 'skills/impact-brief/scripts/impact_brief.py',
                         'skills/impact-brief/scripts', 'skills/impact-brief'):
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / 'source'
                builder, _ = self.release_fixture(root)
                path = root / relative
                target = Path(tmp) / 'foreign'
                path.rename(target)
                path.symlink_to(target, target_is_directory=target.is_dir())
                output = Path(tmp) / 'output'
                output.mkdir()
                (output / 'optimax-plugin.zip').write_bytes(b'previous')
                with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                    with self.assertRaisesRegex(ValueError, 'symlink'):
                        builder.build(output)
                self.assertEqual((output / 'optimax-plugin.zip').read_bytes(), b'previous')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'source'
            builder, _ = self.release_fixture(root)
            (root / 'skills/impact-brief/agents/openai.yaml').unlink()
            with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                with self.assertRaisesRegex(ValueError, 'missing release file'):
                    builder.build(Path(tmp) / 'output')

    def test_manifests_credit_alo_labs(self):
        for name in ('.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
            with self.subTest(manifest=name):
                manifest = json.loads((ROOT / name).read_text(encoding='utf-8'))
                self.assertEqual(manifest['author']['name'], 'Ālo Labs')
                self.assertIn('Ālo Labs', manifest['description'])

    def test_readme_and_manifests_do_not_name_a_person(self):
        for name in ('README.md', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
            with self.subTest(file=name):
                self.assertNotIn('shafqat', (ROOT / name).read_text(encoding='utf-8').lower())

    def test_packaged_plugin_homepages_point_to_live_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as plugin:
                for name in ('.claude-plugin/plugin.json',):
                    with self.subTest(manifest=name):
                        self.assertEqual(json.loads(plugin.read(name))['homepage'], 'https://alo-exp.github.io/optimax/')

    def test_candidate_release_archive_identifies_0_7_7(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as plugin:
                for name in ('.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
                    with self.subTest(manifest=name):
                        self.assertEqual(json.loads(plugin.read(name))['version'], '0.7.7')
            self.assertRegex((ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'), r'\A# Changelog\n\n## 0\.7\.7')

    def test_release_archive_ships_read_only_session_start_hook_and_dispatch_guard(self):
        # -B keeps the hooks from writing __pycache__ into the installed plugin cache.
        expected_command = 'python3 -I -B "${CLAUDE_PLUGIN_ROOT}/skills/optimax/scripts/activation.py" hook'
        guard_command = 'python3 -I -B "${CLAUDE_PLUGIN_ROOT}/skills/optimax/scripts/dispatch_guard.py"'
        subagent_command = 'python3 -I -B "${CLAUDE_PLUGIN_ROOT}/skills/optimax/scripts/activation.py" subagent-hook'
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as plugin:
                names = set(plugin.namelist())
                self.assertIn('hooks/hooks.json', names)
                self.assertIn('skills/optimax/scripts/activation.py', names)
                self.assertEqual(plugin.read('skills/optimax/scripts/dispatch_guard.py'),
                                 (RUNTIME / 'scripts/dispatch_guard.py').read_bytes())
                config = json.loads(plugin.read('hooks/hooks.json'))
                self.assertEqual(set(config), {'description', 'hooks'})
                self.assertIn('dispatch guard', config['description'])
                self.assertEqual(set(config['hooks']), {'SessionStart', 'SubagentStart', 'PreToolUse', 'PostToolUse',
                                                        'UserPromptSubmit', 'Stop'})
                # 0.7.7: the review-run tool captures a Claude Code reviewer's <review-result> after the spawn returns.
                captures = config['hooks']['PostToolUse']
                self.assertEqual(len(captures), 1)
                self.assertEqual(captures[0]['matcher'], '^(Agent|Task)$')
                self.assertEqual(captures[0]['hooks'], [{
                    'type': 'command', 'timeout': 10, 'statusMessage': 'Optimax: capturing review result',
                    'command': 'python3 -I -B "${CLAUDE_PLUGIN_ROOT}/skills/review-ladder/scripts/review_run.py" hook'}])
                self.assertIn('skills/review-ladder/scripts/review_run.py', names)
                # A helper gets the context stack line from activation.py's read-only subagent-hook mode (Claude Code).
                helpers = config['hooks']['SubagentStart']
                self.assertEqual(len(helpers), 1)
                self.assertNotIn('matcher', helpers[0])
                self.assertEqual(helpers[0]['hooks'], [{'type': 'command', 'command': subagent_command, 'timeout': 5,
                                                        'statusMessage': 'Optimax: loading helper context'}])
                groups = config['hooks']['SessionStart']
                self.assertEqual(len(groups), 1)
                self.assertEqual(groups[0]['matcher'], 'startup|resume|clear|compact')
                self.assertEqual(len(groups[0]['hooks']), 1)
                hook = groups[0]['hooks'][0]
                self.assertEqual(hook, {'type': 'command', 'command': expected_command, 'timeout': 10,
                                        'statusMessage': 'Optimax: loading activation context'})
                guards = config['hooks']['PreToolUse']
                self.assertEqual(len(guards), 1)
                self.assertEqual(guards[0]['matcher'], '^(Agent|Task|SendMessage)$|spawn_agent$|followup_task$|send_message$|^mcp__.*(agentmemory|lean[-_]?ctx)|^Bash$')
                self.assertEqual(guards[0]['hooks'], [{'type': 'command', 'command': guard_command, 'timeout': 5,
                                                       'statusMessage': 'Optimax: checking helper dispatch'}])
                prompts = config['hooks']['UserPromptSubmit']
                self.assertEqual(len(prompts), 1)
                self.assertNotIn('matcher', prompts[0])  # a prompt has no tool to match
                self.assertEqual(prompts[0]['hooks'], [{'type': 'command', 'command': guard_command, 'timeout': 5,
                                                        'statusMessage': 'Optimax: checking review prompt'}])
                # The same script, dispatched on hook_event_name, blocks a Stop once while runs are unassessed.
                stops = config['hooks']['Stop']
                self.assertEqual(len(stops), 1)
                self.assertNotIn('matcher', stops[0])  # Stop has no matcher
                self.assertEqual(stops[0]['hooks'], [{'type': 'command', 'command': guard_command, 'timeout': 5,
                                                      'statusMessage': 'Optimax: checking pending helper runs'}])
                # Each command's script path must resolve to an archived member.
                for command in (hook['command'], guards[0]['hooks'][0]['command'], stops[0]['hooks'][0]['command'],
                                helpers[0]['hooks'][0]['command']):
                    match = re.search(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^"]+)"', command)
                    self.assertIsNotNone(match)
                    self.assertIn(match.group(1), names)
                for manifest in ('.claude-plugin/plugin.json',):
                    # Claude auto-discovers hooks; a manifest hooks field could double-register them.
                    self.assertNotIn('hooks', json.loads(plugin.read(manifest)))
                self.assertEqual(json.loads(plugin.read('.codex-plugin/plugin.json'))['hooks'], './hooks/hooks.json')

    def test_dispatch_guard_matcher_matches_host_tool_names(self):
        matcher = re.compile(json.loads((ROOT / 'hooks/hooks.json').read_text(encoding='utf-8'))['hooks']['PreToolUse'][0]['matcher'])
        for name in ('Agent', 'Task', 'SendMessage', 'spawn_agent', 'collaborationspawn_agent', 'mcp__codex__spawn_agent',
                     'followup_task', 'collaborationfollowup_task', 'send_message', 'collaborationsend_message', 'Bash', 'mcp__agentmemory__memory_save',
                     'mcp__plugin_lean-ctx_lean-ctx__ctx_read'):
            with self.subTest(name=name):
                self.assertIsNotNone(matcher.search(name))
        for name in ('TaskCreate', 'TaskUpdate', 'AgentTool', 'BashOutput', 'KillBash', 'wait_agent', 'SendMessageTool', 'send_input',
                     'collaborationwait_agent', 'collaborationinterrupt_agent', 'collaborationlist_agents'):
            with self.subTest(name=name):
                self.assertIsNone(matcher.search(name))

    def test_no_root_plugin_json_and_codex_hooks_pointer(self):
        # Codex prefers a root plugin.json and then ignores hooks entirely (live-confirmed, 0.172.0).
        self.assertFalse((ROOT / 'plugin.json').exists())
        codex = json.loads((ROOT / '.codex-plugin/plugin.json').read_text(encoding='utf-8'))
        self.assertEqual(codex['hooks'], './hooks/hooks.json')
        self.assertTrue((ROOT / codex['hooks']).is_file())
        with tempfile.TemporaryDirectory() as tmp:
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', tmp], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(Path(tmp) / 'optimax-plugin.zip') as plugin:
                self.assertNotIn('plugin.json', plugin.namelist())
                self.assertEqual(json.loads(plugin.read('.codex-plugin/plugin.json'))['hooks'], './hooks/hooks.json')
                self.assertIn('hooks/hooks.json', plugin.namelist())

    def test_build_refuses_root_plugin_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'source'
            builder, _ = self.release_fixture(root)
            (root / 'plugin.json').write_text('{"name": "optimax"}', encoding='utf-8')
            with patch.object(builder, 'ROOT', root), patch.object(builder, 'RUNTIME', root / 'skills/optimax'):
                with self.assertRaisesRegex(ValueError, 'root plugin.json'):
                    builder.build(Path(tmp) / 'output')

    def test_release_archives_include_instruction_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            for archive, member in (('optimax-plugin.zip', 'skills/optimax/scripts/instruction_audit.py'),):
                with self.subTest(archive=archive), zipfile.ZipFile(output / archive) as z:
                    self.assertEqual(z.read(member), (RUNTIME / 'scripts/instruction_audit.py').read_bytes())

    def test_release_archives_include_the_identity_detector_and_the_shipped_hook_resolves_an_id_with_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'out'
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as z:
                self.assertEqual(z.read('skills/optimax/scripts/identity.py'), (RUNTIME / 'scripts/identity.py').read_bytes())
                extracted = Path(tmp) / 'plugin'
                z.extractall(extracted)
            project, home, gh = Path(tmp) / 'project', Path(tmp) / 'home', Path(tmp) / 'gh'
            for directory in (project, home, gh):
                directory.mkdir()
            (gh / 'hosts.yml').write_text('github.com:\n    user: Packaged\n', encoding='utf-8')
            payload = json.dumps({'hook_event_name': 'SessionStart', 'source': 'startup', 'session_id': 's1', 'cwd': str(project)})
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'GH_CONFIG_DIR': str(gh), 'OPTIMAX_DEFAULT': 'on',
                   'CLAUDE_PROJECT_DIR': str(project), 'GIT_CONFIG_GLOBAL': os.devnull}
            done = subprocess.run([sys.executable, '-I', '-B', str(extracted / 'skills/optimax/scripts/activation.py'), 'hook'],
                                  input=payload, capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn('Optimax user id: packaged (from the GitHub CLI login)', done.stdout)
            self.assertEqual(done.stderr, '')

    def test_release_archives_include_the_settings_check_and_the_shipped_hook_prints_its_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'out'
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as z:
                self.assertEqual(z.read('skills/optimax/scripts/settings_check.py'), (RUNTIME / 'scripts/settings_check.py').read_bytes())
                extracted = Path(tmp) / 'plugin'
                z.extractall(extracted)
            project, home = Path(tmp) / 'project', Path(tmp) / 'home'
            for directory in (project, home):
                directory.mkdir()
            # The settings line is the Claude host's only (F3-3): Claude always sends a transcript path.
            payload = json.dumps({'hook_event_name': 'SessionStart', 'source': 'startup', 'session_id': 's1', 'cwd': str(project),
                                  'transcript_path': str(home / '.claude' / 'projects' / 'p' / 's1.jsonl')})
            env = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'OPTIMAX_DEFAULT': 'on', 'OPTIMAX_USER': 'alice',
                   'CLAUDE_PROJECT_DIR': str(project), 'GIT_CONFIG_GLOBAL': os.devnull}
            done = subprocess.run([sys.executable, '-I', '-B', str(extracted / 'skills/optimax/scripts/activation.py'), 'hook'],
                                  input=payload, capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual((done.returncode, done.stderr), (0, ''))
            context = json.loads(done.stdout)['hookSpecificOutput']['additionalContext']
            self.assertRegex(context, r'Optimax settings check: \d+ cost settings differ from recommended')
            script = (extracted / 'skills/optimax/scripts/settings_check.py').resolve()
            self.assertIn('%s --root %s`' % (shlex.quote(str(script)), shlex.quote(str(project.resolve()))), context)
            self.assertFalse(list(extracted.rglob('__pycache__')))

    def test_release_archives_include_receipt_finder(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(output / 'optimax-plugin.zip') as z:
                self.assertEqual(z.read('skills/optimax/scripts/receipt.py'), (RUNTIME / 'scripts/receipt.py').read_bytes())

    def test_release_archives_match_current_changelog_and_runtime_sources(self):
        release = re.search(r'^## (\d+\.\d+\.\d+)(?:\s|$)', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'), re.MULTILINE)
        self.assertIsNotNone(release, 'changelog must identify the current release')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(out)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(out / 'optimax-plugin.zip') as plugin:
                for name in ('.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
                    with self.subTest(manifest=name):
                        archived = plugin.read(name)
                        self.assertEqual(archived, (ROOT / name).read_bytes())
                        self.assertEqual(json.loads(archived)['version'], release.group(1))
                for name in plugin.namelist():
                    with self.subTest(source=name):
                        self.assertEqual(plugin.read(name), (ROOT / name).read_bytes())
            status = subprocess.run([sys.executable, '-I', '-B', str(RUNTIME / 'scripts/performance.py'), '--root', str(out), '--user', 'release-test', '--session', 'release-test', 'status'], capture_output=True, text=True)
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertIs(json.loads(status.stdout)['enabled'], False)

    def test_builder_is_deterministic_and_excludes_private_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            cmd = [sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', str(out)]
            first = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            plugin = out / 'optimax-plugin.zip'
            original = plugin.read_bytes()
            second = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(original, plugin.read_bytes())
            with zipfile.ZipFile(plugin) as z:
                names = set(z.namelist())
                self.assertIn('LICENSE', names)
                self.assertNotIn('plugin.json', names)
                self.assertIn('.claude-plugin/plugin.json', names)
                self.assertIn('skills/optimax/SKILL.md', names)
                self.assertIn('skills/review-ladder/SKILL.md', names)
                self.assertIn('skills/context-stack/SKILL.md', names)
                self.assertFalse(any('model-perf' in n or '__pycache__' in n for n in names))


class ReleaseDocAndListTests(unittest.TestCase):
    def load_builder(self):
        spec = importlib.util.spec_from_file_location('packaging_builder_lists', ROOT / 'build_release.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        return builder

    def load_release_validation(self):
        spec = importlib.util.spec_from_file_location('packaging_release_validation', ROOT / 'release_validation.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_releasing_page_states_the_archive_member_count_the_builder_writes(self):
        page = (ROOT / 'site/content/docs/releasing.md').read_text(encoding='utf-8')
        stated = re.search(r'It holds (\d+) files', page)
        self.assertIsNotNone(stated, 'releasing.md must state how many files the archive holds')
        with tempfile.TemporaryDirectory() as tmp:
            build = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'build_release.py'), '--output', tmp],
                                   capture_output=True, text=True, timeout=300)
            self.assertEqual(build.returncode, 0, build.stderr)
            with zipfile.ZipFile(Path(tmp) / 'optimax-plugin.zip') as plugin:
                members = len(plugin.namelist())
        self.assertEqual(int(stated.group(1)), members, 'releasing.md must count the built archive members')

    def test_the_releasing_page_names_the_role_agent_files(self):
        page = (ROOT / 'site/content/docs/releasing.md').read_text(encoding='utf-8')
        for relative in self.load_builder().AGENT_FILES:
            self.assertIn('`%s`' % relative.split('/')[-1], page, relative)

    def test_the_releasing_and_architecture_pages_name_the_stack_redact_module(self):
        releasing = (ROOT / 'site/content/docs/releasing.md').read_text(encoding='utf-8')
        architecture = (ROOT / 'site/content/docs/architecture.md').read_text(encoding='utf-8')
        self.assertIn('`stack_redact.py`', releasing, 'releasing.md must list stack_redact.py in the context-stack scripts')
        self.assertIn('`stack_redact.py`', architecture, 'architecture.md must name the stack_redact.py module')

    def test_the_releasing_page_has_no_stale_install_guide_sentence(self):
        page = (ROOT / 'site/content/docs/releasing.md').read_text(encoding='utf-8')
        self.assertNotIn('v0.2.0', page)

    def test_the_version_constants_equal_the_manifest_version_and_the_changelog_heading(self):
        # P5-C3R1-01: three hand-kept version strings in the code must follow the manifests and the newest CHANGELOG heading.
        manifests = {json.loads((ROOT / name).read_text(encoding='utf-8'))['version']
                     for name in ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json')}
        self.assertEqual(len(manifests), 1, 'both manifests must carry one version')
        version = manifests.pop()
        heading = re.search(r'^## (\d+\.\d+\.\d+)(?:\s|$)', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'), re.MULTILINE)
        self.assertIsNotNone(heading, 'CHANGELOG.md must start its sections with a ## x.y.z heading')
        self.assertEqual(heading.group(1), version, 'the newest CHANGELOG heading must be the manifest version')
        constants = {
            'skills/optimax/scripts/dispatch_guard.py _VERSION': module_constant('skills/optimax/scripts/dispatch_guard.py', '_VERSION'),
            'skills/context-stack/scripts/stack.py VERSION': module_constant('skills/context-stack/scripts/stack.py', 'VERSION'),
            'skills/context-stack/scripts/stack_probe.py CLIENT_INFO version':
                module_constant('skills/context-stack/scripts/stack_probe.py', 'CLIENT_INFO')['version'],
        }
        self.assertEqual({name: value for name, value in constants.items() if value != version}, {},
                         f'version constants that differ from the manifest version {version}')

    def test_the_release_steps_bump_every_version_constant(self):
        # P5-C3R1-01: the release procedure must name each hand-kept version string, or a release ships a stale one.
        page = (ROOT / 'site/content/docs/releasing.md').read_text(encoding='utf-8')
        steps = page.split('## A release, step by step', 1)[1].split('\n## ', 1)[0]
        step_two = re.search(r'^2\. (.*)$', steps, re.MULTILINE)
        self.assertIsNotNone(step_two, 'releasing.md must number the release steps, step 2 included')
        for path in ('skills/optimax/scripts/dispatch_guard.py', 'skills/context-stack/scripts/stack.py',
                     'skills/context-stack/scripts/stack_probe.py'):
            self.assertIn(f'`{path}`', step_two.group(1), f'release step 2 must bump the version in {path}')
        for constant in ('`_VERSION`', '`VERSION`', '`CLIENT_INFO`'):
            self.assertIn(constant, step_two.group(1), f'release step 2 must name the {constant} constant')

    def test_runtime_and_review_ladder_file_lists_match_the_disk_exactly(self):
        builder = self.load_builder()
        runtime_on_disk = {path.relative_to(RUNTIME).as_posix() for path in RUNTIME.rglob('*')
                           if path.is_file() and '__pycache__' not in path.parts}
        self.assertEqual(runtime_on_disk, set(builder.FILES),
                         'every file under skills/optimax must be in FILES, and every FILES entry must exist')
        ladder = ROOT / 'skills/review-ladder'
        ladder_on_disk = {path.relative_to(ladder).as_posix() for path in ladder.rglob('*')
                          if path.is_file() and '__pycache__' not in path.parts}
        self.assertEqual(ladder_on_disk, set(builder.REVIEW_LADDER_FILES))


if __name__ == '__main__':
    unittest.main()
