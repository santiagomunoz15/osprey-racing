"""Portable report preserves statistics, calibration and safe HTML."""
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live.recording import Recording
from osprey_telemetry.live.run_report import build_report
from osprey_telemetry.live.usb_receiver import make_point


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None
    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
        elif tag == 'td':
            self.cell = ''
    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data
    def handle_endtag(self, tag):
        if tag == 'td':
            self.row.append(self.cell)
            self.cell = None
        elif tag == 'tr' and self.row:
            self.rows.append(self.row)
            self.row = None


class RunReportTests(unittest.TestCase):
    def test_export_scales_samples_and_labels_missing_and_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.jsonl'
            meta = {'session': 'test<script>alert(1)</script>', 'device': 'receiver', 'source': 'usb'}
            recording = Recording(path, meta)
            for index, (cid, raw_value) in enumerate([(2, 100), (2, 200), (2, 1000), (1, 65535), (8, -1)]):
                stamp = (index + 1) * 1_000_000_000
                raw = json.dumps({'can_id': cid, 'data': (raw_value & 0xffff).to_bytes(2, 'big').hex()})
                recording.append({'type': 'sample', 'timestamp_ns': stamp, 'raw': raw,
                                  'point': make_point(raw, stamp, **meta)})
            recording.close()
            report = build_report(path)
            self.assertNotIn('<script>', report)
            self.assertIn('&lt;script&gt;', report)
            self.assertIn('Channels seen', report)
            self.assertIn('do not measure packet loss', report)
            parser = TableParser()
            parser.feed(report)
            rows = {row[0]: row for row in parser.rows}
            self.assertEqual(len(rows), 27)
            self.assertEqual(rows['0x002'][3:7], ['10.0', '43.3', '100.0', '3'])
            self.assertEqual(rows['0x001'][3], '655.35')  # Battery uses unsigned data.
            self.assertEqual(rows['0x008'][2:5], ['raw counts (signed)', '-1', '-1'])
            self.assertEqual(rows['0x003'][3:7], ['—', '—', '—', '0'])
            self.assertEqual(rows['0x020'][-1], 'rear calibration pending')

    def test_corrupt_file_does_not_generate_report(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'broken.jsonl'
            path.write_text('{broken')
            with self.assertRaises(ValueError):
                build_report(path)

    def test_threshold_observations_report_samples_and_unknown_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.jsonl'
            meta = {'session': 'run', 'device': 'receiver', 'source': 'simulation'}
            recording = Recording(path, meta)
            for index, raw_value in enumerate((990, 1000, 1100)):
                stamp = (index + 1) * 1_000_000_000
                raw = json.dumps({'can_id': 5, 'data': raw_value.to_bytes(2, 'big').hex()})
                recording.append({'type': 'sample', 'timestamp_ns': stamp, 'raw': raw,
                                  'point': make_point(raw, stamp, **meta)})
            recording.close()
            rules = Path(directory) / 'rules.json'
            rules.write_text(json.dumps({'groups': [{'rules': [
                {'title': 'Coolant ≥ 100', 'data': [
                    {'refId': 'A', 'model': {'query': 'r.can_id == "5" and r._field == "signed_be"; float(v: r._value) * 0.1'}},
                    {'refId': 'C', 'model': {'expression': '$B >= 100'}}]},
                {'title': 'Unsupported', 'data': []}]}]}))
            with patch('osprey_telemetry.live.run_report._RULES', rules):
                report = build_report(path)
            self.assertIn('2 samples at or above threshold', report)
            self.assertIn('Not evaluated (paused or unsupported rule)', report)
            self.assertIn('not a history of Grafana alert firings', report)


if __name__ == '__main__':
    unittest.main()
