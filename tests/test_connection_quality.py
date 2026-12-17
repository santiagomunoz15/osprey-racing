"""Connection summaries use completed recordings and observed receive times."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live.connection_quality import format_connection, summarize_connection
from osprey_telemetry.live.recording import Recording
from osprey_telemetry.live.usb_receiver import make_point


class ConnectionQualityTests(unittest.TestCase):
    def write_recording(self, path, samples):
        metadata = {'session': 'test-run', 'device': 'receiver', 'source': 'usb'}
        recording = Recording(path, metadata)
        try:
            for seconds, cid in samples:
                timestamp = int(seconds * 1_000_000_000)
                raw = json.dumps({'can_id': cid, 'data': '0000'})
                recording.append({'type': 'sample', 'timestamp_ns': timestamp, 'raw': raw,
                                  'point': make_point(raw, timestamp, **metadata)})
        finally:
            recording.close()

    def test_rates_gaps_and_missing_channels_use_whole_observed_span(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'run.jsonl'
            self.write_recording(path, [(1, 1), (2, 2), (3, 1), (6, 1), (7, 2)])
            result = summarize_connection(path)
            self.assertEqual(result['duration_seconds'], 6)
            one, two, missing = (result['channels'][cid] for cid in (1, 2, 3))
            self.assertEqual(one['count'], 3)
            self.assertEqual(one['rate_hz'], 0.5)
            self.assertEqual(one['gaps'], 1)  # Exactly 2 seconds is not stale.
            self.assertEqual(one['longest_seconds'], 3)
            self.assertEqual(two['gaps'], 1)
            self.assertEqual(two['longest_seconds'], 5)
            self.assertIsNone(missing['rate_hz'])
            self.assertIsNone(missing['gaps'])
            rendered = format_connection(result)
            self.assertIn('Channels seen: 2/27', rendered)
            self.assertIn('No data', rendered)
            self.assertIn('do not measure radio packet loss', rendered)

    def test_edges_count_as_silence_and_single_sample_has_no_rate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'run.jsonl'
            self.write_recording(path, [(1, 1), (4, 2), (7, 1)])
            channel = summarize_connection(path)['channels'][2]
            self.assertEqual(channel['gaps'], 2)
            self.assertEqual(channel['longest_seconds'], 3)
            self.write_recording(Path(directory) / 'single.jsonl', [(1, 1)])
            single = summarize_connection(Path(directory) / 'single.jsonl')
            self.assertIsNone(single['channels'][1]['rate_hz'])

    def test_corrupt_or_non_can3_recording_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'run.jsonl'
            self.write_recording(path, [(1, 1)])
            with path.open('a') as target:
                target.write('{broken')
            with self.assertRaises(ValueError):
                summarize_connection(path)
            empty = Path(directory) / 'empty.jsonl'
            self.write_recording(empty, [])
            with self.assertRaisesRegex(ValueError, 'no valid CAN3'):
                summarize_connection(empty)


if __name__ == '__main__':
    unittest.main()
