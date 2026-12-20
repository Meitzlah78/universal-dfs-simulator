"""Archived FD full-roster support diagnostic; not a trained challenger.
Run: python offline_salary_support_probe.py prelock_archive.zip
Requires NumPy and pandas. No standings, network, or production state used.
Only run on previously inspected TUNING archives.
"""
import argparse
import base64
import collections
import io
import json
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

SLOTS = ["QB", "RB1", "RB2", "WR1", "WR2", "WR3", "TE", "FLEX", "D"]
FLOOR = "(60000,59000,4)"
ACCEPTANCE = "probability=np.array([acceptance.get(int(s),.01 if s>=58000 else .002) for s in total])"


def run(archive):
    with zipfile.ZipFile(archive) as z:
        source = z.read("implementation/simmah_classic_field.py").decode()
        construction = z.read("implementation/simmah_field_construction.py")
        pool = pd.read_csv(z.open("player_pool.csv"))
        context = dict(json.loads(z.read("solver/explicit_context.json"))["value"])
        weights = np.load(io.BytesIO(base64.b64decode(context["ownership_weights"]["value"])), allow_pickle=False)
        archived = pd.read_json(io.StringIO(context["field_proposals"]["value"]), orient="table")
        history = json.loads(z.read("implementation/data/fd_full_salary_history.json"))
    if source.count(FLOOR) != 1 or source.count(ACCEPTANCE) != 1:
        raise ValueError("Unexpected archived implementation; refuse to patch")
    altered = source.replace(FLOOR, "(60000,0,4)")
    variants = {"baseline": source, "remove_floor": altered,
                "remove_floor_and_curve": altered.replace(ACCEPTANCE, "probability=np.ones(n)")}
    lookup = pool.set_index("Name")
    report = {"split": "TUNING", "seed": context["field_seed"],
              "history_scope": history["scope"], "history_entries": history["entries"],
              "note": "Mechanism isolation only; not a learned model or Rattle execution.", "results": {}}
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "simmah_field_construction.py").write_bytes(construction)
        sys.path.insert(0, folder)
        try:
            for label, code in variants.items():
                namespace = {}
                exec(compile(code, "<archived sampler>", "exec"), namespace)
                start = time.perf_counter()
                f = namespace["build_full_roster_field"](pool, weights, SLOTS, len(archived),
                        rng=np.random.default_rng(context["field_seed"]), platform="FanDuel")
                elapsed = time.perf_counter() - start
                assert len(f) == len(archived)
                identical = f[archived.columns].equals(archived)
                if label == "baseline" and not identical:
                    raise ValueError("Archived baseline did not reproduce exactly")
                keys = []
                for row in f[SLOTS].itertuples(index=False, name=None):
                    assert len(set(row)) == 9
                    assert sum(lookup.at[n, "Salary"] for n in row) <= 60000
                    assert max(collections.Counter(lookup.at[n, "Team"] for n in row).values()) <= 4
                    assert len({lookup.at[n, "Game"] for n in row}) >= 2
                    for slot, n in zip(SLOTS, row):
                        pos = lookup.at[n, "Position"]
                        assert pos in {"RB", "WR", "TE"} if slot == "FLEX" else pos == slot.rstrip("123")
                    keys.append(tuple(sorted(row)))
                report["results"][label] = {"seconds": round(elapsed, 4), "rows": len(f),
                    "proposals": f.attrs["proposals"], "min_salary": int(f.Salary.min()),
                    "mean_salary": float(f.Salary.mean()), "full_salary_pct": float(100*(f.Salary==60000).mean()),
                    "under_59000_pct": float(100*(f.Salary<59000).mean()), "unique": len(set(keys)),
                    "exact_archived_match": identical}
        finally:
            sys.path.remove(folder)
            sys.modules.pop("simmah_field_construction", None)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    run(parser.parse_args().archive)
