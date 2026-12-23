"""Analytical, read-only Flux checks for complete-run statistics.

Set OSPREY_INFLUX_TESTS=1 to evaluate the dashboard's actual query against
local InfluxDB. Fixtures use array.from; no telemetry or test data is written.
"""
import csv
import io
import json
import os
from pathlib import Path
import re
import sys
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


@unittest.skipUnless(os.getenv('OSPREY_INFLUX_TESTS') == '1', 'requires local InfluxDB')
class RunSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from osprey_telemetry.live.usb_receiver import load_env
        load_env(ROOT / '.env')
        dashboard = json.loads((ROOT / 'config/grafana/dashboards/recorded-runs.json').read_text())
        cls.flux = next(panel for panel in dashboard['panels'] if panel['id'] == 2100)['targets'][0]['query']

    @staticmethod
    def frame(can_id, value, *, session='summary-test', source='simulation', second=0):
        """Each frame stores four raw fields but represents just one sample."""
        unsigned = value & 0xFFFF
        fields = {'unsigned_be': unsigned,
                  'signed_be': unsigned if unsigned < 32768 else unsigned - 65536,
                  'byte_0': unsigned >> 8, 'byte_1': unsigned & 0xFF}
        return [dict(_time=f'2000-01-01T00:{second // 60:02}:{second % 60:02}Z',
                     _measurement='can3_raw', source=source, session=session,
                     can_id=str(can_id), _field=field, _value=reading)
                for field, reading in fields.items()]

    def query(self, frames, *, encoding='signed_be', session='summary-test', origin='simulation'):
        rows = ',\n'.join('{' + ', '.join(
            key + ': ' + (f'time(v: {json.dumps(value)})' if key == '_time' else json.dumps(value))
            for key, value in row.items()) + '}' for row in frames)
        flux = re.sub(r'recorded = from\(bucket: v.defaultBucket\)\n  \|> range\(start: -365d\)',
                      lambda _: 'recorded = array.from(rows: [\n' + rows + '\n])', self.flux, count=1)
        self.assertNotEqual(flux, self.flux, 'fixture must replace only the database scan')
        flux = flux.replace('${encoding}', encoding).replace('${origin}', origin)
        flux = flux.replace('${session:regex}', re.escape(session)).replace('${session:doublequote}', json.dumps(session))
        # The graph is zoomed into the final second. The fixture's earlier
        # readings must still contribute to full-run statistics.
        variables = ('option v = {defaultBucket: "unused", timeRangeStart: '
                     '2000-01-01T00:00:59Z, timeRangeStop: 2000-01-01T00:01:00Z, '
                     'windowPeriod: 30s}\n')
        flux = flux.replace('channelInfo =', variables + 'channelInfo =', 1)
        request = Request(os.getenv('INFLUX_URL', 'http://127.0.0.1:8086').rstrip('/') +
                          '/api/v2/query?' + urlencode({'org': os.getenv('INFLUX_ORG', 'osprey-racing')}),
                          data=flux.encode(), headers={'Content-Type': 'application/vnd.flux',
                          'Accept': 'application/csv', 'Authorization': 'Token ' + os.environ['INFLUX_DB_API_TOKEN']})
        try:
            with urlopen(request, timeout=30) as response:
                result = response.read().decode()
        except HTTPError as error:
            self.fail(error.read().decode())
        records = list(csv.DictReader(io.StringIO(result)))
        self.assertEqual(len(records), 27)
        return {row['can_id']: row for row in records}

    def test_full_run_mean_counts_every_frame_once_with_no_zero_padding(self):
        frames = (self.frame(2, 100, second=0) + self.frame(2, 200, second=10) +
                  self.frame(2, 1000, second=59))
        summary = self.query(frames)
        brake = summary['0x002']
        self.assertEqual(int(brake['samples']), 3)
        self.assertAlmostEqual(float(brake['minimum']), 10)
        self.assertAlmostEqual(float(brake['maximum']), 100)
        self.assertAlmostEqual(float(brake['average']), 130 / 3)
        self.assertEqual(brake['unit'], 'psi')
        self.assertEqual(brake['calibration'], 'provisional')
        self.assertEqual(brake['data'], 'Recorded')

    def test_lot_18_pressure_scales(self):
        summary = self.query(self.frame(4, 3134) + self.frame(6, 3303))
        for channel, expected in [('0x004', 31.34), ('0x006', 33.03)]:
            self.assertAlmostEqual(float(summary[channel]['maximum']), expected)
            self.assertEqual(summary[channel]['unit'], 'psi')
            self.assertEqual(summary[channel]['calibration'], 'range-based')

    def test_unsigned_battery_signed_dynamics_and_celsius_are_independent(self):
        summary = self.query(self.frame(1, 65535) + self.frame(18, -100) +
                             self.frame(18, 50, second=59) + self.frame(7, 900) +
                             self.frame(7, 1030, second=30) + self.frame(7, 950, second=59))
        battery = summary['0x001']
        self.assertEqual(battery['unit'], 'V')
        self.assertAlmostEqual(float(battery['minimum']), 655.35)
        lateral = summary['0x012']
        self.assertEqual(lateral['unit'], 'G')
        self.assertAlmostEqual(float(lateral['minimum']), -1)
        self.assertAlmostEqual(float(lateral['maximum']), 0.5)
        self.assertAlmostEqual(float(lateral['average']), -0.25)
        oil = summary['0x007']
        self.assertEqual(oil['unit'], '°C')
        self.assertAlmostEqual(float(oil['minimum']), 90)
        self.assertAlmostEqual(float(oil['maximum']), 103)
        self.assertAlmostEqual(float(oil['average']), 96)

    def test_missing_channels_are_null_while_recorded_zero_is_a_real_value(self):
        summary = self.query(self.frame(5, 0))
        absent = summary['0x006']
        self.assertEqual(absent['data'], 'No data')
        self.assertEqual(int(absent['samples']), 0)
        for column in ('minimum', 'average', 'maximum'):
            self.assertEqual(absent[column], '')
            self.assertEqual(float(summary['0x005'][column]), 0)
        self.assertEqual(summary['0x005']['data'], 'Recorded')
        self.assertEqual(summary['0x005']['unit'], '°C')

    def test_no_matching_session_still_lists_all_channels_without_values(self):
        summary = self.query(self.frame(8, 9500, session='different-run'))
        self.assertTrue(all(row['data'] == 'No data' for row in summary.values()))
        self.assertTrue(all(int(row['samples']) == 0 for row in summary.values()))
        self.assertTrue(all(row[column] == '' for row in summary.values()
                            for column in ('minimum', 'average', 'maximum')))

    def test_unscaled_channels_respect_encoding_but_calibrated_channels_stay_signed(self):
        frames = (self.frame(8, -1) + self.frame(17, -2) +
                  self.frame(35, -3) + self.frame(19, -100))
        signed = self.query(frames)
        unsigned = self.query(frames, encoding='unsigned_be')
        for can_id, negative in [('0x008', -1), ('0x011', -2), ('0x023', -3)]:
            self.assertEqual(float(signed[can_id]['minimum']), negative)
            self.assertEqual(float(unsigned[can_id]['minimum']), 65536 + negative)
            self.assertEqual(unsigned[can_id]['unit'], 'raw counts')
            self.assertEqual(unsigned[can_id]['calibration'], 'scaling pending')
        self.assertEqual(float(unsigned['0x013']['minimum']), -1)

    def test_other_sessions_and_sources_cannot_pollute_the_selected_run(self):
        frames = (self.frame(2, 100) + self.frame(2, 1000, session='summary-test-extra') +
                  self.frame(2, 2000, source='unrelated') + self.frame(2, 2500, source='usb') +
                  self.frame(2, 3000, session='different'))
        summary = self.query(frames)
        self.assertEqual(int(summary['0x002']['samples']), 1)
        self.assertEqual(float(summary['0x002']['average']), 10)

    def test_original_run_name_alias_keeps_historical_statistics_available(self):
        frames = (self.frame(16, 946, session='can3-all-live-20261111', source='usb') +
                  self.frame(16, 5000, session='other', source='usb'))
        summary = self.query(frames, session='2026-11-11__17-11-50__shop__no-driver', origin='usb')
        self.assertEqual(int(summary['0x010']['samples']), 1)
        self.assertAlmostEqual(float(summary['0x010']['average']), 9.46)


if __name__ == '__main__':
    unittest.main()
