# Motion MCP Tools and ToF Forward Avoidance

## Models and Voice Entry Points

| MCP tool | Existing ONNX model | Behavior |
| --- | --- | --- |
| `Duck.Stand` | `xgoduck_getup` / `xgoduck_walk` | Gets up and balances at zero speed. If seated, stands up through the sit-stand model first |
| `Duck.Forward`, `Duck.Move`, `Duck.Turn` | `xgoduck_walk` | Walks forward and back, sidesteps and turns on normal feet |
| `Duck.SetWalkingMode(mode="roller")`, then Move/Turn | `xgoduck_roller` | Drives and turns on roller feet. The user must confirm that rollers are fitted |
| `Duck.Pick` | `xgoduck_pick` | One grab, about 4 seconds |
| `Duck.Roulade` | `xgoduck_roulade` | One roll, about 1.9 seconds |
| `Duck.Sit`, then `Duck.Stand` | `xgoduck_sitstand` | Stays seated with torque on. Stand runs the original sit-to-stand transition |
| `Duck.LeftKick` | `xgoduck_ballkick_left` | Kicks with the left foot for about 0.4 seconds, then returns to balance |
| `Duck.RightKick` | `xgoduck_ballkick_right` | Kicks with the right foot for about 0.4 seconds, then returns to balance |

A tool call that is accepted or queued does not mean the pose or movement has finished. `Duck.GetStatus` returns
`active_model`, `roller`, `sitstand`, the kick state, the current, queued and latest actions, and `obstacle_avoidance`.
`Duck.GetToF` reads the host's live ToF cache over read-only local IPC. It returns the nearest valid forward distance
(mm/cm), the number of valid zones, the frame number, the frame age and the full 8×8 array. Sampling stays at 5 Hz.
The forward-limit cache and the sensor cache each carry their own frame number and age, and can differ by about one
50 ms refresh, so they are not presented as a synchronized sample or a newly triggered measurement.
When unavailable, the distance is null and the real reason is reported. The call does not start the camera or motion,
and it does not infer object types from distance.
Sit, kick, pick and roulade need Duck to stand steadily first, and use the existing permission, joint feedback and
control ownership checks. Switching between normal and roller feet clears old speeds and the queue, and does not arm
the servos. The model cannot be changed during a sit-stand transition or a kick.
The original web page and base walking allow up to 0.2 m/s forward and 0.18 m/s back. Rollers allow up to 0.4 m/s
forward and back and ±0.25 rad/s turning, with no sidestep. Voice MCP has separate, lower limits: 0.1 m/s by default
and at most 0.15 m/s in every direction, including roller mode.

A plain "walk forward" calls `Duck.Forward`, at 0.1 m/s when `pace` is omitted or `normal`.
An explicit "walk faster", "take big steps" or "go as fast as you can" uses `pace=fast`, 0.15 m/s.
It takes no arbitrary speed. The duration defaults to 3 seconds and can be set from 0.1 to 10 seconds. The model does
not change. Explicit slow walking, a given speed, walking back or sidestepping uses `Duck.Move`. Explicit values from
0 to 0.15 m/s are kept as given. Requests above 0.15 are refused, so the AI cannot bypass the limit. Move defaults to
0.1 m/s in every direction when the speed is omitted. The phone `RemoteMove` percentage mapping and the turn rate are
unchanged. These are the model's speed targets. Actual motion is still subject to the original permissions, standing
confirmation, queue and ToF limits. An accepted command does not mean the full time or distance was covered.

## Forward Limits

The VL53L5CX runs independently on the MCU's `Wire1` at 8×8, 5 Hz. The host keeps renewing a read-only cache in the
background, with no web page open. The control thread sends no ranging RPCs. Only the forward speed of the walking and
roller models is limited. ONNX weights, joint mapping, the dedicated inputs of the get-up, pick, roulade, sit-stand and
kick models, and the original web resources are unchanged.

