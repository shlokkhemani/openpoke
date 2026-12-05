"""Repeat both frozen 500-worker OpenAI runs twice. Each trial has a fresh server."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parents[1]
ROOT = EXPERIMENTS.parent
sys.path.insert(0, str(EXPERIMENTS / "003-routing-decisions"))
from benchmark import openai_key

ORIGINAL = {"full": EXPERIMENTS / "005-automatic-worker-notes/openai.json",
            "shortlist": EXPERIMENTS / "006-worker-shortlist/openai.json"}


def frozen_source(target, settings):
    target.mkdir()
    archive = subprocess.check_output(
        ["git", "-C", str(ROOT), "archive", settings["commit"], "server", "experiments/routing-decisions/benchmark.py",
         "experiments/initial-benchmark"])
    subprocess.run(["tar", "-xf", "-", "-C", str(target)], input=archive, check=True)
    runner = target / "experiments/routing-decisions/benchmark.py"
    if hashlib.sha256(runner.read_bytes()).hexdigest() != settings["runner_sha256"]:
        raise ValueError("Runner differs from the original measurement")
    return runner


def run_trial(repeat, arm, case, runner, reference, env):
    with TemporaryDirectory(prefix="openpoke-trial-") as tmp:
        shutil.copytree(runner.parents[2] / "server", Path(tmp) / "server")
        proc = subprocess.run(
            [sys.executable, str(runner), "--live", "--provider", "openai", "--trial", case, "--size", "500"],
            cwd=tmp, env={**env, "PYTHONPATH": tmp}, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(f"{repeat}/{arm}/{case}: {proc.stderr[-1300:]}")
    row = json.loads(proc.stdout)
    if row["first_request"] != reference["first_request"] or row["case"] != case or row["size"] != 500:
        raise ValueError(f"Trial differs from original input: {repeat}/{arm}/{case}")
    return {"repeat": repeat, "arm": arm, **row}


def run(output):
    originals = {arm: json.loads(p.read_text()) for arm, p in ORIGINAL.items()}
    refs = {arm: {r["case"]: r for r in d["trials"] if r["size"] == 500} for arm, d in originals.items()}
    cases = list(refs["full"])
    if set(cases) != set(refs["shortlist"]) or len(cases) != 20:
        raise ValueError("Original case lists differ")
    settings = {arm: d["settings"] for arm, d in originals.items()}
    if output.exists():
        report = json.loads(output.read_text())
        if settings != report["settings"]:
            raise ValueError("Saved trial settings differ")
    else:
        report = {"settings": settings, "started_utc": datetime.now(timezone.utc).isoformat(), "trials": []}
    seen = {(r["repeat"], r["arm"], r["case"]) for r in report["trials"]}
    env = {**os.environ, "OPENAI_API_KEY": openai_key(), "OPENROUTER_API_KEY": "unused", "COMPOSIO_API_KEY": ""}
    with TemporaryDirectory(prefix="openpoke-repeats-") as tmp, ThreadPoolExecutor(max_workers=4) as pool:
        runners = {arm: frozen_source(Path(tmp) / arm, s) for arm, s in settings.items()}
        for repeat in (2, 3):
            for offset in range(0, len(cases), 4):
                for wave in (0, 1):
                    jobs = []
                    for i, case in enumerate(cases[offset:offset + 4], start=offset):
                        arm = ("full", "shortlist")[(i + wave + repeat) % 2]
                        if (repeat, arm, case) not in seen:
                            jobs.append(pool.submit(run_trial, repeat, arm, case, runners[arm], refs[arm][case], env))
                    failures = []
                    for job in as_completed(jobs):
                        try:
                            row = job.result()
                        except Exception as exc:
                            failures.append(str(exc))
                            continue
                        report["trials"].append(row)
                        temp = output.with_suffix(".tmp")
                        temp.write_text(json.dumps(report, indent=2) + "\n")
                        temp.replace(output)
                        print(len(report["trials"]), repeat, row["arm"], row["case"], row["pass"], flush=True)
                    if failures:
                        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
