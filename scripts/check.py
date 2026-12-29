#!/usr/bin/env python3
"""Simulator-free checks for FS Copilot. Run from anywhere: python3 scripts/check.py

Covers what the C# compiler cannot see: the contracts duplicated by hand between
the desktop app (C#), the WASM module (C++) and the discovery server (C#), plus
YAML definitions, bridge JavaScript syntax and the pure C++ headers.

Exit code 1 on any FAIL. KNOWN lines are pre-existing defects listed in
docs/KNOWN_ISSUES.md; delete the KNOWN_* entry when you fix one.
Needs: Python 3.9+, PyYAML. Optional: node, g++ or clang++ (skipped if missing).
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WASM = ROOT / "FsCopilot.Bridge.Wasm"
APP = ROOT / "FsCopilot"
SERVER = ROOT / "FsCopilot.Discovery"
JS = ROOT / "FsCopilot.Bridge/PackageSources/HTML_UI/FsCopilot"

# Client data areas whose C# and C++ sizes already disagree.
KNOWN_SIZE_MISMATCH = {"FSC_EXE"}

failures = 0


def report(ok, name, detail="", known=False):
    global failures
    status = "ok   " if ok else "KNOWN" if known else "FAIL "
    if not ok and not known:
        failures += 1
    print(f"{status} {name}" + (f": {detail}" if detail and not ok else ""))


def skip(name, why):
    print(f"skip  {name}: {why}")


def read(path):
    """Source text without line comments, so disabled code is not matched."""
    text = path.read_text(encoding="utf-8-sig")
    return re.sub(r"(?m)^\s*//.*$", "", text)


def must(pattern, text, what):
    m = re.search(pattern, text, re.S)
    if not m:
        raise SystemExit(f"FAIL  check.py cannot find {what}; update the script to match the code")
    return m


# ---------------------------------------------------------------- definitions

def check_definitions():
    for path in sorted((ROOT / "Definitions").rglob("*.y*ml")):
        name = str(path.relative_to(ROOT))
        problems = []
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except yaml.YAMLError as e:
            report(False, name, str(e))
            continue
        if data is None:  # fully commented out, e.g. FSDT_GSX
            report(True, name)
            continue
        if not isinstance(data, dict):
            report(False, name, "top level must be a mapping")
            continue
        # The app's YamlDotNet deserializer rejects unknown keys.
        problems += [f"unknown key '{k}'" for k in data if k not in ("include", "shared", "master", "ignore")]
        for inc in data.get("include") or []:
            if not (ROOT / "Definitions" / inc).is_file():
                problems.append(f"include not found: {inc}")
        for section in ("shared", "master"):
            for i, link in enumerate(data.get(section) or []):
                where = f"{section}[{i}]"
                if not isinstance(link, dict):
                    problems.append(f"{where} is not a mapping")
                    continue
                problems += [f"{where} unknown key '{k}'" for k in link if k not in ("get", "set", "skp")]
                if not re.match(r"[A-Z]:\S", str(link.get("get") or "")):
                    problems.append(f"{where} get must look like 'L:NAME[, Units]'")
        report(not problems, name, "; ".join(problems))


# ------------------------------------------------------------------- protocol

CPP_SIZES = {"double": 8, "uint64_t": 8, "uint32_t": 4, "int32_t": 4, "char": 1}
CS_TO_CPP = {"double": "double", "ulong": "uint64_t", "uint": "uint32_t", "int": "int32_t"}


def cpp_structs():
    text = read(WASM / "protocol.h")
    out = {}
    for name, body in re.findall(r"struct (\w+)\s*\{(.*?)\};", text, re.S):
        out[name] = [(t, n, int(c or 1)) for t, n, c in re.findall(r"(\w+)\s+(\w+)(?:\[(\d+)\])?;", body)]
    return out


def size(fields):
    return sum(CPP_SIZES[t] * count for t, _, count in fields)


def check_packets(cpp):
    """Physics.cs / Surfaces.cs memory layout must equal the packed C++ struct."""
    for cs_name, cpp_name in (("Physics", "physics"), ("Surfaces", "surfaces")):
        text = read(APP / f"Simulation/{cs_name}.cs")
        head = text.split("class Codec")[0]
        fields = re.findall(r"public (double|ulong|uint|int) (\w+);", head)
        cs_types = [CS_TO_CPP[t] for t, _ in fields]
        cpp_types = [t for t, _, _ in cpp[cpp_name]]
        report(cs_types == cpp_types, f"{cs_name}.cs layout matches protocol.h", f"{cs_types} vs {cpp_types}")

        norm = lambda s: s.replace("_", "").lower()
        names = [norm(n) for _, n in fields]
        cpp_names = [norm(n) for _, n, _ in cpp[cpp_name]]
        report(names == cpp_names, f"{cs_name}.cs field order matches protocol.h", f"{names} vs {cpp_names}")

        order = [n for _, n in fields]
        enc = re.findall(r"bw\.Write\(packet\.(\w+)\)", text)
        dec = re.findall(r"(\w+) = br\.Read", text)
        report(enc == dec == order, f"{cs_name} codec covers every field in order", f"encode={enc} decode={dec}")


def check_client_data(cpp):
    """Every FSC_* area: same name on both sides, same size as the C# struct."""
    cs = read(APP / "Connection/SimClient.cs")
    wasm = read(WASM / "wasm_module.cpp")

    cs_struct_size = {}
    for name, body in re.findall(r"private struct (\w+)\s*\{(.*?)\n    \}", cs, re.S):
        total = sum(int(n) for n in re.findall(r"SizeConst = (\d+)", body))
        total += 8 * len(re.findall(r"public double", body)) + 4 * len(re.findall(r"public int", body))
        cs_struct_size[name] = total

    areas = {area: cs_struct_size[t] for t, area in re.findall(r'RegisterClientStruct<(\w+)>\("(\w+)"', cs)}
    areas["FSC_PHYSICS"] = size(cpp["physics"])   # SimClient.Register<T>() builds these names
    areas["FSC_SURFACES"] = size(cpp["surfaces"])

    wasm_areas = {}
    for area, define in re.findall(r'MapClientDataNameToID\(h_sim, "(\w+)", (\w+)\)', wasm):
        if area == "FSC_CLOCK":  # internal to the module
            continue
        t = must(rf"CreateClientData\(h_sim, {define}, sizeof\(fsc::protocol::(\w+)\)", wasm, area).group(1)
        wasm_areas[area] = size(cpp[t])

    report(set(areas) == set(wasm_areas), "client data areas exist on both sides", str(set(areas) ^ set(wasm_areas)))
    for area in sorted(set(areas) & set(wasm_areas)):
        report(areas[area] == wasm_areas[area], f"{area} size",
               f"app {areas[area]} bytes, module {wasm_areas[area]} bytes", known=area in KNOWN_SIZE_MISMATCH)


