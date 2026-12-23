"""Check the generated demo as a recording that existing tools can replay."""
from collections import defaultdict
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live.recording import read_points
from osprey_telemetry.live.simulated_lap import generate_recording


class SimulatedLapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.path = Path(cls.directory.name) / 'simulated-lap.jsonl'
        cls.start = 1_700_000_000_000_000_000
        cls.count = generate_recording(cls.path, 'threshold-test__simulation', cls.start)
        with cls.path.open() as recording:
            cls.header = json.loads(next(recording))
            cls.samples = [json.loads(line) for line in recording]
        cls.channels = defaultdict(list)
        for sample in cls.samples:
            frame = json.loads(sample['raw'])
            cls.channels[frame['can_id']].append(sample)

    @staticmethod
    def raw(sample, signed=True):
        payload = bytes.fromhex(json.loads(sample['raw'])['data'])
        return int.from_bytes(payload, 'big', signed=signed)

    @classmethod
    def at(cls, can_id, seconds):
        return cls.channels[can_id][round(seconds * 10)]

    def test_complete_two_minute_run_replays_without_changes(self):
        expected_ids = {int(value, 16) for value in (
            '001', '002', '003', '004', '005', '006', '007', '008', '009',
            '010', '011', '012', '013', '014', '015', '016', '017', '018',
            '019', '020', '021', '022', '023', '024', '025', '026', '027')}
        self.assertEqual(set(self.channels), expected_ids)
        self.assertEqual(self.count, 27 * 1_200)
        self.assertEqual(len(self.samples), self.count)
        self.assertEqual(list(read_points(self.path)), [row['point'] for row in self.samples])
        timestamps = [row['timestamp_ns'] for row in self.samples]
        self.assertEqual(timestamps[0], self.start)
        self.assertTrue(all(first < second for first, second in zip(timestamps, timestamps[1:])))
        self.assertLess(timestamps[-1], self.start + 120_000_000_000)
        self.assertGreaterEqual(timestamps[-1], self.start + 119_900_000_000)
        for can_id, samples in self.channels.items():
            with self.subTest(can_id=hex(can_id)):
                self.assertEqual(len(samples), 1_200)
                self.assertTrue(all(second['timestamp_ns'] - first['timestamp_ns'] == 100_000_000
                                    for first, second in zip(samples, samples[1:])))

    def test_recording_is_identified_as_synthetic(self):
        self.assertEqual(self.header['type'], 'session')
        self.assertEqual(self.header['version'], 1)
        self.assertEqual(self.header['source'], 'simulation')
        self.assertIs(self.header['synthetic'], True)
        self.assertIn('simulation', self.header['session'])
        self.assertEqual(self.header['duration_seconds'], 120)
        self.assertEqual(self.header['sample_rate_hz'], 10)
        self.assertEqual(self.header['end_ns'] - self.header['start_ns'], 120_000_000_000)
        self.assertTrue(all(',source=simulation,' in row['point'] for row in self.samples))

    def test_payloads_fit_can_frames_and_have_finite_values(self):
        for sample in self.samples:
            frame = json.loads(sample['raw'])
            payload = bytes.fromhex(frame['data'])
            self.assertEqual(len(payload), 2)
            self.assertTrue(math.isfinite(self.raw(sample)))
            self.assertGreaterEqual(self.raw(sample), -32_768)
            self.assertLessEqual(self.raw(sample), 32_767)
            self.assertEqual(sample['type'], 'sample')
            self.assertIsNotNone(sample['point'])

    def test_known_values_decode_to_the_current_engineering_units(self):
        # Independent reference values catch a factor-of-ten error in the
        # payloads, which would otherwise still produce a valid recording.
        self.assertAlmostEqual(self.raw(self.at(0x001, 0), signed=False) / 100, 13.8)
        self.assertEqual(self.raw(self.at(0x004, 0)), 1205)
        self.assertEqual(self.raw(self.at(0x006, 0)), 4290)
        self.assertAlmostEqual(self.raw(self.at(0x005, 0)) / 10, 78.0)
        self.assertAlmostEqual(self.raw(self.at(0x007, 0)) / 10, 90.6)
        self.assertAlmostEqual(self.raw(self.at(0x018, 0)) / 100, 24.0)
        self.assertAlmostEqual(self.raw(self.at(0x022, 40)) / 10, 100.0)
        self.assertAlmostEqual(self.raw(self.at(0x024, 0)) / 10, 8.0)
        self.assertAlmostEqual(self.raw(self.at(0x012, 54)) / 100, -1.5)
        self.assertAlmostEqual(self.raw(self.at(0x014, 0)) / 100, 1.0)

    def test_signed_cornering_and_braking_are_preserved(self):
        self.assertLess(self.raw(self.at(0x012, 54)), 0)
        self.assertGreater(self.raw(self.at(0x012, 26.5)), 0)
        self.assertLess(self.raw(self.at(0x013, 48)), 0)
        self.assertLess(self.raw(self.at(0x023, 54)), 0)
        negative = self.at(0x012, 54)
        self.assertGreater(self.raw(negative, signed=False), 32_767)

    def test_rpm_has_a_visible_six_second_threshold_crossing(self):
        rpm = self.channels[0x008]
        self.assertTrue(all(self.raw(sample) == 9_500 for sample in rpm[400:461]))
        self.assertLess(self.raw(self.at(0x008, 30)), 9_000)
        self.assertLess(self.raw(self.at(0x008, 55)), 9_000)
        self.assertEqual(max(map(self.raw, rpm)), 9_500)
        self.assertGreaterEqual(sum(self.raw(sample) > 9_000 for sample in rpm), 60)

    def test_oil_crosses_100_celsius_and_returns_below_it(self):
        oil = self.channels[0x007]
        self.assertLess(self.raw(oil[0]) / 10, 100)
        self.assertGreater(self.raw(self.at(0x007, 78)) / 10, 100)
        self.assertGreater(self.raw(self.at(0x007, 94)) / 10, 100)
        self.assertLess(self.raw(oil[-1]) / 10, 100)
        self.assertAlmostEqual(max(map(self.raw, oil)) / 10, 103.3)

    def test_existing_recording_is_never_overwritten(self):
        path = Path(self.directory.name) / 'existing.jsonl'
        original = b'Existing recording must survive.\n'
        path.write_bytes(original)
        with self.assertRaises(FileExistsError):
            generate_recording(path, 'another__simulation', self.start)
        self.assertEqual(path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
