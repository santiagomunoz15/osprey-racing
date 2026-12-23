"""Exercise the actual Tk widgets and event queue without a receiver or Docker."""
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

try:
    import tkinter as tk
except ImportError:
    tk = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from osprey_telemetry.live.can3 import CHANNELS
from osprey_telemetry.live.recording import Recording
from osprey_telemetry.live.usb_receiver import make_point


@unittest.skipIf(tk is None, 'Tk is not installed')
class DesktopTests(unittest.TestCase):
    def setUp(self):
        from osprey_telemetry.live.desktop import TelemetryApp
        try:
            self.window = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f'Tk display unavailable: {error}')
        self.window.withdraw()
        self.addCleanup(self.destroy_window)
        ports = [SimpleNamespace(device='COM5', description='Ground receiver'),
                 SimpleNamespace(device='COM6', description='Bluetooth')]
        with patch('serial.tools.list_ports.comports', return_value=ports), \
             patch.object(self.window, 'iconphoto', wraps=self.window.iconphoto) as icon:
            self.app = TelemetryApp(self.window, ROOT)
        self.assertEqual([image.width() for image in icon.call_args.args[1:]], [224, 64, 32, 16])
        self.window.update_idletasks()

    def destroy_window(self):
        for timer in self.window.tk.call('after', 'info'):
            self.window.after_cancel(timer)
        self.window.destroy()

    def wait_for_review(self):
        deadline = time.monotonic() + 5
        while self.app.review_busy and time.monotonic() < deadline:
            self.window.update()
            time.sleep(0.01)
        self.assertFalse(self.app.review_busy)

    def test_pixel_readouts_replace_images_during_capture(self):
        app = self.app
        self.assertGreater(app.circuit.width(), 0)
        app.handle_event('state', 'recording')
        self.assertEqual(app.state_label['text'], 'RECORDING')
        initial = len(self.window.image_names())
        for i in range(20):
            app.elapsed.set(f'01:00:{i:02d}')
            app.handle_event('log', f'Received={i} written={i} invalid={i} dropped=0')
        self.assertEqual(app.counts['received'].get(), '19')
        # A long run must not retain a bitmap for every distinct timer or counter value.
        self.assertLessEqual(len(self.window.image_names()), initial)

    def test_setup_validates_names_and_switches_controls_during_capture(self):
        app = self.app
        self.assertEqual(len(app.tabs.tabs()), 4)
        self.assertEqual(list(app.devices.values()), ['COM5'])
        app.location.set('invalid name')
        app.action.invoke()
        self.assertEqual(app.phase, 'idle')
        self.assertIn('hyphens', app.status['text'])
        app.location.set('track')
        self.assertTrue(app.preview.get().endswith('__track__no-driver'))
        with patch.object(app.controller, 'start') as start:
            app.action.invoke()
            start.assert_called_once_with('COM5', 115200, 'track', 'no-driver')
        self.assertEqual(app.action['text'], 'Cancel')
        self.assertTrue(app.ports.instate(['disabled']))
        app.handle_event('state', 'recording')
        self.assertIn('Stop & save', app.action['text'])
        with patch.object(app.controller, 'open_dashboard') as open_dashboard:
            app.dashboards[1].invoke()
            open_dashboard.assert_called_once_with('recorded')
        with patch.object(app.controller, 'stop') as stop:
            app.tabs.select(1)
            app.action.invoke()
            stop.assert_called_once()
        app.handle_event('state', 'stopping')
        self.assertTrue(app.action.instate(['disabled']))
        app.handle_event('state', 'idle')
        self.assertTrue(app.ports.instate(['readonly', '!disabled']))

    def test_live_counts_filter_staleness_disconnect_and_final_snapshot(self):
        app = self.app
        app.handle_event('state', 'recording')
        app.handle_event('log', 'USB connected: COM5 at 115200 baud')
        row = dict(can_id=34, count=17, raw=[65499, -37], age=0, hz=10)
        app.handle_event('log', 'CHANNEL_HEALTH ' + json.dumps([row]))
        self.assertEqual(app.receiving.get(), f'1 / {len(CHANNELS)}')
        self.assertNotIn('CHANNEL_HEALTH', app.log.output.get('1.0', 'end'))
        app.filter.set('throttle')
        table = app.channel_table
        self.assertEqual(table.get_children(), ('34',))
        self.assertEqual(table.set('34', 'raw'), '65499 / -37')
        app.health_at -= 6
        app.render_health()
        self.assertEqual(table.set('34', 'state'), 'Stale')
        self.assertEqual(table.set('34', 'hz'), '0.0')
        app.filter.set('')
        self.assertEqual(len(table.get_children()), len(CHANNELS))
        app.handle_event('log', 'USB unavailable; reconnecting in 2 seconds')
        app.handle_event('log', 'Received=17 written=16 invalid=2 dropped=1')
        self.assertEqual([v.get() for v in app.counts.values()], ['17', '16', '2', '1'])
        self.assertIn('disconnected', app.status['text'])
        app.handle_event('state', 'idle')
        self.assertEqual(table.set('34', 'count'), '17')
        self.assertEqual(table.set('34', 'state'), 'Stopped')

    def test_upload_queue_add_remove_cancel_and_retry(self):
        app = self.app
        table = app.upload_table
        a, b, c = (str(Path(folder) / 'test run.jsonl') for folder in ('drive', 'local', 'other'))
        self.assertTrue(app.upload.instate(['disabled']))
        with patch('tkinter.filedialog.askopenfilenames', side_effect=[(a, b), (), (a, c)]):
            app.choose_upload.invoke()
            app.choose_upload.invoke()
            app.choose_upload.invoke()
        self.assertEqual(table.get_children(), (a, b, c))
        table.selection_set(c)
        self.window.update()
        self.assertEqual(app.upload_log.path.get(), c)
        app.remove_upload.invoke()
        self.assertEqual(table.get_children(), (a, b))
        with patch.object(app.controller, 'upload_recordings') as upload:
            app.upload.invoke()
            upload.assert_called_once_with((a, b))
        app.handle_event('state', 'uploading')
        for widget in (app.upload, app.choose_upload, app.remove_upload, app.clear_upload):
            self.assertTrue(widget.instate(['disabled']))
        self.assertEqual(app.action['text'], 'Cancel')
        app.handle_event('upload_file', (a, 'Uploading'))
        app.handle_event('upload_file', (a, 'Complete'))
        app.handle_event('upload_file', (b, 'Failed'))
        self.assertIn('1 / 2 complete', app.upload_progress.get())
        self.assertIn('1 failed', app.upload_progress.get())
        app.handle_event('upload_log', 'Validated 3 measurements.')
        self.assertIn('Validated', app.upload_log.output.get('1.0', 'end'))
        app.handle_event('state', 'idle')
        self.assertEqual(app.upload['text'], 'Retry unfinished')
        with patch.object(app.controller, 'upload_recordings') as retry:
            app.upload.invoke()
            retry.assert_called_once_with((b,))
        self.assertEqual(table.set(a, 'state'), 'Complete')
        self.assertEqual(table.set(b, 'state'), 'Queued')
        app.handle_event('upload_file', (b, 'Complete'))
        app.handle_event('state', 'idle')
        self.assertTrue(app.upload.instate(['disabled']))
        app.clear_upload.invoke()
        self.assertEqual(table.get_children(), ())

    def test_single_upload_and_quality_use_separate_pickers(self):
        app = self.app
        with patch('tkinter.filedialog.askopenfilenames', return_value=('drive run.jsonl',)), \
             patch('tkinter.filedialog.askopenfilename', return_value='check.jsonl'), \
             patch.object(app, 'analyze_quality') as analyze, \
             patch.object(app.controller, 'upload_recordings') as upload:
            app.choose_upload.invoke()
            app.choose_quality.invoke()
            analyze.assert_called_once_with('check.jsonl')
            app.upload.invoke()
            upload.assert_called_once_with(('drive run.jsonl',))
        app.handle_event('upload_file', ('drive run.jsonl', 'Cancelled'))
        app.handle_event('state', 'idle')
        self.assertEqual(app.upload['text'], 'Retry unfinished')

    def test_closed_recording_summary_html_and_corrupt_file(self):
        app = self.app
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'run.jsonl'
            metadata = dict(session='test-run', device='test', source='simulation')
            recording = Recording(path, metadata)
            raw = '{"can_id": 1, "data": "0000"}'
            recording.append(dict(type='sample', timestamp_ns=1, raw=raw,
                                  point=make_point(raw, 1, **metadata)))
            recording.close()
            app.handle_event('recording_closed', str(path))
            self.wait_for_review()
            self.assertIn('1 of 27', app.details.get())
            self.assertEqual(len(app.quality_table.get_children()), len(CHANNELS))
            self.assertTrue(app.save_report.instate(['!disabled']))
            target = Path(folder) / 'report.html'
            with patch('tkinter.filedialog.asksaveasfilename', return_value=str(target)):
                app.save_report.invoke()
            self.wait_for_review()
            self.assertIn('test-run', target.read_text(encoding='utf-8'))
            path.write_text('invalid')
            app.analyze_quality(str(path))
            self.wait_for_review()
            self.assertFalse(app.quality_table.get_children())
            self.assertTrue(app.save_report.instate(['disabled']))
            self.assertIn('Could not analyze', app.quality_status.get())
