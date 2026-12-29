# Architecture

## Data flow

```
 MSFS process                                 FsCopilot.exe                          other pilot
 ------------                                 -------------                          -----------
 SimVars, K events ----- SimConnect --------> SimClient --> Coordinator --> INetwork ---> same app
 instruments (hook.js) -CommBus-> WASM -FSC_*-^    |            ^               |
        ^                          ^               |            |               |
        +------- CommBus ----------+---- FSC_* ----+            +-- Definitions |
                                                                +-- MasterSwitch
```

`Program.cs` wires everything as singletons. `MainViewModel` loads the definitions for the current aircraft, which is the
folder name under `SimObjects\Airplanes`, and passes them to `Coordinator.Load`.

## What is synced

| Data | Direction | Rate | Delivery | Applied by |
|---|---|---|---|---|
| `Physics`, `Surfaces` | master to slaves | 50 ms | unreliable | WASM, interpolated 0.4 s behind |
| `master:` links | master to slaves | 30 ms sample | unreliable | `SimClient.Set` |
| `shared:` links | any peer to all | on change | reliable ordered | `SimClient.Execute` (calculator code) |
| `Interact` (mouse, keyboard, input in HTML instruments) | any peer to all | on event | reliable ordered | `events.js` |

`unreliable` maps to LiteNetLib `Sequenced`.

### Master and slave

`MasterSwitch` starts as master. Joining makes the local side a slave; Take Control broadcasts `SetMaster` and everyone else
becomes a slave. The app writes the state to `FSC_CONTROL` every 200 ms. The module freezes the slave's position, altitude
and attitude, and releases them if it hears nothing for 1 s.

### Echo suppression

Applying a remote `shared:` change makes the local variable change, which would be sent straight back. Before applying,
`Coordinator` calls `Skip.Next(var)`; the next local change of that variable is then swallowed by `Skip.Should`. Entries expire
after 2 s with a "Possible desync" warning.

`skp:` in a definition does the same for a second variable. `H:` events are delayed 500 ms so that the skip is in place first.
Expressions containing `TOGGLE` are not run when the value already matches.

## Definitions

`Definitions.Load` reads `Definitions/<aircraft>.yaml` next to the executable and flattens `include:` (paths relative to
`Definitions/`), children first. Unknown keys fail the whole file.

How `set:` is interpreted (`Definition.Set`):

| `set:` | Result |
|---|---|
| missing | `<value> (>GET, Units)` |
| contains a single quote, backtick, `?`, `{` or `}` | evaluated as JavaScript by Jint with `value` and `current`; must return a string |
| starts with `(` | `<value> <set>` |
| anything else | sent as is, so `value * 2 (>L:X)` is **not** JavaScript |

Units default to `Number`, except for `K:` and `H:`.

Reading depends on the prefix (`SimClient.Stream`): `A:` and `L:` use SimConnect data on two round-robin connections, `K:` a
notification group, `H:` the JS hook. Everything else (`B:`, `Z:`, ...) is polled by the WASM module.

## SimConnect wrapper

`SimClient` owns one main consumer, two extra consumers and one producer. Each has its own thread and reconnects every 2 s.
SimConnect objects may only be touched on their own thread, hence `Configure` and `Post`. Streams are cached and ref-counted.

## App to WASM contract

SimConnect client data areas, packed with no padding. C# structs are in `SimClient.cs`, C++ in `protocol.h`.

| Area | Writer | Type | Purpose |
|---|---|---|---|
| `FSC_READY` | module | `str_msg` | protocol version |
| `FSC_CONTROL` | app | `control` | 1 master, 2 slave; also the heartbeat |
| `FSC_PHYSICS`, `FSC_SURFACES` | app | `physics`, `surfaces` | remote state to interpolate |
| `FSC_BUS_OUT` / `FSC_BUS_IN` | module / app | `str_msg` | JSON to and from instruments |
| `FSC_WATCH`, `FSC_UNWATCH` | app | `var_set` | start or stop polling a variable; watch is re-sent every second |
| `FSC_VARIABLE` | module | `var_set` | polled value changed |
| `FSC_EXE` | app | `str_msg` | calculator code to execute |

`str_msg` holds 512 bytes, `var_set` a 128-byte name, 64-byte units and a double. `FSC_CLOCK` is internal to the module and
drives MSFS 2020, which has no `Update_StandAlone`.

## Network

`HybridNetwork.Connect` tries `P2PNetwork` for 4 s, then falls back to `RelayNetwork`. Peers exchange `PeerTags` on connect
and everyone joins everyone, forming a mesh.

- **Peer id**: 8 random letters per launch. This is the session code.
- **P2P**: UDP 3480. The client registers every 20 s, then sends `CALL|self|target`; the server introduces both or answers
  `REJECT|self|target|NOT_FOUND`.
- **Relay**: UDP 3600. Token `pid=...;schema=...`. Channel 0 carries control messages, whose codes are duplicated in
  `RelayNetwork.cs` and `Relay.cs`. Channel 1 carries data, forwarded without decoding.
- **Packets**: one id byte, assigned in `RegisterPacket` order, then the codec's bytes.
- **Schema**: SHA-256 per packet type over assembly-qualified names and fields. Peers with different schemas are rejected.

To add a packet: write a type and an `IPacketCodec<T>`, call `RegisterPacket` in a constructor that always runs, then use
`SendAll` and `Stream<T>`. This breaks compatibility with older clients.

## Outside this repo

- The profile API at `http://p2p.fscopilot.com:2320` (`/api/profiles/...`), used by `Updater.cs`
- Aircraft profiles
- The compiled bridge package. `FsCopilot.Bridge/Packages` is git-ignored, so a clean checkout builds an app that has no
  bridge to install

## Release order

1. On Windows with the MSFS SDK, build `FsCopilotWasm.sln`. It copies the module into `FsCopilot.Bridge/PackageSources/Modules`.
2. In MSFS, open `FsCopilot.Bridge/fs-copilot.xml` and build the package into `FsCopilot.Bridge/Packages`.
3. Bump `<Version>` in `FsCopilot.csproj`.
4. `dotnet publish FsCopilot/FsCopilot.csproj -c Release -r win-x64`. The package is copied in as `Community/`.
