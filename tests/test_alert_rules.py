"""Live alert isolation, scaling, and threshold checks.

Opt in to read-only Grafana/Flux evaluation with OSPREY_INFLUX_TESTS=1.
Fixtures never write telemetry, save alert rules, or send notifications.
"""
import base64
import copy
import json
import os
from pathlib import Path
import re
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
PROVISIONING = ROOT / 'config/grafana/provisioning/alerting/live-thresholds.json'
CONFIGURATION = json.loads(PROVISIONING.read_text())
GROUP = CONFIGURATION['groups'][0]
RULES = GROUP['rules']


class AlertRuleConfigurationTests(unittest.TestCase):
    def test_high_alert_limits_match_both_dashboard_graphs(self):
        for name in ('can3.json', 'recorded-runs.json'):
            dashboard = json.loads((ROOT / 'config/grafana/dashboards' / name).read_text())
            panels = {panel['id']: panel for panel in dashboard['panels']}
            for rule in RULES:
                panel = panels[rule['panelId']]
                config = panel['fieldConfig']['defaults']
                if rule['labels']['channel'] == 'oil_temperature':
                    config = next(prop['value'] for override in panel['fieldConfig']['overrides']
                                  if override['matcher'] == {'id': 'byFrameRefID', 'options': 'Temperature'}
                                  for prop in override['properties'] if prop['id'] == 'thresholds')
                else:
                    config = config['thresholds']
                high = next(step['value'] for step in config['steps'] if step['color'] == 'red')
                expression = rule['data'][-1]['model']['expression']
                with self.subTest(dashboard=name, channel=rule['labels']['channel']):
                    self.assertEqual(expression, f'$B >= {high}')

    def test_missing_or_failed_telemetry_is_visible_and_not_reported_normal(self):
        self.assertEqual(GROUP['interval'], '10s')
        for rule in RULES:
            self.assertEqual(rule['for'], '0s')
            self.assertEqual(rule['noDataState'], 'NoData')
            self.assertEqual(rule['execErrState'], 'Error')
            self.assertEqual(rule['labels']['source'], 'usb')
            self.assertEqual(rule['labels']['telemetry'], 'can3')

    def test_rules_cannot_inherit_external_notification_routes(self):
        self.assertNotIn('policies', CONFIGURATION)
        self.assertNotIn('contactPoints', CONFIGURATION)
        timing = CONFIGURATION['muteTimes'][0]
        self.assertEqual(timing['name'], 'CAN3 on-screen only')
        self.assertEqual(timing['time_intervals'], [
            {'times': [{'start_time': '00:00', 'end_time': '24:00'}], 'location': 'UTC'}])
        for rule in RULES:
            self.assertEqual(rule['notification_settings'], {
                'receiver': 'empty', 'mute_time_intervals': [timing['name']]})

    def test_missing_evaluation_values_have_an_unavailable_annotation_branch(self):
        for rule in RULES:
            annotations = rule['annotations']
            for field in ('summary', 'description'):
                self.assertTrue(annotations[field].startswith('{{ if $values.B }}'))
                unavailable = annotations[field].split('{{ else }}', 1)[1].removesuffix('{{ end }}')
                self.assertNotIn('$values', unavailable)
                self.assertNotIn('printf', unavailable)
                self.assertNotIn('exceeded', unavailable)
                self.assertIn('available', unavailable)


