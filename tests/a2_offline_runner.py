"""Run only the named A2 modules; guard sockets in every Python child too."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
attempts = []
child_guards = []


def deny_socket(event, args):
    if event.startswith("socket."):
        attempts.append(event)
        raise RuntimeError("DEMO_ socket access denied")


sys.addaudithook(deny_socket)
# Prove the block works before running the suite, without opening a socket.
import socket
try:
    socket.socket()
except RuntimeError:
    pass
else:
    raise AssertionError("DEMO_ socket guard is inactive")
assert attempts == ["socket.__new__"]
attempts.clear()
os.environ["DEMO_A2_OFFLINE"] = "1"
os.environ["DEMO_A2_SOCKET_GUARD"] = "active"
original_popen = subprocess.Popen


def guarded_popen(argv, *args, **kwargs):
    argv = list(argv)
    if Path(argv[0]).resolve() == Path(sys.executable).resolve():
        child_guards.append(1)
        bootstrap = ('import runpy,sys; sys.argv=["tests/a2_offline_runner.py", "--child", '
                     + repr(json.dumps(argv[1:])) + ']; runpy.run_path(sys.argv[0],run_name="__main__")')
        argv = [sys.executable, "-B", "-S", "-c", bootstrap]
    return original_popen(argv, *args, **kwargs)


subprocess.Popen = guarded_popen
if len(sys.argv) > 1 and sys.argv[1] == "--child":
    argv = json.loads(sys.argv[2])
    while argv and argv[0] in ("-B", "-S"):
        argv.pop(0)
    if argv[0] == "-m":
        sys.argv = [argv[1], *argv[2:]]
        runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
    elif argv[0] == "-c":
        sys.argv = ["-c", *argv[2:]]
        exec(compile(argv[1], "<DEMO_child>", "exec"), {"__name__": "__main__"})
    else:
        sys.argv = argv
        runpy.run_path(argv[0], run_name="__main__")
else:
    names = ["tests.test_ledger", "tests.test_a2_asof", "tests.test_a2_last_revision",
             "tests.test_a2_delivery"]
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names))
    print("socket attempts:", len(attempts))
    print("child guards:", len(child_guards))
    raise SystemExit(0 if result.wasSuccessful() and not attempts and child_guards else 1)