Slowing and stopping use the current valid distance, by default the nearest valid point in the central 4×4 zones of the
8×8 image. A single valid near reading is enough to trigger the limit.

- Up to 0.2 m/s forward: Duck slows gradually within 15 cm of an obstacle, and forward input stops at 10 cm or less. There is no limit at 31 cm.
- Faster speeds keep a distance margin. Each additional 0.1 m/s adds 7.5 cm to the stop and slow thresholds. At 0.4 m/s they are 25 and 30 cm.
- With no sensor, an offline sensor, a reading older than 600 ms or no valid echo in the central zones, ToF avoidance is temporarily unavailable, and remote and voice control can drive forward. After reconnecting the sensor, restart Duck to detect it again.
- A stop keeps balance mode and servo torque. Duck does not turn or release torque by itself. Walking back, sidestepping and turning in place are still checked against the original motion conditions.
- A blocked voice forward task is marked `blocked`, its queued actions are cancelled, and the actual reason is logged. After the obstacle is gone, ask Duck to walk forward again. With the web page, gamepad or phone remote, release the direction key or center the stick before driving forward again. You can also back up or turn first.

**Being blocked is a normal result.** A command blocked before it starts returns `status=success`,
`execution.status=blocked`, `started=false`, the actual distance and reason, and a request to issue the command again,
with MCP `isError=false`. A block before a queued action runs is also recorded as `blocked`. A block during execution
keeps the actual stop record. Out-of-range parameters, disabled permissions, and servo, IMU or control communication
faults are still reported as real errors, so avoidance results do not hide faults.

This is forward speed limiting by distance. It is not path planning. It cannot guarantee braking distance, find
transparent objects, detect drops, or cover the sides and back.
The sensor must face forward with an unobstructed window. Test, with the actual mounting height and tilt, whether it
treats the floor, Duck itself or the shell as an obstacle. Near readings while Duck is lying down do not represent the
space available after it stands.

## Local Settings and Diagnostics

Save these settings in `data/obstacle-avoidance.json` on the board, then restart the App. The distributed ZIP does not
include this per-device file. With no file, avoidance is on with the defaults. A damaged file pauses forward motion and
reports the reason. Chat can still start.

```json
{
  "enabled": true,
  "stop_mm": 100,
  "slow_mm": 150,
  "max_age_ms": 600,
  "rows": [2, 6],
  "columns": [2, 6]
}
```

`rows` and `columns` are zone indexes, including the start and excluding the end. `enabled=false` turns off the forward
limit. `clear_margin_mm` and `min_valid_zones` in older files are still read.
`obstacle_avoidance` in `GET /api/status` includes the distance, frame age, valid zone count, slowdown ratio, stop
reason, stop count and the input sources waiting for a new operation. A sensor that is missing, offline or without a
valid distance shows `state=absent`, `state=offline` or `state=unavailable`. With a normal configuration, all three have
`available=false`, `forward_ready=true` and an empty distance. `GET /api/tof/status` provides the full array.

## MCP Packet Size

Read-only check of the running China MQTT gateway on 2026-11-02: `max_mqtt_payload_size=16000`,
`mcp_client.max_tools_count=60`. The 16,000 is the byte size of the whole MQTT packet, including the topic and headers,
not only the MCP JSON, and it is not a general MCP limit. The 8,192 in older guides is not the current China deployment
value. The regression check uses the envelope actually serialized by `send_mcp_message`, including escaped Chinese JSON,
and reserves another 512 bytes for the topic and headers. Check the running gateway's settings for other deployments.

## Verification

Local regression tests cover model entry points and durations, sit-to-stand queueing, kick completion and stop, roller
limits, forward slowdown and blocking, dropped, stale and invalid zones, late lease renewal, recovery of valid distance,
keeping torque, and no automatic resume. The tests use a simulated MCU.
On the board, keep torque off first and check the sensor, voice, gains and calibration read-only. Then have the user
support Duck and leave space for the body motion checks. Move a hand toward and away from the sensor to check zones and
thresholds before testing slow forward motion.
