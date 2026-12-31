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

    def _job_for(pid):
        """Return a job that holds this process and ends its members when closed, or None."""
        job = _KERNEL.CreateJobObjectW(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        process = _KERNEL.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, pid)
        try:
            configured = _KERNEL.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits))
            if process and configured and _KERNEL.AssignProcessToJobObject(job, process):
                return job
        finally:
            if process:
                _KERNEL.CloseHandle(process)
        _KERNEL.CloseHandle(job)
        return None


def alive(pid):
    """True when a process with this identity is running on this machine."""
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

    def __init__(self, child):
        self.child = child
        self.job = _job_for(child.pid) if WINDOWS else None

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


def run(argv, cwd, environment, output_path, error_path, time_limit_seconds, stop):
    """Run a command; return (exit status, "exited"), (None, "timed-out") or (None, "stopped").

    Standard output and standard error go to the two files. Standard input is
    closed, because a tool that waits for input would never end. ``stop`` is
    an event that asks for the run to be ended early.
    """
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
    with open(output_path, "wb") as output, open(error_path, "wb") as errors:
        child = subprocess.Popen(list(argv), cwd=cwd, env=environment, stdin=subprocess.DEVNULL, stdout=output, stderr=errors, **options)
        tree = _Tree(child)
        try:
            deadline = time.monotonic() + time_limit_seconds
            while True:
                try:
                    return child.wait(timeout=_WAIT_SECONDS), "exited"
                except subprocess.TimeoutExpired:
                    pass
                if stop.is_set():
                    tree.end()
                    return None, "stopped"
                if time.monotonic() >= deadline:
                    tree.end()
                    return None, "timed-out"
        finally:
            tree.close()
