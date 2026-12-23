# Osprey Racing telemetry

Telemetry capture and analysis for 27 CAN3 channels from the MoTeC C125. The car
ESP32 reads the CAN bus through a transceiver and streams frames through an
RFD900x radio pair. A ground ESP32 forwards received frames over USB to the
laptop. Direct USB capture from the car ESP32 is also supported.

The Python receiver saves incoming messages to a local JSONL recovery recording
and uploads raw readings to InfluxDB. Grafana queries InfluxDB for live plots and
recorded-run analysis. Both services run locally in Docker; the receiver runs on
the laptop. Completed recordings can be copied automatically to a shared Google
Drive folder through Drive for desktop.

For capture, double-click **[Telemetry.command](Telemetry.command)** on macOS,
or run `python scripts/telemetry-gui.py` in the project environment. The desktop
launcher keeps session controls, elapsed time and Grafana links available on
every tab. Capture uses 115200 baud. The firmware forwards up to 10 updates
per channel per second.

| Launcher tab | What you can do |
| --- | --- |
| **Telemetry Setup** | Name a session, check the USB receiver and Docker, start services and watch the receiver log. |
| **Channel health** | Filter all 27 channels by name, CAN ID or status and inspect rates, ages and raw readings. |
| **Upload runs** | Queue completed JSONL files from Drive or local storage, upload them together and retry unfinished runs. |
| **Connection quality** | Review receive gaps and rates, copy a text summary or save a standalone HTML report. |

- [First-time setup](docs/setup.md): install dependencies, configure credentials and Drive, and prepare the ESP32.
- [Daily operation](docs/session-quickstart.md): start a named run, stop, review, share and replay recordings.
- [Technical reference](docs/technical-reference.md): data format, channel map, factors, thresholds and troubleshooting details.

| Dashboard | Purpose |
| --- | --- |
| [Race Control](http://localhost:3000/d/osprey-can3) | Live CAN3 reception, engine limits, breach history and USB alerts. Choose USB receiver for radio reception. |
| [Vehicle Dynamics](http://localhost:3000/d/osprey-dynamics) | Brakes, throttle, signed acceleration, G-G plot, steering, suspension and wheel speeds. |
| [Powertrain](http://localhost:3000/d/osprey-powertrain) | Engine speed, gear, oil pressure against RPM, cooling, battery and fuel. |
| [Diagnostics](http://localhost:3000/d/osprey-diagnostics) | Freshness, sample age, frame rate, last value and calibration for all 27 channels. |
| [Run Analysis](http://localhost:3000/d/osprey-recorded) | Search sessions, load exact recorded dates, inspect high readings and review full-run statistics. |
| [Compare Runs](http://localhost:3000/d/osprey-compare) | Overlay two runs by elapsed seconds from their first stored frames. |

The GUI's **Recorded runs** button opens the most recently started stored run
at its actual start and end times. Each sensor time series legend shows the received
message rate averaged over five seconds. Browser refresh, received message rate
and the sensor's own sampling rate are separate. Run Analysis also summarizes
all 27 channels with Min, Average, Max, units, sample counts and calibration
status. The summary covers the complete selected run even when a graph is zoomed.

## Thresholds, live alerts and simulation

| Channel | Reading colors and graph reference lines |
| --- | --- |
| Coolant temperature | Green below 100°C; red at 100°C and above. |
| Oil temperature | Yellow below -6.7°C; green from -6.7°C to below 100°C; red at 100°C and above. |
| Engine speed | Green below 9,000; red at 9,000 and above, assuming one raw count equals one RPM. |

CAN3 shows three live high-limit cards, a last-60-seconds threshold-breach table
and a Grafana alert-state panel. The cards and breach table follow the selected
Input; the three native alert rules monitor **USB receiver** data only, every
10 seconds with no pending delay. Stale or missing data is shown separately.
Alerts are on screen; external notifications are muted. Several conversion
factors remain provisional, and both rear suspension channels require calibration.
See the [alert behavior](docs/technical-reference.md#live-alerting) before testing.

For dashboard testing without the car, start the services and run
`python scripts/simulate-lap.py --upload` in the project environment. It creates
a two-minute, 10 Hz run across all 27 channels, including 9,500 RPM and oil above
100°C. Open the printed Run Analysis link. Generated runs are marked
**Simulation** and are not copied to Drive automatically. See
[Daily operation](docs/session-quickstart.md) for the full workflow.

## Recording and sharing

The receiver records continuously while a session is running. Stopping ends
capture and triggers the optional Drive copy; it is not required for readings
already written to InfluxDB to be stored. Keep the local JSONL for replay if a
database upload is interrupted.

GitHub shares code and dashboard configuration. Telemetry recordings, database
volumes, backups and `.env` credentials remain local. Completed JSONL recordings
are shared through Google Drive and imported into local InfluxDB instances for
analysis in Grafana.

## Project layout

- `firmware/can3_stream/`: all-channel ESP32 streaming sketch.
- `firmware/can3_diagnostic/`: troubleshooting sketch with channel names and frame counters.
- `scripts/`: GUI, capture, replay, lap simulation, Drive-copy retry and credential setup.
- `src/osprey_telemetry/live/`: receiver, recording, GUI operations, simulation and channel definitions.
- `config/grafana/` contains dashboard templates, generated JSON, datasource configuration and alert rules.
  Run `python scripts/build-dashboards.py` after changing the templates, generator or channel map.
- `data/recordings/`: local JSONL recordings, excluded from Git.
- `backups/`: local backups, excluded from Git.
- `tests/`: receiver, recovery, GUI, simulation, run-link, summary and alert-query checks.

The current runtime uses only InfluxDB and Grafana; CSV import/export is not part
of the capture or analysis workflow.
