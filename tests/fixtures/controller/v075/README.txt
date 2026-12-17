Frozen Optimax 0.7.5 controller, used only by tests/test_performance_crossversion.py.

performance.py, ladder.py, activation.py, session_policy.py and instruction_audit.py are byte-identical
to skills/optimax/scripts/ at the 0.7.5 release (git show 063e9f9:skills/optimax/scripts/<file>) and to
the copy at live-test-076/wp0/src075. Do not edit them: the test replays 0.7.6 ledgers with this code
(and the reverse) to prove that 0.7.6 stores nothing a 0.7.5 controller cannot read.

0.7.5 calls Path.stat(follow_symlinks=False), which needs Python 3.10, so the test runs it only on 3.10+.
