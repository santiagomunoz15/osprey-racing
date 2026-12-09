"""Live limit status and brief-peak checks; Flux fixtures never write telemetry."""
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
DASHBOARD = ROOT / 'config/grafana/dashboards/can3.json'


class LiveAlertPanelDefinitionTests(unittest.TestCase):
    def test_limit_cards_match_existing_graph_thresholds(self):
        panels = {panel['id']: panel for panel in json.loads(DASHBOARD.read_text())['panels']}
        for card_id, graph_id in ((1100, 8), (1101, 5), (1102, 6)):
            with self.subTest(card=card_id):
                card = panels[card_id]
                self.assertEqual(card['fieldConfig']['defaults']['thresholds']['steps'][-1],
                                 panels[graph_id]['fieldConfig']['defaults']['thresholds']['steps'][-1])
                null_mapping = card['fieldConfig']['defaults']['mappings'][0]['options']
                self.assertEqual(null_mapping['match'], 'null')
                self.assertEqual(null_mapping['result']['color'], 'yellow')
                self.assertIn('${source:text}', card['title'])

    def test_backend_list_stays_explicitly_scoped_to_real_receiver(self):
        panel = next(panel for panel in json.loads(DASHBOARD.read_text())['panels'] if panel['id'] == 1104)
        self.assertIn('USB receiver', panel['title'])
        self.assertEqual(panel['options']['alertInstanceLabelFilter'], '{telemetry="can3",source="usb"}')
        self.assertTrue(panel['options']['stateFilter']['noData'])
        self.assertTrue(panel['options']['stateFilter']['error'])
        # Grafana 13 reports NoData/Error instances under inactive parent rules.
        # Its alert-list first filters the parent state, so this must stay on
        # alongside the distinct NoData/Error instance filters above.
        self.assertTrue(panel['options']['stateFilter']['normal'])
        # Group actual instances, avoiding a misleading Normal parent heading
        # when the instance itself is NoData or Error.
        self.assertEqual(panel['options']['groupMode'], 'custom')
        self.assertEqual(panel['options']['groupBy'], ['alertname'])


