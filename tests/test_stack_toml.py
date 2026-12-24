"""Qualification for the structural, text-preserving Codex config.toml editor."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from pathlib import Path
import sys
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_toml as st

try:
    import tomllib
except ImportError:  # Python < 3.11: the editor fails closed, so these tests cannot run
    tomllib = None

pytestless_skip = unittest.skipIf(tomllib is None, "tomllib requires Python 3.11+")

BASE = '''# Codex user config
model = "gpt-5"   # keep me
approval_policy = "on-request"

[features]
hooks = true

# my server
[mcp_servers.docs]
command = "docs-server"
args = ["--port", "9"]  # trailing comment

[mcp_servers.docs.env]
TOKEN = "abc"

[profiles.fast]
model = "mini"
'''

GRAPHIFY = {"command": "/usr/bin/graphify-mcp", "args": ["--transport", "stdio"]}
AGENT = {"command": "/usr/bin/agentmemory", "args": ["mcp"], "env": {"AGENTMEMORY_URL": "http://localhost:3111"}}


def data(text):
    return tomllib.loads(text)


@pytestless_skip
class ReadTests(unittest.TestCase):
    def test_get_and_list_servers(self):
        self.assertEqual(st.list_servers(BASE), ["docs"])
        self.assertEqual(st.get_server(BASE, "docs"),
                         {"command": "docs-server", "args": ["--port", "9"], "env": {"TOKEN": "abc"}})
        self.assertIsNone(st.get_server(BASE, "nope"))
        self.assertEqual(st.list_servers(""), [])

    def test_check_reports_the_exact_parse_problem(self):
        self.assertIsNone(st.check(BASE))
        problem = st.check('a = 1\na = 2\n')
        self.assertIn("line 2", problem)
        self.assertIsNotNone(st.check('a = 1\n[x]\nb = \n'))


@pytestless_skip
class SetServerTests(unittest.TestCase):
    def test_appends_new_table_into_empty_text(self):
        out = st.set_server("", "agentmemory", AGENT)
        self.assertEqual(out, '[mcp_servers.agentmemory]\ncommand = "/usr/bin/agentmemory"\nargs = ["mcp"]\n\n'
                              '[mcp_servers.agentmemory.env]\nAGENTMEMORY_URL = "http://localhost:3111"\n')

    def test_append_preserves_every_existing_byte(self):
        out = st.set_server(BASE, "graphify", GRAPHIFY)
        self.assertTrue(out.startswith(BASE))
        self.assertEqual(data(out)["mcp_servers"]["graphify"], GRAPHIFY)
        self.assertEqual(data(out)["mcp_servers"]["docs"], data(BASE)["mcp_servers"]["docs"])

    def test_text_without_trailing_newline(self):
        out = st.set_server('a = 1', "graphify", GRAPHIFY)
        self.assertTrue(out.startswith('a = 1\n'))
        self.assertEqual(data(out)["mcp_servers"]["graphify"], GRAPHIFY)

    def test_update_in_place_keeps_comments_and_neighbours(self):
        out = st.set_server(BASE, "docs", {"command": "/new/docs"})
        self.assertEqual(out, BASE.replace('command = "docs-server"', 'command = "/new/docs"'))

    def test_update_keeps_trailing_comment_on_replaced_value(self):
        out = st.set_server(BASE, "docs", {"args": ["x"]})
        self.assertIn('args = ["x"]  # trailing comment\n', out)

    def test_noop_when_values_already_equal_even_if_formatted_differently(self):
        text = "[mcp_servers.a]\ncommand = 'x'\n"
        self.assertEqual(st.set_server(text, "a", {"command": "x"}), text)
        self.assertEqual(st.set_server(BASE, "docs", {"command": "docs-server", "env": {"TOKEN": "abc"}}), BASE)

    def test_missing_key_is_inserted_after_last_key_and_extras_survive(self):
        out = st.set_server(BASE, "docs", {"startup_timeout_sec": 30})
        self.assertIn('args = ["--port", "9"]  # trailing comment\nstartup_timeout_sec = 30\n\n', out)
        self.assertEqual(data(out)["mcp_servers"]["docs"]["command"], "docs-server")

    def test_env_subtable_added_when_absent_and_updated_when_present(self):
        text = '[mcp_servers.a]\ncommand = "x"\n\n[other]\nk = 1\n'
        out = st.set_server(text, "a", {"env": {"K": "v"}})
        self.assertEqual(out, '[mcp_servers.a]\ncommand = "x"\n\n[mcp_servers.a.env]\nK = "v"\n\n[other]\nk = 1\n')
        again = st.set_server(out, "a", {"env": {"K": "v2", "J": "1"}})
        self.assertEqual(data(again)["mcp_servers"]["a"]["env"], {"K": "v2", "J": "1"})
        self.assertIn('[other]\nk = 1\n', again)

    def test_existing_env_values_not_listed_are_kept(self):
        out = st.set_server(BASE, "docs", {"env": {"NEW": "1"}})
        self.assertEqual(data(out)["mcp_servers"]["docs"]["env"], {"TOKEN": "abc", "NEW": "1"})

    def test_remove_keys_and_remove_env_keys(self):
        out = st.set_server(BASE, "docs", {}, remove_keys=["args"], remove_env_keys=["TOKEN"])
        self.assertNotIn("args", data(out)["mcp_servers"]["docs"])
        self.assertEqual(data(out)["mcp_servers"]["docs"]["env"], {})
        self.assertEqual(data(out)["profiles"], data(BASE)["profiles"])

    def test_quoted_table_name_is_matched(self):
        text = '[mcp_servers."context-mode"]\ncommand = "old"\n'
        out = st.set_server(text, "context-mode", {"command": "new"})
        self.assertEqual(out, '[mcp_servers."context-mode"]\ncommand = "new"\n')

    def test_special_characters_round_trip(self):
        value = 'C:\\Program Files\\x "q" \u00e9 \t tab'
        out = st.set_server("", "w", {"command": value, "args": [value, "b"]})
        self.assertEqual(data(out)["mcp_servers"]["w"], {"command": value, "args": [value, "b"]})

    def test_scalar_types(self):
        out = st.set_server("", "t", {"enabled": True, "n": 3, "ratio": 1.5, "name": "x"})
        self.assertEqual(data(out)["mcp_servers"]["t"], {"enabled": True, "n": 3, "ratio": 1.5, "name": "x"})


@pytestless_skip
class ScannerRobustnessTests(unittest.TestCase):
    def test_multiline_array_value_is_replaced_whole(self):
        text = '[mcp_servers.a]\ncommand = "x"\nargs = [\n  "a",  # why\n  "b",\n]\nafter = 1\n'
        out = st.set_server(text, "a", {"args": ["z"]})
        self.assertEqual(out, '[mcp_servers.a]\ncommand = "x"\nargs = ["z"]\nafter = 1\n')

    def test_header_lookalikes_inside_strings_and_comments_are_ignored(self):
        text = ('note = """\n[mcp_servers.a]\ncommand = "evil"\n"""\n# [mcp_servers.a]\n'
                '[mcp_servers.a]\ncommand = "x"\nlist = ["[mcp_servers.a]", \'#\']\n')
        out = st.set_server(text, "a", {"command": "y"})
        self.assertEqual(out, text.replace('command = "x"', 'command = "y"'))
        self.assertEqual(data(out)["note"], '[mcp_servers.a]\ncommand = "evil"\n')

    def test_multiline_literal_string_and_hash_in_values(self):
        text = "[mcp_servers.a]\ncmd = '''\n[x]\n'''\nurl = \"http://h/#frag\" # real comment\n"
        out = st.set_server(text, "a", {"url": "http://h2/"})
        self.assertEqual(out, text.replace("http://h/#frag", "http://h2/"))

    def test_inline_arrays_of_inline_tables_elsewhere_are_untouched(self):
        text = 'x = [ {a = 1}, {b = [2, 3]} ]\n[mcp_servers.a]\ncommand = "x"\n'
        out = st.set_server(text, "a", {"command": "y"})
        self.assertEqual(out, text.replace('"x"', '"y"'))

    def test_unrelated_dotted_keys_and_bare_parent_header_are_fine(self):
        text = 'tui.theme = "dark"\nshell.env.A = "1"\n[mcp_servers]\n\n[ mcp_servers . a ]\ncommand = "x"\n'
        out = st.set_server(text, "a", {"command": "y"})
        self.assertEqual(out, text.replace('"x"', '"y"'))
        out = st.set_server(text, "b", GRAPHIFY)
        self.assertTrue(out.startswith(text))
        self.assertEqual(data(out)["tui"], {"theme": "dark"})

    def test_env_table_present_but_main_table_implicit(self):
        text = '[mcp_servers.a.env]\nK = "v"\n'
        out = st.set_server(text, "a", {"command": "x", "env": {"J": "1"}})
        self.assertEqual(data(out)["mcp_servers"]["a"], {"command": "x", "env": {"K": "v", "J": "1"}})
        self.assertTrue(out.startswith(text.replace('K = "v"\n', 'K = "v"\nJ = "1"\n')))

    def test_array_of_tables_elsewhere_is_fine(self):
        text = '[[plugins]]\nname = "a"\n[[plugins]]\nname = "b"\n'
        out = st.set_server(text, "a", GRAPHIFY)
        self.assertTrue(out.startswith(text))
        self.assertEqual(data(out)["plugins"], [{"name": "a"}, {"name": "b"}])

    def test_crlf_files_stay_crlf(self):
        text = BASE.replace("\n", "\r\n")
        out = st.set_server(text, "graphify", GRAPHIFY)
        self.assertNotIn("\n", out.replace("\r\n", ""))
        self.assertTrue(out.startswith(text))
        out2 = st.set_server(text, "docs", {"command": "n", "startup": 1, "env": {"A": "b"}})
        self.assertNotIn("\n", out2.replace("\r\n", ""))
        self.assertEqual(data(out2)["mcp_servers"]["docs"]["env"], {"TOKEN": "abc", "A": "b"})

    def test_crlf_replacement_of_multiline_value(self):
        text = '[mcp_servers.a]\r\nargs = [\r\n "a",\r\n]\r\nz = 1\r\n'
        out = st.set_server(text, "a", {"args": ["q"]})
        self.assertEqual(out, '[mcp_servers.a]\r\nargs = ["q"]\r\nz = 1\r\n')

    def test_unrelated_content_is_unchanged_across_every_edit(self):
        for name, cfg in (("docs", {"command": "n"}), ("new", GRAPHIFY), ("docs", {"env": {"Z": "1"}})):
            out = st.set_server(BASE, name, cfg)
            a, b = data(BASE), data(out)
            a["mcp_servers"].pop(name, None)
            b["mcp_servers"].pop(name, None)
            self.assertEqual(a, b)


@pytestless_skip
class RefusalTests(unittest.TestCase):
    def refuses(self, text, name="a", cfg=None):
        with self.assertRaises(st.TomlEditError):
            st.set_server(text, name, cfg or {"command": "x", "env": {"K": "v"}})

    def test_parse_failure(self):
        self.refuses("[mcp_servers.a\ncommand = 1\n")
        self.refuses("x = 1\nx = 2\n")

    def test_duplicate_tables(self):
        self.refuses('[mcp_servers.a]\ncommand = "1"\n[mcp_servers.a]\ncommand = "2"\n')

    def test_dotted_key_definitions_of_mcp_servers(self):
        self.refuses('mcp_servers.a.command = "x"\n')
        self.refuses('mcp_servers.b.command = "x"\n', name="a")
        self.refuses('[mcp_servers]\na.command = "x"\n')

    def test_inline_table_definitions_of_servers(self):
        self.refuses('mcp_servers = { a = { command = "x" } }\n')
        self.refuses('[mcp_servers]\na = { command = "x" }\n')

    def test_inline_or_dotted_env_inside_a_server_table_when_env_is_edited(self):
        self.refuses('[mcp_servers.a]\ncommand = "x"\nenv = { K = "old" }\n')
        self.refuses('[mcp_servers.a]\ncommand = "x"\nenv.K = "old"\n')
        text = '[mcp_servers.a]\ncommand = "x"\nenv = { K = "old" }\n'
        self.assertEqual(st.set_server(text, "a", {"command": "y"}),
                         text.replace('"x"', '"y"'))  # untouched env is fine

    def test_array_of_tables_for_mcp_servers(self):
        self.refuses('[[mcp_servers.a]]\ncommand = "x"\n')

    def test_dotted_key_for_an_edited_scalar(self):
        self.refuses('[mcp_servers.a]\ncommand.x = 1\n', cfg={"command": "x"})

    def test_failure_leaves_no_partial_result(self):
        text = 'mcp_servers.a.command = "x"\n'
        with self.assertRaises(st.TomlEditError):
            st.remove_server(text, "a")

    def test_unsupported_value_type(self):
        with self.assertRaises(st.TomlEditError):
            st.set_server("", "a", {"command": {"nested": 1}})

    def test_fails_closed_without_tomllib(self):
        with mock.patch.object(st, "tomllib", None):
            with self.assertRaises(st.TomlEditError) as ctx:
                st.set_server("", "a", GRAPHIFY)
        self.assertIn("3.11", str(ctx.exception))


@pytestless_skip
class RemoveServerTests(unittest.TestCase):
    def test_removes_table_and_env_subtable_only(self):
        out = st.remove_server(BASE, "docs")
        self.assertEqual(out, BASE.replace(
            '# my server\n[mcp_servers.docs]\ncommand = "docs-server"\nargs = ["--port", "9"]  # trailing comment\n\n'
            '[mcp_servers.docs.env]\nTOKEN = "abc"\n\n', '# my server\n'))
        self.assertNotIn("mcp_servers", data(out))

    def test_absent_server_is_a_noop(self):
        self.assertEqual(st.remove_server(BASE, "zzz"), BASE)

    def test_set_then_remove_round_trips(self):
        for original in ("", "a = 1\n", BASE, BASE.replace("\n", "\r\n")):
            out = st.set_server(original, "agentmemory", AGENT)
            self.assertEqual(st.remove_server(out, "agentmemory"), original)

    def test_keeps_neighbouring_servers(self):
        text = st.set_server(st.set_server(BASE, "graphify", GRAPHIFY), "agentmemory", AGENT)
        out = st.remove_server(text, "graphify")
        self.assertEqual(sorted(data(out)["mcp_servers"]), ["agentmemory", "docs"])
        self.assertEqual(out, st.set_server(BASE, "agentmemory", AGENT))

    def test_comments_directly_above_the_next_table_stay_with_it(self):
        text = ('[mcp_servers.a]\ncommand = "x"\n\n# the fast profile\n# (used by CI)\n[profiles.fast]\nmodel = "m"\n')
        self.assertEqual(st.remove_server(text, "a"), '# the fast profile\n# (used by CI)\n[profiles.fast]\nmodel = "m"\n')

    def test_a_comment_above_the_next_server_stays_when_an_env_subtable_is_removed_too(self):
        text = ('[mcp_servers.a]\ncommand = "x"\n\n[mcp_servers.a.env]\nK = "v"\n\n# b is mine\n[mcp_servers.b]\ncommand = "y"\n')
        out = st.remove_server(text, "a")
        self.assertEqual(out, '# b is mine\n[mcp_servers.b]\ncommand = "y"\n')

    def test_comments_inside_the_removed_table_go_with_it(self):
        text = '[mcp_servers.a]\n# about command\ncommand = "x"\n# trailing note\n\n[profiles.fast]\nmodel = "m"\n'
        self.assertEqual(st.remove_server(text, "a"), '[profiles.fast]\nmodel = "m"\n')

    def test_a_comment_above_the_next_table_survives_crlf_files(self):
        text = '[mcp_servers.a]\r\ncommand = "x"\r\n\r\n# keep\r\n[profiles.fast]\r\nmodel = "m"\r\n'
        self.assertEqual(st.remove_server(text, "a"), '# keep\r\n[profiles.fast]\r\nmodel = "m"\r\n')


@pytestless_skip
class RemoveServerCommentTests(unittest.TestCase):
    """P4b-R1-04: comments that are not part of the removed table survive its removal."""

    def test_a_comment_separated_by_a_blank_line_above_the_next_table_stays(self):
        text = '[mcp_servers.a]\ncommand = "x"\n\n# about the next table\n\n[profiles.fast]\nmodel = "m"\n'
        self.assertEqual(st.remove_server(text, "a"), '# about the next table\n\n[profiles.fast]\nmodel = "m"\n')

    def test_a_footer_comment_at_the_end_of_the_file_stays(self):
        text = '[features]\nhooks = true\n\n[mcp_servers.a]\ncommand = "x"\n\n# footer: keep me\n'
        self.assertEqual(st.remove_server(text, "a"), '[features]\nhooks = true\n\n# footer: keep me\n')

    def test_a_footer_comment_stays_with_an_env_subtable_removed_too(self):
        text = ('[mcp_servers.a]\ncommand = "x"\n\n[mcp_servers.a.env]\nK = "v"\n\n# footer\n# more footer\n')
        self.assertEqual(st.remove_server(text, "a"), '# footer\n# more footer\n')

    def test_crlf_footer_comment_stays(self):
        text = '[mcp_servers.a]\r\ncommand = "x"\r\n\r\n# footer\r\n'
        self.assertEqual(st.remove_server(text, "a"), '# footer\r\n')

    def test_a_footer_comment_without_a_final_newline_stays(self):
        text = '[mcp_servers.a]\ncommand = "x"\n\n# footer'
        self.assertEqual(st.remove_server(text, "a"), '# footer')


@pytestless_skip
class BatchThreeTomlTests(unittest.TestCase):
    def test_cl042_the_same_sub_table_under_different_array_elements_is_not_a_duplicate(self):
        text = '[[fruit]]\nname = "a"\n[fruit.physical]\ncolor = "red"\n[[fruit]]\nname = "b"\n[fruit.physical]\ncolor = "blue"\n'
        out = st.set_server(text, "agentmemory", AGENT)
        self.assertTrue(out.startswith(text))
        self.assertEqual(data(out)["fruit"][1]["physical"], {"color": "blue"})
        self.assertEqual(st.remove_server(out, "agentmemory"), text)

    def test_cl042_a_real_duplicate_table_is_still_refused(self):
        with self.assertRaises(st.TomlEditError):
            st.set_server('[a]\nx = 1\n[a]\ny = 2\n', "agentmemory", AGENT)

    def test_cl042_a_duplicate_inside_one_array_element_is_still_refused(self):
        text = '[[fruit]]\n[fruit.physical]\nc = 1\n[fruit.physical]\nd = 2\n'
        with self.assertRaises(st.TomlEditError):
            st.set_server(text, "agentmemory", AGENT)

    def test_cl043_a_quoted_key_with_a_u_escape_is_read_as_the_character(self):
        text = '[mcp_servers."caf\\U000000e9"]\ncommand = "x"\n'
        out = st.set_server(text, "caf\u00e9", {"command": "y"})
        self.assertEqual(data(out)["mcp_servers"]["caf\u00e9"]["command"], "y")
        self.assertEqual(out.count("[mcp_servers."), 1)

    def test_cl043_short_unicode_and_astral_escapes_in_keys(self):
        text = '[mcp_servers."a\\u00e9\\U0001F600"]\ncommand = "x"\n'
        name = "a\u00e9\U0001F600"
        self.assertEqual(st.get_server(text, name), {"command": "x"})
        out = st.remove_server(text, name)
        self.assertNotIn("mcp_servers", data(out))


@pytestless_skip
class DatetimeValuesTests(unittest.TestCase):
    TEXT = '[mcp_servers.a]\ncommand = "x"\nsince = 1979-05-27T07:32:00Z\n'

    def test_editing_a_server_that_holds_a_datetime_is_a_clean_refusal_not_a_type_error(self):
        with self.assertRaises(st.TomlEditError):
            st.set_server(self.TEXT, "a", {"command": "y"})

    def test_a_datetime_value_elsewhere_in_the_file_does_not_matter(self):
        text = 'when = 1979-05-27\n[mcp_servers.a]\ncommand = "x"\n'
        self.assertIn('command = "y"', st.set_server(text, "a", {"command": "y"}))


if __name__ == "__main__":
    unittest.main()
