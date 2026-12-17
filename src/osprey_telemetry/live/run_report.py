"""Create a self-contained, printable report from a completed CAN3 recording."""
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .can3 import CHANNELS
from .connection_quality import GAP_SECONDS, summarize_connection
from .recording import read_points

_FIELDS = re.compile(r'unsigned_be=(\d+)i,signed_be=(-?\d+)i ')
_CHANNEL = re.compile(r',can_id=(\d+),channel=[a-z0-9_]+ ')
_UNIT = {'Celcius': '°C', 'farenheit': '°F', 'Degrees': '°', 'Gear': 'gear', 'Ratio': 'λ'}
_RULES = Path(__file__).resolve().parents[3] / 'config/grafana/provisioning/alerting/live-thresholds.json'


def _thresholds():
    """Read recognizable current high-threshold rules; never guess unsupported rules."""
    try:
        config = json.loads(_RULES.read_text(encoding='utf-8'))
        rules = [rule for group in config['groups'] for rule in group['rules']]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    result = []
    for rule in rules:
        item = {'title': str(rule.get('title', 'Unnamed rule')), 'count': 0, 'samples': 0,
                'first_ns': None, 'supported': False}
        try:
            models = {entry['refId']: entry['model'] for entry in rule['data']}
            query, expression = models['A']['query'], models['C']['expression']
            channel = re.search(r'r\.can_id == "(\d+)"', query)
            factor = re.search(r'float\(v: r\._value\) \* ([\d.]+)', query)
            threshold = re.fullmatch(r'\$B\s*>=\s*([\d.]+)', expression.strip())
            if (not rule.get('isPaused', False) and channel and factor and threshold
                    and 'r._field == "signed_be"' in query and int(channel[1]) in CHANNELS):
                item.update(supported=True, cid=int(channel[1]), factor=float(factor[1]),
                            threshold=float(threshold[1]))
        except (KeyError, TypeError, ValueError):
            pass
        result.append(item)
    return result


def _time(timestamp_ns):
    try:
        zone = ZoneInfo('America/New_York')
    except ZoneInfoNotFoundError:
        zone = timezone.utc
    return datetime.fromtimestamp(timestamp_ns / 1_000_000_000, zone).strftime('%Y-%m-%d %H:%M:%S %Z')


