"""The checks container: runs the integrations' checks, apart from the web app.

    python -m homebase.system.checks

Only this process can open the tools' keys: its private key is in CHECKS_KEYS_DIR,
which the web app's container doesn't have. It has no account on the board, no
open port and not the app's .env. Work and reports go through files in CHECKS_DIR
(see common/exchange.py).
"""

import logging
import os
import shutil
import signal
import tempfile
import threading
import time
from pathlib import Path

from homebase.common import sealed
from homebase.common.exchange import read_json, write
from homebase.features.weather import Fetcher
from homebase.tools import TOOLS

ROUND_SECONDS = 2
RECHECK_SECONDS = 60
RESULT_KEPT_SECONDS = 600
logger = logging.getLogger("homebase.checks")


class Runner:
    def __init__(self, shared: Path, private: Path):
        self.shared, self.private = Path(shared), Path(private)
        self.last_run = {}   # (id, sealed) -> time.monotonic(); a replaced key runs at once
        self.reported = {}   # (id, sealed) -> the problems in its last report
        self.held = set()    # (id, sealed) with a new problem, waiting for a second look
        for folder in (self.shared, self.private):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.weather = Fetcher(self.shared)
        key = self.private / "private.pem"
        if not key.exists():
            write(key, sealed.new_private_key())
        self.key = key.read_bytes()
        write(self.shared / "public.pem", sealed.public_key(self.key))

    def check(self, text, folder: Path) -> tuple:
        """One round: ({"reports": ...} or {"error": ...}, what to call once it's handed over)."""
        try:
            job = sealed.unseal(self.key, text)
            reports, remember = TOOLS[job["tool"]].run(job["address"], job["secret"], folder)
            return {"reports": reports}, remember
        except sealed.CannotOpen:
            return {"error": "Its key can't be opened on this server. Enter the key again."}, None
        except Exception as exc:   # one broken check mustn't stop the others
            logger.exception("A check failed")
            return {"error": f"The check itself failed ({type(exc).__name__}). See: docker logs homebase-checks"}, None

    def hold(self, job: tuple, result: dict) -> bool:
        """True if this has a problem the last report didn't: look again in a minute before
        saying so, since a restart or a moment without network is no reason to alert.
        The second look is always reported, whatever it finds."""
        problems = {(kind, found["fingerprint"]) for kind, report in result.get("reports", {}).items()
                    for found in report["findings"]}
        if job not in self.held and problems - self.reported.get(job, set()):
            self.held.add(job)
            return True
        self.held.discard(job)
        self.reported[job] = problems
        return False

    def round(self) -> None:
        (self.shared / "alive").touch()
        self.weather.tick()
        for path in sorted((self.shared / "tests").glob("*.json")):
            test = read_json(path) or {}
            path.unlink(missing_ok=True)
            with tempfile.TemporaryDirectory() as folder:
                write(self.shared / "results" / path.name, self.check(test.get("sealed"), Path(folder))[0])
        for path in (self.shared / "results").glob("*.json"):
            if time.time() - path.stat().st_mtime > RESULT_KEPT_SECONDS:   # nobody came for it
                path.unlink(missing_ok=True)

        jobs = read_json(self.shared / "jobs.json")
        if jobs is None:
            return
        for folder in self.private.iterdir():
            if folder.is_dir() and folder.name not in jobs:
                shutil.rmtree(folder)   # the integration was removed
        # shortcut: one check at a time, fine for a handful; use threads when slow ones delay the rest.
        for number, job in jobs.items():
            report = self.shared / "reports" / f"{int(number)}.json"
            key = (number, job["sealed"])
            last = self.last_run.get(key)
            wait = RECHECK_SECONDS if key in self.held else job["every"] * 60
            # A report still there means the web app is away: wait, so none is lost.
            if job["paused"] or report.exists() or (last and time.monotonic() - last < wait):
                continue
            self.last_run[key] = time.monotonic()
            folder = self.private / str(int(number))
            folder.mkdir(mode=0o700, exist_ok=True)
            result, remember = self.check(job["sealed"], folder)
            if not self.hold(key, result):
                write(report, result)
                if remember:
                    remember()
            (self.shared / "alive").touch()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    runner = Runner(Path(os.environ["CHECKS_DIR"]), Path(os.environ["CHECKS_KEYS_DIR"]))
    logger.info("Checks are running")
    while not stop.is_set():
        try:
            runner.round()
        except Exception:
            logger.exception("A round of checks failed")
        stop.wait(ROUND_SECONDS)


if __name__ == "__main__":
    main()
