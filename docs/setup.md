# First-time setup

Use this once per computer. For each test session, follow [Daily operation](session-quickstart.md).

The current capture path is **C125 CAN3 → CAN transceiver → car ESP32-WROVER →
RFD900x radio pair → ground ESP32 → USB → Python receiver**. The receiver writes
to local InfluxDB and a JSONL recording; Grafana displays live and recorded
readings. Reviewing or generating a recorded run does not require the car or
radio hardware.

## Install and clone

Install Git, Docker Desktop and Python **3.10 or newer**. Arduino IDE and its
ESP32 board package are needed only to flash firmware, not to review saved runs.
Clone the repository and open a Terminal in it:

```sh
git clone https://github.com/santiagomunoz15/osprey-racing.git
cd osprey-racing
```

## Create the Python environment

On macOS/Linux, use a Python 3.10+ interpreter:

```sh
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[gui]'
```

If `python3` is older than 3.10, use the installed newer interpreter instead.
On Windows PowerShell:

```powershell
py -3 --version
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[gui]'
```

The remaining Python commands assume this environment is activated.

### Desktop launcher setup

The launcher uses Python's Tkinter GUI toolkit. Verify it with
`python -m tkinter`; a small test window should open. Standard python.org
Windows/macOS installers include Tk support. Homebrew Python needs its matching
Tk package; for Python 3.12, run `brew install python-tk@3.12`. On Linux, install
your distribution's Tkinter package for the selected Python version.

Launch with `python scripts/telemetry-gui.py`. The launcher uses the team
wordmark in [logo.png](../data/images/logo.png) and its bird for the window
icon on supported desktops. On macOS, double-clicking
`Telemetry.command` uses the checkout's `.venv` automatically and closes its
dedicated Terminal window after a clean GUI exit. Terminal windows containing
other tabs remain open. macOS may request permission to control Terminal on first use.
Command-line-only installations can use `.[live]` instead of `.[gui]` and do not
need Tk. Install `tzdata` as well if the system lacks an IANA time-zone database
and the simulated-lap script reports missing Eastern timezone data; the GUI
dependencies already include it.

## Configure local credentials and storage

Generate `.env` directly; do not copy another teammate's credentials:

```sh
python scripts/setup-env.py
```

The script fills missing or empty credential entries and preserves populated
values. If the launcher reports a missing variable such as `INFLUX_ADMIN_PASSWORD`,
run the script again. Keep the populated `.env` private. On an existing database,
recover its original credentials if they were lost. Newly generated values only
initialize a new database.

Open Docker Desktop and wait for its engine, then run:

```sh
docker compose config --quiet
docker compose up -d influxdb grafana
```

The GUI's **Open Docker** button can open Docker Desktop. Its **Start services**
button starts Grafana and InfluxDB without opening a serial port or starting
a capture session. The **Live dashboard** and **Recorded runs** buttons also
start the services when idle and open the selected dashboard after readiness
checks. Docker's engine must be running before those checks succeed.

Open http://localhost:3000/d/osprey-can3. The Grafana username is `admin`; use
`GRAFANA_ADMIN_PASSWORD` from this computer's `.env`. Services bind to localhost.
InfluxDB defaults to organization `osprey-racing`, bucket `telemetry-test` and
http://127.0.0.1:8086. Grafana connects to it inside Docker using the configured
token. No internet is required for capture once dependencies and Docker images
are installed; Google Drive synchronization requires a connection.

The Compose command above also mounts the D14 and team artwork in Grafana.
Use it after upgrading an existing checkout so Docker picks up the new mount.
Dashboard JSON files reload through provisioning. To reload changed native
alert rules, restart Grafana once:

```sh
docker compose restart grafana
```

