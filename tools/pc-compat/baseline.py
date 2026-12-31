"""Promote a reviewed complete run, keeping the baseline independent of 'latest'."""
from pathlib import Path
import json
import sys

from run import HERE, RESULTS, HOST, cases


def save(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    required = {Path(t).stem for t in HOST}
    tests = [t for t in data["host"] if t["id"] in required]
    if {t["id"] for t in tests} != required or any(t["status"] != "pass" for t in data["host"]):
        raise SystemExit("Refusing an incomplete or failing host baseline")
    ids = {g["id"] for g in cases(HERE / "games.json", [])}
    if {g["id"] for g in data["games"]} != ids or any(g["status"] != "visible" for g in data["games"]):
        raise SystemExit("Refusing an incomplete or failing game baseline")
    data.update(host=tests, changes=[], original_run=path.parent.name)
    dest = RESULTS / "baseline.json"
    dest.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(dest)


if __name__ == "__main__":
    save(Path(sys.argv[1]))
