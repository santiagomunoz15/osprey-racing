# Technical reference

For installation see [First-time setup](setup.md); for capture and sharing see
[Daily operation](session-quickstart.md).

## Current system

```text
C125 CAN3 -> CAN transceiver -> car ESP32-WROVER -> car RFD900x
                                                    ~~~ radio ~~~
                             laptop USB <- ground ESP32 <- ground RFD900x
                                  |
                             Python receiver
                                  |-> local JSONL -> completed copy to Google Drive
                                  |-> InfluxDB -> Grafana
```

InfluxDB and Grafana run locally in Docker. The receiver runs directly on the
laptop to read the ground ESP32's USB serial port. Direct USB from the car ESP32
also remains available for bench checks and debugging. Both transports use the
same Python receiver and Grafana **USB receiver** input; `source=usb` describes
the laptop's serial connection, not whether the upstream link is wireless.

Grafana is the viewer; Python writes the readings. The receiver sends InfluxDB
line-protocol points over its HTTP API; the database
manages its own disk files. Grafana uses its Flux datasource to query them.
The default bucket is `telemetry-test`, with no automatic retention expiry.
Changing a graph factor does not rewrite the stored raw readings.

## Firmware and wire format

The car sketch is [can3_stream.ino](../firmware/can3_stream/can3_stream.ino).
Keep [radio_config.h](../firmware/can3_stream/radio_config.h) in the same
`firmware/can3_stream/` folder as the `.ino` file. Open the `.ino` in Arduino IDE;
the header is part of that sketch, not a separately installed Arduino library.
The exact filename is `radio_config.h`, with an underscore.

The sketch uses GPIO 4 TX / GPIO 5 RX, a CAN transceiver, 1 Mbit/s and NORMAL mode.
It accepts standard non-remote frames with exactly two payload bytes for the
configured IDs. IDs in the channel sheet are **hexadecimal**: throttle `022`
means `0x022` (decimal 34), not decimal 22.

USB runs at 115200 baud. Each new sample is a newline-terminated JSON message:

```json
{"can_id":34,"data":"0064"}
```

`can_id` is the actual ID as a decimal JSON integer. `data` preserves the two
received bytes as hexadecimal text. A CAN receive task updates the latest value;
the output loop forwards new samples on a 100 ms interval, at up to 10 Hz per
channel. A channel without a new CAN frame is not retransmitted; intermediate
frames between output cycles are intentionally downsampled. This is live
visualization sampling, not a full-rate CAN-bus logger. Startup text does not
produce database readings and is retained locally as invalid input.

The receiver also accepts earlier diagnostic-table rows and single-channel
`ID: 0x012 | Raw: 0 | Sensor Reading: 0.0 Unit` messages. Those are compatibility
formats; the all-channel JSON sketch is the normal setup. The diagnostic sketch
under `firmware/can3_diagnostic/` remains available for troubleshooting.

## RFD900x2 wireless transport

Radio output is enabled in the current `radio_config.h`
(`CAN3_RADIO_ENABLED=1`). Both car and ground ESP32 UART connections have been
confirmed as **GPIO18 RX / GPIO19 TX at 115200 baud**:

- ESP32 GPIO19 TX connects to its radio's RX.
- The radio's TX connects to ESP32 GPIO18 RX, with a common ground.
- The car's CAN interface remains on GPIO4 TX / GPIO5 RX.

The car module is WROVER; the firmware rejects GPIO16/17 for the radio because
those pins are reserved for PSRAM in this setup. GPIO18/19 replace the pins in
the early trial sketch. `CAN3_RADIO_BAUD` controls the ESP32 UART, not the modem's
RF configuration. `CAN3_STREAM_INTERVAL_MS=100` controls the output interval.
Setting `CAN3_RADIO_ENABLED=0` produces direct USB output only.

The car sketch sends the same newline-delimited CAN JSON over USB and UART2;
startup diagnostics stay on USB. The ground ESP32 forwards radio UART lines to
its USB connection, adding `Received Data: ` before each line. Python accepts
both the plain JSON and this prefix. Select the **ground ESP32's USB serial
port** on the laptop for wireless capture. The repository contains the car
streaming sketch; the ground forwarding sketch is currently maintained outside
this repository.

