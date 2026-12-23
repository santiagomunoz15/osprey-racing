"""Open persisted runs at their recorded bounds rather than a relative time range."""
import csv
import io
import json
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .usb_receiver import load_env


RECORDED_DASHBOARD = 'http://localhost:3000/d/osprey-recorded'
LIVE_DASHBOARD = 'http://localhost:3000/d/osprey-can3'
LEGACY_SESSION = 'can3-all-live-20261111'
LEGACY_SESSION_NAME = '2026-11-11__17-11-50__shop__no-driver'


def recorded_run_url(session, start_ns, last_ns, source=None):
    """Influx range stops are exclusive; include the final sample when rounding."""
    if start_ns < 0 or last_ns < start_ns:
        raise ValueError('Invalid recorded run bounds.')
    start_ms = start_ns // 1_000_000
    stop_ms = max(start_ms + 1, last_ns // 1_000_000 + 1)
    if session == LEGACY_SESSION:
        session = LEGACY_SESSION_NAME
    params = {'var-session': session, 'from': start_ms, 'to': stop_ms}
    if source is not None:
        if source not in ('usb', 'simulation'):
            raise ValueError('Unknown telemetry source.')
        params['var-origin'] = source
    return RECORDED_DASHBOARD + '?' + urlencode(params)


def latest_recorded_url(root):
    """Resolve the most recently started CAN3 run without scanning every sample."""
    load_env(root / '.env')
    token = os.getenv('INFLUX_DB_API_TOKEN') or os.getenv('INFLUX_DB_API')
    if not token:
        raise ValueError('InfluxDB credentials are unavailable.')
    bucket = json.dumps(os.getenv('INFLUX_BUCKET', 'telemetry-test'))
    query = f'''data = from(bucket: {bucket})
  |> range(start: -365d)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r._field == "signed_be" and (r.source == "usb" or r.source == "simulation"))
union(tables: [data |> first(), data |> last()])
  |> group(columns: ["session", "source"])
  |> reduce(identity: {{start_ns: 0, end_ns: 0}}, fn: (r, accumulator) => ({{
    start_ns: if accumulator.start_ns == 0 or int(v: r._time) < accumulator.start_ns then int(v: r._time) else accumulator.start_ns,
    end_ns: if int(v: r._time) > accumulator.end_ns then int(v: r._time) else accumulator.end_ns
  }}))
  |> group()
  |> sort(columns: ["start_ns"], desc: true)
  |> limit(n: 1)
  |> keep(columns: ["session", "source", "start_ns", "end_ns"])
'''
    url = os.getenv('INFLUX_URL', 'http://127.0.0.1:8086').rstrip('/')
    url += '/api/v2/query?' + urlencode({'org': os.getenv('INFLUX_ORG', 'osprey-racing')})
    request = Request(url, data=query.encode('utf-8'), headers={
        'Authorization': 'Token ' + token,
        'Content-Type': 'application/vnd.flux',
        'Accept': 'application/csv',
    })
    with urlopen(request, timeout=5) as response:
        result = response.read(1_048_577)
    if len(result) > 1_048_576:
        raise ValueError('Unexpected recorded run query response.')
    lines = (line for line in io.StringIO(result.decode('utf-8'))
             if line.strip() and not line.startswith('#'))
    reader = csv.DictReader(lines, strict=True)
    try:
        rows = list(reader)
    except csv.Error:
        raise ValueError('Unexpected recorded run query response.') from None
    if reader.fieldnames and not {'session', 'start_ns', 'end_ns'} <= set(reader.fieldnames):
        raise ValueError('Unexpected recorded run query response.')
    if not rows:
        return RECORDED_DASHBOARD
    if len(rows) != 1:
        raise ValueError('Unexpected recorded run query response.')
    row = rows[0]
    return recorded_run_url(row['session'], int(row['start_ns']), int(row['end_ns']), row.get('source'))
