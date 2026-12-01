import contextlib
import io
import json
from pathlib import Path
import queue
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live.channel_health import ChannelHealth
from osprey_telemetry.live.can3 import CHANNELS
from osprey_telemetry.live.usb_receiver import collect, make_point


class ChannelHealthTests(unittest.TestCase):
    def test_counts_rate_age_and_signed_raw(self):
        now = [0.0]
        health = ChannelHealth(clock=lambda: now[0])
        self.assertEqual(len(health.snapshot()), 27)
        point = make_point('{"can_id":34,"data":"ffdb"}', 123, 'test', 'usb', 'test')
        for timestamp in (1, 2, 3, 4, 5):
            now[0] = timestamp
            health.observe(point)
        row = next(r for r in health.snapshot() if r['can_id'] == 34)
        self.assertEqual((row['count'], row['hz'], row['age'], row['raw']), (5, 1.0, 0.0, [65499, -37]))
        now[0] = 8
        row = next(r for r in health.snapshot() if r['can_id'] == 34)
        self.assertGreater(row['age'], health.stale_after)
        self.assertEqual(row['hz'], 0.4)
        now[0] = 11
        row = next(r for r in health.snapshot() if r['can_id'] == 34)
        self.assertEqual((row['hz'], row['count']), (0, 5))
        unseen = next(r for r in health.snapshot() if r['can_id'] == 1)
        self.assertIsNone(unseen['age'])
        self.assertIsNone(unseen['raw'])

    def test_legacy_messages_do_not_invent_can_channels(self):
        health = ChannelHealth()
        health.observe(make_point('Brake Pressure: 1 | Throttle: 10%', 1, 'test', 'usb', 'test'))
        self.assertTrue(all(row['count'] == 0 for row in health.snapshot()))

    def test_all_channels_report_even_when_upload_queue_is_full(self):
        args = SimpleNamespace(simulate=True, protocol='can3', samples=54, rate=100000,
                               device='test', source='simulation', session='health-test',
                               channel_health=True, local_only=False)
        stats = dict(received=0, invalid=0, dropped=0, written=0)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch('osprey_telemetry.live.usb_receiver.LOG.error'):
            collect(args, queue.Queue(maxsize=1), threading.Event(), stats)
        reports = [json.loads(line.split(' ', 1)[1]) for line in output.getvalue().splitlines()]
        self.assertEqual({r['can_id'] for r in reports[-1]}, set(CHANNELS))
        self.assertTrue(all(row['count'] == 2 for row in reports[-1]))
        self.assertTrue(all(row['count'] == 0 for row in reports[0]))
        self.assertEqual(stats['received'], 54)
        self.assertEqual(stats['dropped'], 53)