The supplied radio configuration identifies RFD SiK 3.57 on RFD900X2, with
`SERIAL_SPEED=115` (115200 UART baud), `AIR_SPEED=224`, `NETID=14`,
`MAVLINK=0` and `RTSCTS=0`. These are supplied settings, not a saved readback of
both modems. The ESP32s use ordinary UART JSON without hardware flow control;
RF packet boundaries do not replace the serial newline delimiters. The air-rate
setting alone does not establish usable throughput or end-to-end latency.
Radio pairing, antenna and power configuration are handled on the hardware;
the Python receiver does not configure the modems.

Before a car test, start a named session from the launcher and use **Channel
health** to confirm all expected IDs and their receive rates. Use the
[channel verification worksheet](can3-verification.csv) to record comparisons
with the dash. Then check sustained reception and range under the intended
conditions. Startup messages such as `Radio UART ready` and `CAN3 stream ready`
only confirm local initialization. They do not establish an RF link or CAN
reception. All-channel wireless operation, range and engine-running performance
still require test evidence; confirmed pins and earlier channel reception do
not establish those results.

Python timestamps arrivals on the laptop. Sensor acquisition timestamps, packet
sequence tracking and automatic RF-loss measurement are not implemented. A local
JSONL preserves only messages that reach Python; it cannot recover losses on
the CAN bus or radio link.

## Stored readings and recovery

Measurement: `can3_raw`. Tags: `device`, `source`, `session`, `can_id`, `channel`.
Fields: `byte_0`, `byte_1`, `unsigned_be`, `signed_be`. Both 16-bit interpretations
are preserved. Timestamps are nanosecond laptop receipt timestamps, not sensor
acquisition times. Source is `usb` or `simulation`.

Each local JSONL file starts with session metadata, followed by sample records
containing original text, receipt time and the exact database point. Invalid
complete lines are retained with a null point. During receiver capture, each
append is flushed and synced to disk before upload queueing. JSONL is actual
telemetry data, not an import instruction file. The replay script supplies the
database import logic.

USB reads run separately from writes. Writes batch at 50 points or 0.5 seconds;
the in-memory upload queue holds 5,000 points. Failed writes retry with original
timestamps. If the queue fills, new live-upload points are dropped but complete
messages remain locally recorded. Shutdown can leave a queued tail; replay the
completed file to recover it. Disk write failures stop capture. Partial lines
and oversized discarded lines are not preserved. Radio/bus losses before USB
cannot be recovered by the laptop.

Replay validates a whole recording before writing it and preserves timestamps
and tags. Replaying the same file into the same bucket writes the same points,
rather than creating a new run. Damaged or truncated recordings are rejected.
Keep originals intact before investigating recovery. The optional `--local-only` receiver mode records
without InfluxDB; `--dry-run` prints rather than writes database points and still
creates a local recording. Use `--record` to choose a new file; files are not
overwritten.

## Channels and display factors

The machine-readable map is
[can3_channels.json](../src/osprey_telemetry/live/can3_channels.json). Its `display`
entries document factors, units, evidence and status. Regenerate the provisioned
JSON with [build-dashboards.py](../scripts/build-dashboards.py) after editing
channel metadata. Current conversions use a multiplier and zero offset.
For monitored channels, review the breach and event templates and
update the native rules in
[live-thresholds.json](../config/grafana/provisioning/alerting/live-thresholds.json)
to match the displayed units and limits.

All listed channels were verified as received during earlier channel checks;
that does not establish sensor calibration or complete wireless validation.
Values use signed big-endian counts except battery voltage, which uses unsigned
big-endian counts. Offsets are currently zero.

