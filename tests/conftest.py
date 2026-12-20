import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["POLYGLOT_SKIP_MODEL_LOAD"] = "1"
os.environ["POLYGLOT_LAZY_LOAD"] = "1"

from backend import main as main_mod  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(main_mod.app) as test_client:
        yield test_client
