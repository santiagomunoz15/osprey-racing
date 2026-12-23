"""Recorded run links preserve old test dates and include the final sample."""
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live import recorded_runs

ROOT = Path(__file__).resolve().parents[1]


class RecordedRunTests(unittest.TestCase):
    def test_old_run_link_has_absolute_dates_and_includes_last_sample(self):
        start_ns = int(datetime(2026, 11, 11, 22, 11, 50, tzinfo=timezone.utc).timestamp()) * 1_000_000_000
        last_ns = start_ns + 120_000_000_026
        query = parse_qs(urlsplit(recorded_runs.recorded_run_url('old-run', start_ns, last_ns)).query)
        self.assertEqual(query, {
            'var-session': ['old-run'],
            'from': [str(start_ns // 1_000_000)],
            'to': [str(start_ns // 1_000_000 + 120_001)],
        })
        self.assertGreater(int(query['to'][0]) * 1_000_000, last_ns)

    def test_single_sample_gets_a_nonempty_interval_and_session_is_url_encoded(self):
        session = 'shop & track=1 / driver? #1+2'
        query = parse_qs(urlsplit(recorded_runs.recorded_run_url(session, 1_000_000_123, 1_000_000_123)).query)
        self.assertEqual(query, {'var-session': [session], 'from': ['1000'], 'to': ['1001']})

    def test_legacy_session_uses_existing_dashboard_alias(self):
        url = recorded_runs.recorded_run_url('can3-all-live-20261111', 1_000_000, 2_000_000)
        self.assertEqual(parse_qs(urlsplit(url).query)['var-session'],
                         ['2026-11-11__17-11-50__shop__no-driver'])

    def test_latest_run_query_uses_stored_bounds_and_annotated_csv(self):
        response = (b'#datatype,string,long,string,string,long,long\r\n'
                    b'#group,false,false,false,false,false,false\r\n'
                    b',result,table,session,source,start_ns,end_ns\r\n'
                    b',_result,0,simulation-lap,simulation,1796696316000000000,1796696435900000026\r\n')
        environment = {'INFLUX_DB_API_TOKEN': 'test-token', 'INFLUX_URL': 'http://influx.test:8086',
                       'INFLUX_ORG': 'Osprey Racing', 'INFLUX_BUCKET': 'test-bucket'}
        with patch.dict(os.environ, environment, clear=True), \
             patch.object(recorded_runs, 'load_env') as load, \
             patch.object(recorded_runs, 'urlopen', return_value=io.BytesIO(response)) as request:
            url = recorded_runs.latest_recorded_url(ROOT)
        self.assertEqual(parse_qs(urlsplit(url).query), {
            'var-session': ['simulation-lap'], 'var-origin': ['simulation'],
            'from': ['1796696316000'], 'to': ['1796696435901'],
        })
        load.assert_called_once_with(ROOT / '.env')
        call = request.call_args
        self.assertEqual(call.kwargs['timeout'], 5)
        sent = call.args[0]
        self.assertEqual(sent.full_url, 'http://influx.test:8086/api/v2/query?org=Osprey+Racing')
        self.assertEqual(sent.get_header('Authorization'), 'Token test-token')
        flux = sent.data.decode()
        self.assertIn('range(start: -365d)', flux)
        self.assertIn('union(tables: [data |> first(), data |> last()])', flux)
        self.assertIn('sort(columns: ["start_ns"], desc: true)', flux)

    def test_empty_database_opens_catalog_without_an_invented_run(self):
        with patch.dict(os.environ, {'INFLUX_DB_API_TOKEN': 'test-token'}, clear=True), \
             patch.object(recorded_runs, 'load_env'), \
             patch.object(recorded_runs, 'urlopen', return_value=io.BytesIO(b'\r\n')):
            self.assertEqual(recorded_runs.latest_recorded_url(ROOT), recorded_runs.RECORDED_DASHBOARD)

    def test_unexpected_csv_is_reported_as_a_query_failure(self):
        for response in (b'unexpected response\n',
                         b'session,start_ns,end_ns\n"unterminated,100,200\n',
                         b'session,start_ns,end_ns\nrun,invalid,200\n'):
            with self.subTest(response=response), \
                 patch.dict(os.environ, {'INFLUX_DB_API_TOKEN': 'test-token'}, clear=True), \
                 patch.object(recorded_runs, 'load_env'), \
                 patch.object(recorded_runs, 'urlopen', return_value=io.BytesIO(response)):
                with self.assertRaises(ValueError):
                    recorded_runs.latest_recorded_url(ROOT)

    def test_invalid_bounds_are_rejected(self):
        for start, stop in [(10, 9), (-1, 2)]:
            with self.assertRaises(ValueError):
                recorded_runs.recorded_run_url('run', start, stop)
