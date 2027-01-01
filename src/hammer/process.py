"""Run one tool process to its end, its time limit or a stop, and end its whole tree.

An AI tool starts helpers of its own, so ending only the process hammer
started would leave work running. On Windows the process is placed in a job
that ends every member when it is closed, which also covers an engine that
dies. Elsewhere the process leads its own process group.
"""

import os
import signal
import subprocess
import sys
import time

WINDOWS = sys.platform == "win32"
_WAIT_SECONDS = 0.1

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _STILL_ACTIVE = 259
    _ACCESS_DENIED = 5
    _EXTENDED_LIMIT_INFORMATION = 9
    _KILL_ON_JOB_CLOSE = 0x2000
    _CREATE_SUSPENDED = 0x00000004
    _SNAPSHOT_THREADS = 0x00000004
    _THREAD_SUSPEND_RESUME = 0x0002
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    _RESUME_FAILED = 0xFFFFFFFF

    class _ThreadEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _KERNEL.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _KERNEL.OpenProcess.restype = wintypes.HANDLE
    _KERNEL.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _KERNEL.GetExitCodeProcess.restype = wintypes.BOOL
    _KERNEL.CloseHandle.argtypes = (wintypes.HANDLE,)
    _KERNEL.CloseHandle.restype = wintypes.BOOL
    _KERNEL.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    _KERNEL.CreateJobObjectW.restype = wintypes.HANDLE
    _KERNEL.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    _KERNEL.SetInformationJobObject.restype = wintypes.BOOL
    _KERNEL.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _KERNEL.AssignProcessToJobObject.restype = wintypes.BOOL
    _KERNEL.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _KERNEL.TerminateJobObject.restype = wintypes.BOOL
    _KERNEL.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _KERNEL.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _KERNEL.Thread32First.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ThreadEntry))
    _KERNEL.Thread32First.restype = wintypes.BOOL
    _KERNEL.Thread32Next.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ThreadEntry))
    _KERNEL.Thread32Next.restype = wintypes.BOOL
    _KERNEL.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _KERNEL.OpenThread.restype = wintypes.HANDLE
    _KERNEL.ResumeThread.argtypes = (wintypes.HANDLE,)
    _KERNEL.ResumeThread.restype = wintypes.DWORD

    def _job_for(pid):
        """Return (job, None) for a job that holds this process and ends its members when closed, or (None, why not)."""
        job = _KERNEL.CreateJobObjectW(None, None)
        if not job:
            return None, f"a job could not be created (Windows error {ctypes.get_last_error()})"
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        process = _KERNEL.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, pid)
        try:
            if not process:
                problem = "the process could not be opened"
            elif not _KERNEL.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)):
                problem = "the job could not be configured"
            elif not _KERNEL.AssignProcessToJobObject(job, process):
                problem = "the process could not be placed in the job"
            else:
                return job, None
            problem = f"{problem} (Windows error {ctypes.get_last_error()})"
        finally:
            if process:
                _KERNEL.CloseHandle(process)
        _KERNEL.CloseHandle(job)
        return None, problem

    def _resume(pid):
        """Let a process that was created suspended run; return whether it was released."""
        snapshot = _KERNEL.CreateToolhelp32Snapshot(_SNAPSHOT_THREADS, 0)
        if not snapshot or snapshot == _INVALID_HANDLE:
            return False
        released = False
        try:
            entry = _ThreadEntry()
            entry.dwSize = ctypes.sizeof(entry)
            more = _KERNEL.Thread32First(snapshot, ctypes.byref(entry))
            while more:
                if entry.th32OwnerProcessID == pid:
                    thread = _KERNEL.OpenThread(_THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                    if thread:
                        released = _KERNEL.ResumeThread(thread) != _RESUME_FAILED or released
                        _KERNEL.CloseHandle(thread)
                more = _KERNEL.Thread32Next(snapshot, ctypes.byref(entry))
        finally:
            _KERNEL.CloseHandle(snapshot)
        return released


def alive(pid):
    """True when a process with this identity is running on this machine."""
    if not isinstance(pid, int) or pid <= 0:
        return False  # No process has such an identity; to a signal, 0 and -1 mean groups of processes.
    if WINDOWS:
        handle = _KERNEL.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ACCESS_DENIED
        try:
            code = wintypes.DWORD()
            return bool(_KERNEL.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == _STILL_ACTIVE
        finally:
            _KERNEL.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class _Tree:
    """The process hammer started and everything that process started."""

    def __init__(self, child, job=None):
        self.child = child
        self.job = job

    def end(self):
        if WINDOWS:
            if self.job:
                _KERNEL.TerminateJobObject(self.job, 1)
            else:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.child.pid)], stdin=subprocess.DEVNULL, capture_output=True, check=False)
        else:
            try:
                os.killpg(self.child.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()

    def close(self):
        """Leave nothing of the tree behind once the turn is over."""
        if WINDOWS:
            if self.job:
                _KERNEL.CloseHandle(self.job)
                self.job = None
        else:
            try:
                os.killpg(self.child.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def _begin(argv, cwd, environment, output, errors):
    """Start the command; return (its process tree, how the tree is held).

    On Windows the process is created suspended, placed in its job and only
    then let run, so nothing it starts can be outside the job. When the job
    cannot be made the process still runs, and the answer says the tree is
    not held: the engine can still end it by asking Windows for the tree, but
    an engine that dies leaves it running.
    """
    streams = {"stdin": subprocess.DEVNULL, "stdout": output, "stderr": errors}
    if not WINDOWS:
        child = subprocess.Popen(list(argv), cwd=cwd, env=environment, start_new_session=True, **streams)
        return _Tree(child), "process group"
    child = subprocess.Popen(list(argv), cwd=cwd, env=environment, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | _CREATE_SUSPENDED, **streams)
    job, problem = _job_for(child.pid)
    if not _resume(child.pid):
        child.kill()
        child.wait()
        if job:
            _KERNEL.CloseHandle(job)
        raise OSError("the tool was started but Windows did not let hammer release it to run")
    return _Tree(child, job), "job" if job else f"not held: {problem}"


def run(argv, cwd, environment, output_path, error_path, time_limit_seconds, stop):
    """Run a command; return (exit status, how it ended, how its process tree was held).

    How it ended is "exited", "timed-out" or "stopped"; the exit status is
    None for the last two. Standard output and standard error go to the two
    files. Standard input is closed, because a tool that waits for input
    would never end. ``stop`` is an event that asks for the run to be ended
    early.
    """
    with open(output_path, "wb") as output, open(error_path, "wb") as errors:
        tree, held = _begin(argv, cwd, environment, output, errors)
        try:
            deadline = time.monotonic() + time_limit_seconds
            while True:
                try:
                    # Never wait past the limit, so a short limit is kept.
                    return tree.child.wait(timeout=max(0.001, min(_WAIT_SECONDS, deadline - time.monotonic()))), "exited", held
                except subprocess.TimeoutExpired:
                    pass
                if stop.is_set():
                    tree.end()
                    return None, "stopped", held
                if time.monotonic() >= deadline:
                    tree.end()
                    return None, "timed-out", held
        finally:
            tree.close()
