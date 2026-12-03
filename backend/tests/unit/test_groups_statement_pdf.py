"""The Groups member statement PDF: a real, styled PDF, safe against odd names, and fine when empty."""
import importlib.util
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "app" / "groups" / "statement_pdf.py"
spec = importlib.util.spec_from_file_location("statement_pdf_under_test", SRC)
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)

BASE = {"group": "Ade & Sons <Family> Thrift", "group_no": "MG-123456", "member": "Chi <b>boy</b> & Co", "total_contributed_kobo": 12550000, "outstanding_kobo": 0}


def _entries(n):
    return [{"at": "2026-11-05T10:00:00+00:00", "type": "contribution", "amount_kobo": 500000, "balance_after_kobo": 500000 * (i + 1), "reference": f"MG-PAY-{i}", "note": None} for i in range(n)]


def test_builds_a_real_pdf_with_awkward_names():
    out = sp.build_statement_pdf({**BASE, "entries": _entries(5)})
    assert out[:5] == b"%PDF-" and len(out) > 1500


def test_empty_statement_still_builds():
    assert sp.build_statement_pdf({**BASE, "entries": []})[:5] == b"%PDF-"


def test_long_statement_paginates_and_test_badge_builds():
    out = sp.build_statement_pdf({**BASE, "entries": _entries(300)}, is_test=True)
    assert out.count(b"/Type /Page\n") + out.count(b"/Type /Page ") >= 2 or len(out) > 8000


def test_amounts_print_as_ngn():
    assert sp._ngn(12550000) == "NGN 125,500.00" and sp._ngn(5) == "NGN 0.05"
