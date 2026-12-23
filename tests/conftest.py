import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# ANACIM's own bulletins are not in the public repository, so the tests that read them are left out there.
FIXTURES = Path(__file__).parent / "fixtures"
if not all((FIXTURES / name).exists() for name in ("peche.pdf", "avis.pdf", "bulletin_24h.txt")):
    collect_ignore = ["test_bulletins.py", "test_radio.py", "test_site.py"]


def pytest_report_header():
    if "collect_ignore" in globals():
        return "ANACIM bulletins missing: test_bulletins, test_radio and test_site are left out"
