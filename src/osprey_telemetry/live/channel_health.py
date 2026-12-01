"""Receive-side health for validated CAN3 points, independent of database writes."""
from collections import deque
import re
import time

from .can3 import CHANNELS


class ChannelHealth:
    window = 5.0
    stale_after = 2.0

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.channels = {}

    def observe(self, point):
        if not point.startswith('can3_raw,'):
            return
        match = re.search(r',can_id=(\d+),', point)
        raw = re.search(r'unsigned_be=(-?\d+)i,signed_be=(-?\d+)i', point)
        if not match or not raw or int(match[1]) not in CHANNELS:
            return
        cid = int(match[1])
        state = self.channels.setdefault(cid, {'count': 0, 'times': deque()})
        now = self.clock()
        state['count'] += 1
        state['last'] = now
        state['raw'] = [int(raw[1]), int(raw[2])]
        state['times'].append(now)
        self._prune(state, now)

    def _prune(self, state, now):
        while state['times'] and state['times'][0] <= now - self.window:
            state['times'].popleft()

    def snapshot(self):
        now = self.clock()
        duration = min(self.window, max(now - self.started, 0.001))
        rows = []
        for cid in CHANNELS:
            state = self.channels.get(cid)
            if state is None:
                rows.append({'can_id': cid, 'count': 0, 'age': None, 'hz': 0, 'raw': None})
                continue
            self._prune(state, now)
            rows.append({'can_id': cid, 'count': state['count'],
                         'age': round(max(0, now - state['last']), 2),
                         'hz': round(len(state['times']) / duration, 1), 'raw': state['raw']})
        return rows
