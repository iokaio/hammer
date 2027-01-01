import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from hammer import process


class ObserverTests(unittest.TestCase):
    def test_raising_observer_does_not_fail_or_change_the_process_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []

            def observe(_figures, *, final):
                calls.append(final)
                raise RuntimeError("sample could not be used")

            status, how, _held = process.run(
                [sys.executable, "-c", "print('finished')"],
                root, os.environ, root / "output", root / "errors", 10,
                threading.Event(), observe=observe,
            )
            self.assertEqual((status, how), (0, "exited"))
            self.assertEqual((root / "output").read_text(encoding="utf-8").strip(), "finished")
            self.assertIs(calls[0], False)
            self.assertIs(calls[-1], True)


@unittest.skipUnless(process.WINDOWS, "Windows job accounting")
class UnavailableLoadTests(unittest.TestCase):
    def test_load_is_unavailable_not_zero_without_a_job_or_after_it_is_closed(self):
        self.assert_unavailable(process._Tree(None))
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        job, problem = process._job_for(sleeper.pid)
        if job is None:
            sleeper.kill()
            sleeper.wait()
            self.skipTest(problem)
        closed = process._Tree(sleeper, job)
        closed.close()
        sleeper.wait(timeout=10)
        self.assert_unavailable(closed)

    def assert_unavailable(self, tree):
        load = tree.load()
        self.assertIsNone(load["processes"])
        self.assertIsNone(load["cpu_seconds"])
        self.assertIsNone(load["memory_bytes"])
        self.assertIsNone(load["peak_memory_bytes"])

    def test_a_job_handle_that_cannot_be_queried_gives_unavailable_figures_and_does_not_raise(self):
        # A pseudo-handle for the current process is never a job handle.
        self.assert_unavailable(process._Tree(None, -1))


@unittest.skipUnless(process.WINDOWS, "Windows job accounting")
class JobAccountingTests(unittest.TestCase):
    def test_running_and_exited_grandchild_count_toward_job_cpu(self):
        grandchild = """
from pathlib import Path
from sys import argv
from time import process_time, sleep

memory = bytearray(32 * 1024 * 1024)
memory[::4096] = bytes(len(memory) // 4096)
start = process_time()
while process_time() - start < 0.2:
    sum(range(10_000))
Path(argv[1]).touch()
while not Path(argv[2]).exists():
    sleep(0.05)
"""
        child = "import subprocess, sys; subprocess.run([sys.executable, '-c', *sys.argv[1:]], check=True)"
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready"
            release = Path(directory) / "release"
            argv = [sys.executable, "-c", child, child, grandchild, str(ready), str(release)]
            tree, held = process._begin(argv, directory, os.environ, subprocess.DEVNULL, subprocess.DEVNULL)
            try:
                if held != "job":
                    self.skipTest(held)
                deadline = time.monotonic() + 15
                while not ready.exists() and tree.child.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.exists(), "grandchild must finish its CPU work")
                live = tree.load()
                self.assertEqual(live["processes"], 3)
                self.assertGreaterEqual(live["cpu_seconds"], 0.15)
                with self.subTest(memory="live"):
                    self.assertGreaterEqual(live["memory_bytes"], 32 * 1024 * 1024)
                with mock.patch.object(process._KERNEL, "K32GetProcessMemoryInfo", return_value=False):
                    unreadable = tree.load()
                self.assertIsNone(unreadable["memory_bytes"])
                self.assertEqual(unreadable["processes"], 3)
                self.assertGreaterEqual(unreadable["peak_memory_bytes"], 32 * 1024 * 1024)
                release.touch()
                self.assertEqual(tree.child.wait(timeout=10), 0)
                finished = tree.load()
                self.assertEqual(finished["processes"], 0)
                self.assertGreaterEqual(finished["cpu_seconds"], live["cpu_seconds"])
                with self.subTest(memory="peak"):
                    self.assertGreaterEqual(finished["peak_memory_bytes"], 32 * 1024 * 1024)
            finally:
                if tree.child.poll() is None:
                    tree.end()
                tree.close()


@unittest.skipUnless(process.WINDOWS, "Windows job accounting")
class ChangingMembershipTests(unittest.TestCase):
    def test_memory_is_unavailable_when_a_member_joins_while_it_is_being_read(self):
        sleep = [sys.executable, "-c", "import time; time.sleep(30)"]
        first = subprocess.Popen(sleep)
        late = subprocess.Popen(sleep)
        job, problem = process._job_for(first.pid)
        if job is None:
            first.kill()
            late.kill()
            first.wait()
            late.wait()
            self.skipTest(problem)
        tree = process._Tree(first, job)
        real = process._KERNEL
        joined = []

        class Joining:
            def __getattr__(self, name):
                return getattr(real, name)

            def K32GetProcessMemoryInfo(self, *args):
                if not joined:
                    handle = real.OpenProcess(process._PROCESS_TERMINATE | process._PROCESS_SET_QUOTA, False, late.pid)
                    try:
                        joined.append(bool(handle and real.AssignProcessToJobObject(job, handle)))
                    finally:
                        if handle:
                            real.CloseHandle(handle)
                return real.K32GetProcessMemoryInfo(*args)

        try:
            self.assertGreater(tree.load()["memory_bytes"], 0, "a steady job reads")
            with mock.patch.object(process, "_KERNEL", Joining()):
                changed = tree.load()
            self.assertEqual(joined, [True], "the late member joined")
            self.assertIsNone(changed["memory_bytes"], "a sum over members read before one joined is not the job's memory")
        finally:
            tree.close()
            for member in (first, late):
                member.kill()
                member.wait(timeout=10)
