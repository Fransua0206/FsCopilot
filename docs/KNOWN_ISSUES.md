# Known issues

Found by reading upstream commit `7b85a16` (1.2.1). Nothing here has been fixed. "Reproduced" means shown by a test outside
the simulator; the rest is read from the code, and in-sim impact still needs confirming.

## Defects

1. **Writes to `L:`, `A:` and `K:` run twice.** `SimClient.Set(string, ...)` handles each prefix, then falls through to
   `Execute`, whose condition matches every prefix. Introduced in `b8e8ca1`. It affects `master:` links and `>K:#` events. A
   toggle or increment event would fire twice, and multi-argument events get their arguments reversed the second time.
   Likely fix: `return` after each handled prefix.
2. **`FSC_EXE` has two sizes.** The app declares 512 bytes, `wasm_module.cpp` creates 200 (`var_set` instead of `str_msg`).
   Long `set:` expressions may be cut or rejected. Fixing it means a WASM rebuild and version bump. Reported as `KNOWN` by
   `check.py`; remove it from `KNOWN_SIZE_MISMATCH` afterwards.
3. **NAT-PMP is never used.** `P2PNetwork.Start` discards the result of the second `GetNat` call, so `device` stays null.
4. **`stream_buffer` re-adds its pending sample every frame when packets stop.** Reproduced: with 21 packets 50 ms apart and
   then silence, 571 of 600 `interpolate` calls returned false. The buffer grows until the next packet arrives. The pending
   flag is not cleared after the push.
5. **Zip path check is loose.** `Installer.DeployProfiles` uses `StartsWith` without a trailing separator, so an entry can
   land in a sibling folder whose name begins with `Definitions`.

## Traps

- **Stream cache ignores units.** `SimVar_{name}` and `ClientVar_{name}` are the keys, so when two definitions read the same
  variable in different units, both get the units of the first.
- **`feet` and `percent` are read as integers** for `A:` variables (`SimConnectExtensions.InferDataType`).
- **`Skip` is not fully thread-safe.** Counters are changed on several scheduler threads without a lock.
- **Profiles are executable and arrive over plain HTTP.** They contain JavaScript and calculator code. The Jint engine has no
  time or memory limit.
- **Peers are trusted.** A connected peer can set any variable that the loaded definitions list.
- **A fork still points upstream.** The update check (`Updater.cs`) and the server host (`Program.cs`) are hard-coded.

## Stale files

- `FsCopilot.Bridge.Wasm/CMakeLists.txt` lists files that no longer exist. Use the Visual Studio solution.
- `FsCopilot.Discovery/readme.md` says the server does not proxy traffic. It does since `Relay.cs`.

## Good first tasks

1. Add a C# test project covering `Definition.Set` / `ParseSet`, codec round trips and `Skip`. None of these needs a simulator.
2. Fix defects 1 and 3. Both are small and C# only.
3. Make the server host configurable, so development does not use the live server.
