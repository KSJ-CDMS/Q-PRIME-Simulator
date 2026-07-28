import json
import os
import sys
import time

import pytest

CORE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "services", "core")
sys.path.insert(0, CORE_DIR)

# Force the in-memory store for tests (no MongoDB needed)
os.environ.setdefault("MONGO_URI", "mongodb://127.0.0.1:1")  # unreachable on purpose

DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sample_records.json")


@pytest.fixture()
def sample_records():
    """The six representative records from the paper's testbed, with fresh
    timestamps so timeliness reflects a live pipeline."""
    with open(DATA_PATH) as fh:
        records = json.load(fh)
    now_ms = int(time.time() * 1000)
    for r in records:
        r["timestamp"] = now_ms
    return records


@pytest.fixture()
def client():
    import app as core_app
    from qprime.storage import stores
    from qprime import sla as sla_mod
    from qprime.config import runtime_config

    stores.reset()
    sla_mod.reset_baselines()
    runtime_config.reload()
    core_app.app.config["TESTING"] = True
    with core_app.app.test_client() as c:
        yield c
    stores.reset()
    sla_mod.reset_baselines()
    runtime_config.reload()