def check_versions():
    cs = must(r'WasmVersion = "([^"]+)"', read(APP / "Connection/SimClient.cs"), "WasmVersion").group(1)
    cpp = must(r'k_version = "([^"]+)"', read(WASM / "wasm_module.cpp"), "k_version").group(1)
    report(cs == cpp, "WASM protocol version matches", f"app {cs}, module {cpp}")


def check_server():
    client, server = read(APP / "Network/RelayNetwork.cs"), read(SERVER / "Relay.cs")
    stun_client, stun_server = read(APP / "Network/P2PNetwork.cs"), read(SERVER / "Stun.cs")

    def port(text, name):
        return must(rf"const int {name} = (\d+)", text, name).group(1)

    def codes(text):
        body = must(r"enum ControlType : byte\s*\{(.*?)\}", text, "ControlType").group(1)
        return sorted(int(v) for v in re.findall(r"= (\d+)", body))

    report(port(client, "RelayPort") == port(server, "Port"), "relay port matches")
    report(port(stun_client, "StunPort") == port(stun_server, "Port"), "STUN port matches")
    report(codes(client) == codes(server), "relay control codes match", f"{codes(client)} vs {codes(server)}")

    lnl = {re.search(r'"LiteNetLib" Version="([^"]+)"', p.read_text(encoding="utf-8-sig")).group(1)
           for p in (APP / "FsCopilot.csproj", SERVER / "FsCopilot.Discovery.csproj")}
    report(len(lnl) == 1, "LiteNetLib version matches", str(lnl))


# ------------------------------------------------------------------ toolchains

def check_js():
    node = shutil.which("node")
    if not node:
        return skip("bridge JavaScript syntax", "node not installed")
    for path in sorted(JS.glob("*.js")):
        r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
        report(r.returncode == 0, f"{path.name} syntax", r.stderr.strip())


def check_native():
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        return skip("native header tests", "no C++ compiler")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "native_test"
        r = subprocess.run([cxx, "-std=c++17", "-Wall", f"-I{WASM}", str(ROOT / "tests/native/headers_test.cpp"),
                            "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            return report(False, "native header tests compile", r.stderr.strip())
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        report(r.returncode == 0, "native header tests", (r.stdout + r.stderr).strip())


if __name__ == "__main__":
    structs = cpp_structs()
    check_definitions()
    check_packets(structs)
    check_client_data(structs)
    check_versions()
    check_server()
    check_js()
    check_native()
    print(f"\n{failures} failure(s)")
    sys.exit(1 if failures else 0)
