"""P2: Tests for Independent System-Wide RAM Safety Watchdog (safe mocked & controlled-process tests)."""

import os
import subprocess
import sys
import tempfile
import time
from django.test import SimpleTestCase

from common.ram_watchdog import (
    BLOCKED_STATUS_LABEL,
    HARD_STOP_GB,
    WARN_BLOCK_GB,
    ProcessInfo,
    RamSnapshot,
    RamWatchdog,
    get_workload_process_tree,
    is_protected_process,
)


class RamWatchdogTestCase(SimpleTestCase):
    def test_1_ram_below_12_5_allows_workload_and_groups(self):
        wd = RamWatchdog(
            ram_reader=lambda: RamSnapshot(used_gb=10.2, available_gb=5.07, total_gb=15.27),
            poll_interval=0.05,
        )
        self.assertTrue(wd.can_start_next_group())
        self.assertFalse(wd.group_scheduling_blocked)
        self.assertFalse(wd.stop_requested)

    def test_2_ram_reaches_12_5_blocks_additional_groups(self):
        wd = RamWatchdog(
            ram_reader=lambda: RamSnapshot(used_gb=WARN_BLOCK_GB, available_gb=2.77, total_gb=15.27),
            poll_interval=0.05,
        )
        self.assertFalse(wd.can_start_next_group())
        self.assertTrue(wd.group_scheduling_blocked)
        self.assertFalse(wd.stop_requested)
        self.assertEqual(wd.abort_status, BLOCKED_STATUS_LABEL)

    def test_3_and_4_ram_reaches_13_0_signals_graceful_shutdown_success(self):
        graceful_called = []
        terminated_calls = []

        wd = RamWatchdog(
            workload_pid=9999,
            poll_interval=0.02,
            grace_period_seconds=0.2,
            ram_reader=lambda: RamSnapshot(used_gb=HARD_STOP_GB, available_gb=2.27, total_gb=15.27),
            process_lister=lambda: [ProcessInfo(pid=9999, ppid=1, name="python.exe")],
            graceful_stop_callback=lambda: graceful_called.append(True),
            pid_terminator=lambda pid, force: terminated_calls.append((pid, force)) or True,
            pid_alive_checker=lambda pid: False,  # Exits cleanly on graceful signal
        )
        wd.start()
        time.sleep(0.15)
        wd.stop()

        self.assertTrue(wd.stop_requested)
        self.assertTrue(graceful_called)
        self.assertIn((9999, False), terminated_calls)
        self.assertNotIn((9999, True), terminated_calls)
        self.assertEqual(wd.abort_status, BLOCKED_STATUS_LABEL)
        self.assertFalse(wd.auto_restart)
        self.assertTrue(wd.threshold_events[-1]["graceful_succeeded"])

    def test_5_and_6_real_spawned_child_process_tree_terminated_no_orphans(self):
        # Spawn a controlled parent python process that spawns a child sleep process
        code = (
            "import subprocess, sys, time; "
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
            "print(c.pid, flush=True); "
            "time.sleep(30)"
        )
        parent = subprocess.Popen(
            [sys.executable, "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            child_pid_line = parent.stdout.readline().strip()
            child_pid = int(child_pid_line)

            # Verify both parent and child exist in process tree before threshold
            tree_pids, _ = get_workload_process_tree(parent.pid)
            self.assertIn(parent.pid, tree_pids)
            self.assertIn(child_pid, tree_pids)

            # Simulate RAM crossing 13.0 GB while workload ignores graceful signal (pid_terminator ignores force=False)
            from common.ram_watchdog import _terminate_pid_win32, _is_pid_alive_win32

            def selective_terminator(pid: int, force: bool) -> bool:
                if not force:
                    return False  # Force graceful failure path
                return _terminate_pid_win32(pid, force=True)

            with tempfile.TemporaryDirectory() as tmpdir:
                log_file = os.path.join(tmpdir, "watchdog.jsonl")
                wd = RamWatchdog(
                    workload_pid=parent.pid,
                    poll_interval=0.02,
                    grace_period_seconds=0.1,
                    ram_reader=lambda: RamSnapshot(used_gb=13.05, available_gb=2.22, total_gb=15.27),
                    pid_terminator=selective_terminator,
                    log_path=log_file,
                )
                wd.start()
                deadline = time.monotonic() + 3.0
                while not wd.threshold_events and time.monotonic() < deadline:
                    time.sleep(0.05)
                wd.stop()

                self.assertTrue(os.path.exists(log_file))
                self.assertTrue(wd.stop_requested)
                self.assertEqual(wd.abort_status, BLOCKED_STATUS_LABEL)
                # Give OS a moment to finalize handles
                time.sleep(0.15)
                self.assertFalse(_is_pid_alive_win32(child_pid))
                self.assertFalse(_is_pid_alive_win32(parent.pid))
        finally:
            if parent.poll() is None:
                parent.kill()
                parent.wait(timeout=2)

    def test_7_and_8_postgresql_and_ollama_remain_protected(self):
        self.assertTrue(is_protected_process("postgres.exe"))
        self.assertTrue(is_protected_process("ollama.exe"))
        self.assertTrue(is_protected_process("memurai.exe"))

        procs = [
            ProcessInfo(pid=100, ppid=1, name="python.exe"),
            ProcessInfo(pid=101, ppid=100, name="python.exe"),
            ProcessInfo(pid=201, ppid=100, name="postgres.exe"),
            ProcessInfo(pid=202, ppid=100, name="ollama.exe"),
        ]
        targets, protected = get_workload_process_tree(100, procs)
        self.assertEqual(set(targets), {100, 101})
        self.assertEqual({p.name for p in protected}, {"postgres.exe", "ollama.exe"})

    def test_9_and_10_threshold_crossed_during_and_between_groups(self):
        readings = iter([
            RamSnapshot(used_gb=10.5, available_gb=4.77, total_gb=15.27),
            RamSnapshot(used_gb=12.6, available_gb=2.67, total_gb=15.27),
        ])
        wd = RamWatchdog(ram_reader=lambda: next(readings), poll_interval=0.05)
        self.assertTrue(wd.can_start_next_group())
        # Between groups, RAM crosses 12.5 GB -> next group must not start
        self.assertFalse(wd.can_start_next_group())
        self.assertEqual(wd.abort_status, BLOCKED_STATUS_LABEL)

    def test_11_interrupted_tests_marked_blocked_label(self):
        self.assertEqual(BLOCKED_STATUS_LABEL, "BLOCKED — RAM SAFETY LIMIT REACHED")

    def test_12_watchdog_error_logged_and_no_unsafe_termination(self):
        killed = []

        def failing_reader():
            raise RuntimeError("Simulated WMI/Win32 failure")

        wd = RamWatchdog(
            workload_pid=9999,
            poll_interval=0.02,
            ram_reader=failing_reader,
            pid_terminator=lambda pid, force: killed.append((pid, force)) or True,
        )
        wd.start()
        time.sleep(0.1)
        wd.stop()

        self.assertGreaterEqual(len(wd.errors), 1)
        self.assertEqual(killed, [])
        self.assertFalse(wd.stop_requested)

    def test_13_in_process_check_ram_safety_aborts_before_next_llm_call(self):
        from common.ram_watchdog import RamLimitExceededError, check_ram_safety

        readings = iter([
            RamSnapshot(used_gb=10.5, available_gb=4.77, total_gb=15.27),
            RamSnapshot(used_gb=13.02, available_gb=2.25, total_gb=15.27),
        ])
        wd = RamWatchdog(ram_reader=lambda: next(readings), poll_interval=0.5)
        # First check passes
        snap1 = check_ram_safety(watchdog=wd)
        self.assertEqual(snap1.used_gb, 10.5)
        # Second check hits 13.02 GB -> raises RamLimitExceededError and sets abort_event
        with self.assertRaises(RamLimitExceededError) as ctx:
            check_ram_safety(watchdog=wd)
        self.assertIn(BLOCKED_STATUS_LABEL, str(ctx.exception))
        self.assertTrue(wd.abort_event.is_set())
        self.assertTrue(wd.stop_requested)
        self.assertFalse(wd.auto_restart)

