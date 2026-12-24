"""tests/test_audit.py — cognitive-ledger 분석 로직 단위 테스트 (표준 unittest)."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "audit_decisions.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("audit_decisions", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


audit = _load_module()


def _decision(**kw):
    base = {
        "id": "T-1", "date": "2026-01-01", "category": "investment",
        "hypothesis": "h", "confidence_pct": 50, "opportunity_cost": 1000,
        "outcome_status": "hit", "actual_result": "r", "review_date": "2026-06-01",
        "_review": date(2026, 6, 1),
    }
    base.update(kw)
    return base


class TestBuckets(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(audit.bucket_label(0), "0–50%")
        self.assertEqual(audit.bucket_label(49), "0–50%")
        self.assertEqual(audit.bucket_label(50), "50–70%")
        self.assertEqual(audit.bucket_label(69), "50–70%")
        self.assertEqual(audit.bucket_label(70), "70–85%")
        self.assertEqual(audit.bucket_label(84), "70–85%")
        self.assertEqual(audit.bucket_label(85), "85–100%")
        self.assertEqual(audit.bucket_label(100), "85–100%")


class TestLoad(unittest.TestCase):
    def test_loads_jsonl(self):
        rows = [
            {"id": "A-1", "date": "2026-01-01", "category": "learning", "hypothesis": "x",
             "confidence_pct": 70, "opportunity_cost": 0, "outcome_status": "hit",
             "actual_result": "ok", "review_date": "2026-03-01"},
            {"id": "A-2", "date": "2026-01-02", "category": "business", "hypothesis": "y",
             "confidence_pct": 40, "opportunity_cost": 500, "outcome_status": "pending",
             "actual_result": "", "review_date": "2026-04-01"},
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.jsonl"
            p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                         encoding="utf-8")
            got = audit.load_decisions(p)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["outcome_status"], "hit")
        self.assertEqual(got[1]["confidence_pct"], 40)

    def test_missing_field_errors(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.jsonl"
            p.write_text(json.dumps({"id": "X"}) + "\n", encoding="utf-8")
            with self.assertRaises(audit.LedgerError):
                audit.load_decisions(p)

    def test_bad_confidence_errors(self):
        row = {"id": "A-1", "date": "2026-01-01", "category": "learning", "hypothesis": "x",
               "confidence_pct": 150, "opportunity_cost": 0, "outcome_status": "hit",
               "actual_result": "ok", "review_date": "2026-03-01"}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.jsonl"
            p.write_text(json.dumps(row) + "\n", encoding="utf-8")
            with self.assertRaises(audit.LedgerError):
                audit.load_decisions(p)


class TestAnalytics(unittest.TestCase):
    def setUp(self):
        self.decisions = [
            _decision(id="D-1", confidence_pct=80, outcome_status="hit", opportunity_cost=100),
            _decision(id="D-2", confidence_pct=60, outcome_status="miss", opportunity_cost=900),
            _decision(id="D-3", confidence_pct=90, outcome_status="partial", opportunity_cost=500),
            _decision(id="D-4", confidence_pct=100, outcome_status="hit", opportunity_cost=0),
            _decision(id="D-5", confidence_pct=70, outcome_status="pending", opportunity_cost=300,
                      review_date="2026-01-01", _review=date(2026, 1, 1)),
        ]
        self.a = audit.compute_analytics(self.decisions, as_of=date(2026, 12, 23))

    def test_counts(self):
        self.assertEqual(self.a["n_total"], 5)
        self.assertEqual(self.a["n_scored"], 4)
        self.assertEqual(self.a["n_pending"], 1)

    def test_confidence_accuracy_gap(self):
        self.assertAlmostEqual(self.a["avg_conf"], 82.5)
        self.assertAlmostEqual(self.a["accuracy"], 62.5)
        self.assertAlmostEqual(self.a["overconfidence_gap"], 20.0)

    def test_brier(self):
        # (0.8-1)^2=.04 | (0.6-0)^2=.36 | (0.9-.5)^2=.16 | (1-1)^2=0  → mean .14
        self.assertAlmostEqual(self.a["brier"], 0.14, places=6)

    def test_calibration_buckets(self):
        b = {x["label"]: x for x in self.a["buckets"]}
        self.assertEqual(b["0–50%"]["n"], 0)
        self.assertIsNone(b["0–50%"]["hit_rate"])
        self.assertEqual(b["50–70%"]["n"], 1)
        self.assertAlmostEqual(b["50–70%"]["hit_rate"], 0.0)
        self.assertAlmostEqual(b["50–70%"]["gap"], 60.0)
        self.assertEqual(b["70–85%"]["n"], 1)
        self.assertAlmostEqual(b["70–85%"]["hit_rate"], 100.0)
        self.assertAlmostEqual(b["70–85%"]["gap"], -20.0)
        self.assertEqual(b["85–100%"]["n"], 2)
        self.assertAlmostEqual(b["85–100%"]["avg_conf"], 95.0)
        self.assertAlmostEqual(b["85–100%"]["hit_rate"], 75.0)
        self.assertAlmostEqual(b["85–100%"]["gap"], 20.0)

    def test_categories(self):
        cats = {c["key"]: c for c in self.a["categories"]}
        self.assertIn("investment", cats)
        c = cats["investment"]
        self.assertEqual(c["n_total"], 5)
        self.assertEqual(c["n_scored"], 4)
        self.assertEqual(c["hits"], 2)
        self.assertEqual(c["misses"], 1)
        self.assertEqual(c["partials"], 1)
        self.assertAlmostEqual(c["accuracy"], 62.5)
        self.assertEqual(c["opp_cost"], 1800)
        self.assertEqual(c["missed_cost"], 1400)  # miss 900 + partial 500

    def test_missed_review_sorted_by_cost(self):
        ids = [d["id"] for d in self.a["missed_reviews"]]
        self.assertEqual(ids, ["D-2", "D-3"])  # 900 then 500

    def test_overdue_pending(self):
        self.assertEqual([d["id"] for d in self.a["overdue_pending"]], ["D-5"])
        self.assertEqual(self.a["upcoming_pending"], [])

    def test_opportunity_cost_totals(self):
        self.assertEqual(self.a["total_opportunity_cost"], 1800)
        self.assertEqual(self.a["missed_opportunity_cost"], 1400)

    def test_html_contains_key_elements(self):
        doc = audit.render_html(self.decisions, self.a)
        for needle in ("<svg", "logTable", "logSearch", "filter-btn", "D-1", "D-2", "Brier"):
            self.assertIn(needle, doc)
        self.assertIn("data-cat='investment'", doc)

    def test_html_v03_interactive_parts(self):
        doc = audit.render_html(self.decisions, self.a)
        for needle in ('id="entryForm"', 'id="fHypothesis"', 'id="fConfidence"',
                       'id="fOutcome"', 'id="exportBtn"', 'id="importBtn"', 'id="clearBtn"',
                       'id="importInput"', 'id="formMsg"', 'id="cards"', 'id="calSvg"',
                       'id="calTable"', 'id="catTable"', 'id="logBody"', 'id="userCount"',
                       'id="initialDecisions"', "localStorage", "computeAnalytics",
                       "exportJsonl", "importJsonl", "JSONL", "row-del"):
            self.assertIn(needle, doc)

    def test_embedded_decisions_roundtrip(self):
        import re
        doc = audit.render_html(self.decisions, self.a)
        m = re.search(r'<script id="initialDecisions" type="application/json">(.*?)</script>', doc, re.S)
        self.assertIsNotNone(m)
        payload = json.loads(m.group(1).replace("<\\/", "</"))
        self.assertEqual(len(payload), 5)
        self.assertEqual(payload[0]["id"], "D-1")
        self.assertNotIn("_review", payload[0])
        self.assertEqual(payload[1]["outcome_status"], "miss")

    def test_as_of_embedded_for_js(self):
        doc = audit.render_html(self.decisions, self.a)
        self.assertIn('var AS_OF = "2026-12-23";', doc)

    def test_v04_csv_export_and_related_demos(self):
        doc = audit.render_html(self.decisions, self.a)
        for needle in ('id="csvExportBtn"', "function exportCsv", "text/csv", "csvCell",
                       "\\ufeff", "related-demos", "Related Open-Source Demos"):
            self.assertIn(needle, doc)
        self.assertIn('href="https://leeyoungjin-git.github.io/cognitive-ledger/" aria-current="page"',
                      doc)
        for slug in ("g2b-b2b-kpi-template", "icfr-control-tester", "personal-stress-engine",
                     "saksin-motion-diff", "yoga-pose-check-poc"):
            self.assertIn(f"https://leeyoungjin-git.github.io/{slug}/", doc)

    def test_v05_restore_sample_button(self):
        doc = audit.render_html(self.decisions, self.a)
        for needle in ('id="restoreBtn"', "샘플 데이터 복원", "function restoreSample",
                       "localStorage.removeItem(STORAGE_KEY)", "restoreBtn.addEventListener",
                       "v0.5"):
            self.assertIn(needle, doc)
        # restore resets filters/search and re-renders from the embedded showcase set
        self.assertIn("state.cat = \"all\"", doc)
        self.assertIn("state.user = []", doc)
        self.assertIn("baseDecisions.length", doc)
        # showcase dataset still embedded for one-click restore
        self.assertIn('id="initialDecisions"', doc)


class TestV06BiasTagsSortEmptyUndo(unittest.TestCase):
    def setUp(self):
        self.decisions = audit.load_decisions(REPO_ROOT / "data" / "sample_decisions.jsonl")
        self.as_of = date(2026, 12, 23)
        self.a = audit.compute_analytics(self.decisions, as_of=self.as_of)
        self.doc = audit.render_html(self.decisions, self.a)

    def test_bias_tag_rules(self):
        self.assertEqual(audit.bias_tags(
            _decision(confidence_pct=85, outcome_status="miss", opportunity_cost=100, _review=date(2026, 6, 1)),
            date(2026, 12, 23)), ["overconfident", "costly", "highconf"])
        self.assertEqual(audit.bias_tags(_decision(confidence_pct=50, outcome_status="hit",
                                                   opportunity_cost=0), date(2026, 12, 23)), ["underconfident"])
        self.assertEqual(audit.bias_tags(_decision(confidence_pct=60, outcome_status="pending",
                                                   opportunity_cost=0, review_date="2026-01-01"),
                                         date(2026, 12, 23)), ["overdue"])
        self.assertEqual(audit.bias_tags(_decision(confidence_pct=60, outcome_status="pending",
                                                   opportunity_cost=0, review_date="2026-12-31"),
                                         date(2026, 12, 23)), [])

    def test_bias_counts_on_sample(self):
        self.assertEqual(audit.bias_counts(self.decisions, self.as_of),
                         {"overconfident": 2, "underconfident": 1, "costly": 8, "overdue": 1, "highconf": 2})

    def test_filter_by_bias_and_tag_search(self):
        over = audit.filter_decisions(self.decisions, bias="overconfident", as_of=self.as_of)
        self.assertEqual([d["id"] for d in over], ["CL-2026-007", "CL-2026-013"])
        self.assertEqual([d["id"] for d in audit.filter_decisions(
            self.decisions, q="과신", as_of=self.as_of)], ["CL-2026-007", "CL-2026-013"])
        self.assertEqual([d["id"] for d in audit.filter_decisions(
            self.decisions, bias="overdue", as_of=self.as_of)], ["CL-2026-014"])
        self.assertEqual(audit.filter_decisions(self.decisions, cat="investment", bias="overdue",
                                                as_of=self.as_of), [])

    def test_sort_modes(self):
        self.assertEqual([d["id"] for d in audit.sort_decisions(self.decisions, "date_desc")][:3],
                         ["CL-2026-015", "CL-2026-014", "CL-2026-013"])
        self.assertEqual([d["id"] for d in audit.sort_decisions(self.decisions, "date_asc")][:3],
                         ["CL-2026-001", "CL-2026-002", "CL-2026-003"])
        self.assertEqual([d["id"] for d in audit.sort_decisions(self.decisions, "conf_desc")][:3],
                         ["CL-2026-011", "CL-2026-007", "CL-2026-003"])
        self.assertEqual([d["id"] for d in audit.sort_decisions(self.decisions, "conf_asc")][0],
                         "CL-2026-009")

    def test_html_v06_parts(self):
        for needle in ('id="biasFilters"', 'data-group="bias"',
                       'id="logSort"', "최신순", "오래된순", "확신도 높은순", "확신도 낮은순",
                       'id="undoBar"', 'id="undoBtn"', 'id="undoDismiss"', "pendingConfirmId",
                       "정말 삭제?", "row-del confirm", "row-del-cancel", "lastDeleted",
                       "empty-row", "clearFiltersBtn", "필터 초기화", "bias-tag",
                       "biasFilters", "sortedDecisions", "biasTags", "state.sort", "v0.6"):
            self.assertIn(needle, self.doc)
        self.assertIn("data-bias='overconfident'", self.doc)
        self.assertIn("과신 (2)", self.doc)
        self.assertIn("놓친 기회비용 (8)", self.doc)


def _import_record(**kw):
    rec = {
        "id": "IMP-001", "date": "2026-11-01", "category": "learning",
        "hypothesis": "가져오기 테스트용 가설", "confidence_pct": 70,
        "opportunity_cost": 10000, "outcome_status": "hit",
        "actual_result": "결과", "review_date": "2026-11-30",
    }
    rec.update(kw)
    return rec


class TestV07ImportValidationSummaryCardsStorage(unittest.TestCase):
    def setUp(self):
        self.decisions = audit.load_decisions(REPO_ROOT / "data" / "sample_decisions.jsonl")
        self.as_of = date(2026, 12, 23)
        self.a = audit.compute_analytics(self.decisions, as_of=self.as_of)
        self.doc = audit.render_html(self.decisions, self.a)

    def _lines(self, *recs):
        return "\n".join(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in recs) + "\n"

    def test_validate_jsonl_import_valid_duplicates_errors(self):
        sample_line = json.dumps({k: self.decisions[0][k] for k in audit.IMPORT_FIELDS}, ensure_ascii=False)
        text = self._lines(_import_record(id="IMP-001"), _import_record(id="IMP-002"),
                           _import_record(id="IMP-001"), sample_line)
        report = audit.validate_jsonl_import(text, existing_ids={"CL-2026-001"})
        self.assertEqual(report["total"], 4)
        self.assertEqual([v["id"] for v in report["valid"]], ["IMP-001", "IMP-002"])
        self.assertEqual(report["duplicates"], ["IMP-001", "CL-2026-001"])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["valid"][0]["confidence_pct"], 70)
        self.assertEqual(report["valid"][0]["actual_result"], "결과")
        self.assertEqual(report["valid"][0]["outcome_status"], "hit")

    def test_validate_errors_detected_per_line(self):
        cases = [
            ("{bad json", 1, "JSON 파싱 오류"),
            ("[1, 2, 3]", 1, "JSON 객체가 아닙니다"),
            (_import_record(id="IMP-003", date="2026-13-40"), 1, "날짜 오류"),
            (_import_record(id="IMP-004", confidence_pct=120), 1, "confidence_pct 오류"),
            (_import_record(id="IMP-005", confidence_pct=70.5), 1, "confidence_pct 오류"),
            (_import_record(id="IMP-006", opportunity_cost=-1), 1, "opportunity_cost 오류"),
            (_import_record(id="IMP-007", outcome_status="unknown"), 1, "outcome_status 오류"),
            (_import_record(id="IMP-008", hypothesis="   "), 1, "hypothesis가 비어 있습니다"),
            (_import_record(id=""), 1, "id가 비어 있습니다"),
        ]
        for rec, line_no, msg in cases:
            report = audit.validate_jsonl_import(self._lines(rec), existing_ids=set())
            self.assertEqual(report["valid"], [], msg)
            self.assertEqual(len(report["errors"]), 1, msg)
            self.assertEqual(report["errors"][0]["line"], line_no, msg)
            self.assertIn(msg, report["errors"][0]["message"])
        missing = audit.validate_jsonl_import(self._lines({"id": "X"}), set())
        self.assertIn("필드 누락", missing["errors"][0]["message"])
        self.assertIn("hypothesis", missing["errors"][0]["message"])
        # 빈 줄은 건너뛰고 total 에 세지 않는다
        blank = audit.validate_jsonl_import("\n\n" + self._lines(_import_record(id="IMP-009")) + "\n", set())
        self.assertEqual(blank["total"], 1)
        self.assertEqual(len(blank["valid"]), 1)
        self.assertEqual(blank["errors"], [])

    def test_bias_summary_items(self):
        items = audit.bias_summary_items(self.decisions, self.as_of)
        self.assertEqual([i["key"] for i in items], [k for k, _ in audit.BIAS_TAGS])
        by_key = {i["key"]: i for i in items}
        self.assertEqual(by_key["overconfident"]["count"], 2)
        self.assertEqual(by_key["costly"]["count"], 8)
        self.assertAlmostEqual(by_key["costly"]["share"], 8 / 15 * 100)
        self.assertAlmostEqual(by_key["underconfident"]["share"], 1 / 15 * 100)

    def test_html_v07_import_toast_cards_storage(self):
        for needle in ("v0.7", 'id="catSummaryCards"', 'id="biasSummaryCards"', "sum-card",
                       "data-sum-cat=\"investment\"", "data-sum-bias=\"costly\"",
                       "전체 결정의 53.3%", "분야 · 편향 태그별 집계 요약 카드",
                       "validateImportLines", "IMPORT_FIELDS", "아무것도 추가하지 않았습니다",
                       "중복 건너뜀", "showToast", 'id="toast"', 'role="status"',
                       "JSONL 가져오기 — 추가 ", 'id="storageAlert"', 'id="storageAlertText"',
                       'id="storageAlertClose"', "storageErrorKind", "storageIssueText",
                       "QuotaExceededError", "NS_ERROR_DOM_QUOTA_REACHED", "flagStorageIssue",
                       "updateStorageAlert", "브라우저 저장 공간(localStorage)이 가득 찼습니다",
                       "이 탭을 닫을 때까지 이번 세션에만 유지됩니다"):
            self.assertIn(needle, self.doc)
        # SSR 요약 카드: 투자 4건 · 적중률 37.5%
        self.assertIn('<p class="sc-value">4건</p>', self.doc)
        self.assertIn("평가 4 · 적중률 37.5%", self.doc)


class TestCLI(unittest.TestCase):
    def test_missing_input_returns_2(self):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc = audit.main(["--input", "/no/such/file.jsonl", "--no-html"])
        self.assertEqual(rc, 2)
        self.assertIn("오류", buf.getvalue())

    def test_sample_end_to_end_no_html(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = audit.main(["--input", str(REPO_ROOT / "data" / "sample_decisions.jsonl"),
                             "--no-html", "--as-of", "2026-12-23"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("Brier score", out)
        self.assertIn("과신 갭", out)


if __name__ == "__main__":
    unittest.main()
