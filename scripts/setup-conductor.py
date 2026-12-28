"""Create an isolated local routing table. Never edit Conductor's default routes."""

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--model", required=True, help="Approved OMP provider/model ID")
p.add_argument("--effort", default="high")
p.add_argument("--engine-root", type=Path, default=Path.home() / ".agents")
p.add_argument("--omp", default=shutil.which("omp"))
args = p.parse_args()
if not args.omp or not Path(args.omp).is_absolute() or not os.access(args.omp, os.X_OK):
    p.error("Pass --omp /absolute/path/to/omp")
for field in [args.model, args.effort]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,159}", field):
        p.error("Unsupported model or effort")
root = args.engine_root.expanduser().resolve()
if not (root / "src/conductor/app/launch_worker.py").is_file():
    p.error("Pass --engine-root pointing to the local Conductor Engine root")
os.umask(0o077)
folder = Path.home() / ".config/tern-projects"
folder.mkdir(parents=True, exist_ok=True)
cfg, routes = folder / "conductor.json", folder / "routing.tsv"
if cfg.exists() or routes.exists():
    p.error("Existing configuration left intact. Edit " + str(folder) + " manually")
with cfg.open("x") as f:
    json.dump(dict(omp=args.omp, engine_root=str(root)), f, indent=2)
with routes.open("x") as f:
    f.write("role\truntime\tmodel\teffort\tspeed\tfallback\n")
    for r in ("impl", "fix", "review-quality", "review-consistency"):
        f.write(f"{r}\tomp\t{args.model}\t{args.effort}\t-\t-\n")
subprocess.run(
    ["/usr/bin/python3", "-I", Path(__file__).with_name("conductor_bridge.py")],
    input='{"action":"check"}',
    text=True,
    check=True,
)
