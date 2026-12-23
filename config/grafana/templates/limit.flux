import "array"
import "date"
import "internal/debug"

alertNow = now()
observed = from(bucket: v.defaultBucket)
  |> range(start: date.sub(d: 5m, from: alertNow), stop: alertNow)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r.can_id == "@id" and r.source == "${source}" and r._field == "signed_be")
  |> last()
  |> map(fn: (r) => ({_time: r._time, value: float(v: r._value) * @factor, seen: true}))
latest = union(tables: [observed, array.from(rows: [{_time: time(v: 0), value: 0.0, seen: false}])])
  |> group()
  |> sort(columns: ["_time"], desc: true)
  |> limit(n: 1)
  |> findRecord(fn: (key) => true, idx: 0)
fresh = latest.seen and int(v: alertNow) - int(v: latest._time) <= 2000000000
status = if not latest.seen then "No data" else if not fresh then "Stale" else if latest.value >= @limit then "Above limit" else "Below high limit"
array.from(rows: [{_time: alertNow, _value: if fresh then latest.value else debug.null(type: "float"), status: status}])
  |> group(columns: ["status"])
