"""Workers that run document jobs. They run inside the API by default, or on their own:

    python -m app.worker          (set WORKER_CONCURRENCY=0 for the API then)

Several processes on one machine are safe. A second machine would also need the same DATA_DIR.
"""
import logging
import os
import socket
import threading
import time

from app import documents
from app.config import Settings, load_settings
from app.db import connect, migrate

log = logging.getLogger("saarthiai")


class Worker(threading.Thread):
    def __init__(self, settings: Settings, number: int = 0):
        super().__init__(name=f"worker-{number}", daemon=True)
        self.settings = settings
        self.id = f"{socket.gethostname()}:{os.getpid()}:{number}"
        self.stopping = threading.Event()

    def run(self):
        while not self.stopping.is_set():
            try:
                with connect(self.settings.database_url, autocommit=True) as conn:
                    documents.remove_orphans(conn, self.settings)
                    while not self.stopping.is_set():
                        if not documents.run_one(conn, self.settings, self.id):
                            self.stopping.wait(1)
            except Exception:
                log.exception("worker error, retrying")
                self.stopping.wait(10)


def start(settings: Settings) -> list[Worker]:
    workers = [Worker(settings, n) for n in range(settings.worker_concurrency)]
    for worker in workers:
        worker.start()
    return workers


def stop(workers: list[Worker]) -> None:
    for worker in workers:
        worker.stopping.set()
    for worker in workers:
        worker.join(timeout=10)  # a job cut off here is taken again when its lock runs out


def main() -> None:
    from dotenv import load_dotenv

    from app.main import setup_logging

    load_dotenv(".env")
    setup_logging()
    settings = load_settings()
    if not settings.worker_concurrency:
        settings = load_settings({**os.environ, "WORKER_CONCURRENCY": "1"})
    migrate(settings.database_url)
    workers = start(settings)
    log.info("started %s worker(s)", len(workers))
    try:
        while True:
            time.sleep(1)  # join() would ignore Ctrl+C on Windows
    except KeyboardInterrupt:
        stop(workers)


if __name__ == "__main__":
    main()
