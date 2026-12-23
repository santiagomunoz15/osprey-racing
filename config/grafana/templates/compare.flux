import "strings"

choice = @choice
origin = strings.splitN(v: choice, t: " / ", i: 2)[0]
session = strings.trimPrefix(v: choice, prefix: origin + " / ")
run = from(bucket: v.defaultBucket)
  |> range(start: -365d)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r.source == origin and r.session == session and r._field == "signed_be")
firstFrame = run |> first() |> group() |> min(column: "_time") |> findRecord(fn: (key) => true, idx: 0)
run
  |> filter(fn: (r) => r.can_id == "@id")
  |> window(every: 100ms, createEmpty: false)
  |> last()
  |> group()
  |> sort(columns: ["_time"])
  |> map(fn: (r) => ({Seconds: float(v: int(v: r._time) - int(v: firstFrame._time)) / 1000000000.0, @series: float(v: r._value) * @factor}))
