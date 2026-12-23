import "array"
import "internal/debug"

channelInfo = (id) =>
  @info

// The catalog and summary cover the same full year, regardless of graph zoom.
requestedSession = ${session:doublequote}
canonicalSession = if requestedSession == "2026-11-11__17-11-50__shop__no-driver" then "can3-all-live-20261111" else requestedSession
recorded = from(bucket: v.defaultBucket)
  |> range(start: -365d)
raw = recorded
  |> filter(fn: (r) => r._measurement == "can3_raw" and @origin and r.session == canonicalSession and (r._field == "signed_be" or r._field == "unsigned_be"))
  |> group(columns: ["can_id", "_field"])
// Aggregate in storage before scaling, metadata lookup, or missing-channel seeds.
// Each channel/field becomes four numbers instead of moving every frame through maps.
minimum = raw |> min() |> map(fn: (r) => ({can_id: r.can_id, _field: r._field, statistic: "minimum", _value: float(v: r._value)}))
average = raw |> mean() |> map(fn: (r) => ({can_id: r.can_id, _field: r._field, statistic: "average", _value: float(v: r._value)}))
maximum = raw |> max() |> map(fn: (r) => ({can_id: r.can_id, _field: r._field, statistic: "maximum", _value: float(v: r._value)}))
counted = raw |> count() |> map(fn: (r) => ({can_id: r.can_id, _field: r._field, statistic: "samples", _value: float(v: r._value)}))
observed = union(tables: [minimum, average, maximum, counted])
  |> group(columns: ["can_id", "_field"])
  |> pivot(rowKey: ["can_id", "_field"], columnKey: ["statistic"], valueColumn: "_value")
  // Choose one raw field per frame; signed and unsigned copies are not extra samples.
  |> filter(fn: (r) => @fields)
  |> map(fn: (r) => {
    factor = @factor
    return {can_id: r.can_id, minimum: r.minimum * factor, average: r.average * factor, maximum: r.maximum * factor, samples: int(v: r.samples)}
  })
// Seeds preserve absent channels. Prefer the observed aggregate when one exists.
empty = array.from(rows: [
  @empty
])
union(tables: [observed, empty])
  |> group(columns: ["can_id"])
  |> sort(columns: ["samples"], desc: true)
  |> first(column: "samples")
  |> map(fn: (r) => {
    info = channelInfo(id: r.can_id)
    return {
      order: info.order,
      channel: info.channel,
      can_id: info.can_id_hex,
      unit: info.unit,
      minimum: if r.samples > 0 then r.minimum else debug.null(type: "float"),
      average: if r.samples > 0 then r.average else debug.null(type: "float"),
      maximum: if r.samples > 0 then r.maximum else debug.null(type: "float"),
      samples: r.samples,
      data: if r.samples > 0 then "Recorded" else "No data",
      calibration: info.calibration
    }
  })
  |> group()
  |> sort(columns: ["order"])
  |> drop(columns: ["order"])
