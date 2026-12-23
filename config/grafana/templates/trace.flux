import "array"
import "date"
import "math"
import "internal/debug"

rateEnd = @end
recent = from(bucket: v.defaultBucket)
  |> range(start: date.sub(d: 5s, from: rateEnd), stop: rateEnd)
  |> filter(fn: (r) => r._measurement == "can3_raw" and @filter)
  |> map(fn: (r) => ({_time: r._time, frames: 1}))
health = union(tables: [recent, array.from(rows: [{_time: time(v: 0), frames: 0}])])
  |> group()
  |> reduce(identity: {frames: 0, last: time(v: 0)}, fn: (r, accumulator) => ({
      frames: accumulator.frames + r.frames,
      last: if r._time > accumulator.last then r._time else accumulator.last
  }))
  |> findRecord(fn: (key) => true, idx: 0)
stale = health.frames > 0 and int(v: rateEnd) - int(v: health.last) > 2000000000
rateLabel = if health.frames == 0 then "0 Hz · No data"
  else if stale then "0 Hz · Stale"
  else string(v: math.round(x: float(v: health.frames) / 5.0 * 10.0) / 10.0) + " Hz"

visible = from(bucket: v.defaultBucket)
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "can3_raw" and @filter)
@select
  |> group(columns: ["channel", "session", "device", "_field"])
  |> aggregateWindow(every: v.windowPeriod, fn: last, createEmpty: true)
  |> keep(columns: ["_time", "_value"])
  |> map(fn: (r) => ({_time: r._time, _value: float(v: r._value) * @factor, receive_rate: rateLabel}))
// A null sample keeps the legend visible for channels with no data; never invent a sensor value.
empty = array.from(rows: [{_time: date.sub(d: 1ns, from: v.timeRangeStop), _value: debug.null(type: "float"), receive_rate: rateLabel}])
union(tables: [plot, empty])
  |> group(columns: ["receive_rate"])
  |> sort(columns: ["_time"])
