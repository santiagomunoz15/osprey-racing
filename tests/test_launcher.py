"""Session naming, guarded startup and cooperative recording shutdown."""
from datetime import datetime, timezone
import io
from pathlib import Path
import threading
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
    def test_compose_error_names_missing_key_without_exposing_values(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / '.env').touch()
            controller = launcher.SessionController(root)
            for diagnostic, hint in [('required variable INFLUX_ADMIN_PASSWORD is missing a value',
                                      'INFLUX_ADMIN_PASSWORD'),
                                     ('invalid yaml', 'docker compose config --quiet')]:
                failure = subprocess.CompletedProcess([], 1, stderr=diagnostic + ' private-value')
                with patch.object(launcher, 'command', return_value=failure), self.assertRaises(launcher.SetupError) as e:
                    controller._check_configuration('docker')
                self.assertIn(hint, str(e.exception))
                self.assertNotIn('private-value', str(e.exception))

    def test_credentials_setup_fills_blanks_without_rotating_settings(self):
        from runpy import run_path
        setup = run_path(str(ROOT / 'scripts/setup-env.py'))['setup']
        with tempfile.TemporaryDirectory() as root:
            env = Path(root) / '.env'
            env.write_text('GRAFANA_ADMIN_PASSWORD=\nINFLUX_DB_API_TOKEN=keep-me\n# local settings')
            setup(env)
            filled = env.read_text()
            self.assertRegex(filled, r'GRAFANA_ADMIN_PASSWORD=[0-9a-f]{64}')
            self.assertRegex(filled, r'INFLUX_ADMIN_PASSWORD=[0-9a-f]{64}')
            self.assertIn('INFLUX_DB_API_TOKEN=keep-me\n# local settings\n', filled)
            setup(env)
            self.assertEqual(env.read_text(), filled)

    def test_upload_runs_replay_with_selected_path_and_reports_result(self):
        controller = launcher.SessionController(ROOT)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'drive run.jsonl'
            path.write_text('recording')
            process = SimpleNamespace(stdout=io.StringIO('Validated 2 measurements\nReplayed 2 measurements.\n'),
                                      wait=lambda: 0)
            with patch.object(launcher, 'check_docker', return_value='docker'), \
                 patch.object(controller, '_check_configuration'), \
                 patch.object(controller, '_start_services') as services, \
                 patch.object(launcher.subprocess, 'Popen', return_value=process) as spawn, \
                 patch.object(launcher, 'check_port') as port:
                controller.upload_recording(path)
                controller.worker.join(3)
                self.assertFalse(controller.active)
                services.assert_called_once_with('docker')
                port.assert_not_called()
                self.assertEqual(spawn.call_args.args[0], [sys.executable, '-u', str(ROOT / 'scripts/replay-usb.py'), str(path.resolve())])
            events = list(controller.events.queue)
            self.assertIn(('upload_log', 'Replayed 2 measurements.'), events)
            self.assertTrue(any(kind == 'status' and 'Upload complete' in value for kind, value in events))

    def test_upload_rejects_invalid_selection_and_reports_replay_failure(self):
        controller = launcher.SessionController(ROOT)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'run.jsonl'
            with self.assertRaises(launcher.SetupError):
                controller.upload_recording(path)
            path.write_text('broken recording')
            process = SimpleNamespace(stdout=io.StringIO('Invalid recording\n'), wait=lambda: 2)
            with patch.object(launcher, 'check_docker', return_value='docker'), \
                 patch.object(controller, '_check_configuration'), \
                 patch.object(controller, '_start_services'), \
                 patch.object(launcher.subprocess, 'Popen', return_value=process):
                controller.upload_recording(path)
                controller.worker.join(3)
            events = list(controller.events.queue)
            self.assertIn(('upload_log', 'Invalid recording'), events)
            self.assertTrue(any(kind == 'error' and 'Upload failed' in value for kind, value in events))
            self.assertEqual(path.read_text(), 'broken recording')

    def test_stop_terminates_upload(self):
        controller = launcher.SessionController(ROOT)
        controller.active = True
        controller.uploading = True
        controller.process = unittest.mock.Mock()
        controller.process.poll.return_value = None
        controller.stop()
        controller.process.terminate.assert_called_once()
        self.assertTrue(controller.cancel.is_set())

    def test_batch_starts_services_once_skips_duplicates_and_continues_after_errors(self):
        controller = launcher.SessionController(ROOT)
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('a.jsonl', 'bad.jsonl', 'missing.jsonl', 'last run.jsonl')]
            for path in (paths[0], paths[1], paths[3]):
                path.write_text('original')
            processes = [SimpleNamespace(stdout=io.StringIO('Replayed\n'), wait=lambda: 0),
                         SimpleNamespace(stdout=io.StringIO('Corrupt\n'), wait=lambda: 2),
                         SimpleNamespace(stdout=io.StringIO('Replayed\n'), wait=lambda: 0)]
            with patch.object(controller, '_check_docker', return_value='docker'), \
                 patch.object(controller, '_check_configuration') as config, \
                 patch.object(controller, '_start_services') as start, \
                 patch.object(launcher.subprocess, 'Popen', side_effect=processes) as spawn:
                controller.upload_recordings([paths[0], *paths])
                controller.worker.join(3)
                self.assertFalse(controller.active)
                config.assert_called_once_with('docker')
                start.assert_called_once_with('docker')
                self.assertEqual([call.args[0][-1] for call in spawn.call_args_list],
                                 [str(paths[i].resolve()) for i in (0, 1, 3)])
            events = list(controller.events.queue)
            outcomes = [value for kind, value in events if kind == 'upload_file' and value[1] != 'Uploading']
            self.assertEqual(outcomes, list(zip(map(str, paths), ('Complete', 'Failed', 'Failed', 'Complete'))))
            self.assertTrue(any(kind == 'error' and '2 of 4 uploaded' in value for kind, value in events))
            self.assertEqual(paths[1].read_text(), 'original')

    def test_cancel_mid_batch_prevents_next_replay(self):
        controller = launcher.SessionController(ROOT)
        started = threading.Event()
        finish = threading.Event()
        def wait():
            started.set()
            finish.wait(3)
            return 1

        process = SimpleNamespace(stdout=io.StringIO(), wait=wait, poll=lambda: None, terminate=finish.set)
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('one.jsonl', 'two.jsonl')]
            for path in paths:
                path.touch()
            with patch.object(controller, '_check_docker'), patch.object(controller, '_check_configuration'), \
                 patch.object(controller, '_start_services'), patch.object(launcher.subprocess, 'Popen', return_value=process) as spawn:
                controller.upload_recordings(paths)
                self.assertTrue(started.wait(3))
                controller.stop()
                controller.worker.join(3)
                self.assertFalse(controller.active)
                spawn.assert_called_once()
            events = list(controller.events.queue)
            self.assertIn(('upload_file', (str(paths[0]), 'Cancelled')), events)
            self.assertNotIn(('upload_file', (str(paths[1]), 'Uploading')), events)
            self.assertEqual(events[-1], ('state', 'idle'))

    def test_viewing_starts_both_services_without_receiver_or_port(self):
        controller = launcher.SessionController(ROOT)
        response = unittest.mock.MagicMock()
        response.__enter__.return_value.status = 200
        with patch.object(launcher, 'check_docker', return_value='docker'), \
             patch.object(controller, '_check_configuration'), \
             patch.object(launcher, 'command', return_value=subprocess.CompletedProcess([], 0)) as command, \
             patch.object(launcher, 'urlopen', return_value=response) as health, \
             patch.object(launcher, 'latest_recorded_url', return_value='http://localhost:3000/d/osprey-recorded?var-session=test&from=1&to=2'), \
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
        self.assertIn(('dashboard_url', 'http://localhost:3000/d/osprey-recorded?var-session=test&from=1&to=2'),
                      list(controller.events.queue))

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
        self.assertIn(('services', 'Unavailable'), events)
        self.assertFalse(any(kind == 'dashboard_url' for kind, value in events))

    def test_recorded_dashboard_during_capture_does_not_block_or_change_capture(self):
        controller = launcher.SessionController(ROOT)
        controller.active = True
        receiver = controller.process = object()
        capture_worker = controller.worker = object()
        waiting, release = threading.Event(), threading.Event()
        def resolve(root):
            waiting.set()
            release.wait(3)
            return 'http://localhost:3000/d/osprey-recorded?var-session=old&from=1&to=2'
        with patch.object(launcher, 'latest_recorded_url', side_effect=resolve), \
             patch.object(launcher, 'check_port') as port, \
             patch.object(launcher, 'command') as command:
            try:
                controller.open_dashboard('recorded')
                self.assertTrue(waiting.wait(1))
                self.assertTrue(controller.dashboard_worker.is_alive())
                self.assertTrue(controller.active)
                self.assertIs(controller.process, receiver)
                self.assertIs(controller.worker, capture_worker)
                self.assertFalse(controller.cancel.is_set())
                port.assert_not_called()
                command.assert_not_called()
            finally:
                release.set()
                controller.dashboard_worker.join(3)
        self.assertIn(('dashboard_url', 'http://localhost:3000/d/osprey-recorded?var-session=old&from=1&to=2'),
                      list(controller.events.queue))

    def test_recorded_query_failure_warns_and_keeps_catalog_accessible(self):
        controller = launcher.SessionController(ROOT)
        with patch.object(launcher, 'latest_recorded_url', side_effect=OSError('connection unavailable')):
            controller.open_dashboard('recorded')
            controller.dashboard_worker.join(3)
        events = list(controller.events.queue)
        self.assertTrue(any(kind == 'warning' and 'Saved runs' in value for kind, value in events))
        self.assertIn(('dashboard_url', launcher.RECORDED_DASHBOARD), events)
        self.assertFalse(any(kind in ('error', 'state') for kind, value in events))

    def test_live_dashboard_link_does_not_query_recorded_runs(self):
        controller = launcher.SessionController(ROOT)
        with patch.object(launcher, 'latest_recorded_url') as query:
            controller.open_dashboard('live')
            controller.dashboard_worker.join(3)
            query.assert_not_called()
        self.assertIn(('dashboard_url', launcher.LIVE_DASHBOARD), list(controller.events.queue))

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
        with patch.object(launcher, 'os', SimpleNamespace(name='posix')), \
             patch('serial.tools.list_ports.comports', return_value=[SimpleNamespace(device='/dev/cu.test')]), \
             patch.object(launcher.shutil, 'which', return_value='/usr/sbin/lsof'), \
             patch.object(launcher, 'command', return_value=result), patch('serial.Serial') as serial:
            with self.assertRaisesRegex(launcher.SetupError, 'in use'):
                launcher.check_port('/dev/cu.test', 115200)
            serial.assert_not_called()

    def test_windows_busy_port_closes_exclusive_probe(self):
        with patch.object(launcher, 'os', SimpleNamespace(name='nt')), \
             patch('serial.tools.list_ports.comports', return_value=[SimpleNamespace(device='COM5')]), \
             patch('serial.Serial') as serial:
            probe = serial.return_value
            probe.open.side_effect = OSError('Access denied')
            with self.assertRaisesRegex(launcher.SetupError, 'in use'):
                launcher.check_port('COM5', 115200)
            self.assertEqual(probe.port, 'COM5')
            self.assertFalse(probe.dtr)
            self.assertFalse(probe.rts)
            probe.close.assert_called_once()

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
        self.assertIn(('docker', 'Unavailable'), list(controller.events.queue))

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

    def test_cancel_during_docker_check_leaves_receiver_alone(self):
        controller = launcher.SessionController(ROOT)
        def cancel_check(root):
            controller.stop()
            return 'docker'
        with patch.object(launcher, 'check_docker', side_effect=cancel_check), \
             patch.object(launcher, 'check_port') as port, patch.object(controller, '_start_services') as services:
            controller.start('COM5', 115200, 'shop', 'no-driver')
            controller.worker.join(3)
        port.assert_not_called()
        services.assert_not_called()
        events = list(controller.events.queue)
        self.assertIn(('status', 'Operation cancelled.'), events)
        self.assertEqual(events[-1], ('state', 'idle'))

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
