"""Build the native Grafana dashboards from CAN3 channels and Flux templates."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from osprey_telemetry.live.can3 import CHANNELS

CONFIG = ROOT / 'config/grafana'
DS = {'type': 'influxdb', 'uid': 'osprey_usb'}
BLUE, ICE = '#50A9FF', '#B1E7FF'
CORNERS = ('#5794F2', '#FF9830', '#73BF69', '#B877D9')
LIMITS = {8: 9000, 5: 100, 7: 212}
LIVE = 'r.source == "${source}"'
ORIGIN = 'r.source == "${origin}"'
RUN = (ORIGIN + ' and (r.session == ${session:doublequote} or '
       '(r.session == "can3-all-live-20261111" and ${session:doublequote} == "2026-11-11__17-11-50__shop__no-driver"))')
TITLES = {'can3': 'Race Control', 'dynamics': 'Vehicle Dynamics', 'powertrain': 'Powertrain',
          'diagnostics': 'Diagnostics', 'recorded': 'Run Analysis', 'compare': 'Compare Runs'}
LIVE_PAGES = ('can3', 'dynamics', 'powertrain', 'diagnostics')


def flux(name, **params):
    body = (CONFIG / 'templates' / (name + '.flux')).read_text(encoding='utf-8')
    return re.sub(r'@(\w+)', lambda m: str(params[m[1]]), body)


def display(n):
    return CHANNELS[n]['display']


def factor(n):
    return float(display(n)['factor'] or 1)


def field(n, recorded):
    return display(n)['field'] if recorded or display(n)['factor'] is not None else 'signed_be'


def match(n, recorded):
    return f'(r.can_id == "{n}" and r._field == "{field(n, recorded)}")'


def calibration(n):
    return 'calibration pending' if n in (32, 33) else display(n)['status']


def unit(n):
    return {5: '°C', 7: '°F', 8: 'raw counts', 17: 'raw counts', 35: 'raw counts',
            9: 'λ', 21: 'gear', 22: '°', 23: '°'}.get(n, CHANNELS[n]['units'])


def channel_table(recorded):
    """Seed missing channels explicitly. Keep the two copies of a frame separate."""
    info, empty = [], []
    seed = 'minimum: 0.0, average: 0.0, maximum: 0.0, samples: 0' if recorded else 'at: 0, frames: 0, raw: 0'
    for i, (n, c) in enumerate(CHANNELS.items()):
        prefix = f'if id == "{n}" then ' if i < len(CHANNELS) - 1 else ''
        info.append(prefix + f'{{order: {i}, channel: "{c["name"]}", can_id_hex: "{c["can_id_hex"]}", '
                    f'unit: "{unit(n)}", calibration: "{calibration(n)}"}}')
        empty.append(f'{{can_id: "{n}", {seed}}}')
    scales = sorted({factor(n) for n in CHANNELS} - {1})
    scale = ''.join(f'if contains(value: r.can_id, set: {json.dumps([str(n) for n in CHANNELS if factor(n) == k])}) '
                    f'then {k} else ' for k in scales) + '1.0'
    return flux('summary' if recorded else 'channels', info='\n  else '.join(info), origin=ORIGIN,
                factor=scale, fields=' or '.join(match(n, recorded) for n in CHANNELS),
                empty=',\n  '.join(empty))


def fixed(color):
    return {'mode': 'fixed', 'fixedColor': color}


def thresholds(*steps):
    return {'mode': 'absolute', 'steps': [{'value': v, 'color': c} for v, c in steps]}


def limits(n, low=False):
    base = [(None, 'yellow'), (20, 'green')] if n == 7 and low else [(None, 'green')]
    return thresholds(*base, (LIMITS[n], 'red'))


def override(name, props, by='byName'):
    return {'matcher': {'id': by, 'options': name},
            'properties': [{'id': k, 'value': v} for k, v in props.items()]}


def panel(pid, title, kind, queries=None, *, defaults=None, overrides=None, options=None, note=''):
    p = dict(id=pid, title=title, type=kind, description=note, options=options or {},
             fieldConfig=dict(defaults=defaults or {}, overrides=overrides or []))
    if kind == 'xychart':
        # Without a version Grafana migrates the modern field matchers as legacy strings.
        p['pluginVersion'] = '11.1.0'
    if queries:
        if isinstance(queries, str):
            queries = {'A': queries}
        p.update(datasource=DS, targets=[dict(refId=k, datasource=DS, query=q) for k, q in queries.items()])
    return p


def stats():
    return dict(reduceOptions=dict(calcs=['lastNotNull'], fields='', values=False),
                graphMode='none', colorMode='value', textMode='value_and_name', justifyMode='center',
                orientation='auto', wideLayout=True)


def table(pid, title, query, columns, note=''):
    p = panel(pid, title, 'table', query, note=note, defaults=dict(decimals=2, noValue='—', custom=dict(minWidth=65)),
              overrides=[override(k, v) for k, v in columns.items() if v],
              options=dict(showHeader=True, cellHeight='sm', footer=dict(show=False)))
    p['transformations'] = [dict(id='organize', options=dict(indexByName={k: i for i, k in enumerate(columns)}))]
    return p


def health():
    fields = {
        'Fresh': {'displayName': 'Fresh', 'unit': 'suffix: / 27', 'decimals': 0, 'custom.width': 90,
                  'custom.cellOptions': dict(type='color-text'), 'color': {'mode': 'thresholds'},
                  'thresholds': thresholds((None, 'orange'), (27, BLUE))},
        'Age': {'displayName': 'Age', 'unit': 'suffix: s', 'decimals': 2, 'custom.width': 90},
        'Session': {'displayName': 'Latest session'},
    }
    return table(100, 'CAN3   /   ${source:text}', flux('health'), fields,
                 note='Stored samples from the selected input. Fresh for 2 s. Latest session and age look back 5 min. '
                      'Check the launcher for the serial link and local recording state.')


def high_card(pid, n, label):
    defaults = dict(unit=display(n)['grafana_unit'], decimals=display(n)['decimals'],
                    displayName='${__field.labels.status}', noValue='—', color=dict(mode='thresholds'),
                    thresholds=limits(n), mappings=[dict(type='special', options=dict(
                        match='null', result=dict(text='—', color='yellow')))])
    query = flux('limit', id=n, factor=factor(n), limit=float(LIMITS[n]))
    options = stats()
    options.update(wideLayout=False, text=dict(titleSize=15, valueSize=32))
    return panel(pid, label + '  ·  ${source:text}', 'stat', query, defaults=defaults, options=options,
                 note='Current for 2 s. Stale values are hidden. No data after 5 min. '
                      'These are configured review thresholds. ' + display(n)['evidence'])


def last_values(ids, recorded=False):
    # One wide record, independent of acquisition order. Never reuse a stale channel.
    scope = RUN if recorded else LIVE
    interval = 'start: v.timeRangeStart, stop: v.timeRangeStop' if recorded else 'start: -2s'
    scale = ''.join(f'if r.can_id == "{n}" then {factor(n)} else ' for n in ids if factor(n) != 1) + '1.0'
    empty = ', '.join(f'{{channel: "{CHANNELS[n]["key"]}", present: 0, value: 0.0}}' for n in ids)
    query = f'''import "array"
import "internal/debug"

samples = from(bucket: v.defaultBucket)
  |> range({interval})
  |> filter(fn: (r) => r._measurement == "can3_raw" and {scope} and ({" or ".join(match(n, recorded) for n in ids)}))
  |> last()
  |> group(columns: ["can_id"])
  |> max(column: "_time")
  |> map(fn: (r) => ({{channel: r.channel, present: 1, value: float(v: r._value) * ({scale})}}))
empty = array.from(rows: [{empty}])
union(tables: [samples, empty])
  |> group(columns: ["channel"])
  |> max(column: "present")
  |> map(fn: (r) => ({{id: "last", channel: r.channel, value: if r.present == 1 then r.value else debug.null(type: "float")}}))
  |> group()
  |> sort(columns: ["channel"])
  |> pivot(rowKey: ["id"], columnKey: ["channel"], valueColumn: "value")
  |> drop(columns: ["id"])'''
    overrides = []
    for n in ids:
        c = CHANNELS[n]
        label = {6: 'Oil pressure*', 1: 'Battery', 8: 'RPM (raw)'}.get(n, c['name'])
        props = dict(displayName=label, unit=display(n)['grafana_unit'], decimals=display(n)['decimals'])
        if n in LIMITS:
            props.update(color=dict(mode='thresholds'), thresholds=limits(n, True))
        if n == 21:
            props['mappings'] = [dict(type='value', options={'0': {'text': 'N'}})]
        overrides.append(override(c['key'], props))
    title = 'Last readings   /   selected interval' if recorded else 'Live readings   /   last 2 s'
    options = stats()
    if recorded:
        options['orientation'] = 'auto'
        options['wideLayout'] = False
    return panel(1000, title, 'stat', query, overrides=overrides, options=options,
                 defaults=dict(color=fixed(BLUE), noValue='—', mappings=[dict(type='special', options=dict(
                     match='null', result=dict(text='—', color='yellow')))]),
                 note='* Provisional oil pressure. Gear 0 is neutral. ' +
                 ('Last value per channel in the selected window.' if recorded else 'Only samples from the last 2 s.'))


def plot_options():
    return dict(legend=dict(showLegend=True, displayMode='list', placement='bottom'),
                tooltip=dict(mode='multi', sort='none'))


def select_stream(recorded):
    # Run Analysis already filters by the selected session and origin.
    if recorded:
        return 'plot = visible'
    return '''// Keep overlapping captures from interleaving on a single trace.
latest = visible |> last() |> group() |> max(column: "_time") |> findRecord(fn: (key) => true, idx: 0)
plot = visible
  |> filter(fn: (r) => r.session == latest.session and r.device == latest.device)'''


def trace(pid, title, *ids, recorded=False):
    scope = RUN if recorded else LIVE
    labels = {8: 'RPM (raw)', 17: 'Fuel level (raw)', 35: 'Yaw (raw)',
              18: 'Lateral', 19: 'Longitudinal', 20: 'Vertical'}
    queries, overrides = {}, []
    n = ids[0]
    custom = dict(spanNulls=False, lineWidth=2, fillOpacity=8, showPoints='never', drawStyle='line')
    defaults = dict(unit=display(n)['grafana_unit'], decimals=display(n)['decimals'],
                    color=fixed(BLUE), custom=custom)
    if n in (18, 19):
        bound = 2 if n == 18 else 1
        custom.update(axisCenteredZero=True, axisSoftMin=-bound, axisSoftMax=bound)
    if n == 20:
        custom.update(axisSoftMin=0, axisSoftMax=2)
    if n == 21:
        custom.update(lineInterpolation='stepAfter', axisSoftMin=0, axisSoftMax=4)
    if n == 34:
        custom.update(axisSoftMin=0, axisSoftMax=100)
    if n in LIMITS or n == 6:
        # A fixed trace with a colored reference line also works on all-null data.
        # Grafana 13.2 cannot construct a scheme gradient when the range is empty.
        defaults.update(thresholds=limits(7 if n == 6 else n, True))
        custom.update(thresholdsStyle=dict(mode='line'))
    for i, ch in enumerate(ids):
        ref = ('Pressure', 'Temperature')[i] if n == 6 else chr(65 + i)
        queries[ref] = flux('trace', end='v.timeRangeStop' if recorded else 'now()',
                            filter=match(ch, recorded) + ' and ' + scope, factor=factor(ch), select=select_stream(recorded))
        color = CORNERS[ch - 36] if ch >= 36 else (BLUE, ICE, '#A59BFF')[i]
        if ch in (24, 25, 32, 33):
            color = CORNERS[(24, 25, 32, 33).index(ch)]
        props = dict(displayName=labels.get(ch, CHANNELS[ch]['name']) + ' · ${__field.labels.receive_rate}')
        if ch not in LIMITS:
            props['color'] = fixed(color)
        if i == 1 and n not in (6, 36):
            props['custom.lineStyle'] = dict(fill='dash', dash=[6, 3])
        if ch == 34 and n == 2:
            props.update({'unit': 'percent', 'custom.axisPlacement': 'right',
                          'custom.axisSoftMin': 0, 'custom.axisSoftMax': 100})
        if n == 6:
            props.update(unit=display(ch)['grafana_unit'])
            props['custom.axisPlacement'] = 'right' if i else 'left'
            if i:
                props.update(thresholds=limits(7, True), color=fixed(ICE))
            else:
                props['custom.thresholdsStyle'] = dict(mode='off')
        overrides.append(override(ref, props, 'byFrameRefID'))
    note = ' '.join(f'{CHANNELS[k]["can_id_hex"]} {CHANNELS[k]["name"]} ({calibration(k)}). '
                    + display(k)['evidence'] for k in ids)
    note += ' Rate counts stored frames over 5 s ' + ('at the interval end.' if recorded else 'up to now.')
    if not recorded:
        note += ' Each trace uses the device and session with its latest sample in view.'
    p = panel(pid, title, 'timeseries', queries, defaults=defaults, overrides=overrides,
              options=plot_options(), note=note + ' Stale after 2 s.')
    p['interval'] = '100ms'
    return p


def xy_options(x, y=None):
    series = {'x': {'matcher': {'id': 'byName', 'options': x}}}
    if y:
        series['y'] = {'matcher': {'id': 'byName', 'options': y}}
    return dict(**plot_options(), mapping='auto', series=[series])


def scatter(oil=False, recorded=False):
    a, b, x, y = (8, 6, 'RPM', 'Oil') if oil else (18, 19, 'Lateral', 'Longitudinal')
    query = flux('pair', scope=RUN if recorded else LIVE, xfilter=match(a, recorded), yfilter=match(b, recorded),
                 x=x, y=y, xkey=CHANNELS[a]['key'], ykey=CHANNELS[b]['key'], xfactor=factor(a), yfactor=factor(b),
                 select=select_stream(recorded))
    custom = dict(show='points', pointSize=dict(fixed=5), pointShape='square', fillOpacity=55)
    if not oil:
        custom.update(axisCenteredZero=True, axisSoftMin=-1, axisSoftMax=1)
    labels = ('RPM · raw', 'Oil pressure · psi') if oil else ('Lateral G', 'Longitudinal G')
    return panel(901 if oil else 900, 'Oil pressure* vs RPM (raw)' if oil else 'G-G   /   lateral × longitudinal',
                 'xychart', query, defaults=dict(custom=custom, color=fixed(BLUE), decimals=2),
                 options=xy_options(x, y), overrides=[override(x, {'custom.axisLabel': labels[0]}),
                                                    override(y, {'custom.axisLabel': labels[1]})],
                 note='One pair per 100 ms bin from the same device and session. Incomplete bins are omitted. '
                      + ('* Provisional pressure. RPM scaling pending.' if oil else 'Both axes are signed.'))


def catalog():
    url = ('/d/osprey-recorded?var-session=${__data.fields.session:percentencode}'
           '&var-origin=${__data.fields.origin:raw}&var-encoding=${encoding}'
           '&from=${__data.fields.start_ms.numeric:raw}&to=${__data.fields.end_ms.numeric:raw}')
    link = [dict(title='Open run', url=url, targetBlank=False)]
    return table(2000, 'Saved runs   /   most recent first', flux('catalog'), {
        'open_run': {'displayName': 'Review', 'custom.cellOptions': {'type': 'data-links'}, 'links': link,
                     'custom.width': 100},
        'session': {'displayName': 'Session', 'links': link, 'custom.filterable': True, 'custom.minWidth': 280},
        'source': {'displayName': 'Origin', 'custom.filterable': True, 'custom.width': 130},
        'duration_s': {'displayName': 'Duration', 'unit': 's', 'decimals': 1, 'custom.width': 100},
        'start_ms': {'unit': 'dateTimeAsLocal', 'displayName': 'Started', 'custom.width': 188},
        'end_ms': {'unit': 'dateTimeAsLocal', 'displayName': 'Last sample', 'custom.width': 188},
        'samples': {'displayName': 'Frames', 'decimals': 0, 'custom.width': 110},
        'origin': {'custom.hidden': True}
    }, 'Filter the Session or Origin columns. Open run restores the exact recorded bounds. Covers the last 365 days.')


def summary():
    names = {'channel': 'Channel', 'can_id': 'CAN ID', 'unit': 'Unit', 'minimum': 'Min', 'average': 'Average',
             'maximum': 'Max', 'samples': 'Samples', 'data': 'Data', 'calibration': 'Calibration'}
    columns = {k: {'displayName': v} for k, v in names.items()}
    columns['samples']['decimals'] = 0
    columns['channel'].update({'custom.width': 192, 'custom.filterable': True})
    columns['can_id']['unit'] = 'string'
    columns['calibration']['custom.width'] = 178
    return table(2100, 'Run summary   /   full recorded run   ·   ${session}', channel_table(True), columns,
                 'All stored samples in the selected session and origin in the past 365 days, independent of zoom. '
                 'Each received frame counts once toward the average. A dash means no samples.')


def variables(page):
    encoding = dict(type='custom', name='encoding', label='Raw counts',
                    query='Signed big-endian : signed_be,Unsigned big-endian : unsigned_be',
                    current=dict(text='Signed big-endian', value='signed_be'))
    if page == 'recorded':
        source = '''import "influxdata/influxdb/schema"
name = if ${session:doublequote} == "2026-11-11__17-11-50__shop__no-driver" then "can3-all-live-20261111" else ${session:doublequote}
schema.tagValues(bucket: v.defaultBucket, tag: "source", start: -365d,
  predicate: (r) => r._measurement == "can3_raw" and r.session == name and (r.source == "usb" or r.source == "simulation"))'''
        return [dict(type='textbox', name='session', label='Run', hide=2, current=dict(text='', value=''), query=''),
                dict(type='query', name='origin', hide=2, datasource=DS, query=source, refresh=1,
                     current={}, options=[]), encoding]
    bounds = flux('sessions')
    if page == 'compare':
        # Put the preceding run first in B without removing any options from either picker.
        second = '''
  |> map(fn: (r) => ({r with position: 1}))
  |> cumulativeSum(columns: ["position"])
  |> map(fn: (r) => ({r with position: if r.position == 2 then 0 else r.position}))
  |> sort(columns: ["position"])'''
        names = '\n  |> map(fn: (r) => ({_value: r.source + " / " + r.session}))'
        return [dict(name=name, label=label, type='query', refresh=1, datasource=DS,
                     query=bounds + '\nbounds' + (second if name == 'right' else '') + names,
                     current={}, options=[]) for name, label in [('left', 'Run A'), ('right', 'Run B')]]
    # Only canonical session slugs may be interpolated raw. Other names use the catalog's encoded links.
    latest = bounds + '''
bounds
  |> limit(n: 1)
  |> map(fn: (r) => ({_value: if r.session =~ /^[a-zA-Z0-9_.-]+$/ then
    "var-origin=" + r.source + "&from=" + string(v: r.start / 1000000) + "&to=" + string(v: r.stop / 1000000 + 1) +
    "&var-session=" + r.session else "catalog"}))'''
    return [dict(type='custom', name='source', label='Input', query='USB receiver : usb,Simulation : simulation',
                 current=dict(text='USB receiver', value='usb')),
            dict(type='query', name='latest', hide=2, skipUrlSync=True, query=latest, datasource=DS,
                 refresh=1, current={}, options=[])]


def dashboard(page):
    live = page in LIVE_PAGES
    links = []
    for key, title in TITLES.items():
        if key == page:
            continue
        url = '/d/osprey-' + key
        if live and key in LIVE_PAGES:
            url += '?var-source=${source}'
        elif live and key == 'recorded':
            url += '?${latest:raw}'
        links.append(dict(title=title, type='link', url=url, targetBlank=False))
    d = dict(uid='osprey-' + page, title='Osprey Racing / ' + TITLES[page], schemaVersion=39, version=25,
             editable=True, tags=['osprey-racing', 'can3'], timezone='browser', graphTooltip=1,
             time={'from': 'now-1m' if page == 'can3' else 'now-5m', 'to': 'now'}, refresh='1s' if live else '',
             templating=dict(list=variables(page)), links=links, panels=[])
    if live:
        d['timepicker'] = dict(refresh_intervals=['1s', '2s', '5s', '10s', '30s', '1m'])
    if page == 'compare':
        d['timepicker'] = dict(hidden=True)
    return d


def row(d, height, *cells):
    y = max((p['gridPos']['y'] + p['gridPos']['h'] for p in d['panels']), default=0)
    x = 0
    for width, p in cells:
        p['gridPos'] = dict(x=x, y=y, w=width, h=height)
        x += width
        d['panels'].append(p)
    assert x == 24


def heading(d, pid, text):
    row(d, 1, (24, dict(id=pid, type='row', collapsed=False, panels=[], title=text)))


def banner(page):
    label = ''
    if page in LIVE_PAGES:
        label = ('<div style="background:#0b2546;color:#99ceff;padding:5px 10px;letter-spacing:2px;'
                 'font-family:monospace;font-weight:bold">▦ &nbsp;' + TITLES[page].upper() + '</div>')
    content = ('<div style="background:#061427;border-left:5px solid #248bff;padding:5px 10px;'
               'display:flex;align-items:center;justify-content:space-between;color:#cde8ff">'
               '<img src="/public/img/osprey/logo.png" alt="Osprey Racing" style="width:40%;max-width:186px">'
               '<b style="font-family:monospace;font-size:18px;letter-spacing:1px">D14</b>'
               '<img src="/public/img/osprey/d14.png" alt="D14" style="width:37%;max-width:144px"></div>' + label)
    return panel(1, '', 'text', options=dict(mode='html', content=content))


def race_control():
    d = dashboard('can3')
    row(d, 4, (9, banner('can3')), (15, health()))
    row(d, 4, (8, high_card(1100, 8, 'RPM raw   /   9,000')),
        (8, high_card(1101, 5, 'Coolant   /   100 °C')), (8, high_card(1102, 7, 'Oil*   /   212 °F')))
    row(d, 3, (24, last_values([1, 6, 21])))
    row(d, 6, (12, trace(8, 'Engine speed   /   raw', 8)),
        (12, trace(6, 'Oil pressure + temperature   /   provisional', 6, 7)))
    row(d, 6, (12, trace(5, 'Coolant temperature', 5)), (12, trace(3, 'Battery voltage', 1)))
    row(d, 7, (24, table(1103, 'Threshold breaches   /   last 60 s   ·   ${source:text}', flux('breaches'), {
        'Time': {'unit': 'dateTimeAsLocal'}, 'Channel': {'custom.width': 255},
        'Peak': {'color': fixed('red'), 'custom.cellOptions': dict(type='color-text')}, 'Limit': {}, 'Unit': {}
    }, 'One high peak per channel per second, checked before downsampling. Check reception if empty.')))
    heading(d, 1105, 'USB RECEIVER ONLY   /   independent of selected input')
    options = json.loads((CONFIG / 'templates/usb-alerts.json').read_text())
    row(d, 9, (24, panel(1104, 'Live receiver alerts   /   USB receiver', 'alertlist', options=options,
                         note='Native alerts evaluate every 10 s and always monitor USB, even during simulation.')))
    return d


def dynamics(d, recorded=False):
    def graph(*args):
        return trace(*args, recorded=recorded)
    row(d, 7, (24, graph(10, 'Driver inputs   /   front + rear brake pressure and throttle · provisional', 2, 3, 34)))
    row(d, 7, (12, graph(22, 'Longitudinal acceleration', 19)), (12, graph(21, 'Lateral acceleration', 18)))
    row(d, 10, (12, scatter(recorded=recorded)), (12, graph(23, 'Vertical acceleration', 20)))
    row(d, 7, (12, graph(13, 'Steering wheel + steered angle', 22, 23)), (12, graph(24, 'Yaw rate   /   raw', 35)))
    heading(d, 25, 'SUSPENSION   /   rear calibration pending')
    for a, b, n in [(26, 27, 24), (28, 29, 32)]:
        row(d, 6, (12, graph(a, CHANNELS[n]['name'], n)), (12, graph(b, CHANNELS[n+1]['name'], n+1)))
    row(d, 8, (24, graph(31, 'Wheel speeds   /   all corners · provisional', 36, 37, 38, 39)))


def powertrain(d, recorded=False):
    def graph(*args):
        return trace(*args, recorded=recorded)
    row(d, 7, (16, graph(8, 'Engine speed   /   raw', 8)), (8, graph(12, 'Gear   /   0 = neutral', 21)))
    row(d, 8, (12, graph(6, 'Oil pressure + temperature   /   provisional', 6, 7)),
        (12, scatter(oil=True, recorded=recorded)))
    row(d, 7, (8, graph(5, 'Coolant temperature', 5)), (8, graph(4, 'Coolant pressure   /   provisional', 4)),
        (8, graph(3, 'Battery voltage', 1)))
    row(d, 7, (8, graph(17, 'Lambda   /   provisional', 9)), (8, graph(18, 'Fuel pressure   /   provisional', 16)),
        (8, graph(19, 'Fuel level   /   raw', 17)))


def diagnostics(d):
    status = {'custom.cellOptions': dict(type='color-text'),
              'mappings': [dict(type='value', options={v: dict(text=v, color=c)
                           for v, c in [('Fresh', BLUE), ('Stale', 'orange'), ('No data', 'yellow')]})]}
    row(d, 16, (24, table(101, 'Channel health   /   ${source:text}', channel_table(False), {
        'State': {**status, 'custom.filterable': True}, 'Channel': {'custom.width': 184}, 'CAN': {'unit': 'string'},
        'Value': {}, 'Unit': {'custom.width': 100}, 'Hz': {'decimals': 1, 'custom.width': 68},
        'Age': {'unit': 'suffix: s'}, 'Calibration': {'custom.width': 178}
    }, 'Latest stored samples over 5 s. Values expire after 2 s. No data means no frames in 5 s.')))
    rx = '''from(bucket: v.defaultBucket)
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r.source == "${source}" and r._field == "signed_be")
  |> group()
  |> aggregateWindow(every: 1s, fn: count, createEmpty: true)
  |> keep(columns: ["_time", "_value"])'''
    row(d, 7, (24, panel(102, 'Reception history   /   stored frames per second', 'timeseries', rx,
                         defaults=dict(displayName='Frames/s', color=fixed(BLUE),
                                       custom=dict(drawStyle='bars', fillOpacity=65)), options=plot_options(),
                         note='Database query errors indicate the data source is unavailable. Counts include all input devices.')))


def analysis():
    d = dashboard('recorded')
    row(d, 3, (12, banner('recorded')), (12, panel(2010, 'Selected run   ${origin}', 'text',
        options=dict(mode='markdown', content='${session}\n\n**Open run** loads the complete recorded interval.'))))
    row(d, 6, (24, catalog()))
    heading(d, 2020, 'DRIVER INPUTS   /   selected interval')
    dynamics(d, recorded=True)
    heading(d, 2021, 'POWERTRAIN   /   selected interval')
    powertrain(d, recorded=True)
    heading(d, 2022, 'STATISTICS   /   full run and selected interval')
    row(d, 16, (24, summary()))
    row(d, 10, (24, last_values(list(CHANNELS), recorded=True)))
    events = flux('events', scope=RUN, fields=' or '.join(match(n, True) for n in LIMITS))
    d['annotations'] = dict(list=[dict(name='High readings', datasource=DS, query=events,
                                       enable=True, hide=False, iconColor='#ff805f', type='tags')])
    return d


def comparison():
    d = dashboard('compare')
    row(d, 3, (12, banner('compare')), (12, panel(2, 'Elapsed seconds   /   full runs', 'text',
        options=dict(mode='markdown', content='**A** solid blue &nbsp; · &nbsp; **B** dashed ice &nbsp; · &nbsp; '
                     'Zero is each run’s first stored frame. Select two sessions above.'))))
    for i, n in enumerate([8, 34, 2, 3, 22, 19, 18]):
        target = {key: flux('compare', choice=choice, id=n, series=key, factor=factor(n))
                  for key, choice in [('A', '${left:doublequote}'), ('B', '${right:doublequote}')]}
        options = xy_options('Seconds')
        custom = dict(show='lines', lineWidth=2, axisLabel=unit(n))
        overrides = [override('Seconds', {'custom.axisLabel': 'Elapsed seconds', 'unit': 'suffix: s'}),
                     override('B', {'color': fixed(ICE), 'custom.lineStyle': dict(fill='dash', dash=[7, 4])})]
        label = CHANNELS[n]['name'] + '   /   ' + calibration(n)
        row(d, 8, (24, panel(300+i, label, 'xychart', target, options=options,
                             defaults=dict(color=fixed(BLUE), custom=custom, decimals=display(n)['decimals']), overrides=overrides,
                             note='Signed samples in 100 ms intervals. Traces align by elapsed time from the first stored frame.')))
    return d


def dashboards():
    yield 'can3', race_control()
    for name, build in [('dynamics', dynamics), ('powertrain', powertrain), ('diagnostics', diagnostics)]:
        d = dashboard(name)
        row(d, 4, (9, banner(name)), (15, health()))
        build(d)
        yield name, d
    yield 'recorded-runs', analysis()
    yield 'compare', comparison()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=CONFIG / 'dashboards')
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=True)
    for name, definition in dashboards():
        (out / (name + '.json')).write_text(json.dumps(definition, indent=2) + '\n', encoding='utf-8')