| CAN ID (hex) | Channel | Display conversion | Unit | Status |
| --- | --- | --- | --- | --- |
| 0x001 | Battery Volts | raw / 100 | V | comparison-based |
| 0x002 | Front Brake | raw / 10 | psi | provisional |
| 0x003 | Rear Brake | raw / 10 | psi | provisional |
| 0x004 | Coolant Pressure | raw / 100 | psi | range-based |
| 0x005 | Coolant Temperature | raw / 10 | °C | comparison-based |
| 0x006 | Oil Pressure | raw / 100 | psi | range-based |
| 0x007 | Oil Temperature | raw / 10 | °C | range-based |
| 0x008 | RPM | raw counts | raw RPM counts | scaling pending |
| 0x009 | Lambda | raw / 10 | Ratio | provisional |
| 0x010 | Fuel Pressure | raw / 100 | psi | provisional |
| 0x011 | Fuel Level | raw counts | unconfirmed | scaling pending |
| 0x012 | G Force Lat | raw / 100 | G | comparison-based |
| 0x013 | G Force Long | raw / 100 | G | comparison-based |
| 0x014 | G Force Vert | raw / 100 | G | comparison-based |
| 0x015 | Gear | integer; 0 = N | Gear | comparison-based |
| 0x016 | Steering Wheel Angle | raw / 10 | degrees | comparison-based |
| 0x017 | Steered Angle | raw / 10 | degrees | comparison-based |
| 0x018 | Sus Pos FL | raw / 100 | mm | comparison-based |
| 0x019 | Sus Pos FR | raw / 100 | mm | comparison-based |
| 0x020 | Sus Pos RL | raw / 100 | mm | comparison-based |
| 0x021 | Sus Pos RR | raw / 100 | mm | comparison-based |
| 0x022 | Throttle | raw / 10 | % | provisional |
| 0x023 | Yaw Rate | raw counts | unconfirmed | scaling pending |
| 0x024 | Wheel Speed FL | raw / 10 | m/s | provisional |
| 0x025 | Wheel Speed FR | raw / 10 | m/s | provisional |
| 0x026 | Wheel Speed RL | raw / 10 | m/s | provisional |
| 0x027 | Wheel Speed RR | raw / 10 | m/s | provisional |

Range-based conversions are estimates from December 16, 2026 USB recordings.
The 11:20 Lot 18 run peaked at 3,134 coolant pressure counts (31.34 psi)
and had median oil pressure of 3,303 counts (33.03 psi). Cold shop coolant
pressure started at 20.06 psi. Check the sensor offset and pressure reference
before treating it as gauge pressure. Oil started at 22 °C alongside 15 °C
coolant in the shop and reached 81 °C on track. Verify all three against
simultaneous dash readings. Regenerate older simulated laps for these scales.

Comparison-based factors come from the dash observations. Provisional factors
were selected for initial visualization and need nonzero reference comparisons.
Both rear suspension channels still need proper scale/offset calibration; /100
and a fixed mm label are only the current display setup. Decide whether to
measure sensor travel or wheel travel before calibration; wheel travel also
requires the suspension geometry/motion ratio.

## Dashboard behavior

- **Race Control** keeps the CAN3 URL and USB receiver/Simulation selector.
  The four live dashboards refresh every second. The header counts distinct
  CAN IDs seen in the last two seconds and identifies the most recent session
  received in the last five minutes. The live cards hide values older than two
  seconds. Each live time series uses the session and device with the latest
  visible sample for its channel. This prevents interleaved traces during
  overlapping captures. The stream can contain up to 10 updates per channel
  per second while Grafana redraws once per second.
- **Diagnostics** groups by CAN ID. The channel table counts each stored frame
  once over five seconds. Stale readings disappear after two seconds. The table
  reports No data when the five-second window empties.
- **Run Analysis** contains a USB and simulation session catalog for the past 365 days,
  with Origin and Duration columns distinguishing generated data and showing run
  length. Automatic refresh is off. Open run selects the origin, session and actual
  first-to-last-sample time range. The session variable remains available to
  links but is hidden from the toolbar, preventing a session-only selection
  from leaving unrelated dates on the graphs. The GUI opens the most recently
  started stored run with absolute bounds. The live dashboards resolve their
  link at load time for standard session names. A bare URL opens the catalog.
  Catalog links pass `start_ms.numeric:raw` and
  `end_ms.numeric:raw` so date display formatting cannot change epoch milliseconds
  into an invalid time range.
  Last-value cards use the selected historical window. The High readings
  annotation marks the first visible sample of each continuous high stretch.
  An active session can appear in the catalog; refresh to update its end time.
  The end bound includes the final stored sample, accounting for Flux's exclusive
  range stop and the URL's millisecond precision.
