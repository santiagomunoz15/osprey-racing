# Daily operation

Complete [First-time setup](setup.md) once. Run commands from the repository root
with its Python environment activated.

## Desktop launcher

On macOS, double-click **Telemetry.command** in the project folder in Finder. On other
systems, activate the project environment and run `python scripts/telemetry-gui.py`.

The top bar shows the session state and elapsed recording time on every tab.
The blue **Start session** button changes to **Cancel** during setup and to
**Stop & save** during capture. The dashboard links remain available during capture.
In narrower windows, **Live dashboard** appears as **Live**.

![Telemetry Setup with live counters, session fields, system status and the receiver log](telemetry-launcher.png)

1. Open the **Telemetry Setup** tab, connect the ground ESP32 to the laptop by
   USB, and close Arduino Serial Monitor or other receivers. The car-side chain
   is C125 CAN3 → CAN transceiver → car ESP32 → RFD900x radio pair → ground ESP32.
2. Enter **Location** and **Driver** (defaults: `shop`, `no-driver`). The launcher
   adds the actual start date/time in Eastern time automatically.
3. Select the USB serial port. The launcher uses **115200 baud** automatically. Use
   **Refresh ports** after connecting hardware.
4. Click **Check setup** to verify Docker and port availability. If Docker is
   stopped, click **Open Docker**, wait for its engine, and check again.
5. Click **Start session**. It repeats the checks, starts InfluxDB and Grafana,
   waits for InfluxDB, then starts capture. Use **Live dashboard** and select
   **USB receiver**. Confirm Received and Written increase; an open port alone
   does not establish that CAN data is arriving.
6. Click **Stop & save** and wait for completion and the Drive-copy log. Closing
   the window during capture requests the same stop and waits for cleanup.
   InfluxDB and Grafana remain running. Use **Recorded runs** to review the run.

To review data without the car connected, click **Start services** next to
**Grafana + InfluxDB** in **System status**.
This starts the two services without opening a serial port or creating a session.
**Live dashboard** and **Recorded runs** also start both services when the launcher
is idle, wait for readiness, then open the selected dashboard in the browser.
During capture, these buttons open the dashboards while recording continues.

After capture stops, **Connection quality** analyzes the completed local
recording. You can also choose a completed recording from another run. The tab
shows samples, average receive rate, silence gaps longer than two seconds and
the longest silence for each channel. Rates cover the span from the first to
the last valid CAN3 sample; gaps include the edges of that span. Channels with
no data have no measurable rate or gap. Time before the first and after the
last sample is unknown. Gaps can have several causes and are not packet-loss
or signal-strength measurements.

Use **Copy summary** for a text table you can paste into a team message.
For a printable post-run report, click **Save report…** on that tab after the
summary appears. Choose where to save the standalone HTML file, then share it
or open it in a browser and print to PDF. It includes channel statistics,
calibration labels, connection quality and observations against supported
current Grafana high-threshold rules. Threshold observations are recorded sample
checks, not a history of Grafana alert firings. The report uses the current
conversion settings and does not require a running database.
**Recorded runs** opens the most recently started stored run with its actual
start and end dates, even when the test took place several days earlier. With
no saved runs, it opens the catalog. The latest run can be a simulation; check
**Origin** in the catalog before analyzing it as vehicle data.

### Verify channels in the launcher

Start a session from **Telemetry Setup**, then open **Channel health**.
Both tabs show the running totals and a strip with one segment per CAN ID in
channel order. The strip stays dark blue when capture is idle. During capture,
**Live channels** counts channels currently receiving data.

The table lists all 27 CAN IDs, with status, received frames per second, time
since the last reading, total frames and unsigned/signed raw values. Type a
name, CAN ID or status such as `throttle`, `0x022` or `stale` into **Filter
channels** to narrow the rows. The counters always cover the entire session.

