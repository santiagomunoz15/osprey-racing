import "date"

alertNow = now()
samples = from(bucket: v.defaultBucket)
  |> range(start: date.sub(d: 60s, from: alertNow), stop: alertNow)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r.source == "${source}" and r._field == "signed_be" and (r.can_id == "8" or r.can_id == "5" or r.can_id == "7"))
// Inspect every raw sample before reducing the displayed rows, retaining brief peaks.
breaches = samples
  |> map(fn: (r) => ({r with _value: if r.can_id == "8" then float(v: r._value) else float(v: r._value) / 10.0}))
  |> filter(fn: (r) => if r.can_id == "8" then r._value >= 9000.0 else if r.can_id == "5" then r._value >= 100.0 else r._value >= 212.0)
  |> group(columns: ["can_id"])
  |> aggregateWindow(every: 1s, fn: max, createEmpty: false, timeSrc: "_start")
  |> map(fn: (r) => ({Time: r._time, Channel: if r.can_id == "8" then "RPM (raw)" else if r.can_id == "5" then "Coolant temperature" else "Oil temperature (provisional)", Peak: r._value, Limit: if r.can_id == "8" then 9000.0 else if r.can_id == "5" then 100.0 else 212.0, Unit: if r.can_id == "8" then "RPM assumed" else if r.can_id == "5" then "°C" else "°F"}))
  |> group()
  |> sort(columns: ["Time"], desc: true)
  |> keep(columns: ["Time", "Channel", "Peak", "Limit", "Unit"])
breaches
