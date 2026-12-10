"""Export the disk space used by each Qdrant node."""
import os
import time

from prometheus_client import Gauge, start_http_server

STORAGE = Gauge("qdrant_storage_bytes", "Disk used by a Qdrant node", ["node"])


def used(path):
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_blocks * 512
            except FileNotFoundError:
                pass
    return total


start_http_server(9101)
while True:
    for n in (1, 2, 3):
        STORAGE.labels(f"qdrant-{n}").set(used(f"/qdrant/{n}"))
    time.sleep(30)
