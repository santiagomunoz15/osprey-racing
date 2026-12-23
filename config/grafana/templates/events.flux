from(bucket: v.defaultBucket)
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "can3_raw" and @scope and (@fields))
  // Mark the start of a high stretch, including one already high at the left edge.
  |> stateCount(fn: (r) => if r.can_id == "8" then r._value >= 9000
                          else if r.can_id == "5" then r._value >= 1000 else r._value >= 2120)
  |> filter(fn: (r) => r.stateCount == 1)
  |> map(fn: (r) => ({_time: r._time, text: if r.can_id == "8" then "RPM high"
      else if r.can_id == "5" then "Coolant high" else "Oil temperature high"}))
  |> group()
  |> sort(columns: ["_time"])
