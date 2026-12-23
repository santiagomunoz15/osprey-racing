from(bucket: v.defaultBucket)
  |> range(start: -365d)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r._field == "signed_be" and (r.source == "usb" or r.source == "simulation"))
  |> group(columns: ["session", "source"])
  |> reduce(identity: {start_ms: 0, end_ms: 0, samples: 0}, fn: (r, accumulator) => ({
    start_ms: if accumulator.start_ms == 0 or int(v: r._time) / 1000000 < accumulator.start_ms then int(v: r._time) / 1000000 else accumulator.start_ms,
    end_ms: if int(v: r._time) / 1000000 > accumulator.end_ms then int(v: r._time) / 1000000 else accumulator.end_ms,
    samples: accumulator.samples + 1
  }))
  |> map(fn: (r) => ({r with duration_s: float(v: r.end_ms - r.start_ms) / 1000.0, end_ms: r.end_ms + 1}))
  |> group()
  |> sort(columns: ["start_ms"], desc: true)
  |> map(fn: (r) => ({r with session: if r.session == "can3-all-live-20261111" then "2026-11-11__17-11-50__shop__no-driver" else r.session}))
  |> map(fn: (r) => ({r with origin: r.source, source: if r.source == "simulation" then "Simulation" else "USB receiver"}))
  |> map(fn: (r) => ({r with open_run: "Open run"}))
  |> keep(columns: ["session", "source", "start_ms", "end_ms", "samples", "duration_s", "open_run", "origin"])