def build_report(path):
    """Return portable HTML with observed reception and sample-weighted stats."""
    summary = summarize_connection(path)  # Validates the full recording.
    values = {cid: {'min': None, 'max': None, 'sum': 0, 'count': 0} for cid in CHANNELS}
    thresholds = _thresholds()
    for point in read_points(path):
        if not point.startswith('can3_raw,'):
            continue
        channel_match, field_match = _CHANNEL.search(point), _FIELDS.search(point)
        if not channel_match or not field_match:
            continue
        cid = int(channel_match[1])
        definition = CHANNELS[cid]
        display = definition['display']
        # Pending conversions use signed raw counts, as Grafana's default does.
        raw = int(field_match[1] if display['field'] == 'unsigned_be' else field_match[2])
        factor = display['factor'] if display['factor'] is not None else 1
        offset = display['offset'] if display['offset'] is not None else 0
        value = raw * factor + offset
        row = values[cid]
        row['count'] += 1
        row['sum'] += value
        row['min'] = value if row['min'] is None else min(row['min'], value)
        row['max'] = value if row['max'] is None else max(row['max'], value)
        for rule in thresholds or []:
            if rule['supported'] and rule['cid'] == cid:
                rule['samples'] += 1
                if int(field_match[2]) * rule['factor'] >= rule['threshold']:
                    rule['count'] += 1
                    if rule['first_ns'] is None:
                        rule['first_ns'] = int(point.rsplit(' ', 1)[1])
    seen = sum(row['count'] > 0 for row in values.values())
    rows = []
    for cid, definition in CHANNELS.items():
        value, quality = values[cid], summary['channels'][cid]
        display = definition['display']
        calibration = 'rear calibration pending' if cid in (32, 33) else display['status']
        unit = 'raw counts (signed)' if display['factor'] is None else _UNIT.get(definition['units'], definition['units'])
        if value['count']:
            precision = display['decimals']
            minimum = f"{value['min']:.{precision}f}"
            average = f"{value['sum'] / value['count']:.{precision}f}"
            maximum = f"{value['max']:.{precision}f}"
            rate = f"{quality['rate_hz']:.2f}" if quality['rate_hz'] is not None else '—'
            gap = f"{quality['longest_seconds']:.1f} s"
            gaps = str(quality['gaps'])
        else:
            minimum = average = maximum = rate = gap = gaps = '—'
        cells = [f'0x{cid:03X}', definition['name'], unit, minimum, average, maximum,
                 str(value['count']), rate, gaps, gap, calibration]
        rows.append('<tr>' + ''.join('<td>' + escape(str(cell)) + '</td>' for cell in cells) + '</tr>')
    session, source = escape(summary['session']), escape(summary['source'])
    started, ended = escape(_time(summary['start_ns'])), escape(_time(summary['end_ns']))
    if thresholds is None:
        threshold_html = '<p>Threshold configuration is unavailable; no checks were performed.</p>'
    elif not thresholds:
        threshold_html = '<p>No live threshold rules are configured.</p>'
    else:
        items = []
        for rule in thresholds:
            if not rule['supported']:
                outcome = 'Not evaluated (paused or unsupported rule)'
            elif not rule['samples']:
                outcome = 'No recorded samples'
            elif rule['count']:
                outcome = f"{rule['count']} samples at or above threshold; first at {_time(rule['first_ns'])}"
            else:
                outcome = 'No recorded samples at or above threshold'
            items.append(f"<li><strong>{escape(rule['title'])}:</strong> {escape(outcome)}</li>")
        threshold_html = '<ul>' + ''.join(items) + '</ul>'
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Osprey Racing · Run report · {session}</title>
<style>
:root {{ color-scheme: light; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #142338; }}
body {{ margin: 0; background: #f1f5f9; }} main {{ max-width: 1260px; margin: 32px auto; padding: 0 24px 36px; }}
header {{ background: #102b46; color: white; padding: 28px 32px; border-radius: 12px; }}
header p {{ color: #bcd0df; margin: 0 0 8px; text-transform: uppercase; letter-spacing: .12em; font-size: 12px; }}
h1 {{ margin: 0; font-size: 28px; overflow-wrap: anywhere; }} h2 {{ margin: 28px 0 10px; }}
.cards {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 18px; }}
.card {{ background: white; border: 1px solid #dce5ed; border-radius: 8px; padding: 14px 18px; flex: 1; min-width: 145px; }}
.card span {{ display: block; color: #50657b; font-size: 12px; margin-bottom: 5px; }} .card strong {{ font-size: 16px; }}
.note {{ color: #46596a; line-height: 1.5; font-size: 13px; }} .table-wrap {{ overflow-x: auto; background: white; border: 1px solid #dce5ed; border-radius: 8px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 12px; }} th, td {{ padding: 9px 8px; text-align: left; border-bottom: 1px solid #e5edf3; white-space: nowrap; }}
th {{ background: #e9f0f5; color: #334e68; }} tr:last-child td {{ border-bottom: 0; }}
@page {{ size: landscape; margin: 12mm; }}
@media print {{ body {{ background: white; }} main {{ max-width: none; margin: 0; padding: 0; }} header {{ background: white; color: #142338; border: 1px solid #ccd8e2; }} header p {{ color: #50657b; }} .table-wrap {{ overflow: visible; }} table {{ font-size: 8px; }} th, td {{ padding: 4px; }} tr {{ break-inside: avoid; }} }}
</style></head><body><main>
<header><p>Osprey Racing · Telemetry</p><h1>Post-run report</h1><div>{session}</div></header>
<div class="cards"><div class="card"><span>First received CAN3 sample</span><strong>{started}</strong></div>
<div class="card"><span>Last received CAN3 sample</span><strong>{ended}</strong></div>
<div class="card"><span>Observed sample span</span><strong>{summary['duration_seconds']:.1f} s</strong></div>
<div class="card"><span>Channels seen</span><strong>{seen} / {len(CHANNELS)}</strong></div>
<div class="card"><span>Source</span><strong>{source}</strong></div></div>
<h2>Threshold observations</h2><p class="note">Samples are compared with supported current Grafana high-threshold rules. These are recorded sample observations, not a history of Grafana alert firings. Calibration may be provisional.</p>{threshold_html}
<h2>Channel overview</h2><p class="note">Average values are sample-weighted. Conversion labels reflect the current configuration; pending channels show signed raw counts. No-data channels are shown with dashes.</p>
<div class="table-wrap"><table><thead><tr><th>CAN ID</th><th>Channel</th><th>Unit</th><th>Min</th><th>Average</th><th>Max</th><th>Samples</th><th>Avg Hz</th><th>Gaps</th><th>Longest silence</th><th>Calibration</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p class="note">Receive rate is samples divided by the first-to-last valid CAN3 sample span. Gaps are silences longer than {GAP_SECONDS:g} seconds, including the edges of that span. No rate is available for a zero-length span. Time before the first and after the last sample is unknown. Gaps can have several causes; they do not measure packet loss or signal strength.</p>
<p class="note">Generated from the completed local recording, independently of InfluxDB. Use your browser’s Print command to save a PDF.</p>
</main></body></html>'''
