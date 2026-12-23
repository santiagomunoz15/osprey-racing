"""Deterministic CAN3 demo data for dashboard testing, not vehicle calibration."""
import json
import math
import os
from pathlib import Path

from .can3 import CHANNELS
from .usb_receiver import make_point, tag

DURATION_SECONDS = 120
SAMPLE_RATE_HZ = 10
DEVICE = 'simulated-can3'
EVENTS = [
    {'start_s': 40, 'end_s': 46, 'description': 'Hold 9,500 RPM above the 9,000 threshold'},
    {'start_s': 78, 'end_s': 94, 'description': 'Oil temperature held above 100 degrees C'},
]

SPEED = [(0, 8), (8, 18), (16, 28), (20, 30), (24, 12), (30, 14),
         (35, 23), (40, 32), (46, 34), (50, 16), (56, 14), (62, 26),
         (67, 28), (72, 13), (78, 15), (84, 27), (90, 29), (96, 12),
         (102, 18), (108, 28), (114, 20), (120, 8)]
RPM = [(0, 4200), (8, 6500), (14, 8200), (16, 6800), (20, 8800),
       (24, 5200), (30, 6000), (35, 7900), (38, 8600), (40, 9500),
       (46, 9500), (48, 8500), (50, 5800), (56, 5700), (62, 8200),
       (67, 8800), (72, 5400), (78, 6100), (84, 8100), (90, 8900),
       (96, 5200), (102, 6800), (108, 8800), (114, 7000), (120, 4200)]


def interpolate(anchors, seconds):
    """Smooth values and first derivatives at the scenario's control points."""
    if seconds <= anchors[0][0]:
        return anchors[0][1]
    for (start, first), (end, last) in zip(anchors, anchors[1:]):
        if seconds <= end:
            fraction = (seconds - start) / (end - start)
            return first + (last - first) * fraction * fraction * (3 - 2 * fraction)
    return anchors[-1][1]


def pulse(seconds, start, end):
    return math.sin(math.pi * (seconds - start) / (end - start)) ** 2 if start < seconds < end else 0


def lap_values(seconds):
    """Display units for scaled channels; synthetic raw counts for pending ones.

    RPM counts equal RPM in this demo only. Fuel level and yaw remain raw in
    Grafana; their illustrative counts do not establish real sensor conversions.
    """
    speed = interpolate(SPEED, seconds)
    acceleration = (interpolate(SPEED, seconds + 0.01) - interpolate(SPEED, seconds - 0.01)) / 0.02
    longitudinal = acceleration / 9.80665
    lateral = (1.35 * pulse(seconds, 22, 31) - 1.5 * pulse(seconds, 49, 59)
               + 1.6 * pulse(seconds, 70, 80) - 1.4 * pulse(seconds, 93, 103)
               + 1.2 * pulse(seconds, 111, 120))
    yaw = lateral * 9.80665 / speed
    steered = math.degrees(math.atan(1.55 * yaw / speed))
    bumps = 0.9 * pulse(seconds, 32, 33) + 1.2 * pulse(seconds, 82, 83)
    vibration = 0.035 * math.sin(seconds * 17)
    rpm = interpolate(RPM, seconds)
    braking = min(1, max(0, -longitudinal / 0.7))
    throttle = max(0, min(100, 27 + max(0, longitudinal) * 180 - braking * 100))
    if 39 <= seconds <= 46:
        throttle = 100
    gear = 1 if speed < 14 else 2 if speed < 22 else 3 if speed < 30 else 4
    oil_temperature = interpolate([(0, 90.6), (45, 96.1), (70, 98.9), (78, 102.2),
                                   (88, 103.3), (94, 102.2), (105, 97.8), (120, 95.6)], seconds)
    common = 1.4 * math.sin(seconds * 8) + 5 * bumps
    front = 24 - longitudinal * 10
    rear = 26 + longitudinal * 8
    roll = lateral * 6
    wheel_delta = yaw * 0.6
    values = {
        'battery_voltage': 13.8 + 0.12 * math.sin(seconds * 0.8) - braking * 0.1,
        'brake_front': braking * 780, 'brake_rear': braking * 560,
        'coolant_pressure': 12 + (rpm - 4000) / 4000 + 0.3 * math.sin(seconds),
        'coolant_temperature': interpolate([(0, 78), (45, 85), (90, 94), (120, 89)], seconds),
        'oil_pressure': 24 + rpm * 0.0045 + 0.7 * math.sin(seconds * 3),
        'oil_temperature': oil_temperature, 'engine_speed': rpm,
        'lambda': 1.1 if braking > 0.3 else 0.9 if throttle > 70 else 1.0,
        'fuel_pressure': 43 + 0.6 * math.sin(seconds * 0.7) - throttle * 0.006,
        'fuel_level': 750 - seconds * 0.12 + 5 * lateral,
        'g_lat': lateral, 'g_long': longitudinal,
        'g_vert': 1 + bumps + vibration, 'gear': gear,
        'steering_wheel_angle': steered * 5, 'steered_angle': steered,
        'suspension_fl': front + roll + common,
        'suspension_fr': front - roll + common * 0.9,
        'suspension_rl': rear + roll * 0.8 + common * 0.7,
        'suspension_rr': rear - roll * 0.8 + common * 0.8,
        'throttle': throttle, 'yaw_rate': math.degrees(yaw),
        'wheel_speed_fl': speed - wheel_delta, 'wheel_speed_fr': speed + wheel_delta,
        'wheel_speed_rl': speed - wheel_delta + throttle * 0.002,
        'wheel_speed_rr': speed + wheel_delta + throttle * 0.002,
    }
    return values