- **Run summary:** Run Analysis shows Min, Average and Max for all 27 channels
  across the complete selected session available in the past 365 days. It uses
  raw stored frames independently of the time picker, graph zoom and graph
  downsampling. Each channel frame contributes once; the average is sample
  weighted, not time weighted. Storage aggregates run before display conversion
  and metadata lookup. Battery uses unsigned values; calibrated channels use
  signed values; pending RPM, fuel-level and yaw channels follow the encoding
  selector. Units, frame counts, data availability and conversion/calibration
  status accompany the results. Absent channels return null numeric values;
  measured zeros remain valid readings. The summary updates when the dashboard
  is refreshed, including samples received so far for an active session. It does
  not mark a session completed or change the last-reading cards' selected window.
- **Compare Runs** uses elapsed seconds since each run's first stored CAN3 frame.
  A and B each use one origin and session across the catalog window. The
  default selections are the two most recent runs when available. Comparison
  uses signed counts for RPM. The traces use the last reading in each 100 ms bin.
- **Receive-rate legends:** every sensor time series shows `Channel · X Hz` below the
  plot; shared graphs show a separate rate for each channel. Rates count stored
  raw messages over five seconds, using one raw field per frame, so an unchanged
  sensor value still counts. CAN3 evaluates at the current time; Run Analysis
  evaluates at the end of the selected historical range. No frame in the window
  shows `0 Hz · No data`; frames in the window but none in the last two seconds
  show `0 Hz · Stale`. Empty graphs retain a legend without adding a fake zero
  sensor value. These rates reflect uploaded laptop telemetry, rather than the
  sensor's internal sample rate, and may lag the GUI during database outages.
  The calculation works with existing recordings and requires no firmware change.
- **Colors:** FL blue, FR orange, RL green, RR purple for suspension and wheel speed.
- **Suspension:** fixed mm suffix with two decimals, avoiding automatic unit-prefix changes.
- **Oil:** pressure and temperature share one graph, psi on the left and °C on the right.
- **Thresholds** use colored reference lines over blue traces. High-limit cards
  change color at the values listed below. Historical last readings also show
  the low oil temperature threshold.
- **G forces** use signed raw /100. Lateral and longitudinal graphs center on
  zero with soft limits. Vertical acceleration uses an independent scale.
  The G-G and pressure versus RPM plots pair samples only within the same
  100 ms bin, device, source and session. Bins missing either reading are omitted.

Threshold colors apply to live and recorded plots. Live USB telemetry also
feeds the alerting rules below. InfluxDB is the telemetry database. The current
workflow does not use CSV import/export, PostgreSQL or Prometheus.

### Live alerting

Race Control shows three high-limit cards, **Threshold breaches / last 60 s**, and
**Live receiver alerts / USB receiver**. The limits are RPM ≥9,000 raw counts
(assuming counts equal RPM), coolant ≥100°C, and oil temperature ≥100°C.
The lower oil-temperature threshold of -6.7°C remains a yellow graph color and
does not have a native alert rule. These values are configured review thresholds,
not independently validated engine operating limits.

The cards and breach table follow the dashboard's Input selector and refresh
once per second. Cards require a latest sample no more than two seconds old;
stale or missing readings show amber status. The breach table examines received
raw samples before grouping them into one-second intervals, retaining each
channel's highest above-limit value per interval for 60 seconds. It records
breach intervals, rather than distinct rising-edge events.

Three provisioned native Grafana rules always monitor **USB receiver** data.
They evaluate every 10 seconds with a zero-second pending period. Each checks
the maximum for each fresh USB device/session over the last 10 seconds and
requires the channel's latest reading to be no more than two seconds old. This
can catch a brief received peak that returned to normal before evaluation. Missing/stale
telemetry yields **No Data**, and query failures yield **Error**; neither is
reported as a normal fresh reading. No-data or error states can remain visible
after capture stops. Older recordings and simulation data do not trigger these
USB rules. Selecting Simulation affects the dashboard cards and breach table
only.

