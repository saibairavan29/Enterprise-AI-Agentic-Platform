"""
Independent System-Wide RAM Safety Watchdog (Windows-compatible, zero external deps).

Measurement convention:
    Uses Windows GlobalMemoryStatusEx (ullTotalPhys - ullAvailPhys) / (1024**3),
    matching Win32_OperatingSystem (TotalVisibleMemorySize - FreePhysicalMemory)
    for total system-wide physical RAM currently in use (in GB).

Mandatory thresholds:
    - WARN_BLOCK_GB = 12.5 GB: Block launching additional test groups / heavy operations.
    - HARD_STOP_GB  = 13.0 GB: Absolute hard stop; terminate active workload & its
                               descendant child processes while protecting essential
                               infrastructure (PostgreSQL, Ollama, Memurai/Redis, etc.).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("enterprise.ram_watchdog")

WARN_BLOCK_GB = 12.5
HARD_STOP_GB = 13.0
BLOCKED_STATUS_LABEL = "BLOCKED — RAM SAFETY LIMIT REACHED"


class RamLimitExceededError(RuntimeError):
    """Raised when system-wide RAM reaches or exceeds the safety threshold."""

    def __init__(self, used_gb: float, threshold_gb: float = HARD_STOP_GB, status_label: str = BLOCKED_STATUS_LABEL):
        self.used_gb = used_gb
        self.threshold_gb = threshold_gb
        self.status_label = status_label
        super().__init__(f"{status_label} (used={used_gb:.3f} GB >= threshold={threshold_gb:.2f} GB)")


def check_ram_safety(
    watchdog: Optional["RamWatchdog"] = None,
    hard_stop_gb: float = HARD_STOP_GB,
    ram_reader: Optional[Callable[[], "RamSnapshot"]] = None,
) -> "RamSnapshot":
    """
    Synchronous pre-call safety check used before launching any LLM call or heavy stage.
    Raises RamLimitExceededError if watchdog already stopped or system RAM >= hard_stop_gb.
    """
    if watchdog is not None and (watchdog.stop_requested or watchdog.abort_event.is_set()):
        used = watchdog.last_snapshot.used_gb if watchdog.last_snapshot else hard_stop_gb
        raise RamLimitExceededError(used_gb=used, threshold_gb=hard_stop_gb)
    reader = ram_reader or (watchdog.ram_reader if watchdog is not None else get_system_ram_snapshot)
    snap = reader()
    if snap.used_gb >= hard_stop_gb:
        if watchdog is not None:
            watchdog._handle_hard_stop(snap)
        raise RamLimitExceededError(used_gb=snap.used_gb, threshold_gb=hard_stop_gb)
    return snap

PROTECTED_PROCESS_NAMES: frozenset[str] = frozenset({
    "postgres.exe",
    "pg_ctl.exe",
    "ollama.exe",
    "ollama_app.exe",
    "memurai.exe",
    "redis-server.exe",
    "svchost.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "explorer.exe",
    "code.exe",
    "antigravity.exe",
})


@dataclass(frozen=True)
class RamSnapshot:
    used_gb: float
    available_gb: float
    total_gb: float
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    ppid: int
    name: str


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("sullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def get_system_ram_snapshot() -> RamSnapshot:
    """Reads system-wide physical memory usage via Win32 GlobalMemoryStatusEx."""
    stat = _MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
        raise OSError("GlobalMemoryStatusEx failed")
    gib = 1024 ** 3
    total_gb = stat.ullTotalPhys / gib
    avail_gb = stat.ullAvailPhys / gib
    used_gb = (stat.ullTotalPhys - stat.ullAvailPhys) / gib
    return RamSnapshot(
        used_gb=round(used_gb, 3),
        available_gb=round(avail_gb, 3),
        total_gb=round(total_gb, 3),
    )


def list_windows_processes() -> List[ProcessInfo]:
    """Enumerates running Windows processes (pid, ppid, exe_name) via Toolhelp32."""
    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return []
    processes: List[ProcessInfo] = []
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                processes.append(
                    ProcessInfo(
                        pid=int(entry.th32ProcessID),
                        ppid=int(entry.th32ParentProcessID),
                        name=str(entry.szExeFile),
                    )
                )
                if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return processes


def is_protected_process(exe_name: str) -> bool:
    return (exe_name or "").strip().lower() in PROTECTED_PROCESS_NAMES


def get_workload_process_tree(
    root_pid: Optional[int],
    process_list: Optional[List[ProcessInfo]] = None,
) -> Tuple[List[int], List[ProcessInfo]]:
    """
    Returns (target_pids_children_first, protected_skipped) for root_pid.
    Protected infrastructure processes are NEVER included in target_pids.
    """
    if root_pid is None or root_pid <= 0:
        return [], []
    procs = process_list if process_list is not None else list_windows_processes()
    by_pid: Dict[int, ProcessInfo] = {p.pid: p for p in procs}
    children_map: Dict[int, List[int]] = {}
    for p in procs:
        children_map.setdefault(p.ppid, []).append(p.pid)

    visited: Set[int] = set()
    ordered_children_first: List[int] = []
    protected_skipped: List[ProcessInfo] = []

    def _dfs(pid: int) -> None:
        if pid in visited:
            return
        visited.add(pid)
        info = by_pid.get(pid)
        if info and is_protected_process(info.name):
            protected_skipped.append(info)
            return
        for child_pid in children_map.get(pid, []):
            _dfs(child_pid)
        ordered_children_first.append(pid)

    _dfs(root_pid)
    return ordered_children_first, protected_skipped


def _terminate_pid_win32(pid: int, force: bool = False) -> bool:
    """Terminates a single PID safely on Windows."""
    if pid <= 0 or pid == os.getpid():
        return False
    if not force:
        try:
            sig = getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM)
            os.kill(pid, sig)
            return True
        except Exception:
            return False

    PROCESS_TERMINATE = 0x0001
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        return bool(kernel32.TerminateProcess(handle, 1))
    finally:
        kernel32.CloseHandle(handle)


def _is_pid_alive_win32(pid: int) -> bool:
    if pid <= 0:
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        exit_code = wintypes.DWORD()
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return exit_code.value == STILL_ACTIVE
        return False
    finally:
        kernel32.CloseHandle(handle)


class RamWatchdog:
    """
    Independent concurrent RAM watchdog thread.
    Monitors system-wide physical RAM continuously, blocks new test groups at 12.5 GB,
    and terminates the monitored workload tree (excluding protected services) at 13.0 GB.
    Never automatically restarts the workload.
    """

    def __init__(
        self,
        workload_pid: Optional[int] = None,
        warn_block_gb: float = WARN_BLOCK_GB,
        hard_stop_gb: float = HARD_STOP_GB,
        poll_interval: float = 0.5,
        grace_period_seconds: float = 2.0,
        ram_reader: Optional[Callable[[], RamSnapshot]] = None,
        process_lister: Optional[Callable[[], List[ProcessInfo]]] = None,
        graceful_stop_callback: Optional[Callable[[], None]] = None,
        pid_terminator: Optional[Callable[[int, bool], bool]] = None,
        pid_alive_checker: Optional[Callable[[int], bool]] = None,
        log_path: Optional[str] = None,
    ):
        self.workload_pid = workload_pid
        self.warn_block_gb = float(warn_block_gb)
        self.hard_stop_gb = float(hard_stop_gb)
        self.poll_interval = float(poll_interval)
        self.grace_period_seconds = float(grace_period_seconds)
        self.ram_reader = ram_reader or get_system_ram_snapshot
        self.process_lister = process_lister or list_windows_processes
        self.graceful_stop_callback = graceful_stop_callback
        self.pid_terminator = pid_terminator or _terminate_pid_win32
        self.pid_alive_checker = pid_alive_checker or _is_pid_alive_win32
        self.log_path = log_path

        self.auto_restart: bool = False
        self.stop_requested: bool = False
        self.group_scheduling_blocked: bool = False
        self.abort_status: Optional[str] = None
        self.peak_ram_gb: float = 0.0
        self.last_snapshot: Optional[RamSnapshot] = None
        self.threshold_events: List[Dict] = []
        self.errors: List[str] = []
        self.abort_event = threading.Event()

        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._monitor_loop, name="RamSafetyWatchdog", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def set_workload_pid(self, pid: Optional[int]) -> None:
        with self._lock:
            self.workload_pid = pid

    def can_start_next_group(self) -> bool:
        """Checks current RAM and watchdog state before launching a new test group."""
        with self._lock:
            if self.stop_requested or self.group_scheduling_blocked:
                return False
        try:
            snap = self.ram_reader()
        except Exception as exc:
            err_msg = f"Watchdog ram_reader error in can_start_next_group: {exc}"
            logger.error(err_msg)
            with self._lock:
                self.errors.append(err_msg)
            return True

        with self._lock:
            self.last_snapshot = snap
            if snap.used_gb > self.peak_ram_gb:
                self.peak_ram_gb = snap.used_gb
            if snap.used_gb >= self.hard_stop_gb:
                self.group_scheduling_blocked = True
                self.stop_requested = True
                self.abort_status = BLOCKED_STATUS_LABEL
                return False
            if snap.used_gb >= self.warn_block_gb:
                self.group_scheduling_blocked = True
                self.abort_status = BLOCKED_STATUS_LABEL
                self._record_event({
                    "event": "WARN_BLOCK_THRESHOLD_REACHED",
                    "used_gb": snap.used_gb,
                    "total_gb": snap.total_gb,
                    "threshold_gb": self.warn_block_gb,
                    "timestamp": snap.timestamp,
                })
                return False
        return True

    def _record_event(self, event: Dict) -> None:
        self.threshold_events.append(event)
        if self.log_path:
            try:
                os.makedirs(os.path.dirname(os.path.abspath(self.log_path)), exist_ok=True)
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(event) + "\n")
            except Exception as exc:
                logger.warning(f"Failed writing watchdog event log: {exc}")

    def _handle_hard_stop(self, snap: RamSnapshot) -> None:
        with self._lock:
            if self.stop_requested and self.threshold_events and any(
                e.get("event") == "HARD_STOP_TRIGGERED" for e in self.threshold_events
            ):
                return
            self.stop_requested = True
            self.group_scheduling_blocked = True
            self.abort_status = BLOCKED_STATUS_LABEL
            self.abort_event.set()
            root_pid = self.workload_pid

        procs = self.process_lister()
        target_pids, protected_skipped = get_workload_process_tree(root_pid, procs)

        # 1. Signal graceful termination
        if self.graceful_stop_callback is not None:
            try:
                self.graceful_stop_callback()
            except Exception as exc:
                logger.warning(f"Graceful stop callback error: {exc}")

        for pid in target_pids:
            try:
                self.pid_terminator(pid, False)
            except Exception as exc:
                logger.warning(f"Graceful signal error for pid={pid}: {exc}")

        # 2. Bounded wait for graceful exit
        deadline = time.monotonic() + self.grace_period_seconds
        while time.monotonic() < deadline:
            alive = [pid for pid in target_pids if self.pid_alive_checker(pid)]
            if not alive:
                break
            time.sleep(0.05)

        # 3. Force-terminate any remaining non-protected workload processes (children first)
        remaining_alive = [pid for pid in target_pids if self.pid_alive_checker(pid)]
        force_killed: List[int] = []
        for pid in remaining_alive:
            if self.pid_terminator(pid, True):
                force_killed.append(pid)

        still_alive_after_force = [pid for pid in remaining_alive if self.pid_alive_checker(pid)]
        event = {
            "event": "HARD_STOP_TRIGGERED",
            "status": BLOCKED_STATUS_LABEL,
            "used_gb": snap.used_gb,
            "total_gb": snap.total_gb,
            "threshold_gb": self.hard_stop_gb,
            "timestamp": snap.timestamp,
            "workload_pid": root_pid,
            "target_pids": target_pids,
            "protected_skipped": [{"pid": p.pid, "name": p.name} for p in protected_skipped],
            "graceful_succeeded": len(remaining_alive) == 0,
            "force_killed_pids": force_killed,
            "orphaned_pids": still_alive_after_force,
            "auto_restart": False,
        }
        with self._lock:
            self._record_event(event)
        logger.critical(f"RAM HARD STOP TRIGGERED at {snap.used_gb:.2f} GB: {event}")

    def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                snap = self.ram_reader()
                with self._lock:
                    self.last_snapshot = snap
                    if snap.used_gb > self.peak_ram_gb:
                        self.peak_ram_gb = snap.used_gb
                if snap.used_gb >= self.hard_stop_gb:
                    self._handle_hard_stop(snap)
                    self._stop_event.set()
                    break
                elif snap.used_gb >= self.warn_block_gb:
                    with self._lock:
                        if not self.group_scheduling_blocked:
                            self.group_scheduling_blocked = True
                            self._record_event({
                                "event": "WARN_BLOCK_THRESHOLD_REACHED",
                                "used_gb": snap.used_gb,
                                "total_gb": snap.total_gb,
                                "threshold_gb": self.warn_block_gb,
                                "timestamp": snap.timestamp,
                            })
            except Exception as exc:
                # Never trigger unsafe broad termination on monitoring error
                err_msg = f"Watchdog monitoring error: {exc}"
                logger.error(err_msg)
                with self._lock:
                    self.errors.append(err_msg)
            self._stop_event.wait(self.poll_interval)


def run_sequential_test_groups(
    groups: List[Tuple[str, List[str]]],
    cwd: Optional[str] = None,
    poll_interval: float = 0.5,
    log_path: Optional[str] = None,
) -> Dict:
    """
    Executes test groups sequentially under an independent RamWatchdog.
    Does NOT automatically restart any aborted group.
    """
    watchdog = RamWatchdog(poll_interval=poll_interval, log_path=log_path)
    results: List[Dict] = []
    watchdog.start()
    try:
        for idx, (group_name, cmd) in enumerate(groups):
            if not watchdog.can_start_next_group():
                for rem_name, _ in groups[idx:]:
                    results.append({
                        "group": rem_name,
                        "status": BLOCKED_STATUS_LABEL,
                        "returncode": None,
                    })
                break

            ram_before = get_system_ram_snapshot()
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            proc = subprocess.Popen(cmd, cwd=cwd, creationflags=creationflags)
            watchdog.set_workload_pid(proc.pid)
            rc = proc.wait()
            watchdog.set_workload_pid(None)
            ram_after = get_system_ram_snapshot()

            if watchdog.stop_requested:
                results.append({
                    "group": group_name,
                    "status": BLOCKED_STATUS_LABEL,
                    "returncode": rc,
                    "ram_before_gb": ram_before.used_gb,
                    "ram_after_gb": ram_after.used_gb,
                })
                for rem_name, _ in groups[idx + 1:]:
                    results.append({
                        "group": rem_name,
                        "status": BLOCKED_STATUS_LABEL,
                        "returncode": None,
                    })
                break

            results.append({
                "group": group_name,
                "status": "PASS" if rc == 0 else "FAIL",
                "returncode": rc,
                "ram_before_gb": ram_before.used_gb,
                "ram_after_gb": ram_after.used_gb,
            })
    finally:
        watchdog.stop()

    return {
        "results": results,
        "peak_ram_gb": watchdog.peak_ram_gb,
        "threshold_events": watchdog.threshold_events,
        "errors": watchdog.errors,
        "auto_restart": watchdog.auto_restart,
    }