def encode_frame(channel, value):
    """Invert today's dashboard factor without modifying the channel map."""
    display = channel['display']
    factor = display['factor'] if display['factor'] is not None else 1
    offset = display['offset'] if display['offset'] is not None else 0
    raw = round((value - offset) / factor)
    signed = display['field'] != 'unsigned_be'
    payload = raw.to_bytes(channel['length'], 'big', signed=signed)
    return json.dumps({'can_id': channel['can_id'], 'data': payload.hex().upper()}, separators=(',', ':'))


def generate_recording(path, session, start_ns):
    """Write a new replay-compatible synthetic recording; never overwrite one."""
    tag(session)
    if type(start_ns) is not int or start_ns <= 0:
        raise ValueError('Start timestamp must be positive integer nanoseconds')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = dict(type='session', version=1, session=session, source='simulation',
                    device=DEVICE, synthetic=True, duration_seconds=DURATION_SECONDS,
                    sample_rate_hz=SAMPLE_RATE_HZ, start_ns=start_ns,
                    end_ns=start_ns + DURATION_SECONDS * 1_000_000_000,
                    events=EVENTS, purpose='Dashboard threshold demonstration; not calibration or real car data',
                    assumptions='Uses current display factors. Pending RPM, fuel level and yaw channels use illustrative raw counts.')
    count = 0
    with path.open('x', encoding='utf-8') as output:
        output.write(json.dumps(metadata) + '\n')
        for step in range(DURATION_SECONDS * SAMPLE_RATE_HZ):
            values = lap_values(step / SAMPLE_RATE_HZ)
            for index, channel in enumerate(CHANNELS.values()):
                # Unique nanoseconds preserve strict replay order across channels.
                timestamp = start_ns + step * (1_000_000_000 // SAMPLE_RATE_HZ) + index
                raw = encode_frame(channel, values[channel['key']])
                point = make_point(raw, timestamp, DEVICE, 'simulation', session)
                output.write(json.dumps(dict(type='sample', timestamp_ns=timestamp, raw=raw, point=point)) + '\n')
                count += 1
        # This is generated data, so flush once after completion rather than at
        # every sample as the hardware receiver does for crash recovery.
        output.flush()
        os.fsync(output.fileno())
    return count
