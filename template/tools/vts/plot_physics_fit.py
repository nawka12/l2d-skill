# /// script
# requires-python = ">=3.10"
# dependencies = ["matplotlib"]
# ///
"""Plot the physics fit:  uv run tools/vts/plot_physics_fit.py [--out export/vts/physics_fit.png] [--curves FILE]

One panel per physics output: the web rig's spring (physics.js, as the output param) against the Cubism pendulum with the
dynamics in tools/export_vts.py's PHYSICS table (what physics3.json holds), under the scripted motion of
tools/vts/tune_physics.mjs. Runs `node tune_physics.mjs --eval --curves` itself unless --curves FILE is given."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--out", default=str(ROOT / "export" / "vts" / "physics_fit.png"))
ap.add_argument("--curves", help="curves JSON written by tune_physics.mjs --curves (default: run it with --eval)")
args = ap.parse_args()

if args.curves:
    path, summary = Path(args.curves), None
else:
    path = Path(tempfile.mkdtemp()) / "curves.json"
    r = subprocess.run(["node", str(ROOT / "tools" / "vts" / "tune_physics.mjs"), "--eval", "--curves", str(path)],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[-2000:])
    summary = json.loads(r.stdout)
cur = json.load(open(path))
dt, outs = cur["dt"], cur["outputs"]

cols = 2
rows = (len(outs) + cols - 1) // cols
fig, axes = plt.subplots(rows, cols, figsize=(14, 2.2 * rows), sharex=True, squeeze=False)
for ax, (sid, c) in zip(axes.flat, outs.items()):
    t = [i * dt for i in range(len(c["rig"]))]
    ax.plot(t, c["rig"], color="#1f77b4", lw=1.6, label="rig spring (physics.js)")
    ax.plot(t, c["after"], color="#d95f02", lw=1.2, label="Cubism pendulum (physics3.json)")
    title = f"{sid}  ->  {c['param']}"
    if summary:
        a = summary[sid]["after"]
        title += f"   RMS {a['rms']:.3f}  max {a['max']:.3f}"
    ax.set_title(title, fontsize=9, loc="left")
    ax.set_ylim(-1.1, 1.1)
    ax.grid(alpha=0.25)
for ax in axes.flat[len(outs):]:
    ax.axis("off")
for ax in axes[-1]:
    ax.set_xlabel("time (s)")
axes[0][0].legend(fontsize=8, loc="upper right")
fig.supylabel("param value (+-1 = +-max x over)")
fig.tight_layout()
Path(args.out).parent.mkdir(parents=True, exist_ok=True)
fig.savefig(args.out, dpi=110, metadata={"Software": None})
print(args.out)
