#!/usr/bin/env python3
"""Check that VTube Studio really loads an installed model, without clicking anything (Linux / Proton only).

    python3 tools/vts/vts_load_test.py [--model NAME] [--timeout 90] [--dry-run]

NAME is the folder under VTube Studio's Live2DModels (default "avatar"; install it first with
`uv run tools/export_vts.py --install`). Steps:
  1. back up StreamingAssets/Config/vts_config.json, then set Config_LastModelPath to the model and
     Config_RememberLastBackgroundAndModel to true (VTS auto-loads its last model at start-up);
  2. start VTS without Steam, straight through Proton (a window opens on your desktop);
  3. follow the newest StreamingAssets/Logs/application_log_*.txt until "Finished loading model", an error or
     the timeout, and print the model-loading lines (consistency check, parameters, art meshes, textures, errors);
  4. kill VTS (wineserver -k) and ALWAYS restore vts_config.json (verified byte for byte).
Refuses to run while VTS is already running. --dry-run prints the resolved paths and commands and launches nothing.
Overrides: VTS_DIR (VTS install folder), PROTON (path of the `proton` script).
"""
import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from locate import find_vts, steam_roots   # noqa: E402

STDOUT_LOG = Path(tempfile.gettempdir()) / "vts_load_test.stdout.txt"   # Proton's own output, for debugging
APP_ID = "1325860"                          # VTube Studio on Steam
SHOW = re.compile(r"ModelLoader|CubismMoc|consistency|parameter|art ?mesh|drawable|texture|Finished loading|"
                  r"\[Error\]|Exception|failed", re.I)
SKIP = re.compile(r"\[Localization\]|\[TextureHelper\]|\[Live2DMaskTexture\]|\[Texture Cache\]|\[DeviceInfo\]")
ERROR = re.compile(r"\[Error\]|Exception|consistency check (failed|did not pass)", re.I)


