// Pair the last received values in matching 100 ms bins, within one device and run.
visible = from(bucket: v.defaultBucket)
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "can3_raw" and @scope and (@xfilter or @yfilter))
@select
plot
  |> aggregateWindow(every: 100ms, fn: last, createEmpty: false)
  |> group(columns: ["device", "session", "source"])
  |> pivot(rowKey: ["_time"], columnKey: ["channel"], valueColumn: "_value")
  |> filter(fn: (r) => exists r.@xkey and exists r.@ykey)
  |> map(fn: (r) => ({@x: float(v: r.@xkey) * @xfactor, @y: float(v: r.@ykey) * @yfactor}))
  |> group()
