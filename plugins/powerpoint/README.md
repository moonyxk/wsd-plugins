# PowerPoint plugin

The official `powerpoint` plugin for Wireless Stream Deck controls a PowerPoint
slide show through the host-side `app-bridge:powerpoint` bridge. It is built as a
WASI Preview 2 component using `wsd:plugin@0.2.0`.

## Publication status

The implementation is in this repository, but it is **not published**. The
root `index.json` remains empty until an official signed release is produced.
Do not add the plugin to a gallery manually.

## Host requirements

- Wireless Stream Deck host with the PowerPoint application bridge.
- Microsoft PowerPoint running on the host. Windows and macOS are supported by
  the host implementation; the bridge reports unsupported platforms.
- User approval for exactly the capabilities `app-bridge:powerpoint` and
  `storage`.
- `status_interval_ms` is `1000`. Status polling only affects visible actions.

The component never launches PowerPoint, sends keyboard input, or accesses
application data directly. A remote deck triggers the bridge on the host.
Some host commands can be platform-specific: for example, macOS may report a
clear unsupported error for the laser pointer, and its `goto` implementation may
take longer because it advances by bounded slide navigation. The plugin never
relabels such bridge errors as success.

## Actions

`start`, `end`, `next`, `previous`, `goto`, `black`, `white`, `pen`, `laser`,
and `timer_reset` are exported. `goto` requires the `slide` setting; its dynamic
picker stores a numeric string, while execution also accepts whole JSON numbers.

Timer state is stored under `powerpoint.timer_started_at` as a small JSON record.
`start` records the current Unix time in milliseconds only when the bridge
reports a false-to-true `running` transition. `timer_reset` records the current
time only while PowerPoint is running and otherwise returns an error. Invalid or
oversized timer data is reported as corrupt rather than being interpreted.

Live navigation statuses use `slide/total`. Lifecycle actions show `Live` or
`Bereit`; a stopped presentation is `Offline`. The timer shows `MM:SS` or
`HH:MM:SS`. Dynamic slide options are `1` / `Slide 1` through the current total
and are filtered by `query`; they are empty while the presentation is stopped
and return a generic host-bridge error when PowerPoint is unavailable.

## Bridge contract

All calls use `host_bridge.call("powerpoint", method, args_json)`:

| Method | Arguments | Result |
| --- | --- | --- |
| `state` | `{}` | `{"running":bool,"slide":number,"total":number}` |
| `start` | `{"from":number\|null}` | ignored command response |
| `end`, `next`, `previous` | `{}` | ignored command response |
| `goto` | `{"n":number}` | ignored command response |
| `screen` | `{"mode":"black"\|"white"\|"normal"}` | ignored command response |
| `pointer` | `{"mode":"arrow"\|"pen"\|"laser"}` | ignored command response |

The plugin only emits the fixed command modes listed by its actions. It does not
reflect host error strings into user-facing output.

## Development

From the repository root:

```powershell
rustup target add wasm32-wasip2
cargo fmt --all --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
wsd-plugin build plugins\powerpoint
wsd-plugin pack plugins\powerpoint
wsd-plugin verify plugins\powerpoint\powerpoint-0.1.0.wsd
```

The SDK is pinned to Wireless Stream Deck commit
`601ac94922e1543e7d2d4802040eb0dd0e03b27a`. The committed WIT copy documents the
same `wsd:plugin@0.2.0` interface that the SDK generates and exports.

`icon.png` is an original generic presentation icon. No PowerPoint trademark
asset is used.
