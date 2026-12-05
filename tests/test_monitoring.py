import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
EXPOSED = (ROOT / "src/nvda/metrics.py").read_text() if (ROOT / "src").exists() else ""


def test_dashboard_and_rules_only_use_exposed_metrics():
    folder = ROOT / "monitoring"
    if not folder.exists():
        pytest.skip("the test image does not carry monitoring files")
    text = (folder / "alerts.yml").read_text()
    dashboard = json.loads((folder / "grafana/dashboards/nvda.json").read_text())
    text += " ".join(t["expr"] for p in dashboard["panels"] for t in p["targets"])
    for name in set(re.findall(r"nvda_[a-z_]+", text)):
        base = re.sub(r"_(total|bucket)$", "", name)
        assert f'"{base}"' in EXPOSED or f'"{name}"' in EXPOSED, name
