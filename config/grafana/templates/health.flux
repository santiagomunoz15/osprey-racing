import "array"
import "internal/debug"

stamp = now()
latest = from(bucket: v.defaultBucket)
  |> range(start: -5m, stop: stamp)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r.source == "${source}" and r._field == "signed_be")
  |> last()
  |> group(columns: ["can_id"])
  |> max(column: "_time")
  |> map(fn: (r) => ({at: int(v: r._time), session: r.session}))
union(tables: [latest, array.from(rows: [{at: 0, session: "No data"}])])
  |> group()
  |> reduce(identity: {fresh: 0, at: 0, session: "No data"}, fn: (r, accumulator) => ({
    fresh: accumulator.fresh + (if int(v: stamp) - r.at <= 2000000000 then 1 else 0),
    at: if r.at > accumulator.at then r.at else accumulator.at,
    session: if r.at > accumulator.at then r.session else accumulator.session
  }))
  |> map(fn: (r) => ({Fresh: r.fresh, Age: if r.at == 0 then debug.null(type: "float") else float(v: int(v: stamp) - r.at) / 1000000000.0, Session: r.session}))
