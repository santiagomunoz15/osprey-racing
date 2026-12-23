"""Contract checks for the provisioned dashboard files. No services required."""
import json
from pathlib import Path
import re
from runpy import run_path
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILDER = run_path(str(ROOT / 'scripts/build-dashboards.py'))
DASHBOARDS = ROOT / 'config/grafana/dashboards'


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in DASHBOARDS.glob('*.json')}

    def panels(self, name):
        return {p['id']: p for p in self.pages[name]['panels']}

    def test_checked_in_dashboards_match_generator_and_templates(self):
        for name, expected in BUILDER['dashboards']():
            with self.subTest(page=name):
                self.assertEqual(self.pages[name], expected, 'Run python scripts/build-dashboards.py')

    def test_links_and_grid(self):
        uids = {d['uid'] for d in self.pages.values()}
        for name, d in self.pages.items():
            self.assertEqual(len(self.panels(name)), len(d['panels']))
            self.assertEqual({link['url'].split('?')[0].split('/')[-1] for link in d['links']}, uids - {d['uid']})
            occupied = set()
            for p in d['panels']:
                pos = p['gridPos']
                self.assertLessEqual(pos['w'] + pos['x'], 24)
                for x in range(pos['x'], pos['x'] + pos['w']):
                    for y in range(pos['y'], pos['y'] + pos['h']):
                        self.assertNotIn((x, y), occupied, (name, p['id']))
                        occupied.add((x, y))
                if p['type'] == 'xychart':
                    self.assertIn('pluginVersion', p)
                    self.assertIn('x', p['options']['series'][0])

    def test_all_channels_have_live_and_recorded_traces(self):
        expected = {str(k) for k in BUILDER['CHANNELS']}
        for names in [('can3', 'powertrain', 'dynamics'), ('recorded-runs',)]:
            ids = set()
            for name in names:
                for panel in self.pages[name]['panels']:
                    if panel['type'] == 'timeseries':
                        for target in panel['targets']:
                            ids.update(re.findall(r'r\.can_id == "(\d+)"', target['query']))
            self.assertEqual(ids, expected)

    def test_signed_acceleration_and_corner_layout(self):
        for name in ('dynamics', 'recorded-runs'):
            panels = self.panels(name)
            for pid in (21, 22, 23):
                fields = panels[pid]['fieldConfig']['defaults']
                self.assertNotIn('min', fields)
                self.assertNotIn('max', fields)
                if pid != 23:
                    self.assertTrue(fields['custom']['axisCenteredZero'])
                    self.assertLess(fields['custom']['axisSoftMin'], 0)
                self.assertIn('signed_be', panels[pid]['targets'][0]['query'])
            fl, fr, rl, rr = [panels[i]['gridPos'] for i in (26, 27, 28, 29)]
            self.assertEqual((fl['x'], fr['x']), (rl['x'], rr['x']))
            self.assertLess(fl['x'], fr['x'])
            self.assertLess(fl['y'], rl['y'])
            self.assertEqual(len(panels[31]['targets']), 4)
            self.assertIn('exists r.g_lat and exists r.g_long', panels[900]['targets'][0]['query'])

    def test_live_values_expire_and_only_numeric_fields_become_stats(self):
        live = self.panels('can3')
        self.assertIn('range(start: -2s)', live[1000]['targets'][0]['query'])
        self.assertLessEqual(sum(len(p.get('targets', [])) for p in live.values()), 12)
        for pid in (1000, 1100, 1101, 1102):
            self.assertEqual(live[pid]['options']['reduceOptions']['fields'], '')
        for p in (live[100], self.panels('diagnostics')[101]):
            self.assertIn('<= 2000000000', p['targets'][0]['query'])

    def test_run_links_include_source_and_bounds(self):
        recorded = self.pages['recorded-runs']
        self.assertEqual(recorded['time']['to'], 'now')
        catalog = json.dumps(self.panels('recorded-runs')[2000])
        for field in ('var-origin=', 'var-session=', 'start_ms.numeric:raw', 'end_ms.numeric:raw'):
            self.assertIn(field, catalog)
        for p in recorded['panels']:
            if p['id'] == 2000:
                continue
            for t in p.get('targets', []):
                self.assertIn('${origin}', t['query'])
                self.assertIn('${session:doublequote}', t['query'])
        events = recorded['annotations']['list'][0]['query']
        self.assertIn('r.stateCount == 1', events)
        self.assertIn('${origin}', events)
