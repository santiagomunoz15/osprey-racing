"""Record ESP32 CAN3 and legacy USB messages and upload batches to InfluxDB."""
from .recording import Recording
import argparse
import logging
import json
import math
import os
from pathlib import Path
import queue
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)
MESSAGE = re.compile(
    r"(?:Received Data\s*(?:->|→)\s*)?Brake Pressure:\s*(\S+)\s*\|\s*Throttle:\s*(\S+)%\s*"
)


def parse_message(line):
    match = MESSAGE.fullmatch(line.strip())
    if not match:
        raise ValueError("Expected Brake Pressure: NUMBER | Throttle: NUMBER%")
    pressure, throttle = map(float, match.groups())
    if not all(math.isfinite(value) for value in (pressure, throttle)):
        raise ValueError("Measurements must be finite")
    if pressure < 0 or not 0 <= throttle <= 100:
        raise ValueError("Pressure must be nonnegative and throttle between 0 and 100")
    return pressure, throttle


class LineFramer:
    """Retain partial USB reads until newline; discard oversized messages."""
    def __init__(self, limit=4096):
        self.buffer = bytearray()
        self.limit = limit
        self.discarding = False
        self.discarded = 0

    def feed(self, data):
        lines = []
        for byte in data:
            if byte == 10:
                if not self.discarding:
                    lines.append(self.buffer.decode("utf-8", errors="replace"))
                self.buffer.clear()
                self.discarding = False
            elif not self.discarding:
                self.buffer.append(byte)
                if len(self.buffer) > self.limit:
                    self.buffer.clear()
                    self.discarding = True
                    self.discarded += 1
        return lines


def load_env(path):
    """Load local settings without replacing values already set in the environment."""
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def tag(value):
    if not value or any(c in value for c in "\r\n"):
        raise ValueError("Tags must be nonempty and contain no newlines")
    return value.replace("\\", "\\\\").replace(" ", "\\ ").replace(",", "\\,").replace("=", "\\=")


def make_point(line, timestamp_ns, device, source, session):
    # Ground ESP32 wraps each complete radio line with this display prefix.
    # Preserve the original text in the caller's JSONL recording.
    normalized = line.strip()
    prefix = "Received Data:"
    if normalized.startswith(prefix) and normalized[len(prefix):].lstrip().startswith("{"):
        line = normalized[len(prefix):].lstrip()
    if line.lstrip().startswith("{") or re.match(r"^\s*(?:[0-9A-Fa-f]{3}/\d+\s|ID:\s*0x|Received Data:\s*THROTTLE\s*\|)", line):
        from .can3 import make_can3_point
        return make_can3_point(line, timestamp_ns, device, source, session)
    pressure, throttle = parse_message(line)
    return (f"vehicle,device={tag(device)},source={tag(source)},session={tag(session)} "
            f"brake_pressure_raw={pressure},throttle_pct={throttle} {timestamp_ns}")


class InfluxWriter:
    def __init__(self, url, org, bucket, token):
        if urlparse(url).scheme not in ("http", "https"):
            raise ValueError("InfluxDB URL must use http or https")
        self.url = url.rstrip("/") + "/api/v2/write?" + urlencode(
            {"org": org, "bucket": bucket, "precision": "ns"})
        self.token = token

    def write(self, points):
        request = Request(self.url, data="\n".join(points).encode("utf-8"), method="POST",
                          headers={"Authorization": "Token " + self.token, "Content-Type": "text/plain"})
        try:
            with urlopen(request, timeout=5) as response:
                if response.status != 204:
                    raise RuntimeError(f"Unexpected InfluxDB status {response.status}")
        except HTTPError as error:
            # Avoid printing request headers, credentials, or server response bodies.
            raise RuntimeError(f"InfluxDB write rejected (HTTP {error.code})") from None
        except (URLError, TimeoutError, OSError):
            raise RuntimeError("InfluxDB connection failed") from None


