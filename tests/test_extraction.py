import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "extract_nvda.py"
SOURCE = (
    "date,open,high,low,close,volume,Name\n"
    "2025-03-06,1.0,2,0.5,1.50,10,AAA\n"
    "2025-03-06,120.00,124,119,123,20,NVDA\n"
)


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


def test_extracts_only_nvda_without_reformatting(tmp_path):
    source, target = tmp_path / "all.csv", tmp_path / "nvda.csv"
    source.write_text(SOURCE)
    assert run(source, target).returncode == 0
    expected = b"date,open,high,low,close,volume\n2025-03-06,120.00,124,119,123,20\n"
    assert target.read_bytes() == expected
    assert source.read_text() == SOURCE
    assert run(source, target, "--check").returncode == 0
    target.write_text("changed\n")
    assert run(source, target, "--check").returncode == 1


def test_refuses_to_overwrite_source(tmp_path):
    source = tmp_path / "all.csv"
    source.write_text(SOURCE)
    assert run(source, source).returncode != 0
    assert source.read_text() == SOURCE
