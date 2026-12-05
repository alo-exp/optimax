"""Qualification for the context CLI surface: trusted tool resolution, the SessionStart routing line,
and loopback-only agentmemory recall. Stdlib unittest; no external servers or subprocesses."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_cli_surface as cs  # noqa: E402

PREFIX = "Optimax context CLIs:"


class FakeResponse:
    def __init__(self, body):
        self._body = body

    def read(self, amt=-1):
        if amt is None or amt < 0:
            out, self._body = self._body, b""
        else:
            out, self._body = self._body[:amt], self._body[amt:]
        return out


class DripResponse:
    """Sends one byte per read, for ever: only a total deadline stops it."""

    def __init__(self):
        self.reads = 0

    def read(self, amt=-1):
        self.reads += 1
        if self.reads > 10000:
            raise AssertionError("no total deadline: still reading")
        return b" "


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(os.path.realpath(self.tmp.name))
        self.work = self.root / "work"
        self.work.mkdir()
        before = os.getcwd()
        os.chdir(str(self.work))
        self.addCleanup(os.chdir, before)

    def exe(self, directory, name="graphify", mode=0o755):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(mode)
        return path

    @staticmethod
    def real(path):
        return os.path.realpath(str(path))


class ResolveToolTests(Base):
    def setUp(self):
        super().setUp()
        self.system = self.root / "system" / "bin"
        self.repo = self.root / "repo"

    def test_first_executable_on_path_is_returned_as_realpath(self):
        found = self.exe(self.system)
        self.assertEqual(cs.resolve_tool("graphify", {"PATH": str(self.system)}), self.real(found))

    def test_binary_planted_in_project_root_is_ignored_even_first_on_path(self):
        self.exe(self.repo / "bin")
        good = self.exe(self.system)
        env = {"PATH": os.pathsep.join([str(self.repo / "bin"), str(self.system)])}
        self.assertEqual(cs.resolve_tool("graphify", env, project_root=self.repo), self.real(good))

    def test_symlink_whose_real_path_is_inside_project_root_is_ignored(self):
        planted = self.exe(self.repo / "bin")
        self.system.mkdir(parents=True)
        os.symlink(str(planted), str(self.system / "graphify"))
        env = {"PATH": str(self.system)}
        self.assertIsNone(cs.resolve_tool("graphify", env, project_root=self.repo))

    def test_relative_and_empty_path_entries_are_ignored(self):
        # "../sib/bin" resolves outside the working directory, so only the relative-entry rule rejects it.
        self.exe(self.root / "sib" / "bin")
        good = self.exe(self.system)
        env = {"PATH": os.pathsep.join(["../sib/bin", "", "relbin", ".", str(self.system)])}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(good))

    def test_non_executable_file_and_directory_named_like_the_tool_are_skipped(self):
        self.exe(self.root / "a", mode=0o644)
        (self.root / "b" / "graphify").mkdir(parents=True)
        good = self.exe(self.root / "c")
        env = {"PATH": os.pathsep.join([str(self.root / "a"), str(self.root / "b"), str(self.root / "c")])}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(good))
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": os.pathsep.join([str(self.root / "a"), str(self.root / "b")])}))

    def test_extra_dirs_win_over_path(self):
        known = self.exe(self.root / "home" / ".optimax" / "stack" / "bin")
        self.exe(self.system)
        env = {"PATH": str(self.system)}
        self.assertEqual(cs.resolve_tool("graphify", env, extra_dirs=[str(known.parent)]), self.real(known))

    def test_extra_dir_inside_working_directory_is_trusted(self):
        known = self.exe(self.work / ".optimax" / "stack" / "bin")
        self.assertEqual(cs.resolve_tool("graphify", {"PATH": ""}, extra_dirs=[str(known.parent)]), self.real(known))

    def test_path_directory_inside_working_directory_is_ignored(self):
        self.exe(self.work / "bin")
        good = self.exe(self.system)
        env = {"PATH": os.pathsep.join([str(self.work / "bin"), str(self.system)])}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(good))

    def test_path_directory_inside_working_directory_is_trusted_when_that_directory_is_known(self):
        found = self.exe(self.work / "bin")
        env = {"PATH": str(self.work / "bin")}
        self.assertEqual(cs.resolve_tool("graphify", env, extra_dirs=[str(self.work)]), self.real(found))

    def test_path_entries_under_home_are_kept_when_working_directory_is_home(self):
        home = self.root / "home"
        local = self.exe(home / ".local" / "bin")
        cargo = self.exe(home / ".cargo" / "bin", "leanctx")
        os.chdir(str(home))
        env = {"PATH": os.pathsep.join([str(home / ".local" / "bin"), str(home / ".cargo" / "bin")]), "HOME": str(home)}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(local))
        self.assertEqual(cs.resolve_tool("leanctx", env), self.real(cargo))

    def test_home_exemption_follows_a_symlinked_home(self):
        home = self.root / "home"
        found = self.exe(home / ".local" / "bin")
        link = self.root / "homelink"
        link.symlink_to(home)
        os.chdir(str(link))
        env = {"PATH": str(link / ".local" / "bin"), "HOME": str(link)}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(found))

    def test_standard_per_user_bin_dirs_survive_a_working_directory_above_home(self):
        home = self.root / "home" / "user"
        found = self.exe(home / ".local" / "bin")
        os.chdir(str(self.root / "home"))
        env = {"PATH": str(home / ".local" / "bin"), "HOME": str(home)}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(found))

    def test_project_local_bin_dirs_are_still_ignored_when_the_project_lives_under_home(self):
        home = self.root / "home"
        project = home / "repo"
        self.exe(project / "node_modules" / ".bin")
        self.exe(project / "bin")
        good = self.exe(home / ".local" / "bin")
        os.makedirs(str(project), exist_ok=True)
        os.chdir(str(project))
        env = {"PATH": os.pathsep.join([str(project / "node_modules" / ".bin"), str(project / "bin"),
                                        str(home / ".local" / "bin")]), "HOME": str(home)}
        self.assertEqual(cs.resolve_tool("graphify", env), self.real(good))

    def test_project_local_bin_is_ignored_when_it_is_the_only_candidate_under_home(self):
        home = self.root / "home"
        project = home / "repo"
        self.exe(project / "bin")
        os.chdir(str(project))
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": str(project / "bin"), "HOME": str(home)}))

    def test_a_non_standard_dir_under_a_working_directory_that_is_not_home_is_still_ignored(self):
        home = self.root / "home"
        self.exe(self.work / ".local" / "bin")      # looks like a per-user dir, but HOME is elsewhere
        env = {"PATH": str(self.work / ".local" / "bin"), "HOME": str(home)}
        self.assertIsNone(cs.resolve_tool("graphify", env))

    def test_p5b_1_extra_dirs_are_never_refused_by_the_project_root_rule(self):
        # extra_dirs are Optimax's own install locations: trusted even when they lie inside the project root
        installed = self.exe(self.repo / "bin")
        self.assertEqual(cs.resolve_tool("graphify", {"PATH": ""}, project_root=self.repo,
                                         extra_dirs=[str(installed.parent)]), self.real(installed))
        self.exe(self.repo / "planted")
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": str(self.repo / "planted")}, project_root=self.repo))

    def test_p5b_1_a_project_root_equal_to_home_is_not_a_project_root(self):
        home = self.root / "home"
        local = self.exe(home / ".local" / "bin")
        own = self.exe(home / ".optimax" / "stack" / "bin", "lean-ctx")
        os.chdir(str(home))
        env = {"HOME": str(home), "PATH": str(home / ".local" / "bin")}
        self.assertEqual(cs.resolve_tool("graphify", env, project_root=home), self.real(local))
        self.assertEqual(cs.resolve_tool("lean-ctx", env, project_root=home,
                                         extra_dirs=[str(own.parent)]), self.real(own))
        link = self.root / "homelink"
        link.symlink_to(home)
        self.assertEqual(cs.resolve_tool("graphify", env, project_root=link), self.real(local))

    def test_f2_3_a_symlink_planted_in_the_project_root_pointing_outside_is_refused(self):
        outside = self.exe(self.system)
        (self.repo / "bin").mkdir(parents=True)
        os.symlink(str(outside), str(self.repo / "bin" / "graphify"))
        env = {"PATH": str(self.repo / "bin")}
        self.assertIsNone(cs.resolve_tool("graphify", env, project_root=self.repo))

    def test_f2_3_a_symlink_planted_in_the_working_directory_pointing_outside_is_refused(self):
        outside = self.exe(self.system)
        (self.work / "bin").mkdir()
        os.symlink(str(outside), str(self.work / "bin" / "graphify"))
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": str(self.work / "bin")}))

    def test_f2_3_an_unnormalised_path_entry_into_the_project_is_refused(self):
        outside = self.exe(self.system)
        (self.repo / "bin").mkdir(parents=True)
        os.symlink(str(outside), str(self.repo / "bin" / "graphify"))
        env = {"PATH": str(self.root / "elsewhere" / ".." / "repo" / "bin")}
        self.assertIsNone(cs.resolve_tool("graphify", env, project_root=self.repo))

    def test_f2_3_a_symlink_in_a_trusted_or_user_bin_dir_still_resolves(self):
        home = self.root / "home"
        outside = self.exe(self.system)
        local = home / ".local" / "bin"
        local.mkdir(parents=True)
        os.symlink(str(outside), str(local / "graphify"))
        os.chdir(str(home))
        env = {"PATH": str(local), "HOME": str(home)}
        self.assertEqual(cs.resolve_tool("graphify", env, project_root=home), self.real(outside))
        known = self.repo / "known"
        known.mkdir(parents=True)
        os.symlink(str(outside), str(known / "graphify"))
        self.assertEqual(cs.resolve_tool("graphify", {"PATH": ""}, project_root=self.repo,
                                         extra_dirs=[str(known)]), self.real(outside))

    def test_s4_a_project_root_above_home_is_not_a_project_root(self):
        home = self.root / "users" / "me"
        local = self.exe(home / ".local" / "bin")
        env = {"HOME": str(home), "PATH": str(local.parent)}
        for root in (self.root / "users", self.root, Path(os.sep)):
            self.assertEqual(cs.resolve_tool("graphify", env, project_root=root), self.real(local), root)

    def test_relative_extra_dir_is_ignored(self):
        self.exe(self.work / "rel" / "bin")
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": ""}, extra_dirs=["rel/bin"]))

    def test_malformed_names_and_directories_return_none_instead_of_raising(self):
        self.assertIsNone(cs.resolve_tool("gra\x00phite", {"PATH": str(self.system)}))
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": "/bad\x00dir"}, extra_dirs=["/also\x00bad"]))

    def test_binary_name_with_a_separator_is_refused(self):
        self.exe(self.root / "system", name="graphify")
        self.assertIsNone(cs.resolve_tool("../graphify", {"PATH": str(self.system)}))

    def test_missing_binary_or_missing_path_returns_none(self):
        self.assertIsNone(cs.resolve_tool("graphify", {"PATH": str(self.system)}))
        self.assertIsNone(cs.resolve_tool("graphify", {}))


GRAPHIFY = "/opt/cx/graphify"
LEANCTX = "/opt/cx/lean-ctx"
AGENTMEMORY = "/opt/cx/agentmemory"
STACK = "/opt/cx/stack.py"


class RoutingLineTests(unittest.TestCase):
    def test_none_when_no_tool_is_present(self):
        self.assertIsNone(cs.routing_line({}))
        self.assertIsNone(cs.routing_line({"graphify": None, "leanctx": None, "agentmemory": None}, stack_py=STACK))

    def test_lists_only_present_tools_in_fixed_order(self):
        line = cs.routing_line({"leanctx": LEANCTX, "graphify": GRAPHIFY})
        self.assertTrue(line.startswith(PREFIX))
        self.assertIn(GRAPHIFY, line)
        self.assertIn(LEANCTX, line)
        self.assertNotIn("agentmemory", line)
        self.assertLess(line.index(GRAPHIFY), line.index(LEANCTX))
        self.assertLessEqual(len(line), 400)

    def test_agentmemory_is_omitted_without_stack_py(self):
        self.assertIsNone(cs.routing_line({"agentmemory": AGENTMEMORY}))
        line = cs.routing_line({"agentmemory": AGENTMEMORY}, stack_py=STACK)
        self.assertIn('python3 %s recall "<q>"' % STACK, line)

    def test_full_line_carries_the_command_examples_and_stays_under_cap(self):
        line = cs.routing_line({"graphify": GRAPHIFY, "leanctx": LEANCTX, "agentmemory": AGENTMEMORY}, stack_py=STACK)
        for fragment in ('%s query "<q>" --graph graphify-out/graph.json' % GRAPHIFY, "also affected/explain",
                         "%s read <file> -m map" % LEANCTX, "%s grep <pat>" % LEANCTX,
                         "exact host Read before any edit", 'python3 %s recall "<q>"' % STACK):
            self.assertIn(fragment, line)
        self.assertLessEqual(len(line), 400)
        self.assertLess(line.index(GRAPHIFY), line.index(LEANCTX))
        self.assertLess(line.index(LEANCTX), line.index("python3"))

    def test_examples_are_dropped_before_any_tool_when_all_tools_fit_without_them(self):
        paths = {"graphify": "/opt/" + "g" * 60 + "/graphify", "leanctx": "/opt/" + "l" * 60 + "/lean-ctx",
                 "agentmemory": AGENTMEMORY}
        stack_py = "/opt/" + "s" * 60 + "/stack.py"
        line = cs.routing_line(paths, stack_py=stack_py)
        self.assertIsNotNone(line)
        self.assertLessEqual(len(line), 400)
        self.assertNotIn("--graph", line)
        self.assertNotIn("<pat>", line)
        for tool_path in (paths["graphify"], paths["leanctx"], stack_py):
            self.assertIn(tool_path, line)

    def test_cap_holds_with_long_paths_and_keeps_the_leading_tools_that_fit(self):
        long_graphify = "/opt/" + "g" * 120 + "/graphify"
        long_leanctx = "/opt/" + "l" * 120 + "/lean-ctx"
        long_stack = "/opt/" + "s" * 150 + "/stack.py"
        line = cs.routing_line({"graphify": long_graphify, "leanctx": long_leanctx, "agentmemory": AGENTMEMORY},
                               stack_py=long_stack)
        self.assertIsNotNone(line)
        self.assertLessEqual(len(line), 400)
        self.assertTrue(line.startswith(PREFIX))
        self.assertIn(long_graphify, line)
        self.assertNotIn("recall", line)

    def test_p5b_4_paths_with_spaces_are_shell_quoted_in_the_examples(self):
        spaced, stack_py = "/opt/my tools/graphify", "/opt/my stack/stack.py"
        line = cs.routing_line({"graphify": spaced, "leanctx": "/opt/a b/lean-ctx", "agentmemory": AGENTMEMORY},
                               stack_py=stack_py)
        self.assertIn("`'/opt/my tools/graphify' query \"<q>\"", line)
        self.assertIn("`'/opt/a b/lean-ctx' read <file> -m map`", line)
        self.assertIn("`python3 '/opt/my stack/stack.py' recall", line)

    def test_p5b_4_paths_with_backticks_are_not_advertised(self):
        self.assertIsNone(cs.routing_line({"graphify": "/opt/`id`/graphify"}))
        self.assertIsNone(cs.routing_line({"agentmemory": AGENTMEMORY}, stack_py="/opt/`x`/stack.py"))

    def test_p5b_8_a_tool_too_long_to_fit_is_skipped_and_later_tools_keep_their_order(self):
        too_long = "/opt/" + "g" * 400 + "/graphify"
        line = cs.routing_line({"graphify": too_long, "leanctx": LEANCTX, "agentmemory": AGENTMEMORY}, stack_py=STACK)
        self.assertLessEqual(len(line), 400)
        self.assertNotIn(too_long, line)
        self.assertLess(line.index(LEANCTX), line.index(STACK))

    def test_relative_or_multiline_paths_are_not_advertised(self):
        self.assertIsNone(cs.routing_line({"graphify": "graphify"}))
        self.assertIsNone(cs.routing_line({"graphify": "/opt/graphify\n/evil"}))


class RecallTests(unittest.TestCase):
    def test_refuses_every_non_loopback_target_without_calling_the_opener(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return FakeResponse(b"{}")

        targets = ("http://10.0.0.5:3111", "http://example.com:3111", "http://localhost.example.com:3111",
                   "http://user@example.com:3111", "http://127.0.0.1@example.com:3111", "http://0.0.0.0:3111",
                   "file:///etc/passwd", "127.0.0.1:3111")
        for url in targets:
            with self.subTest(url=url):
                result = cs.recall("q", {"AGENTMEMORY_URL": url}, opener=opener)
                self.assertEqual(result, {"ok": False, "reason": "non_loopback"})
        self.assertEqual(calls, [])

    def test_accepts_the_three_loopback_names_and_posts_to_smart_search(self):
        for host in ("127.0.0.1", "localhost", "[::1]"):
            with self.subTest(host=host):
                seen = []

                def opener(request, timeout, seen=seen):
                    seen.append(request)
                    return FakeResponse(b'{"hits": []}')

                result = cs.recall("q", {"AGENTMEMORY_URL": "http://%s:3111/" % host}, opener=opener)
                self.assertEqual(result, {"ok": True, "results": {"hits": []}})
                self.assertEqual(seen[0].full_url, "http://%s:3111/agentmemory/smart-search" % host)

    def test_default_base_is_loopback_port_3111(self):
        seen = []

        def opener(request, timeout):
            seen.append(request.full_url)
            return FakeResponse(b"[]")

        cs.recall("q", {}, opener=opener)
        self.assertEqual(seen, ["http://127.0.0.1:3111/agentmemory/smart-search"])

    def test_success_posts_query_and_limit_as_json_with_the_given_timeout(self):
        seen = {}

        def opener(request, timeout):
            seen["method"] = request.get_method()
            seen["body"] = json.loads(request.data.decode("utf-8"))
            seen["content_type"] = request.get_header("Content-type")
            seen["timeout"] = timeout
            return FakeResponse(b'{"results": [{"id": "m1"}]}')

        result = cs.recall("auth flow", {}, timeout=0.5, limit=3, opener=opener)
        self.assertEqual(result, {"ok": True, "results": {"results": [{"id": "m1"}]}})
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["body"], {"query": "auth flow", "limit": 3})
        self.assertEqual(seen["content_type"], "application/json")
        self.assertEqual(seen["timeout"], 0.5)

    def test_p5b_6_a_server_that_drips_forever_hits_the_total_deadline(self):
        ticks = iter(range(10 ** 6))
        with mock.patch("time.monotonic", side_effect=lambda: next(ticks) * 0.25):
            result = cs.recall("q", {}, timeout=1.0, opener=lambda request, timeout: DripResponse())
        self.assertEqual(result, {"ok": False, "reason": "memory_offline"})

    def test_p5b_1_recall_times_out_while_a_real_response_drips_bytes(self):
        stop = threading.Event()
        sent = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Length", str(128 * 1024))
                self.end_headers()
                try:
                    for _ in range(150):  # finite even against a client stuck in a large buffered read
                        self.wfile.write(b" ")
                        sent.set()
                        if stop.wait(0.02):
                            break
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the client abandoned the body

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            try:
                started = time.monotonic()
                result = cs.recall("q", {"AGENTMEMORY_URL": "http://127.0.0.1:%d" % server.server_port}, timeout=0.4)
                elapsed = time.monotonic() - started
            finally:
                stop.set()
                thread.join(timeout=2)
        self.assertTrue(sent.is_set(), "the test server never sent a body")
        self.assertEqual(result, {"ok": False, "reason": "memory_offline"})
        self.assertLess(elapsed, 1.5)

    def test_p5b_6_a_body_over_one_mib_is_refused(self):
        big = b"[" + b"0," * (1024 * 1024 // 2) + b"0]"  # valid JSON, just over 1 MiB
        result = cs.recall("q", {}, opener=lambda request, timeout: FakeResponse(big))
        self.assertEqual(result, {"ok": False, "reason": "bad_response"})

    def test_refused_connection_timeout_and_url_error_report_memory_offline(self):
        for error in (ConnectionRefusedError("refused"), TimeoutError("timed out"), urllib.error.URLError("no route")):
            with self.subTest(error=type(error).__name__):
                def opener(request, timeout, error=error):
                    raise error

                self.assertEqual(cs.recall("q", {}, opener=opener), {"ok": False, "reason": "memory_offline"})

    def test_http_status_errors_are_reported_as_http_error_not_offline(self):
        def opener(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

        self.assertEqual(cs.recall("q", {}, opener=opener), {"ok": False, "reason": "http_error", "status": 401})

    def test_unparseable_body_is_bad_response(self):
        result = cs.recall("q", {}, opener=lambda request, timeout: FakeResponse(b"<html>"))
        self.assertEqual(result, {"ok": False, "reason": "bad_response"})

    def test_default_opener_ignores_env_proxies_and_never_follows_redirects(self):
        proxy = {"http_proxy": "http://203.0.113.9:8080", "HTTP_PROXY": "http://203.0.113.9:8080"}
        with mock.patch.dict(os.environ, proxy):
            stock = urllib.request.build_opener()
            opener = cs._loopback_opener()
        self.assertTrue(any(isinstance(h, urllib.request.ProxyHandler) for h in stock.handlers))  # premise
        self.assertFalse(any(isinstance(h, urllib.request.ProxyHandler) for h in opener.handlers))
        request = urllib.request.Request("http://127.0.0.1:3111/agentmemory/smart-search")
        self.assertIsNone(cs._NoRedirect().redirect_request(request, None, 302, "Found", {}, "http://203.0.113.1/"))


if __name__ == "__main__":
    unittest.main()