def collect(args, inbox, stop, stats, recording=None):
    """USB reads continue in this thread while the main thread writes batches."""
    last_timestamp = 0
    from .channel_health import ChannelHealth
    health = ChannelHealth() if getattr(args, 'channel_health', False) else None
    last_report = 0

    def report_health(force=False):
        nonlocal last_report
        now = time.monotonic()
        if health is not None and (force or now - last_report >= 1):
            print('CHANNEL_HEALTH ' + json.dumps(health.snapshot(), separators=(',', ':')), flush=True)
            last_report = now

    report_health(force=True)

    def accept(line):
        nonlocal last_timestamp
        timestamp = max(time.time_ns(), last_timestamp + 1)
        last_timestamp = timestamp
        try:
            point = make_point(line, timestamp, args.device, args.source, args.session)
        except ValueError:
            point = None
        if recording is not None:
            recording.append({"type": "sample", "timestamp_ns": timestamp,
                              "raw": line, "point": point})
        if point is None:
            stats["invalid"] += 1
            return
        stats["received"] += 1
        if health is not None:
            health.observe(point)
        if args.local_only:
            return
        try:
            inbox.put_nowait(point)
        except queue.Full:
            stats["dropped"] += 1
            LOG.error("Upload queue full; locally saved measurements skipped for upload=%d", stats["dropped"])

    if args.simulate:
        from .can3 import CHANNELS
        channel_ids = tuple(CHANNELS) if getattr(args, "protocol", "legacy") == "can3" else ()
        deadline = time.monotonic()
        for index in range(args.samples):
            if stop.is_set():
                break
            if channel_ids:
                accept(json.dumps({"can_id": channel_ids[index % len(channel_ids)], "data": f"{index % 65536:04x}"}))
            else:
                accept(f"Received Data -> Brake Pressure: {index % 20 / 10} | Throttle: {index % 101}%")
            report_health()
            deadline += 1 / args.rate
            stop.wait(max(0, deadline - time.monotonic()))
        report_health(force=True)
        return
    import serial
    while not stop.is_set():
        report_health()
        framer = LineFramer()
        try:
            with serial.Serial(args.port, args.baud, timeout=0.1) as connection:
                LOG.info("USB connected: %s at %d baud", args.port, args.baud)
                while not stop.is_set():
                    for line in framer.feed(connection.read(max(1, min(connection.in_waiting, 4096)))):
                        accept(line)
                    report_health()
                    if framer.discarded:
                        stats["invalid"] += framer.discarded
                        framer.discarded = 0
        except serial.SerialException:
            LOG.warning("USB unavailable; reconnecting in 2 seconds")
            stop.wait(2)
    report_health(force=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Windows COM port or macOS /dev/cu.usbserial-* path")
    parser.add_argument("--protocol", choices=("legacy", "can3"), default="legacy",
                        help="Simulation format; USB automatically accepts legacy text and CAN3 JSON")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--list-ports", action="store_true")
    parser.add_argument("--simulate", action="store_true", help="Generate messages without an ESP32")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--rate", type=float, default=50, help="Simulation messages per second")
    parser.add_argument("--dry-run", action="store_true", help="Print measurements without database writes")
    parser.add_argument("--channel-health", action="store_true", help="Emit per-channel receive health once per second")
    parser.add_argument("--stop-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--sync-dir", type=Path, help="Copy closed recording to an existing Drive folder; otherwise use RECORDING_SYNC_DIR")
    parser.add_argument("--record", type=Path, help="New JSONL recording path (never overwritten)")
    parser.add_argument("--local-only", action="store_true", help="Record without InfluxDB")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--url")
    parser.add_argument("--org")
    parser.add_argument("--bucket")
    parser.add_argument("--device", default="esp32-receiver")
    parser.add_argument("--source", choices=("usb", "simulation"))
    parser.add_argument("--session", default="usb-" + str(time.time_ns()))
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--flush-interval", type=float, default=0.5)
    parser.add_argument("--queue-size", type=int, default=5000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.list_ports:
        from serial.tools.list_ports import comports
        ports = list(comports())
        for port in ports:
            print(f"{port.device}: {port.description}")
        if not ports:
            print("No serial ports detected. Connect the receiving ESP32 by USB.")
        return
    if not args.simulate and not args.port:
        parser.error("Choose --port or --simulate")
    if args.port and args.simulate:
        parser.error("Choose either --port or --simulate")
    if not args.simulate:
        try:
            import serial  # Check before starting the background reader.
        except ImportError:
            parser.error('Install the USB dependency: python -m pip install "pyserial>=3.5,<4"')
    if any(v <= 0 for v in (args.baud, args.samples, args.rate, args.batch_size,
                            args.flush_interval, args.queue_size)) or not all(
                                math.isfinite(v) for v in (args.rate, args.flush_interval)):
        parser.error("Rates, sizes, and intervals must be positive and finite")
    args.source = args.source or ("simulation" if args.simulate else "usb")
    for value in (args.device, args.source, args.session):
        tag(value)
    load_env(args.env_file)
    token = os.getenv("INFLUX_DB_API_TOKEN") or os.getenv("INFLUX_DB_API")
    if not args.dry_run and not args.local_only and not token:
        parser.error("Set INFLUX_DB_API_TOKEN in .env (never pass tokens on the command line)")
    writer = None if args.dry_run or args.local_only else InfluxWriter(
        args.url or os.getenv("INFLUX_URL", "http://127.0.0.1:8086"),
        args.org or os.getenv("INFLUX_ORG", "osprey-racing"),
        args.bucket or os.getenv("INFLUX_BUCKET", "telemetry-test"), token)
    inbox = queue.Queue(maxsize=args.queue_size)
    stop = threading.Event()
    stats = {"received": 0, "invalid": 0, "dropped": 0, "written": 0}
    path = args.record or Path("data/recordings") / (str(time.time_ns()) + ".jsonl")
    try:
        recording = Recording(path, {"session": args.session, "device": args.device,
                                    "source": args.source, "started_at_ns": time.time_ns(),
                                    "port": args.port, "baud": args.baud})
    except OSError as error:
        parser.error(f"Cannot create recording: {error}")
    LOG.info("Local recording: %s", path)
    failures = []
    def run_reader():
        try:
            collect(args, inbox, stop, stats, recording)
        except Exception as error:
            failures.append(error)
            stop.set()
            LOG.error("Recording/reader failed; stopping capture: %s", error)
    reader = threading.Thread(target=run_reader)
    reader.start()
    pending = []
    started = last_flush = time.monotonic()
    LOG.info("Session: %s; source: %s", args.session, args.source)
    def check_stop_request():
        if args.stop_file and args.stop_file.exists():
            raise KeyboardInterrupt
    try:
        while not failures and (reader.is_alive() or not inbox.empty() or pending):
            check_stop_request()
            try:
                pending.append(inbox.get(timeout=0.1))
            except queue.Empty:
                pass
            finished = not reader.is_alive() and inbox.empty()
            if pending and (len(pending) >= args.batch_size or finished or
                            time.monotonic() - last_flush >= args.flush_interval):
                if writer:
                    try:
                        writer.write(pending)
                    except RuntimeError as error:
                        LOG.error("%s; retaining batch and retrying in 2 seconds", error)
                        stop.wait(2)
                        # Leave queued points in the bounded inbox while retrying this batch.
                        while not stop.is_set():
                            check_stop_request()
                            try:
                                writer.write(pending)
                                break
                            except RuntimeError as error:
                                LOG.error("%s; retrying in 2 seconds", error)
                                stop.wait(2)
                else:
                    for point in pending:
                        print(point)
                if failures:
                    break
                stats["written"] += len(pending)
                pending.clear()
                last_flush = time.monotonic()
                LOG.info("Received=%d written=%d invalid=%d dropped=%d", stats["received"],
                         stats["written"], stats["invalid"], stats["dropped"])
    except KeyboardInterrupt:
        LOG.info("Stopping; unwritten queued points=%d", inbox.qsize() + len(pending))
    finally:
        stop.set()
        reader.join()
        recording.close()
        LOG.info("Final: received=%d invalid=%d dropped=%d written=%d elapsed=%.2fs",
                 *stats.values(), time.monotonic() - started)
        LOG.info("Recording retained at %s; replay it to recover unsent measurements", path)
    sync_dir = args.sync_dir or os.getenv("RECORDING_SYNC_DIR")
    if sync_dir and not failures and (args.source == "usb" or args.sync_dir is not None):
        from .drive_sync import copy_recording
        try:
            copied = copy_recording(path, sync_dir, args.session)
            LOG.info("Recording copied to Drive folder: %s", copied)
            LOG.info("Google Drive for desktop handles upload; check its sync status to confirm completion")
        except OSError as error:
            LOG.error("Drive copy failed: %s. Original retained at %s; retry with scripts/sync-recording.py", error, path)
            raise SystemExit(1)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
