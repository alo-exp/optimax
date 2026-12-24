"""Shared test bootstrap: no test run writes bytecode into the plugin folders.

Every test module imports this before anything else, so the flags are set whichever modules a run loads. Setting the environment variable makes the
subprocesses the tests start inherit the same rule. `python3 -B` gives the same result from the command line.
"""
import os
import sys


def enable():
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


enable()