The native interval is separate from the dashboard's one-second redraw and
the firmware's up-to-10-Hz-per-channel forwarding. Those stages and radio losses
mean this workflow cannot guarantee detection or an alarm for every CAN frame
or physical sensor transient. The system observes the readings that reach
InfluxDB.

Rules are provisioned from
[live-thresholds.json](../config/grafana/provisioning/alerting/live-thresholds.json).
Their per-rule notification setting uses the empty receiver and an all-day mute
interval so alerts remain on screen without external messages. Provisioning
does not overwrite global notification policies or existing manually created
rules. After updating this file, use `docker compose restart grafana` to load
the rules; dashboard-file changes reload automatically. External email or chat
notifications require a separately configured contact point and routing change.

## Simulated lap

With InfluxDB and Grafana running, `python scripts/simulate-lap.py --upload`
generates a 120-second lap with all 27 channels at 10 Hz, validates its 32,400
samples, uploads them and prints a Run Analysis link with absolute dates. Omit
`--upload` to create only a local replay-compatible JSONL. Each generated run
has `source=simulation`, a session name containing `simulation-lap` and an
**Origin** of **Simulation** in the catalog; it is not copied to Drive.

The scenario holds 9,500 RPM at 40–46 seconds and oil above 100°C during the later
part of the lap, alongside acceleration, braking, corners and suspension bumps.
Its current coolant profile remains below 100°C. These values exercise graph
behavior; they are not car measurements, a calibrated vehicle model or proposed
operating limits. These backdated recordings support historical review and do
not provide current live data or trigger native USB alerts. The generator
inverts the current display factors. RPM, fuel
level and yaw use illustrative raw counts where real scaling is unresolved.
Generated files are flushed and synced at completion, unlike the per-message
sync used for hardware capture.

## Run identity and team sharing

New launcher sessions use `YYYY-MM-DD__HH-MM-SS__location__driver`, with Eastern
start time and no extension. Receiver JSONL filenames on the laptop default to
timestamp IDs; the header contains the session. Shared copies use a sanitized
session name plus a unique
suffix. Renaming a file does not change the embedded session.

The first all-channel run uses internal session `can3-all-live-20261111` and the
friendly label `2026-11-11__17-11-50__shop__no-driver`. Its mapping is documented
in [run-names.json](../config/run-names.json) and explicitly applied in the
Run Analysis catalog and filters. Editing this metadata file alone does not
automatically rename dashboard results or database tags.

The private `.env` setting `RECORDING_SYNC_DIR` selects an existing Drive for
desktop folder on each computer. After a USB recording closes, the receiver
stages a copy, verifies its SHA-256 hash, and renames it to a uniquely named JSONL.
The local original remains. Drive for desktop uploads it independently; the
receiver cannot confirm cloud completion. An unavailable folder is not created
silently; the copy fails and can be retried with `scripts/sync-recording.py`.
The receiver's simulations copy only when an explicit `--sync-dir` is supplied;
the lap generator does not perform Drive copies.

Git excludes `.env`, `data/recordings/` and `backups/`. Database volumes also do
not travel through Git. Teammates use their own credentials, download a completed
recording from Drive and replay it into their own InfluxDB. The code and schema
must support the recording version; strict replay also checks reconstructed
points against recorded points.

## Maintaining the configuration

Grafana dashboards and datasources are provisioned from `config/grafana/` through
Docker mounts. Edit `scripts/build-dashboards.py` and `config/grafana/templates/`,
then run `python scripts/build-dashboards.py`. Commit the regenerated JSON along
with the sources. Teammates can run Grafana without a generation step. Keep the
native alert rules aligned with the corresponding graphs and cards. The provider
polls every 30 seconds. Refresh the browser after the next reload.

Use `python -m unittest discover -s tests -q` for the automated checks. Raw
recordings and private Drive paths should not be committed.