- **Receiving** (cyan) means a valid channel message arrived within two seconds.
- **Stale** (amber) means the channel was seen but has not updated for over two seconds.
- **No data** (red) means the channel has not been seen during this session.
- **Stopped** means capture has ended. The last session's counts remain visible.

Health updates about once per second directly from the serial reader, independently
of InfluxDB writes. Rates average the last five seconds (or elapsed time for a
new session) and measure messages received by the laptop, rather than the dash's
original CAN transmit rate. Raw values precede dashboard scaling/calibration.
A zero sensor value still counts as received data. New sessions reset the table.
Use the **Receiver log** on **Telemetry Setup** for connection and database errors. Arduino Serial Monitor
must stay closed while the Python receiver owns the port.
**Clear** clears the visible log only. Recordings and counters are preserved.

The launcher reports a busy port and leaves its owning application running.
The local JSONL recording is written continuously. If shutdown reports buffered
points, use the replay command below to recover them. Check Google Drive's sync
status to confirm cloud upload after the completed recording is copied.

## Watch live thresholds

On **Race Control**, select **USB receiver** and check the high-limit cards for RPM,
coolant and oil temperature. They turn red at 9,000 counts (assumed RPM), 100°C
and 212°F respectively. Readings must be no more than two seconds old; stale or
missing readings show an amber status. Dashboard refresh is once per second.

**Threshold breaches / last 60 s** retains the highest above-limit reading per
channel per second, so a brief received peak can remain visible after its latest
value returns to normal. Rows represent breach intervals, rather than a count of
separate threshold crossings. **Live receiver alerts / USB receiver** shows the
three native Grafana rules. Those evaluate every 10 seconds with no pending
delay, using the maximum received in the last 10 seconds while requiring a fresh
reading within two seconds. No-data and query-error states remain visible.