CAN3 then provides three high-limit cards, a recent-breach table and a
**Live receiver alerts · USB receiver** panel. Native rules check USB telemetry
every 10 seconds; external notifications are muted. See
[Live alerting](technical-reference.md#live-alerting) for freshness and missing-data
behavior. Existing manually configured rules and notification policies are not
replaced by this provisioning.

Database initialization only runs on a new volume. Editing `.env` afterward
does not rotate passwords/tokens already stored in the databases. Docker volumes
persist across restarts; `docker compose stop` is safe for ending services.
Do not remove volumes to stop a run. Git does not transfer these databases.

## Prepare the car and ground ESP32s

### Car: CAN3 streaming firmware

Open [can3_stream.ino](../firmware/can3_stream/can3_stream.ino) in Arduino IDE.
Keep [radio_config.h](../firmware/can3_stream/radio_config.h) in the same
`firmware/can3_stream/` folder as the `.ino`; Arduino should show it as another
sketch tab. Opening or copying only the `.ino` without this header causes the
`radio_config.h` not found error.

Select **ESP32 Wrover Module** for the current car board and upload speed
**115200**. Use the board setting matching the hardware for any replacement.
The configured connections are:

| Interface | Configuration |
| --- | --- |
| CAN through transceiver | ESP32 GPIO4 TX, GPIO5 RX; 1 Mbit/s; NORMAL mode |
| Radio UART2 | ESP32 GPIO19 TX → radio RX; radio TX → ESP32 GPIO18 RX |
| Radio UART and USB | 115200 baud |

GPIO18 RX / GPIO19 TX were confirmed for both car and ground boards. GPIO16/17
are reserved for PSRAM in this WROVER setup and must not be used for the radio.
Retain the verified wiring, with UART TX connected to the opposite device's RX.

The car sketch forwards the latest values for all 27 configured CAN IDs as
newline-delimited raw JSON over USB and radio, with at most 10 updates per
second per channel. A channel only produces output after a new valid CAN frame
arrives. The radio UART startup message establishes initialization, not an RF
link or incoming CAN data.

### Ground: radio-to-USB bridge

The ground ESP32 uses the team's separate UART-to-USB bridge sketch at 115200
baud, with RX GPIO18 / TX GPIO19. That sketch is not included in this repository.
Its `Received Data: ` prefix is accepted by the Python receiver. The car
`can3_stream` sketch requires a CAN transceiver and is not the ground bridge.
Connect the laptop to the **ground ESP32** for wireless capture; select that
board's USB serial port in the GUI. Direct USB capture from the car ESP32 is
also supported for bench checks.

Close the Python receiver before flashing. Close Arduino Serial Monitor before
starting Python. Only one program can own the USB port. A teammate who only
replays downloaded recordings does not need an ESP32.

See [Wireless transport](technical-reference.md#rfd900x2-wireless-transport) for
radio settings and the bench-test sequence. All-channel wireless throughput,
range and running-car behavior still require hardware testing. Before a real
test, use the GUI's **Channel health** tab during capture to confirm that all
expected channels are arriving.

## Optional automatic Google Drive sharing

Install Google Drive for desktop and sign in with an account that can access the
team's Shared drive. Find or create the **Telemetry Runs** folder in Finder or
File Explorer. Shared-drive desktop uploads require suitable write permissions.
Add this computer's real existing folder path to its private `.env`:

```dotenv
RECORDING_SYNC_DIR="/path/to/Shared drives/Osprey Racing/Telemetry Runs"
```

On macOS, select the folder in Finder and press Option–Command–C to copy its path.
Each computer uses its own path; the personal path is not stored in Git.

A newly started USB receiver reads this setting. After recording closes, it
copies the completed JSONL file there and verifies the copy's SHA-256 hash.
Google Drive for desktop handles the upload; check its sync status to confirm
cloud availability. The original stays in `data/recordings/`. An unavailable
folder produces an error and leaves the original for retry. Simulations are not
copied automatically. Removing the setting disables automatic copies.

## Verify installation

Run the unit tests, then generate and upload a two-minute demonstration lap:

```sh
python -m unittest discover -s tests -q
python scripts/simulate-lap.py --upload
```

The services must be running for `--upload`. The script generates all 27
channels at 10 Hz (32,400 samples), validates a local JSONL recording, then loads
it into InfluxDB. Generation is offline and does not take two minutes to run.
Open its printed **Run Analysis** link to load the simulated lap and its
absolute start/end dates together. The catalog's **Origin** column labels it
**Simulation**; it is not a live car test. RPM reaches 9,500 at 40–46 seconds to
exercise the 9,000 threshold, and oil temperature crosses 100°C later in the lap.
These values illustrate the graphs and do not establish sensor calibration or
safe operating limits.

The JSONL stays in `data/recordings/`; generated laps are not automatically
copied to Drive. Omit `--upload` to create only the local recording and follow
the printed replay command when ready to load it. A historical simulated lap
appears in **Run Analysis** at its recorded dates.
It does not exercise current live alerting: the generated readings are historical
and tagged as simulation, while the native alert rules monitor fresh USB data.

For saved real or simulated runs, choose **Open run** in the Run Analysis
catalog to load the test's actual time range. The GUI's **Recorded runs** button
opens the latest stored run with those bounds automatically. Check **Run summary**
for Min, Average and Max across all 27 channels. The
demonstration contains 1,200 samples per channel; its RPM maximum should be 9,500
and its oil-temperature maximum 103.3°C. Zooming a graph leaves this summary unchanged.

Continue with [Daily operation](session-quickstart.md).