@unittest.skipUnless(os.getenv('OSPREY_INFLUX_TESTS') == '1', 'requires local Grafana and InfluxDB')
class AlertRuleEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from osprey_telemetry.live.usb_receiver import load_env
        load_env(ROOT / '.env')
        cls.auth = 'Basic ' + base64.b64encode(
            ('admin:' + os.environ['GRAFANA_ADMIN_PASSWORD']).encode()).decode()

    def fixture(self, raw, age_ms=100, **tags):
        return {'raw': raw, 'age_ms': age_ms, **tags}

    def evaluate(self, rule, fixtures):
        """Run the actual provisioned Flux/reduce/condition with in-memory rows."""
        rule = copy.deepcopy(rule)
        query = rule['data'][0]['model']['query']
        can_id = re.search(r'r\.can_id == "(\d+)"', query)[1]
        rows = []
        for fixture in fixtures:
            fields = {'_measurement': 'can3_raw', '_field': 'signed_be', 'can_id': can_id,
                      'source': 'usb', 'device': 'fixture-device', 'session': 'fixture-session'}
            fields.update({key: value for key, value in fixture.items() if key not in ('raw', 'age_ms')})
            row = '{_time: date.sub(d: ' + str(fixture['age_ms']) + 'ms, from: evaluationTime), '
            row += '_value: ' + str(fixture['raw']) + ', '
            row += ', '.join(key + ': ' + json.dumps(value) for key, value in fields.items()) + '}'
            rows.append(row)
        query = query.replace('import "date"', 'import "date"\nimport "array"')
        query = query.replace('evaluationTime = now()', 'evaluationTime = 2000-01-01T00:00:10Z')
        query = query.replace('from(bucket: v.defaultBucket)', 'array.from(rows: [' + ','.join(rows) + '])')
        rule['data'][0]['model']['query'] = query
        request = Request('http://127.0.0.1:3000/api/v1/eval',
                          data=json.dumps({key: rule[key] for key in ('condition', 'data')}).encode(),
                          headers={'Content-Type': 'application/json', 'Authorization': self.auth})
        try:
            with urlopen(request, timeout=20) as response:
                result = json.load(response)['results']
        except HTTPError as error:
            self.fail(error.read().decode())
        for ref_id, value in result.items():
            self.assertNotIn('error', value, (ref_id, value))
        values = []
        for frame in result['C'].get('frames', []):
            for field, column in zip(frame['schema']['fields'], frame['data']['values']):
                if field['type'] == 'number':
                    values.extend(column)
        return values, result

    def test_all_threshold_boundaries_use_engineering_units_and_include_exact_limit(self):
        for rule, raw_limit in zip(RULES, (9000, 1000, 1000)):
            for delta, expected in ((-1, 0), (0, 1), (1, 1)):
                with self.subTest(rule=rule['uid'], raw=raw_limit + delta):
                    values, _ = self.evaluate(rule, [self.fixture(raw_limit + delta)])
                    self.assertEqual(values, [expected])

    def test_brief_peak_is_not_lost_when_the_latest_sample_is_normal(self):
        values, result = self.evaluate(RULES[0], [self.fixture(9500, age_ms=9000), self.fixture(7000)])
        self.assertEqual(values, [1])
        self.assertEqual(result['B']['frames'][0]['data']['values'], [[9500]])

    def test_stopped_or_old_channels_return_no_data_instead_of_firing(self):
        for age in (2001, 11000, 86400000):
            with self.subTest(age_ms=age):
                values, _ = self.evaluate(RULES[0], [self.fixture(9500, age_ms=age)])
                self.assertEqual(values, [])

    def test_freshness_boundary(self):
        values, _ = self.evaluate(RULES[0], [self.fixture(9500, age_ms=2000)])
        self.assertEqual(values, [1])

    def test_simulation_wrong_field_and_other_channels_cannot_fire_live_rules(self):
        for tags in ({'source': 'simulation'}, {'_field': 'unsigned_be'}, {'can_id': '34'},
                     {'_measurement': 'unrelated'}):
            with self.subTest(tags=tags):
                values, _ = self.evaluate(RULES[0], [self.fixture(9500, **tags)])
                self.assertEqual(values, [])

    def test_old_session_peak_does_not_leak_into_a_new_live_session(self):
        values, _ = self.evaluate(RULES[0], [self.fixture(9500, age_ms=9000, session='previous-run'),
                                           self.fixture(7000, session='new-run')])
        self.assertEqual(values, [0])
