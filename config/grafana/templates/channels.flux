import "array"
import "internal/debug"

channelInfo = (id) =>
  @info

stamp = now()
recent = from(bucket: v.defaultBucket)
  |> range(start: -5s, stop: stamp)
  |> filter(fn: (r) => r._measurement == "can3_raw" and r.source == "${source}" and (@fields))
  |> group(columns: ["can_id"])
  |> reduce(identity: {at: 0, frames: 0, raw: 0}, fn: (r, accumulator) => ({
    at: if int(v: r._time) > accumulator.at then int(v: r._time) else accumulator.at,
    raw: if int(v: r._time) > accumulator.at then r._value else accumulator.raw,
    frames: accumulator.frames + 1
  }))
empty = array.from(rows: [
  @empty
])
union(tables: [recent, empty])
  |> group(columns: ["can_id"])
  |> max(column: "frames")
  |> map(fn: (r) => {
    info = channelInfo(id: r.can_id)
    factor = @factor
    age = int(v: stamp) - r.at
    fresh = age <= 2000000000
    return {
      order: info.order, Channel: info.channel, CAN: info.can_id_hex,
      State: if r.frames == 0 then "No data" else if fresh then "Fresh" else "Stale",
      Hz: if fresh then float(v: r.frames) / 5.0 else 0.0,
      Age: if r.frames == 0 then debug.null(type: "float") else float(v: age) / 1000000000.0,
      Value: if fresh then float(v: r.raw) * factor else debug.null(type: "float"),
      Unit: info.unit, Calibration: info.calibration
    }
  })
  |> group()
  |> sort(columns: ["order"])
  |> drop(columns: ["order"])
