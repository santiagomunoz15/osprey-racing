"""Session naming, guarded startup and cooperative recording shutdown."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live import launcher
from osprey_telemetry.live.recording import read_points

ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def test_viewing_starts_both_services_without_receiver_or_port(self):
        controller = launcher.SessionController(ROOT)
        response = unittest.mock.MagicMock()
        response.__enter__.return_value.status = 200
        with patch.object(launcher, 'check_docker', return_value='docker'), \
             patch.object(controller, '_check_configuration'), \
             patch.object(launcher, 'command', return_value=subprocess.CompletedProcess([], 0)) as command, \
             patch.object(launcher, 'urlopen', return_value=response) as health, \
             patch.object(launcher, 'check_port') as port, \
             patch.object(launcher.subprocess, 'Popen') as receiver:
            controller.start_services('recorded')
            controller.worker.join(3)
            self.assertFalse(controller.active)
            self.assertEqual(command.call_args.args[0], ['docker', 'compose', 'up', '-d', 'influxdb', 'grafana'])
            self.assertEqual(health.call_count, 2)
            self.assertEqual(health.call_args.args[0], 'http://127.0.0.1:3000/api/health')
            port.assert_not_called()
            receiver.assert_not_called()
        self.assertIn(('dashboard', 'recorded'), list(controller.events.queue))

    def test_failed_services_do_not_open_dashboard(self):
        controller = launcher.SessionController(ROOT)
        with patch.object(launcher, 'check_docker', return_value='docker'), \
             patch.object(controller, '_check_configuration'), \
             patch.object(launcher, 'command', return_value=subprocess.CompletedProcess([], 1)), \
             patch.object(launcher, 'urlopen') as health:
            controller.start_services('live')
            controller.worker.join(3)
            health.assert_not_called()
        events = list(controller.events.queue)
        self.assertTrue(any(kind == 'error' for kind, value in events))
        self.assertFalse(any(kind == 'dashboard' for kind, value in events))

    def test_names_use_eastern_time_and_normalize_fields(self):
        winter = datetime(2026, 12, 1, 17, 30, tzinfo=timezone.utc)
        summer = datetime(2026, 7, 1, 17, 30, tzinfo=timezone.utc)
        self.assertEqual(launcher.session_name(' Shop ', 'No-Driver', winter),
                         '2026-12-01__12-30-00__shop__no-driver')
        self.assertIn('__13-30-00__', launcher.session_name('track', 'driver', summer))
        for invalid in ['', '../shop', 'two words', 'a/b']:
            with self.assertRaises(launcher.SetupError):
                launcher.session_name(invalid, 'driver')

    def test_busy_port_blocks_without_opening_serial(self):
        result = subprocess.CompletedProcess([], 0, stdout='123\n', stderr='')
        with patch('serial.tools.list_ports.comports', return_value=[SimpleNamespace(device='/dev/cu.test')]), \
             patch.object(launcher.shutil, 'which', return_value='/usr/sbin/lsof'), \
             patch.object(launcher, 'command', return_value=result), patch('serial.Serial') as serial:
            with self.assertRaisesRegex(launcher.SetupError, 'in use'):
                launcher.check_port('/dev/cu.test', 115200)
            serial.assert_not_called()

    def test_failed_docker_check_does_not_start_receiver(self):
        controller = launcher.SessionController(ROOT)
        with patch.object(launcher, 'check_docker', side_effect=launcher.SetupError('Docker is not ready')), \
             patch.object(launcher, 'check_port') as port, patch.object(launcher.subprocess, 'Popen') as spawn:
            controller.start('COM1', 115200, 'shop', 'no-driver')
            controller.worker.join(3)
            self.assertFalse(controller.active)
            port.assert_not_called()
            spawn.assert_not_called()
        self.assertIn(('error', 'Docker is not ready'), list(controller.events.queue))

    def test_only_one_operation_and_stop_marker(self):
        controller = launcher.SessionController(ROOT)
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / 'stop'
            controller.active = True
            controller.stop_file = marker
            controller.process = SimpleNamespace(poll=lambda: None)
            with self.assertRaises(launcher.SetupError):
                controller.check('COM1', 115200)
            controller.stop()
            self.assertTrue(marker.exists())
            self.assertTrue(controller.cancel.is_set())

    def test_stop_finishes_replayable_recording_and_drive_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            capture, marker = folder / 'capture.jsonl', folder / 'stop'
            drive = folder / 'drive'
            drive.mkdir()
            process = subprocess.Popen([sys.executable, str(ROOT / 'scripts/receive-usb.py'),
                '--simulate', '--protocol', 'can3', '--samples', '100000', '--rate', '100',
                '--local-only', '--record', str(capture), '--session', 'gui-stop-test',
                '--sync-dir', str(drive), '--stop-file', str(marker)], cwd=ROOT,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 5
                while (not capture.exists() or capture.stat().st_size < 1500) and time.monotonic() < deadline:
                    time.sleep(0.02)
                marker.touch()
                _, log = process.communicate(timeout=8)
                self.assertEqual(process.returncode, 0, log)
                self.assertIn('Stopping;', log)
                self.assertTrue(list(read_points(capture)))
                copies = list(drive.glob('*.jsonl'))
                self.assertEqual(len(copies), 1)
                self.assertEqual(capture.read_bytes(), copies[0].read_bytes())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
