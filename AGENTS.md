# FS Copilot: agent guide

Shared cockpit for MSFS 2024 (2020 best effort). A Windows desktop app on each pilot's PC syncs aircraft position,
flight controls and cockpit switches with its peers over UDP.

Read before changing behaviour:

- `docs/ARCHITECTURE.md`: data flow, threading, the network and WASM contracts
- `docs/KNOWN_ISSUES.md`: confirmed defects and traps; check it before debugging, update it when you fix one
- [Definitions guide](https://github.com/yury-sch/FsCopilot/wiki): the YAML profile format

## Layout

| Path | What | Builds with |
|---|---|---|
| `FsCopilot/` | Desktop app: C#, .NET 9, Avalonia, ReactiveUI, Rx | .NET 9 SDK |
| `FsCopilot/Connection/` | SimConnect wrapper (`SimClient`) | |
| `FsCopilot/Network/` | P2P, relay and hybrid transports, packet codecs | |
| `FsCopilot/Simulation/` | Sync logic (`Coordinator`), definitions, master/slave switch | |
| `FsCopilot.Bridge.Wasm/` | In-sim module: C++14, interpolation, calculator code | Visual Studio + MSFS SDK only |
| `FsCopilot.Bridge/` | MSFS package: JS hook injected into every cockpit instrument | MSFS Project Editor only |
| `FsCopilot.Discovery/` | Server: hole punching and relay, ASP.NET, linux-x64 | .NET 9 SDK |
| `Definitions/modules/` | Reusable YAML modules. Aircraft profiles are not in this repo; the app downloads them | |

## Commands

```bash
python3 scripts/check.py      # needs pyyaml; run after every change
dotnet build FsCopilot/FsCopilot.csproj -c Release -p:Platform=x64
dotnet build FsCopilot.Discovery/FsCopilot.Discovery.csproj -c Release
dotnet run --project FsCopilot.Discovery
```

`check.py` needs no simulator. It compares the contracts that C#, C++ and the server duplicate by hand, lints the
definitions, and runs the native header tests.

App flags: `--dev` (definition inspector instead of the main window), `--debug` (verbose log), `--skip-install` (skip setup).
The app writes its log to a file named `log` in the working directory.

There are no C# unit tests yet. The app only runs on Windows, and syncing needs MSFS plus a second peer.

## Rules

1. **Contracts change on both sides in one commit.** Editing `Physics`, `Surfaces`, `StrMsg`, `VarMsg`, `ControlMsg` or an
   `FSC_*` area in C# means editing `protocol.h` / `wasm_module.cpp` too, and the reverse.
2. **Bump the WASM version when that contract changes**: `WasmVersion` in `SimClient.cs` and `k_version` in
   `wasm_module.cpp`, same value. Someone must then rebuild the `.wasm` on Windows; say so in your summary.
3. **Peers must match exactly.** The packet schema hash contains the assembly version, so changing `<Version>`, a packet's
   shape, its namespace, or the `RegisterPacket` order stops old and new clients from connecting. Never do it incidentally.
4. **Never apply a remote change without echo protection.** Shared links rely on `Skip`; see ARCHITECTURE.
5. **Keep SimConnect calls inside `Configure(...)` or `Post(...)`.** `Configure` is replayed after a reconnect, `Post` is not.
6. **The app is published trimmed.** New reflection or YAML types need `DynamicDependency` / `DynamicallyAccessedMembers`,
   as in `Definitions.cs`. A Debug run will not show the breakage.
7. **Format numbers with `CultureInfo.InvariantCulture`.** Decimal commas have already broken sync for Turkish users.
8. **In `VCockpit.js` edit only between the `FS Copilot Integration` markers.** The rest is a copy of the sim's own file.
9. Do not edit or replace `SimConnect.dll` and `Microsoft.FlightSimulator.SimConnect.dll`.
10. Do not point tests at `p2p.fscopilot.com`. It is the upstream author's live server.

Style: follow `.editorconfig`. File-scoped namespace first, `using` directives after it; `_camelCase` private fields; Rx over
events; log messages start with a `[Component]` tag. Some files use CRLF or a BOM; keep whatever a file already has.

## Reporting what you verified

State which of these you ran: `check.py`, `dotnet build`, in-sim test. Never describe sync, WASM or JS bridge behaviour as
working when it was only compiled. List the manual steps a human with MSFS has to do.
