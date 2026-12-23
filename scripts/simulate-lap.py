"""Create a two-minute CAN3 lap for Grafana threshold testing."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from osprey_telemetry.live.launcher import session_name
from osprey_telemetry.live.recording import read_points
from osprey_telemetry.live.simulated_lap import DURATION_SECONDS, EVENTS, generate_recording
from osprey_telemetry.live.usb_receiver import InfluxWriter, load_env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upload', action='store_true', help='Also load the completed run into local InfluxDB')
    parser.add_argument('--env-file', type=Path, default=Path('.env'))
    parser.add_argument('--record', type=Path, help='New JSONL path; existing files are never overwritten')
    args = parser.parse_args()
    # Place the entire lap in the past so Run Analysis can show it immediately.
    start_ns = (time.time_ns() // 1_000_000_000 - DURATION_SECONDS) * 1_000_000_000
    session = session_name('simulation-lap', 'no-driver', datetime.fromtimestamp(start_ns / 1e9, timezone.utc))
    path = args.record or Path('data/recordings') / f'{session}.jsonl'
    load_env(args.env_file)
    token = os.getenv('INFLUX_DB_API_TOKEN') or os.getenv('INFLUX_DB_API')
    if args.upload and not token:
        parser.error('Set INFLUX_DB_API_TOKEN in .env before uploading')
    try:
        count = generate_recording(path, session, start_ns)
        validated = sum(1 for _ in read_points(path))
        if validated != count:
            raise ValueError('Generated recording count does not match validation')
    except (OSError, ValueError, OverflowError) as error:
        parser.exit(1, f'Cannot create demo: {error}\n')
    print(f'SIMULATION: {session}\nRecording: {path}\nValidated {count:,} samples: 27 channels, 10 Hz, 120 seconds.')
    for event in EVENTS:
        print(f"{event['start_s']}–{event['end_s']} seconds: {event['description']}")
    if args.upload:
        writer = InfluxWriter(os.getenv('INFLUX_URL', 'http://127.0.0.1:8086'),
                              os.getenv('INFLUX_ORG', 'osprey-racing'),
                              os.getenv('INFLUX_BUCKET', 'telemetry-test'), token)
        batch = []
        try:
            for point in read_points(path):
                batch.append(point)
                if len(batch) == 1000:
                    writer.write(batch)
                    batch.clear()
            if batch:
                writer.write(batch)
        except RuntimeError as error:
            parser.exit(1, f'{error}. Recording retained; retry with scripts/replay-usb.py "{path}"\n')
        print('Uploaded to InfluxDB. Open Run Analysis:')
        query = urlencode({'var-session': session, 'var-origin': 'simulation', 'from': start_ns // 1_000_000,
                           'to': (start_ns + DURATION_SECONDS * 1_000_000_000) // 1_000_000})
        print(f'http://localhost:3000/d/osprey-recorded?{query}')
    else:
        print(f'To load into InfluxDB: python scripts/replay-usb.py "{path}"')


if __name__ == '__main__':
    main()
