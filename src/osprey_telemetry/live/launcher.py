"""Desktop-launcher operations, independent of the GUI toolkit."""
from datetime import datetime
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import URLError
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .recorded_runs import LIVE_DASHBOARD, RECORDED_DASHBOARD, latest_recorded_url


class SetupError(RuntimeError):
    pass


def session_name(location, driver, started=None):
    parts = [location.strip().lower(), driver.strip().lower()]
    if not all(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', p) for p in parts):
        raise SetupError('Use letters, numbers and hyphens for location and driver. Use no-driver for a stationary test.')
    try:
        eastern = ZoneInfo('America/New_York')
    except ZoneInfoNotFoundError:
        raise SetupError('Eastern timezone data is missing. Install the GUI dependencies: pip install -e ".[gui]"') from None
    now = datetime.now(eastern) if started is None else started.astimezone(eastern)
    return now.strftime('%Y-%m-%d__%H-%M-%S') + '__' + '__'.join(parts)


def docker_path():
    candidates = [shutil.which('docker'), '/usr/local/bin/docker', '/opt/homebrew/bin/docker',
                  '/Applications/Docker.app/Contents/Resources/bin/docker']
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise SetupError('Docker was not found. Install Docker Desktop, then reopen this launcher.')


def command(args, root, timeout=12):
    try:
        return subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=timeout,
                              **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
    except FileNotFoundError:
        raise SetupError(f'{Path(args[0]).name} was not found.') from None
    except subprocess.TimeoutExpired:
        raise SetupError('The setup check timed out. Check Docker Desktop and try again.') from None


def check_docker(root):
    docker = docker_path()
    result = command([docker, 'info', '--format', '{{.ServerVersion}}'], root)
    if result.returncode:
        raise SetupError('Docker is not ready. Open Docker Desktop, wait for its engine, then check again.')
    return docker


def check_port(port, baud):
    if not port:
        raise SetupError('Connect the ground receiver, refresh ports, and select its USB serial port.')
    if not isinstance(baud, int) or baud <= 0:
        raise SetupError('Select a positive serial baud rate.')
    try:
        import serial
        from serial.tools.list_ports import comports
    except ImportError:
        raise SetupError('Serial support is missing. Install the GUI dependencies: pip install -e ".[gui]"') from None
    if port not in {p.device for p in comports()}:
        raise SetupError(f'{port} is not connected. Refresh ports and select the ground receiver.')
    if os.name != 'nt':
        lsof = shutil.which('lsof') or ('/usr/sbin/lsof' if Path('/usr/sbin/lsof').exists() else None)
        if lsof:
            # macOS exposes callout and dial-in aliases for the same device.
            aliases = [port]
            if port.startswith('/dev/cu.'):
                aliases.append(port.replace('/dev/cu.', '/dev/tty.', 1))
            result = command([lsof, '-t', *aliases], Path.cwd(), timeout=5)
            if result.stdout.strip():
                raise SetupError(f'{port} is in use. Close Arduino Serial Monitor or stop the other receiver, then retry.')
            if result.returncode not in (0, 1):
                raise SetupError('Unable to check serial-port ownership. Close other serial applications and retry.')
            if not os.access(port, os.R_OK | os.W_OK):
                raise SetupError(f'No permission to use {port}. Check serial-device permissions.')
            return  # Check ownership without opening/resetting the ESP32.
    # Windows opens serial ports exclusively; use a brief probe where lsof is unavailable.
    connection = serial.Serial(port=None, baudrate=baud, timeout=0.1)
    connection.dtr = False
    connection.rts = False
    if os.name != 'nt':
        connection.exclusive = True
    connection.port = port
    try:
        connection.open()
    except (serial.SerialException, OSError):
        raise SetupError(f'Cannot open {port}. It may be in use or unavailable. Close other serial applications and retry.') from None
    finally:
        connection.close()


class SessionController:
    """Run checks/capture in a worker; communicate with Tk only through a queue."""
    def __init__(self, root):
        self.root = Path(root)
        self.events = queue.Queue()
        self.active = False
        self.process = None
        self.worker = None
        self.cancel = threading.Event()
        self.stop_file = None
        self.uploading = False
        self.lock = threading.Lock()
        self.dashboard_lock = threading.Lock()
        self.dashboard_worker = None

    def emit(self, kind, value):
        self.events.put((kind, value))

    def _begin(self, work):
        with self.lock:
            if self.active:
                raise SetupError('A check or recording is already running in this window.')
            self.active = True
            self.cancel.clear()
        self.worker = threading.Thread(target=self._work, args=(work,))
        self.worker.start()

    def _work(self, work):
        try:
            work()
        except SetupError as error:
            self.emit('error', str(error))
        except Exception as error:
            self.emit('error', f'Launcher error ({type(error).__name__}). Local recordings remain in data/recordings/.')
        finally:
            with self.lock:
                self.active = False
                self.process = None
                self.stop_file = None
                self.uploading = False
            self.emit('state', 'idle')

    def _check_docker(self):
        try:
            docker = check_docker(self.root)
        except SetupError:
            self.emit('docker', 'Unavailable')
            self.emit('services', 'Unchecked')
            raise
        self.emit('docker', 'Ready')
        return docker

    def _check_port(self, port, baud):
        try:
            check_port(port, baud)
        except SetupError:
            self.emit('port', 'Unavailable' if port else 'No port')
            raise
        self.emit('port', 'Available')

    def _preflight(self, port, baud):
        self.emit('state', 'checking')
        self.emit('status', 'Checking Docker and the receiver port…')
        docker = self._check_docker()
        if self.cancel.is_set():
            return docker
        self._check_port(port, baud)
        self._check_configuration(docker)
        return docker

    def _check_configuration(self, docker):
        if not (self.root / '.env').is_file():
            raise SetupError('Local credentials are missing. Run python scripts/setup-env.py once, then retry.')
        config = command([docker, 'compose', 'config', '--quiet'], self.root)
        if config.returncode:
            # Compose diagnostics can include expanded values. Only expose known key names.
            missing = re.search(r'\b(GRAFANA_ADMIN_PASSWORD|INFLUX_ADMIN_PASSWORD|INFLUX_DB_API_TOKEN)\b',
                                config.stderr or '')
            if missing:
                raise SetupError(f'{missing[1]} is missing or empty. Run python scripts/setup-env.py, then retry.')
            raise SetupError('Docker Compose configuration failed. Run docker compose config --quiet for details.')

    def _wait_for_service(self, name, url):
        deadline = time.monotonic() + 45
        while not self.cancel.is_set():
            try:
                with urlopen(url, timeout=2) as response:
                    if response.status == 200:
                        return
            except (URLError, OSError):
                pass
            if time.monotonic() >= deadline:
                raise SetupError(f'{name} did not become ready. Check Docker Desktop and retry.')
            self.cancel.wait(0.5)

    def _start_services(self, docker, include_grafana=False):
        self.emit('state', 'preparing')
        self.emit('status', 'Starting InfluxDB and Grafana…')
        self.emit('services', 'Starting…')
        try:
            self._launch_services(docker, include_grafana)
        except SetupError:
            self.emit('services', 'Unavailable')
            raise
        self.emit('services', 'Unchecked' if self.cancel.is_set() else 'Ready')

    def _launch_services(self, docker, include_grafana):
        result = command([docker, 'compose', 'up', '-d', 'influxdb', 'grafana'], self.root, timeout=90)
        if result.returncode:
            raise SetupError('Telemetry services could not start. Check Docker Desktop and the setup guide.')
        from .usb_receiver import load_env
        load_env(self.root / '.env')
        health = os.getenv('INFLUX_URL', 'http://127.0.0.1:8086').rstrip('/') + '/health'
        self._wait_for_service('InfluxDB', health)
        if include_grafana and not self.cancel.is_set():
            self._wait_for_service('Grafana', 'http://127.0.0.1:3000/api/health')

    def start_services(self, dashboard=None):
        """Start the viewing stack without touching serial or creating a run."""
        if dashboard not in (None, 'live', 'recorded'):
            raise SetupError('Choose the live or recorded dashboard.')
        def work():
            self.emit('state', 'checking')
            docker = self._check_docker()
            self._check_configuration(docker)
            if self.cancel.is_set():
                return
            self._start_services(docker, include_grafana=True)
            if not self.cancel.is_set():
                self.emit('status', 'Grafana and InfluxDB are ready. Open a dashboard to view telemetry.')
                if dashboard:
                    self._emit_dashboard_url(dashboard)
        self._begin(work)

    def _emit_dashboard_url(self, dashboard):
        url = LIVE_DASHBOARD
        if dashboard == 'recorded':
            try:
                url = latest_recorded_url(self.root)
            except (OSError, ValueError, KeyError, RuntimeError):
                self.emit('warning', 'Could not determine the latest run time range. Opening Saved runs; click Open run to load a recorded interval.')
                url = RECORDED_DASHBOARD
        self.emit('dashboard_url', url)

    def open_dashboard(self, dashboard):
        """Open viewing links during capture without changing the receiver worker."""
        if dashboard not in ('live', 'recorded'):
            raise SetupError('Choose the live or recorded dashboard.')
        if not self.dashboard_lock.acquire(blocking=False):
            return
        def work():
            try:
                self._emit_dashboard_url(dashboard)
            finally:
                self.dashboard_lock.release()
        self.dashboard_worker = threading.Thread(target=work, daemon=True)
        self.dashboard_worker.start()

    def check(self, port, baud):
        def work():
            self._preflight(port, baud)
            if not self.cancel.is_set():
                self.emit('status', 'Ready to start. Docker is running and the port is available.')
        self._begin(work)

    def upload_recording(self, recording):
        """Keep the single-file entry point for callers outside the desktop queue."""
        path = Path(recording).expanduser()
        if not path.is_file() or path.suffix.lower() != '.jsonl':
            raise SetupError('Select an available completed .jsonl recording.')
        self.upload_recordings([path])

    def upload_recordings(self, recordings):
        """Start services once, then validate and replay each queued file in order."""
        paths = tuple(dict.fromkeys(Path(p).expanduser() for p in recordings))
        if not paths:
            raise SetupError('Choose at least one completed .jsonl recording.')
        total = len(paths)

        def work():
            self.emit('state', 'checking')
            self.emit('upload_log', f'Preparing {total} {"recording" if total == 1 else "recordings"}.')
            self.emit('status', 'Preparing to upload recordings…')
            docker = self._check_docker()
            self._check_configuration(docker)
            if not self.cancel.is_set():
                self._start_services(docker)
            if self.cancel.is_set():
                self.emit('status', 'Upload cancelled before writing any points.')
                return
            self.emit('state', 'uploading')
            completed = failed = 0
            for index, path in enumerate(paths, 1):
                if self.cancel.is_set():
                    break
                self.emit('upload_file', (str(path), 'Uploading'))
                self.emit('upload_log', f'[{index}/{total}] {path}')
                self.emit('status', f'Uploading {index} of {total} · {path.name}')
                try:
                    code = self._replay(path)
                except (OSError, SetupError) as error:
                    self.emit('upload_log', f'ERROR  {error}')
                    code = 1
                if code == 0:
                    completed += 1
                    result = 'Complete'
                elif self.cancel.is_set():
                    result = 'Cancelled'
                else:
                    failed += 1
                    result = 'Failed'
                self.emit('upload_file', (str(path), result))
                self.emit('upload_log', f'{result}  {path.name}')

            counts = f'{completed} of {total} uploaded'
            if self.cancel.is_set() and completed < total:
                message = f'Upload cancelled. {counts}. Retry to finish the remaining files.'
            elif failed:
                message = f'Upload failed for {failed} {"file" if failed == 1 else "files"}. {counts}. Check the upload log.'
            else:
                message = f'Upload complete. {counts}. Open Recorded runs to review the data.'
            self.emit('upload_log', message)
            self.emit('error' if failed else 'status', message)
        self._begin(work)

    def _replay(self, path):
        if path.suffix.lower() != '.jsonl' or not path.is_file():
            raise SetupError('Select an available completed .jsonl recording.')
        argv = [sys.executable, '-u', str(self.root / 'scripts/replay-usb.py'), str(path.resolve())]
        # Check cancellation and publish the child under the same lock used by stop().
        with self.lock:
            if self.cancel.is_set():
                return None
            process = subprocess.Popen(argv, cwd=self.root, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, errors='replace', bufsize=1,
                                       **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
            self.process = process
            self.uploading = True
        try:
            with process.stdout:
                for line in process.stdout:
                    self.emit('upload_log', line.rstrip())
        finally:
            code = process.wait()
            with self.lock:
                self.process = None
                self.uploading = False
        return code

    def start(self, port, baud, location, driver):
        session_name(location, driver)  # Validate before starting any services.
        def work():
            docker = self._preflight(port, baud)
            if self.cancel.is_set():
                return
            self._start_services(docker)
            if self.cancel.is_set():
                return
            # Recheck just before opening: another application may have claimed the port.
            self._check_port(port, baud)
            name = session_name(location, driver)
            with tempfile.TemporaryDirectory(prefix='osprey-session-') as temporary:
                marker = Path(temporary) / 'stop'
                argv = [sys.executable, '-u', str(self.root / 'scripts/receive-usb.py'),
                        '--port', port, '--baud', str(baud), '--session', name, '--stop-file', str(marker), '--channel-health']
                with self.lock:
                    if self.cancel.is_set():
                        return
                    process = subprocess.Popen(argv, cwd=self.root, stdout=subprocess.PIPE,
                                               stderr=subprocess.STDOUT, text=True, bufsize=1,
                                               **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
                    self.process = process
                    self.stop_file = marker
                self.emit('session', name)
                self.emit('state', 'recording')
                self.emit('status', 'Receiver started; waiting for readings…')
                assert process.stdout is not None
                recording_path = None
                try:
                    for line in process.stdout:
                        if 'Local recording: ' in line:
                            recording_path = line.split('Local recording: ', 1)[1].strip()
                        self.emit('log', line.rstrip())
                    code = process.wait()
                finally:
                    process.stdout.close()
                if recording_path:
                    self.emit('recording_closed', str(self.root / recording_path))
                if code:
                    raise SetupError('Receiver exited with an error. Check the log; the local recording is retained.')
                self.emit('status', 'Session finished. Check the final counters and Google Drive sync status.')
        self._begin(work)

    def stop(self):
        with self.lock:
            if not self.active:
                return
            self.cancel.set()
            marker = self.stop_file
            process = self.process
            if marker is not None and process is not None and process.poll() is None:
                marker.touch()  # Cooperative stop works without a Windows console signal.
            elif self.uploading and process is not None and process.poll() is None:
                process.terminate()
            # Queue the transition before the worker can acquire the lock and emit idle.
            self.emit('state', 'stopping')
            self.emit('status', 'Stopping the current operation…' if process is not None else 'Operation cancelled.')
