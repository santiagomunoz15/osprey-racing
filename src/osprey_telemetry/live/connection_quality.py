"""Summarize observed CAN3 reception in a completed, validated recording."""
import json
from pathlib import Path
import re

from .can3 import CHANNELS
from .channel_health import ChannelHealth
from .recording import read_points


GAP_SECONDS = ChannelHealth.stale_after
_CAN_ID = re.compile(r',can_id=(\d+),channel=[a-z0-9_]+ ')


def summarize_connection(path):
    """Measure reception between the first and last valid CAN3 samples.

    These laptop receive timestamps cannot identify packet loss or its cause.
    A missing channel has no measurable rate or silence interval.
    """
    path = Path(path)
    with path.open(encoding='utf-8') as source:
        header = json.loads(source.readline())
    channels = {cid: {'count': 0, 'first_ns': None, 'last_ns': None,
                      'longest_ns': 0, 'gaps': 0} for cid in CHANNELS}
    start = end = None
    threshold_ns = int(GAP_SECONDS * 1_000_000_000)
    for point in read_points(path):
        if not point.startswith('can3_raw,'):
            continue
        match = _CAN_ID.search(point)
        if not match or int(match[1]) not in channels:
            continue
        cid = int(match[1])
        timestamp = int(point.rsplit(' ', 1)[1])
        start = timestamp if start is None else start
        end = timestamp
        channel = channels[cid]
        if channel['last_ns'] is None:
            channel['first_ns'] = timestamp
        else:
            gap = timestamp - channel['last_ns']
            channel['longest_ns'] = max(channel['longest_ns'], gap)
            channel['gaps'] += gap > threshold_ns
        channel['last_ns'] = timestamp
        channel['count'] += 1
    if start is None:
        raise ValueError('This recording contains no valid CAN3 samples.')
    duration = (end - start) / 1_000_000_000
    for channel in channels.values():
        if not channel['count']:
            channel.update(rate_hz=None, longest_seconds=None, gaps=None)
            continue
        for gap in (channel['first_ns'] - start, end - channel['last_ns']):
            channel['longest_ns'] = max(channel['longest_ns'], gap)
            channel['gaps'] += gap > threshold_ns
        channel['longest_seconds'] = channel['longest_ns'] / 1_000_000_000
        channel['rate_hz'] = channel['count'] / duration if duration else None
    return {'session': header['session'], 'source': header['source'], 'start_ns': start,
            'end_ns': end, 'duration_seconds': duration, 'channels': channels}


def format_connection(summary):
    channels = summary['channels']
    seen = sum(bool(row['count']) for row in channels.values())
    lines = [f"Session: {summary['session']}", f"Source: {summary['source']}",
             f"Observed span: {summary['duration_seconds']:.1f} s  |  Channels seen: {seen}/{len(CHANNELS)}",
             f'Silence gaps: longer than {GAP_SECONDS:g} s (including start and end of the observed span)',
             '', f"{'CAN ID':<8} {'Channel':<22} {'Samples':>8} {'Avg Hz':>8} {'Gaps':>6} {'Longest':>10}"]
    for cid, definition in CHANNELS.items():
        row = channels[cid]
        if row['count']:
            rate = f"{row['rate_hz']:.2f}" if row['rate_hz'] is not None else '—'
            lines.append(f"0x{cid:03X}    {definition['name']:<22} {row['count']:>8} {rate:>8} {row['gaps']:>6} {row['longest_seconds']:>8.1f} s")
        else:
            lines.append(f"0x{cid:03X}    {definition['name']:<22} {'No data':>8}")
    lines += ['', 'Rates use the full first-to-last CAN3 sample span, not only times when a channel was active.',
              'Receive gaps can have several causes; they do not measure radio packet loss or signal strength.',
              'Time before the first and after the last valid CAN3 sample is not recorded here.']
    return '\n'.join(lines)