These are on-screen alerts; external notifications are muted. Choosing
**Simulation** changes the cards and breach table but never changes the native
USB alert rules. Periodic checks and the firmware's up-to-10-Hz stream cannot
guarantee an alarm for every sensor transient. See the
[alert reference](technical-reference.md#live-alerting) for configuration details.

![Race Control with 27 fresh simulated channels and an oil temperature above the configured review threshold](grafana-race-control.png)

**Diagnostics** lists the latest stored readings for every channel. Filter by
**State** to find stale or missing signals. The launcher shows reception at the
serial port, so a difference between these views can point to an upload problem.
**Vehicle Dynamics** pairs the brake traces and shows all four wheel speeds
together. **Powertrain** includes oil pressure against raw RPM counts.

## Command-line alternative

### 1. Prepare the laptop and car

Open Docker Desktop and wait for the engine. Connect the ground ESP32 by USB,
then power the car/dash and radio chain when ready. For a direct USB bench test,
connect the car ESP32 running the all-channel streaming sketch instead. Close
Arduino Serial Monitor and any other receiver process.

Activate the environment in each new Terminal:

```sh
# macOS/Linux, from the project folder
source .venv/bin/activate
```

```powershell
# Windows PowerShell, from the project folder
.\.venv\Scripts\Activate.ps1
```

Find the USB port:

```sh
python scripts/receive-usb.py --list-ports
```

Use the listed ground ESP32 USB serial port, not Bluetooth. The port can change
after reconnecting hardware. macOS uses a name such as `/dev/cu.usbserial-1410`;
Windows uses a name such as `COM5`. Substitute the listed port in the commands.

### 2. Start a named session

Use `YYYY-MM-DD__HH-MM-SS__location__driver`, with Eastern start time, no file
extension and a new name for each run. Keep location and driver names to letters,
digits and hyphens. Use `shop` and `no-driver` for a stationary test.

On macOS/Linux, this fills in the current Eastern date/time:

```sh
session_name="$(TZ=America/New_York date '+%Y-%m-%d__%H-%M-%S')__shop__no-driver"
python scripts/start-can3.py --port /dev/cu.usbserial-1410 --session "$session_name"
```

On Windows, replace the example with the actual Eastern start time and port:

```powershell
python scripts/start-can3.py --port COM5 --session "2026-11-17__14-30-00__shop__no-driver"
```

`start-can3.py` starts InfluxDB and Grafana, then runs the receiver.
Open http://localhost:3000/d/osprey-can3 and choose **USB receiver**. The only live
selector is Input (USB/Simulation); radio reception also uses **USB receiver**
because the ground ESP32 connects to the laptop by USB. Graphs refresh every
second. Running Grafana alone does not record telemetry.

Keep the receiver Terminal open. Confirm **Received** and **written** counters
increase and check the graphs. The log prints the session name and local JSONL
path. Messages are saved locally before being queued for InfluxDB; a connected
port alone does not establish that CAN data is arriving.

### 3. Stop and share

Press **Ctrl+C in the receiver Terminal** and wait for the final log and any
Drive copy to finish. Data is saved continuously; stopping ends capture.
Grafana and InfluxDB stay running and retain saved readings.

If `RECORDING_SYNC_DIR` is configured, the closed USB recording is copied to the
team's Drive folder with a session-based name and unique suffix. The original
local file stays intact. Check Google Drive's sync status to confirm upload.

If shutdown reports unwritten points, recover them from the exact recording
path in the log:

```sh
python scripts/replay-usb.py "data/recordings/ACTUAL_FILENAME.jsonl"
```

If the Drive copy fails, retry after stopping the receiver and restoring Drive
access:

```sh
python scripts/sync-recording.py "data/recordings/ACTUAL_FILENAME.jsonl"
```

Use only completed recordings for sharing. To shut down the services afterward:

```sh
docker compose stop
```

## 4. Review a saved run

Open [Run Analysis](http://localhost:3000/d/osprey-recorded) and refresh the page if needed.
Click **Open run** in **Saved runs** to select a test and automatically load its
complete recorded time range. The list covers the past 365 days independently
of the graph time picker, so an older test remains available even when the
picker shows the last day. The selected session name appears above the graphs.
Filter the **Session** or **Origin** column to narrow the list. Use **Run summary**
under **Statistics** for Min, Average and Max across all 27 channels, with units, sample counts,
data availability and conversion/calibration status. The average counts each
received channel frame once. Missing channels have no numeric value; an actual
recorded zero remains zero.

Drag on a graph to zoom; last-reading cards follow the selected interval. The
run summary continues to cover the complete selected run, independently of zoom
or the time picker. For a session still being captured, it summarizes the data
received so far; refresh after **Stop & save** to review the final stored values.
Run Analysis reviews USB sessions and simulated runs and does not automatically
refresh. The catalog's **Origin** column identifies simulations.
Click **Open run** again to restore the full test after zooming. The separate Run
dropdown has been hidden so choosing a test always carries its dates with it.
The 365-day catalog window is a viewing filter, not an automatic deletion policy.
The direct link opens the catalog. The GUI's **Recorded runs** button resolves
the latest stored run each time. The live dashboards resolve their **Run Analysis**
link at page load. Refresh the page after recording a new run to update the link.

**High readings** marks the first high sample of each stretch above a review
threshold in the visible interval. Hover a marker for the channel. **Compare Runs**
overlays two sessions. Use the Run A and Run B pickers to select the driver and
location. Each trace starts relative to that session's first stored frame, so a
different warm-up duration can shift events relative to each other.

Current dashboard factors and thresholds also apply to historical raw readings.
Coolant temperature uses °C and turns red at 100°C; oil uses °F and turns red at
212°F. RPM turns red at 9,000 under the current assumption that one raw count
equals one RPM. Recorded-run colors support review; live USB data additionally
feeds the on-screen alert rules described above. See the
[channel factors and threshold reference](technical-reference.md#dashboard-behavior)
for the full settings. Some factors remain provisional; both rear suspension
channels still need calibration.

To create a two-minute demonstration lap with all 27 channels at 10 Hz, start
the services and run:

```sh
python scripts/simulate-lap.py --upload
```

Open the Run Analysis link printed by the script. The session name contains
`simulation-lap`; **Origin** is **Simulation**. At 40–46 seconds, RPM holds at
9,500 to exercise the 9,000 red threshold. Oil temperature exceeds 212°F around
the latter part of the lap. Acceleration, braking, corners and suspension bumps
provide other graph patterns to inspect. These are generated examples, not
calibration data or recommended operating limits. The script backdates the
recording for historical review; it does not create current live readings or
trigger the USB alert rules.
The current demo's coolant peaks at 94°C, so it stays below the new 100°C threshold.

The script retains a replay-compatible JSONL in `data/recordings/` and does not
copy simulations to Drive. Omit `--upload` to generate only the local file.

## 5. Upload one or more runs

Complete setup and start Docker Desktop. Download completed `.jsonl` recordings
from **Telemetry Runs** or make them available through Drive for desktop.

1. Open **Upload runs** and click **Add files…**. Select several files with Ctrl
   on Windows, Command on macOS, or Shift for a range. Use **Add files…** again
   to include another folder. The queue ignores duplicate paths.
2. Select a row to see its path. **Remove selected** and **Clear queue** only
   change the list. Your original files stay on disk.
3. Click **Upload to InfluxDB**. The launcher starts services once and processes
   the queue in order. Each file is validated before its upload. A failed file
   stays in the list while the remaining runs continue.
4. Open **Recorded runs** to review the imported sessions in Grafana.

**Cancel** stops the active upload and leaves later files queued. Check the
upload log, fix any failed files, then click **Retry unfinished**. Completed
rows are skipped. Some points may already have been written for interrupted
files. Replaying the same recording preserves its original timestamps.

![Upload runs showing four completed recordings and the upload log](upload-runs.png)

Alternatively, use the command line:

```sh
docker compose up -d influxdb grafana
python scripts/replay-usb.py "data/recordings/DOWNLOADED_FILENAME.jsonl"
```

Replay validates the entire recording and writes samples with their original
session, source and timestamps. It does not require the ESP32 and does not make
old readings current on live CAN3. Refresh Run Analysis and click **Open run**
beside that session.
Replaying the same recording into the same bucket is safe.

Each sensor time series also shows its receive rate in the bottom legend, averaged over
five seconds. Shared graphs list each channel separately. In Run Analysis the
rate is measured at the end of the selected time range.

## Storage and backups

- **InfluxDB:** main readings stored in persistent Docker volumes on this laptop.
- **`data/recordings/*.jsonl`:** original messages, timestamps and database points
  for recovery and sharing. These contain the actual telemetry.
- **Google Drive:** copies of completed recordings; teammates replay these locally.
- **GitHub:** code and dashboard configuration, not recordings, volumes or `.env`.

Both local storage copies are on the laptop. Confirm shared recordings have
synced, or copy backups to another drive. No CSV export is part of this workflow.

## Quick troubleshooting

| Symptom | Check |
| --- | --- |
| Port busy | Close Serial Monitor and stop other receivers. |
| Docker unavailable | Start Docker Desktop and wait for its engine. |
| Received stays zero | Car/dash power, CAN wiring, streaming firmware and USB port. |
| Ground ESP32 only prints its startup/waiting message | Check car-side CAN transceiver connection and power, radio link, UART wiring and matching 115200 baud; startup text alone is not telemetry. |
| Received rises, written stalls | InfluxDB connection; keep the JSONL and replay after recovery. |
| No saved-run plot | Click Open run in Saved runs to load the test and its dates together. |
| Drive copy fails | Existing folder, desktop app and write permissions; retry the completed file. |

For a test session, note the date, location, driver, car setup, conditions, run
name and any observations or calibration changes alongside the recording.
