import importlib.util
import json
import os
import sys
import time

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(REPO_ROOT, "services", "core")
SIMULATOR_DIR = os.path.join(REPO_ROOT, "services", "simulator")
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


@pytest.fixture(scope="session")
def simulator_module():
    """The simulator service, loaded under its own module name.

    Both services have an ``app.py``; importing them by that name would make
    the second one shadow the first.
    """
    sys.path.insert(0, SIMULATOR_DIR)
    spec = importlib.util.spec_from_file_location(
        "qprime_simulator_app", os.path.join(SIMULATOR_DIR, "app.py")
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["qprime_simulator_app"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def simulator(simulator_module, monkeypatch):
    """Simulator with the network stubbed out: records are counted, not sent."""
    sent = []
    monkeypatch.setattr(simulator_module, "core_health", lambda: {"status": "ok"})
    monkeypatch.setattr(simulator_module, "edgex_up", lambda: False)
    monkeypatch.setattr(
        simulator_module,
        "post_direct",
        lambda record, label: sent.append(record) or {"path": "direct", "decision": "Edge"},
    )
    simulator_module.app.config["TESTING"] = True
    with simulator_module.app.test_client() as c:
        c.sent = sent
        yield c
    c.post("/api/stop")
    # let the worker threads notice the stop flag before the next test
    time.sleep(0.3)


@pytest.fixture(scope="session")
def nlp_modules():
    """The AI/NLP service's SQL generator, loaded from services/nlp."""
    nlp_dir = os.path.join(REPO_ROOT, "services", "nlp")
    sys.path.insert(0, nlp_dir)
    pytest.importorskip("rapidfuzz", reason="NLP service dependencies not installed")
    pytest.importorskip("dateutil", reason="NLP service dependencies not installed")
    import AINatural

    return AINatural