def vts_running():
    """PIDs of processes with 'VTube Studio.exe' as an argument (Steam launch, Proton, wine, the game itself)."""
    pids = []
    for d in Path("/proc").glob("[0-9]*"):
        try:
            argv = (d / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if int(d.name) != os.getpid() and any(re.search(r"(^|[\\/])VTube Studio\.exe$", x) for x in argv):
            pids.append(d.name)
    return pids


def find_proton(compat):
    """$PROTON, else the Proton recorded in the prefix (compatdata/<id>/version), else the newest installed one."""
    if os.environ.get("PROTON"):
        return Path(os.environ["PROTON"]).expanduser()
    tools = [r / "compatibilitytools.d" for r in steam_roots()]
    ver = compat / "version"
    if ver.is_file():
        name = ver.read_text().split()[-1] if ver.read_text().split() else ""
        for t in tools:
            if name and (t / name / "proton").is_file():
                return t / name / "proton"
    cands = [p for t in tools if t.is_dir() for p in t.glob("*/proton")]
    cands += [p for r in steam_roots() for p in (r / "steamapps" / "common").glob("Proton*/proton")]
    cands = [p for p in cands if p.is_file()]
    return max(cands, key=lambda p: p.parent.stat().st_mtime) if cands else None


def resolve(model):
    vts = find_vts()
    if not vts:
        sys.exit("VTube Studio not found (set VTS_DIR to the folder holding 'VTube Studio.exe').")
    assets = vts / "VTube Studio_Data" / "StreamingAssets"
    folder = assets / "Live2DModels" / model
    vtube = sorted(folder.glob("*.vtube.json"))
    steamapps = vts.parent.parent
    compat = steamapps / "compatdata" / APP_ID
    roots = steam_roots()
    proton = find_proton(compat)
    # The value VTS itself writes: Z:<unix path>\Live2DModels\<folder>\<file>.vtube.json
    last = f"Z:{assets.as_posix()}\\Live2DModels\\{model}\\{vtube[0].name if vtube else model + '.vtube.json'}"
    env = {"STEAM_COMPAT_DATA_PATH": str(compat),
           "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(roots[0] if roots else steamapps.parent),
           "STEAM_COMPAT_INSTALL_PATH": str(vts), "SteamAppId": APP_ID, "SteamGameId": APP_ID}
    cmd = [str(proton), "waitforexitandrun", f"Z:{vts.as_posix()}/VTube Studio.exe", "-nosteam"]
    wineserver = proton.parent / "files" / "bin" / "wineserver" if proton else None
    return dict(vts=vts, assets=assets, folder=folder, vtube=vtube, config=assets / "Config" / "vts_config.json",
                logs=assets / "Logs", compat=compat, proton=proton, env=env, cmd=cmd, last=last,
                wineserver=wineserver)


def problems(r):
    p = []
    if sys.platform != "linux":
        p.append("this test needs Linux (VTS under Proton)")
    if not r["vtube"]:
        p.append(f"model not installed: no *.vtube.json in {r['folder']} (run export_vts.py --install)")
    if not r["config"].is_file():
        p.append(f"{r['config']} missing: start VTS once by hand first")
    if not r["compat"].is_dir():
        p.append(f"Proton prefix missing: {r['compat']} (start VTS once through Steam first)")
    if not r["proton"] or not r["proton"].is_file():
        p.append("no Proton found (set PROTON=/path/to/proton)")
    if r["wineserver"] and not r["wineserver"].is_file():
        p.append(f"wineserver not found: {r['wineserver']}")
    return p


def set_entry(cfg, section, key, value):
    for e in cfg[section]:
        if e["Key"] == key:
            e["Value"] = value
            return
    cfg[section].append({"Key": key, "Value": value})


def write_config(path, cfg):
    path.write_text(json.dumps(cfg, indent=4, ensure_ascii=False), encoding="utf-8")


def newest_log(logs, known):
    new = [p for p in logs.glob("application_log_*.txt") if p.name not in known]
    return max(new, key=lambda p: p.stat().st_mtime) if new else None


def follow(logs, known, proc, timeout):
    """Collect log lines until the model is loaded, fails, VTS exits or the timeout. -> (lines, verdict)."""
    deadline, log, pos, lines, verdict = time.time() + timeout, None, 0, [], "timeout"
    while time.time() < deadline:
        log = log or newest_log(logs, known)
        if log:
            with open(log, errors="replace") as f:
                f.seek(pos)
                chunk = f.read()
                pos = f.tell()
            lines += chunk.splitlines()
            text = "\n".join(lines)
            if re.search(r"consistency check (failed|did not pass)", text, re.I):
                verdict = "consistency check FAILED"
                break
            if "Finished loading model" in text:
                verdict = "loaded"
                break
        if proc.poll() is not None:
            verdict = f"VTS exited early (code {proc.returncode})"
            break
        time.sleep(1)
    return lines, verdict


def run(r, timeout):
    config, original = r["config"], r["config"].read_bytes()
    backup = config.with_name(config.name + ".l2dtest.bak")     # also on disk: survives a hard kill of this script
    backup.write_bytes(original)
    cfg = json.loads(original)
    set_entry(cfg, "StringData", "Config_LastModelPath", r["last"])
    set_entry(cfg, "BoolData", "Config_RememberLastBackgroundAndModel", True)
    known = {p.name for p in r["logs"].glob("application_log_*.txt")}
    proc, verdict, lines = None, "not started", []
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(143))      # let `finally` run on kill
    try:
        write_config(config, cfg)
        print("launching VTube Studio (a window opens)...")
        with open(STDOUT_LOG, "w") as out:
            proc = subprocess.Popen(r["cmd"], cwd=r["vts"], env={**os.environ, **r["env"]}, stdout=out,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            lines, verdict = follow(r["logs"], known, proc, timeout)
            time.sleep(1)
    finally:
        env = {**os.environ, "WINEPREFIX": str(r["compat"] / "pfx")}
        subprocess.run([str(r["wineserver"]), "-k"], env=env, capture_output=True)
        if proc and proc.poll() is None:
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        time.sleep(1)                                            # VTS may rewrite the config while dying
        config.write_bytes(original)
        same = config.read_bytes() == original
        if same:
            backup.unlink(missing_ok=True)
        print(f"vts_config.json restored: {'byte-identical' if same else 'MISMATCH, backup kept at ' + str(backup)}")
    start = next((i for i, ln in enumerate(lines) if "Invoked model change" in ln), 0)
    relevant = [ln for ln in lines[start:] if SHOW.search(ln) and not SKIP.search(ln)]
    print(f"\n--- VTS log ({len(lines)} lines), model-related ---")
    print("\n".join(relevant) or "(no model-related lines)")
    errors = [ln for ln in lines[start:] if ERROR.search(ln)]
    ok = verdict == "loaded" and not errors
    print(f"\nRESULT: {'PASS' if ok else 'FAIL'}  ({verdict}; {len(errors)} error line(s); Proton output: {STDOUT_LOG})")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="avatar", help="folder name under Live2DModels (default: %(default)s)")
    ap.add_argument("--timeout", type=int, default=90, help="seconds to wait for the model to load (default: %(default)s)")
    ap.add_argument("--dry-run", action="store_true", help="print resolved paths and commands, launch nothing")
    a = ap.parse_args()
    r = resolve(a.model)
    running = vts_running()
    if a.dry_run:
        env = " ".join(f"{k}={shlex.quote(v)}" for k, v in r["env"].items())
        print(f"VTS dir      : {r['vts']}")
        print(f"model folder : {r['folder']}  ({'found ' + r['vtube'][0].name if r['vtube'] else 'NOT INSTALLED'})")
        print(f"config       : {r['config']}")
        print(f"logs         : {r['logs']}")
        print(f"proton prefix: {r['compat']}")
        print(f"proton       : {r['proton']}")
        print(f"config edits : StringData.Config_LastModelPath = {r['last']}")
        print("               BoolData.Config_RememberLastBackgroundAndModel = True")
        print(f"launch       : cd {shlex.quote(str(r['vts']))} && {env} {' '.join(shlex.quote(c) for c in r['cmd'])}")
        print(f"kill         : WINEPREFIX={shlex.quote(str(r['compat'] / 'pfx'))} {shlex.quote(str(r['wineserver']))} -k")
        for p in problems(r):
            print(f"PROBLEM      : {p}")
        if running:
            print(f"PROBLEM      : VTube Studio is running (pids {' '.join(running)}); a real run would refuse")
        print("dry run: nothing launched, nothing written")
        return 0
    if running:
        sys.exit(f"VTube Studio is already running (pids {' '.join(running)}): close it first.")
    if p := problems(r):
        sys.exit("cannot run:\n  " + "\n  ".join(p))
    return 0 if run(r, a.timeout) else 1


if __name__ == "__main__":
    sys.exit(main())
