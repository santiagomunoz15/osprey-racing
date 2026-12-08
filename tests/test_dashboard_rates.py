"""Read-only Flux integration checks; opt in with OSPREY_INFLUX_TESTS=1."""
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
class DashboardRateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from osprey_telemetry.live.usb_receiver import load_env
        load_env(ROOT / '.env')
        cls.dashboards = [json.loads((ROOT / 'config/grafana/dashboards' / name).read_text())
                          for name in ('can3.json', 'recorded-runs.json')]

    def query(self, flux):
        variables = ('option v = {defaultBucket: ' + json.dumps(os.getenv('INFLUX_BUCKET', 'telemetry-test')) +
                     ', timeRangeStart: 2000-01-01T00:00:00Z, timeRangeStop: 2000-01-01T00:01:00Z, windowPeriod: 1s}\n')
        flux = flux.replace('rateEnd = now()', 'rateEnd = v.timeRangeStop')
        flux = flux.replace('rateEnd =', variables + 'rateEnd =', 1)
        flux = flux.replace('${encoding}', 'signed_be').replace('${source}', 'usb').replace('${session:regex}', '__rate_test_missing_session__').replace('${session:doublequote}', '"__rate_test_missing_session__"')
        request = Request(os.getenv('INFLUX_URL', 'http://127.0.0.1:8086').rstrip('/') +
                          '/api/v2/query?' + urlencode({'org': os.getenv('INFLUX_ORG', 'osprey-racing')}),
                          data=flux.encode(), headers={'Content-Type': 'application/vnd.flux',
                          'Accept': 'application/csv', 'Authorization': 'Token ' + os.environ['INFLUX_DB_API_TOKEN']})
        try:
            with urlopen(request, timeout=20) as response:
                text = response.read().decode()
        except HTTPError as error:
            self.fail(error.read().decode())
        return list(csv.DictReader(io.StringIO(text)))

    def base_query(self):
        return next(p for p in self.dashboards[0]['panels'] if p['id'] == 3)['targets'][0]['query']

    def recent_fixture(self, flux, ages):
        rows = ','.join('{_time: date.sub(d: ' + str(age) + 'ms, from: rateEnd), frames: 1}' for age in ages)
        return re.sub(r'recent = .*?\nhealth =', 'recent = array.from(rows: [' + rows + '])\nhealth =', flux, flags=re.S)

    def test_every_sensor_query_has_a_missing_data_legend_without_a_fake_value(self):
        for dashboard in self.dashboards:
            for panel in dashboard['panels']:
                if panel['type'] != 'timeseries':
                    continue
                for target in panel['targets']:
                    with self.subTest(dashboard=dashboard['uid'], panel=panel['id'], ref=target['refId']):
                        rows = self.query(target['query'])
                        self.assertEqual(len(rows), 1)
                        self.assertEqual(rows[0]['receive_rate'], '0 Hz · No data')
                        self.assertEqual(rows[0]['_value'], '')

    def test_constant_sensor_values_still_count_as_ten_hz(self):
        query = self.recent_fixture(self.base_query(), range(100, 5001, 100))
        query = re.sub(r'plot = .*?\n// A null', 'plot = array.from(rows: [{_time: v.timeRangeStart, _value: 42.0, receive_rate: rateLabel}])\n// A null', query, flags=re.S)
        rows = self.query(query)
        self.assertTrue(all(row['receive_rate'] == '10 Hz' for row in rows))
        self.assertEqual([float(row['_value']) for row in rows if row['_value']], [42.0])

    def test_fractional_rate(self):
        rows = self.query(self.recent_fixture(self.base_query(), [100, 200, 300]))
        self.assertEqual(rows[0]['receive_rate'], '0.6 Hz')

    def test_stale_channel_reports_zero_even_with_recent_frames(self):
        rows = self.query(self.recent_fixture(self.base_query(), [3000, 4000]))
        self.assertEqual(rows[0]['receive_rate'], '0 Hz · Stale')
