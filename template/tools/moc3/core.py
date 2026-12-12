"""Python wrapper around core_eval.mjs (official Cubism Core via Node).

    out = core_eval(moc3_bytes_or_path, [{}, {"ParamAngleZ": 30}])
    out["consistent"], out["frames"][1]["vertexPositions"][i]  # (n, 2) float arrays

Needs `node` on PATH and tools/vendor/live2dcubismcore.min.js.
"""
import json
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).with_name("core_eval.mjs")


def core_eval(moc3, param_sets=()):
    tmp = None
    if isinstance(moc3, (bytes, bytearray)):
        fd, tmp = tempfile.mkstemp(suffix=".moc3")
        with os.fdopen(fd, "wb") as f:
            f.write(moc3)
        moc3 = tmp
    try:
        r = subprocess.run(["node", str(SCRIPT), str(moc3)], input=json.dumps(list(param_sets)),
                           capture_output=True, text=True)
    finally:
        if tmp:
            os.unlink(tmp)
    if r.returncode:
        raise RuntimeError(f"core_eval failed: {r.stderr[-2000:]}")
    out = json.loads(r.stdout)
    for fr in out.get("frames", []):
        fr["vertexPositions"] = [np.array(v, np.float64).reshape(-1, 2) for v in fr["vertexPositions"]]
    return out