@unittest.skipUnless(os.getenv('OSPREY_INFLUX_TESTS') == '1', 'requires local InfluxDB')
class LiveAlertPanelFluxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from osprey_telemetry.live.usb_receiver import load_env
        load_env(ROOT / '.env')
        cls.panels = {panel['id']: panel for panel in json.loads(DASHBOARD.read_text())['panels']}

    def query(self, panel_id, samples, source='usb'):
        """Evaluate the shipped query over in-memory samples at a fixed instant."""
        flux = self.panels[panel_id]['targets'][0]['query']
        # A filtered-out row keeps the empty fixture's column types well defined.
        fixtures = [(1000, '0', 0, 'usb', '__fixture__'), *samples]
        rows = ',\n'.join(
            '{_time: date.sub(d: ' + str(age) + 'ms, from: alertNow), '
            '_measurement: ' + json.dumps(measurement) + ', can_id: ' + json.dumps(channel) +
            ', source: ' + json.dumps(row_source) + ', _field: "signed_be", _value: ' + str(raw) + '}'
            for age, channel, raw, row_source, measurement in fixtures)
        flux = flux.replace('from(bucket: v.defaultBucket)', 'array.from(rows: [' + rows + '])', 1)
        if 'import "array"' not in flux:
            flux = 'import "array"\n' + flux
        flux = flux.replace('alertNow = now()', 'alertNow = 2000-01-01T00:01:00Z')
        flux = flux.replace('${source}', source)
        request = Request(os.getenv('INFLUX_URL', 'http://127.0.0.1:8086').rstrip('/') +
                          '/api/v2/query?' + urlencode({'org': os.getenv('INFLUX_ORG', 'osprey-racing')}),
                          data=flux.encode(), headers={'Content-Type': 'application/vnd.flux',
                          'Accept': 'application/csv', 'Authorization': 'Token ' + os.environ['INFLUX_DB_API_TOKEN']})
        try:
            with urlopen(request, timeout=20) as response:
                body = response.read().decode()
        except HTTPError as error:
            self.fail(error.read().decode())
        return list(csv.DictReader(io.StringIO(body)))

    def sample(self, age, channel, raw, source='usb'):
        return (age, str(channel), raw, source, 'can3_raw')

    def test_zero_is_a_fresh_value_instead_of_missing_data(self):
        for panel, channel in ((1100, 8), (1101, 5), (1102, 7)):
            with self.subTest(panel=panel):
                rows = self.query(panel, [self.sample(100, channel, 0)])
                self.assertEqual(len(rows), 1)
                self.assertEqual(float(rows[0]['_value']), 0.0)
                self.assertEqual(rows[0]['status'], 'Below high limit')

    def test_exact_high_limits_and_scaling(self):
        for panel, channel, raw, value in ((1100, 8, 9000, 9000), (1101, 5, 1000, 100), (1102, 7, 2120, 212)):
            with self.subTest(panel=panel):
                row = self.query(panel, [self.sample(100, channel, raw)])[0]
                self.assertEqual(float(row['_value']), value)
                self.assertEqual(row['status'], 'Above limit')
                below = self.query(panel, [self.sample(100, channel, raw - 1)])[0]
                self.assertEqual(below['status'], 'Below high limit')

    def test_missing_data_never_becomes_a_green_zero(self):
        row = self.query(1100, [])[0]
        self.assertEqual(row['status'], 'No data')
        self.assertEqual(row['_value'], '')

    def test_stale_high_value_is_hidden_and_labeled_stale(self):
        row = self.query(1100, [self.sample(2001, 8, 9500)])[0]
        self.assertEqual(row['status'], 'Stale')
        self.assertEqual(row['_value'], '')
        boundary = self.query(1100, [self.sample(2000, 8, 9500)])[0]
        self.assertEqual(boundary['status'], 'Above limit')

    def test_latest_recovered_value_clears_current_status(self):
        row = self.query(1100, [self.sample(400, 8, 9500), self.sample(100, 8, 7000)])[0]
        self.assertEqual(float(row['_value']), 7000)
        self.assertEqual(row['status'], 'Below high limit')

    def test_brief_spike_remains_in_breach_log_after_latest_recovers(self):
        rows = self.query(1103, [self.sample(400, 8, 9400), self.sample(300, 8, 9500),
                                 self.sample(100, 8, 7000)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(float(rows[0]['Peak']), 9500)
        self.assertEqual(float(rows[0]['Limit']), 9000)
        self.assertEqual(rows[0]['Channel'], 'RPM (raw)')
        self.assertEqual(rows[0]['Unit'], 'RPM assumed')

    def test_breach_log_covers_all_three_limits_in_engineering_units(self):
        rows = self.query(1103, [self.sample(200, 8, 9000), self.sample(200, 5, 1000),
                                 self.sample(200, 7, 2120)])
        self.assertEqual({row['Channel']: (float(row['Peak']), row['Unit']) for row in rows},
                         {'RPM (raw)': (9000, 'RPM assumed'), 'Coolant temperature': (100, '°C'),
                          'Oil temperature (provisional)': (212, '°F')})

    def test_breach_log_expires_after_one_minute_and_ignores_below_limit(self):
        self.assertEqual(self.query(1103, [self.sample(60001, 8, 9500), self.sample(100, 8, 8999)]), [])

    def test_selected_input_isolates_real_and_simulated_status_and_peaks(self):
        samples = [self.sample(200, 8, 9500, 'simulation'), self.sample(100, 8, 7000, 'usb')]
        real = self.query(1100, samples)[0]
        simulated = self.query(1100, samples, source='simulation')[0]
        self.assertEqual(float(real['_value']), 7000)
        self.assertEqual(float(simulated['_value']), 9500)
        self.assertEqual(self.query(1103, samples), [])
        self.assertEqual(float(self.query(1103, samples, source='simulation')[0]['Peak']), 9500)
