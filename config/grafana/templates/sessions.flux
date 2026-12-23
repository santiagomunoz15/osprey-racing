data = from(bucket: v.defaultBucket)
  |> range(start: -365d)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r._field == "signed_be" and (r.source == "usb" or r.source == "simulation"))
bounds = union(tables: [data |> first(), data |> last()])
  |> group(columns: ["session", "source"])
  |> reduce(identity: {start: 0, stop: 0}, fn: (r, accumulator) => ({
    start: if accumulator.start == 0 or int(v: r._time) < accumulator.start then int(v: r._time) else accumulator.start,
    stop: if int(v: r._time) > accumulator.stop then int(v: r._time) else accumulator.stop
  }))
  |> group()
  |> sort(columns: ["start"], desc: true)
