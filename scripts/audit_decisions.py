#!/usr/bin/env python3
"""cognitive-ledger — 개인·투자·사업 의사결정 감사로그 분석기 (표준 라이브러리만 사용).

`data/sample_decisions.jsonl` (의사결정 1건 = JSON 1줄)을 읽어
  · Brier score
  · 과신 갭(평균 확신도 − 실제 적중률)
  · 확신도 구간별 보정(calibration) 버킷
  · 분야별 정확도 / 기회비용
  · 놓친 기회비용(missed opportunity-cost) 리뷰
를 계산하고, 터미널 요약 + `docs/index.html` 리포트를 생성한다.

v0.4 추가
  · CSV 내보내기 버튼 (JSONL 옆에 원클릭 내보내기, Excel용 UTF-8 BOM)
  · Related Open-Source Demos 바닥글 — 6개 공개 데모 상호 링크
  · 모발일(≤480px) 레이아웃 보정

v0.5 추가
  · `샘플 데이터 복원` 버튼 — localStorage를 편집/초기화한 사용자가 한 번에
    쇼케이스 데이터셋으로 되돌아갈 수 있다 (localStorage 키 제거 + 필터·검색 초기화)

사용 예:
    python3 scripts/audit_decisions.py
    python3 scripts/audit_decisions.py --input data/sample_decisions.jsonl --output docs/index.html
    python3 scripts/audit_decisions.py --as-of 2026-12-31
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = REPO_ROOT / "data" / "sample_decisions.jsonl"
DEFAULT_OUTPUT = REPO_ROOT / "docs" / "index.html"

REQUIRED_FIELDS = (
    "id", "date", "category", "hypothesis", "confidence_pct",
    "opportunity_cost", "outcome_status", "actual_result", "review_date",
)
OUTCOME_SCORE = {"hit": 1.0, "partial": 0.5, "miss": 0.0}
VALID_OUTCOMES = {"hit", "partial", "miss", "pending"}

DEMO_BASE = "https://leeyoungjin-git.github.io/"
SISTER_DEMOS = [
    ("g2b-b2b-kpi-template", "G2B·B2B KPI Dashboard", "주간 KPI·실적 대시보드 템플릿"),
    ("icfr-control-tester", "ICFR Control Tester", "전표 이상치·SoD 내부통제 테스트"),
    ("cognitive-ledger", "Cognitive Ledger", "의사결정 감사로그·인지편향 분석"),
    ("personal-stress-engine", "Personal Stress Engine", "금리·환율·물가 → 현금흐름 스트레스 테스트"),
    ("saksin-motion-diff", "Sākṣin Motion Diff", "프라이버시 우선 모션 델타 라이브러리"),
    ("yoga-pose-check-poc", "Yoga Pose Check PoC", "온디바이스 요가 자세 각도 PoC"),
]


def related_demos_nav(current: str) -> str:
    """모든 공개 데모가 공유하는 'Related Open-Source Demos' 바닥글."""
    items = []
    for slug, name, desc in SISTER_DEMOS:
        cur = ' aria-current="page"' if slug == current else ""
        items.append(
            f'<li><a href="{DEMO_BASE}{slug}/"{cur} title="{html.escape(desc)}">{html.escape(name)}</a></li>'
        )
    return (
        '<nav class="related-demos" aria-label="Related Open-Source Demos">\n'
        '    <p class="rd-title">Related Open-Source Demos</p>\n'
        '    <p class="rd-sub">같은 시리즈의 다른 오픈소스 데모 6종 — 모두 표준 라이브러리만 쓰는 무의존(zero-dependency) 데모입니다.</p>\n'
        '    <ul class="rd-list">' + "".join(items) + '</ul>\n'
        '  </nav>'
    )
OUTCOME_LABEL = {"hit": "적중", "partial": "부분 적중", "miss": "빗나감", "pending": "평가 대기"}
CATEGORY_LABEL = {"investment": "투자", "business": "사업", "career": "커리어", "learning": "학습"}
# (하한 이상, 상한 미만, 라벨) — 마지막 버킷은 100 포함
CALIBRATION_BUCKETS = [
    (0, 50, "0–50%"),
    (50, 70, "50–70%"),
    (70, 85, "70–85%"),
    (85, 101, "85–100%"),
]


class LedgerError(Exception):
    """사용자에게 그대로 보여 줄 입력 오류."""


# ---------------------------------------------------------------------------
# 로딩
# ---------------------------------------------------------------------------

def _parse_date(value: str, field: str, ident: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise LedgerError(f"{ident}: '{field}' 날짜 형식(YYYY-MM-DD)이 아닙니다: {value!r}") from exc


def load_decisions(path: Path) -> list[dict]:
    if not path.is_file():
        raise LedgerError(f"입력 JSONL을 찾을 수 없습니다: {path}")
    decisions: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LedgerError(f"입력을 읽을 수 없습니다: {path} ({exc})") from exc

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LedgerError(f"{path.name} {line_no}행: JSON 파싱 실패: {exc}") from exc
        if not isinstance(obj, dict):
            raise LedgerError(f"{path.name} {line_no}행: JSON 객체가 아닙니다.")
        missing = [f for f in REQUIRED_FIELDS if f not in obj]
        if missing:
            raise LedgerError(f"{path.name} {line_no}행: 필수 필드 누락: {', '.join(missing)}")

        ident = str(obj.get("id", f"line{line_no}"))
        try:
            conf = int(obj["confidence_pct"])
        except (TypeError, ValueError) as exc:
            raise LedgerError(f"{ident}: confidence_pct 가 정수가 아닙니다: {obj['confidence_pct']!r}") from exc
        if not 0 <= conf <= 100:
            raise LedgerError(f"{ident}: confidence_pct 는 0~100 이어야 합니다: {conf}")
        try:
            opp = int(float(obj["opportunity_cost"]))
        except (TypeError, ValueError) as exc:
            raise LedgerError(f"{ident}: opportunity_cost 가 숫자가 아닙니다: {obj['opportunity_cost']!r}") from exc
        if opp < 0:
            raise LedgerError(f"{ident}: opportunity_cost 는 0 이상이어야 합니다: {opp}")
        outcome = str(obj["outcome_status"]).strip().lower()
        if outcome not in VALID_OUTCOMES:
            raise LedgerError(f"{ident}: outcome_status 는 {sorted(VALID_OUTCOMES)} 중 하나여야 합니다: {outcome!r}")

        decisions.append({
            "id": ident,
            "date": str(obj["date"]),
            "category": str(obj["category"]),
            "hypothesis": str(obj["hypothesis"]),
            "confidence_pct": conf,
            "opportunity_cost": opp,
            "outcome_status": outcome,
            "actual_result": str(obj.get("actual_result") or ""),
            "review_date": str(obj["review_date"]),
            "_review": _parse_date(str(obj["review_date"]), "review_date", ident),
        })

    if not decisions:
        raise LedgerError(f"입력에 의사결정 데이터가 없습니다: {path}")
    return decisions


# ---------------------------------------------------------------------------
# 분석
# ---------------------------------------------------------------------------

def bucket_label(conf: int) -> str:
    for lo, hi, label in CALIBRATION_BUCKETS:
        if lo <= conf < hi:
            return label
    return CALIBRATION_BUCKETS[-1][2]


def compute_analytics(decisions: list[dict], as_of: date) -> dict:
    scored = [d for d in decisions if d["outcome_status"] in OUTCOME_SCORE]
    pending = [d for d in decisions if d["outcome_status"] == "pending"]
    n_total = len(decisions)
    n_scored = len(scored)

    if n_scored:
        avg_conf = sum(d["confidence_pct"] for d in scored) / n_scored
        accuracy = sum(OUTCOME_SCORE[d["outcome_status"]] for d in scored) / n_scored * 100.0
        brier = sum(
            (d["confidence_pct"] / 100.0 - OUTCOME_SCORE[d["outcome_status"]]) ** 2
            for d in scored
        ) / n_scored
    else:
        avg_conf = accuracy = brier = 0.0
    overconfidence_gap = avg_conf - accuracy

    buckets = []
    for lo, hi, label in CALIBRATION_BUCKETS:
        members = [d for d in scored if lo <= d["confidence_pct"] < hi]
        n = len(members)
        if n:
            b_conf = sum(d["confidence_pct"] for d in members) / n
            b_hit = sum(OUTCOME_SCORE[d["outcome_status"]] for d in members) / n * 100.0
            b_gap = b_conf - b_hit
        else:
            b_conf = b_hit = b_gap = None
        buckets.append({
            "label": label, "lo": lo, "hi": min(hi, 100),
            "n": n, "avg_conf": b_conf, "hit_rate": b_hit, "gap": b_gap,
        })

    # 분야별
    def cat_order(c: str) -> int:
        keys = list(CATEGORY_LABEL)
        return keys.index(c) if c in keys else len(keys)

    categories = []
    for cat in sorted({d["category"] for d in decisions}, key=cat_order):
        allc = [d for d in decisions if d["category"] == cat]
        sc = [d for d in allc if d["outcome_status"] in OUTCOME_SCORE]
        n = len(sc)
        if n:
            c_conf = sum(d["confidence_pct"] for d in sc) / n
            c_acc = sum(OUTCOME_SCORE[d["outcome_status"]] for d in sc) / n * 100.0
            c_brier = sum(
                (d["confidence_pct"] / 100.0 - OUTCOME_SCORE[d["outcome_status"]]) ** 2
                for d in sc
            ) / n
        else:
            c_conf = c_acc = c_brier = None
        categories.append({
            "key": cat,
            "label": CATEGORY_LABEL.get(cat, cat),
            "n_total": len(allc),
            "n_scored": n,
            "avg_conf": c_conf,
            "accuracy": c_acc,
            "brier": c_brier,
            "gap": (c_conf - c_acc) if n else None,
            "opp_cost": sum(d["opportunity_cost"] for d in allc),
            "missed_cost": sum(d["opportunity_cost"] for d in sc if OUTCOME_SCORE[d["outcome_status"]] < 1.0),
            "hits": sum(1 for d in allc if d["outcome_status"] == "hit"),
            "partials": sum(1 for d in allc if d["outcome_status"] == "partial"),
            "misses": sum(1 for d in allc if d["outcome_status"] == "miss"),
            "pending": sum(1 for d in allc if d["outcome_status"] == "pending"),
        })

    missed_reviews = sorted(
        [d for d in scored if OUTCOME_SCORE[d["outcome_status"]] < 1.0],
        key=lambda d: (-d["opportunity_cost"], d["date"]),
    )
    overdue_pending = sorted(
        [d for d in pending if d["_review"] < as_of],
        key=lambda d: d["_review"],
    )
    upcoming_pending = sorted(
        [d for d in pending if d["_review"] >= as_of],
        key=lambda d: d["_review"],
    )

    return {
        "n_total": n_total,
        "n_scored": n_scored,
        "n_pending": len(pending),
        "avg_conf": avg_conf,
        "accuracy": accuracy,
        "overconfidence_gap": overconfidence_gap,
        "brier": brier,
        "total_opportunity_cost": sum(d["opportunity_cost"] for d in decisions),
        "missed_opportunity_cost": sum(d["opportunity_cost"] for d in missed_reviews),
        "hits": sum(1 for d in decisions if d["outcome_status"] == "hit"),
        "partials": sum(1 for d in decisions if d["outcome_status"] == "partial"),
        "misses": sum(1 for d in decisions if d["outcome_status"] == "miss"),
        "buckets": buckets,
        "categories": categories,
        "missed_reviews": missed_reviews,
        "overdue_pending": overdue_pending,
        "upcoming_pending": upcoming_pending,
        "as_of": as_of,
    }


def brier_grade(brier: float) -> str:
    if brier < 0.10:
        return "우수 (<0.10)"
    if brier < 0.20:
        return "양호 (<0.20)"
    if brier < 0.25:
        return "보통 (<0.25)"
    return "개선 필요 (≥0.25)"


# ---------------------------------------------------------------------------
# 터미널 출력
# ---------------------------------------------------------------------------

def fmt_won_krw(n: int) -> str:
    if n >= 100_000_000:
        return f"{n / 100_000_000:,.1f}억 원"
    if n >= 10_000:
        return f"{n / 10_000:,.0f}만 원"
    return f"{n:,}원"


def print_summary(a: dict, input_path: Path) -> None:
    print("=" * 78)
    print("  cognitive-ledger — 의사결정 감사로그 분석 (샘플 데이터)")
    print("=" * 78)
    print(f"입력: {input_path.name} | 결정 {a['n_total']}건 (평가 완료 {a['n_scored']} · 대기 {a['n_pending']}) "
          f"| 기준일 {a['as_of'].isoformat()}")
    print(f"평균 확신도 {a['avg_conf']:.1f}% | 실제 적중률 {a['accuracy']:.1f}% | "
          f"과신 갭 {a['overconfidence_gap']:+.1f}%p")
    print(f"Brier score {a['brier']:.3f} ({brier_grade(a['brier'])}) | "
          f"기회비용 합계 {a['total_opportunity_cost']:,}원 | 놓친 기회비용 {a['missed_opportunity_cost']:,}원")

    print("\n[보정(Calibration) 버킷]")
    print(f"  {'구간':<10}{'결정':>5}{'평균 확신도':>12}{'실제 적중률':>12}{'갭':>10}")
    for b in a["buckets"]:
        if b["n"]:
            print(f"  {b['label']:<12}{b['n']:>4}{b['avg_conf']:>12.1f}%{b['hit_rate']:>11.1f}%{b['gap']:>+9.1f}%p")
        else:
            print(f"  {b['label']:<12}{0:>4}{'—':>13}{'—':>13}{'—':>11}")

    print("\n[분야별]")
    for c in a["categories"]:
        if c["n_scored"]:
            print(f"  {c['label']:<6} 결정 {c['n_total']:>2}건 | 확신 {c['avg_conf']:>5.1f}% | "
                  f"적중률 {c['accuracy']:>5.1f}% | 갭 {c['gap']:>+5.1f}%p | Brier {c['brier']:.3f} | "
                  f"놓친 기회비용 {c['missed_cost']:,}원")
        else:
            print(f"  {c['label']:<6} 결정 {c['n_total']:>2}건 | 평가 대기 중")

    print("\n[놓친 기회비용 리뷰 — 적중하지 못한 결정 (기회비용 순)]")
    for d in a["missed_reviews"]:
        print(f"  · {d['id']} [{OUTCOME_LABEL[d['outcome_status']]}] 기회비용 {d['opportunity_cost']:,}원 | "
              f"{d['hypothesis']}")
        print(f"      ↳ {d['actual_result'] or '(결과 미기재)'} (검토일 {d['review_date']})")

    if a["overdue_pending"]:
        print("\n[⚠ 검토 기한이 지난 미평가 결정]")
        for d in a["overdue_pending"]:
            print(f"  · {d['id']} | 검토일 {d['review_date']} (기준일 {a['as_of'].isoformat()}) | {d['hypothesis']}")


# ---------------------------------------------------------------------------
# HTML 리포트 / SVG
# ---------------------------------------------------------------------------

CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:"Pretendard","Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",system-ui,-apple-system,"Segoe UI",sans-serif;background:#f5f7fb;color:#101828;line-height:1.5}
.top{background:linear-gradient(135deg,#0f172a 0%,#1e3a5f 55%,#0d9488 100%);color:#fff;padding:30px 0 26px}
.wrap{width:min(1160px,94vw);margin:0 auto}
.eyebrow{margin:0 0 6px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#99f6e4;font-weight:600}
.top h1{margin:0;font-size:27px;letter-spacing:-.01em}
.top .sub{margin:8px 0 0;color:#cbd5e1;font-size:13px}
.tag{display:inline-block;padding:2px 9px;border-radius:999px;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.3);font-size:11px;font-weight:700;margin-left:6px;vertical-align:middle}
main{padding:22px 0 48px;display:flex;flex-direction:column;gap:16px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.card{background:#fff;border:1px solid #e4e7ec;border-radius:14px;padding:14px 16px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.card .label{margin:0;font-size:11.5px;color:#667085;font-weight:600}
.card .value{margin:5px 0 2px;font-size:22px;font-weight:700;letter-spacing:-.02em}
.card .sub{margin:0;font-size:11.5px;color:#667085}
.panel{background:#fff;border:1px solid #e4e7ec;border-radius:16px;padding:20px 22px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.panel h2{margin:0 0 12px;font-size:16px;letter-spacing:-.01em}
.grid2{display:grid;grid-template-columns:1.05fr .95fr;gap:16px}
@media (max-width:900px){.grid2{grid-template-columns:1fr}}
.table-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;border-bottom:1px solid #eaecf0;text-align:left;vertical-align:top}
th{font-size:12px;color:#667085;font-weight:600;background:#f9fafb;white-space:nowrap}
th.amount,td.amount{text-align:right;white-space:nowrap}
td.nowrap{white-space:nowrap}
tbody tr:hover{background:#f8faff}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:700;white-space:nowrap}
.pill.hit{background:#e7f6ee;color:#067647}
.pill.partial{background:#fef4e6;color:#b54708}
.pill.miss{background:#fdecea;color:#b42318}
.pill.pending{background:#eef2ff;color:#3538cd}
.gap-bad{color:#b42318;font-weight:700}
.gap-ok{color:#067647;font-weight:600}
.miss-card{border:1px solid #e4e7ec;border-radius:12px;padding:12px 14px;margin-bottom:10px}
.miss-card .head{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:12px;color:#667085}
.miss-card .hyp{margin:6px 0 4px;font-weight:600;font-size:14px}
.miss-card .res{font-size:13px;color:#344054}
.miss-card .cost{font-weight:700;color:#b42318}
.alert-box{background:#fef3f2;border:1px solid #fecdca;color:#b42318;border-radius:10px;padding:10px 12px;font-size:13px;margin-bottom:12px}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}
.filter-btn{border:1px solid #d0d5dd;background:#fff;border-radius:999px;padding:5px 12px;font-size:12px;font-weight:600;color:#344054;cursor:pointer}
.filter-btn.active{background:#0d9488;border-color:#0d9488;color:#fff}
.filter-group{display:flex;gap:6px;flex-wrap:wrap}
.search{margin-left:auto;padding:7px 10px;border:1px solid #d0d5dd;border-radius:8px;font-size:13px;min-width:220px}
.count{font-size:12px;color:#667085;margin-left:8px}
.note{margin:10px 0 0;font-size:12px;color:#667085}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:#667085;margin-top:8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:4px}
footer{color:#667085;font-size:12px}
code{background:#f2f4f7;border-radius:4px;padding:1px 5px;font-size:12px}

.entry-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px 12px;align-items:end}
.fld{display:flex;flex-direction:column;gap:4px;font-size:12px;color:#667085;font-weight:600}
.fld.wide{grid-column:span 2}
@media (max-width:640px){.fld.wide{grid-column:span 1}}
.fld input,.fld select{font-size:13px;padding:8px 10px;border:1px solid #d0d5dd;border-radius:8px;background:#fff;color:#101828;font-family:inherit}
.fld input:focus,.fld select:focus{outline:2px solid #99f6e4;border-color:#0d9488}
.form-actions{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:4px}
.btn{border:1px solid #d0d5dd;background:#fff;color:#344054;border-radius:8px;padding:8px 13px;font-size:12.5px;font-weight:600;cursor:pointer}
.btn.primary{background:#0d9488;border-color:#0d9488;color:#fff}
.btn:hover{filter:brightness(1.04)}
.user-count{margin-left:auto;font-size:12px;color:#667085}
.form-msg{margin:10px 0 0;font-size:12.5px;color:#475467}
.form-msg.ok{color:#067647;font-weight:600}
.form-msg.err{color:#b42318;font-weight:600}
.row-del{border:1px solid #fecdca;background:#fff;color:#b42318;border-radius:6px;padding:2px 8px;font-size:11.5px;font-weight:600;cursor:pointer}
.pill.user{background:#ccfbf1;color:#0f766e;margin-left:4px}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.related-demos{margin:4px 0 0;padding:14px 16px;border:1px solid #e4e7ec;border-radius:14px;background:#fff}
.related-demos .rd-title{margin:0;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:#667085}
.related-demos .rd-sub{margin:4px 0 10px;font-size:12px;color:#667085}
.related-demos .rd-list{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.related-demos a{display:inline-block;text-decoration:none;color:#344054;border:1px solid #e4e7ec;border-radius:999px;padding:5px 11px;font-size:12px;font-weight:600;line-height:1.35}
.related-demos a:hover{border-color:#475467;color:#101828}
.related-demos a[aria-current="page"]{background:#101828;border-color:#101828;color:#fff}
@media (max-width:480px){.top h1{font-size:22px}.panel{padding:16px 14px}.card .value{font-size:21px}.search{min-width:0;width:100%;margin-left:0}.user-count{margin-left:0}}
@media (max-width:420px){.related-demos{padding:12px}.related-demos .rd-sub{font-size:11.5px}.related-demos a{font-size:11.5px;padding:4px 9px}}
@media print{body{background:#fff}.top{background:#fff;color:#101828;padding:14px 0 10px;border-bottom:2px solid #101828}.top .eyebrow,.top .sub{color:#475467}.related-demos{display:none!important}.panel,.card{box-shadow:none;border-color:#98a2b3;break-inside:avoid}main{padding:12px 0}.table-wrap{overflow:visible}}
"""

REPORT_JS = r"""(function () {
  "use strict";
  var CATEGORY_LABEL = __CATEGORY_LABEL__;
  var OUTCOME_LABEL = __OUTCOME_LABEL__;
  var OUTCOME_SCORE = {hit: 1.0, partial: 0.5, miss: 0.0};
  var BUCKETS_DEF = [[0, 50, "0\u201350%"], [50, 70, "50\u201370%"], [70, 85, "70\u201385%"], [85, 101, "85\u2013100%"]];
  var CAT_ORDER = ["investment", "business", "career", "learning"];
  var AS_OF = __AS_OF__;
  var STORAGE_KEY = "cognitive-ledger:user-decisions:v1";
  var baseDecisions = JSON.parse(document.getElementById("initialDecisions").textContent);

  var state = { user: [], cat: "all", status: "all", q: "" };
  var storageOk = true;

  var $ = function (id) { return document.getElementById(id); };

  function esc(v) {
    return String(v === null || v === undefined ? "" : v).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }
  function wonKrw(n) {
    if (n >= 100000000) return (n / 100000000).toFixed(1) + "억 원";
    if (n >= 10000) return Math.round(n / 10000).toLocaleString("ko-KR") + "만 원";
    return Math.round(n).toLocaleString("ko-KR") + "원";
  }
  function brierGrade(b) {
    if (b < 0.10) return "우수 (<0.10)";
    if (b < 0.20) return "양호 (<0.20)";
    if (b < 0.25) return "보통 (<0.25)";
    return "개선 필요 (≥0.25)";
  }
  function isScored(d) { return Object.prototype.hasOwnProperty.call(OUTCOME_SCORE, d.outcome_status); }
  function gapCls(g) { return (g !== null && g > 5) ? "gap-bad" : "gap-ok"; }
  function pad2(n) { return n < 10 ? "0" + n : String(n); }
  function isValidDate(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    if (!m) return false;
    var d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
    return d.getUTCFullYear() === +m[1] && d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3];
  }

  // ---------- localStorage ----------
  function loadUser() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      var arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return [];
      return arr.filter(function (d) { return d && typeof d === "object" && d.id && d.outcome_status; });
    } catch (err) { storageOk = false; return []; }
  }
  function saveUser() {
    try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state.user)); }
    catch (err) { storageOk = false; }
  }

  // ---------- 분석 (Python compute_analytics 와 동일 로직) ----------
  function bucketLabel(conf) {
    for (var i = 0; i < BUCKETS_DEF.length; i++) {
      if (conf >= BUCKETS_DEF[i][0] && conf < BUCKETS_DEF[i][1]) return BUCKETS_DEF[i][2];
    }
    return BUCKETS_DEF[BUCKETS_DEF.length - 1][2];
  }

  function computeAnalytics(decisions, asOf) {
    var scored = decisions.filter(isScored);
    var pending = decisions.filter(function (d) { return d.outcome_status === "pending"; });
    var nTotal = decisions.length, nScored = scored.length;
    var avgConf = 0, accuracy = 0, brier = 0;
    if (nScored) {
      avgConf = scored.reduce(function (s, d) { return s + d.confidence_pct; }, 0) / nScored;
      accuracy = scored.reduce(function (s, d) { return s + OUTCOME_SCORE[d.outcome_status]; }, 0) / nScored * 100.0;
      brier = scored.reduce(function (s, d) {
        var e = d.confidence_pct / 100.0 - OUTCOME_SCORE[d.outcome_status];
        return s + e * e;
      }, 0) / nScored;
    }
    var overconfidenceGap = avgConf - accuracy;

    var buckets = BUCKETS_DEF.map(function (b) {
      var members = scored.filter(function (d) { return d.confidence_pct >= b[0] && d.confidence_pct < b[1]; });
      var n = members.length;
      var bc = null, bh = null, bg = null;
      if (n) {
        bc = members.reduce(function (s, d) { return s + d.confidence_pct; }, 0) / n;
        bh = members.reduce(function (s, d) { return s + OUTCOME_SCORE[d.outcome_status]; }, 0) / n * 100.0;
        bg = bc - bh;
      }
      return {label: b[2], lo: b[0], hi: Math.min(b[1], 100), n: n, avg_conf: bc, hit_rate: bh, gap: bg};
    });

    var cats = [];
    decisions.forEach(function (d) { if (cats.indexOf(d.category) === -1) cats.push(d.category); });
    cats.sort(function (a, b) {
      var ia = CAT_ORDER.indexOf(a), ib = CAT_ORDER.indexOf(b);
      if (ia === -1) ia = CAT_ORDER.length;
      if (ib === -1) ib = CAT_ORDER.length;
      return ia - ib;
    });
    var categories = cats.map(function (cat) {
      var allc = decisions.filter(function (d) { return d.category === cat; });
      var sc = allc.filter(isScored);
      var n = sc.length;
      var cConf = null, cAcc = null, cBrier = null;
      if (n) {
        cConf = sc.reduce(function (s, d) { return s + d.confidence_pct; }, 0) / n;
        cAcc = sc.reduce(function (s, d) { return s + OUTCOME_SCORE[d.outcome_status]; }, 0) / n * 100.0;
        cBrier = sc.reduce(function (s, d) {
          var e = d.confidence_pct / 100.0 - OUTCOME_SCORE[d.outcome_status];
          return s + e * e;
        }, 0) / n;
      }
      return {
        key: cat, label: CATEGORY_LABEL[cat] || cat,
        n_total: allc.length, n_scored: n, avg_conf: cConf, accuracy: cAcc, brier: cBrier,
        gap: n ? (cConf - cAcc) : null,
        opp_cost: allc.reduce(function (s, d) { return s + d.opportunity_cost; }, 0),
        missed_cost: sc.filter(function (d) { return OUTCOME_SCORE[d.outcome_status] < 1.0; })
          .reduce(function (s, d) { return s + d.opportunity_cost; }, 0),
        hits: allc.filter(function (d) { return d.outcome_status === "hit"; }).length,
        partials: allc.filter(function (d) { return d.outcome_status === "partial"; }).length,
        misses: allc.filter(function (d) { return d.outcome_status === "miss"; }).length,
        pending: allc.filter(function (d) { return d.outcome_status === "pending"; }).length
      };
    });

    var missedReviews = scored.filter(function (d) { return OUTCOME_SCORE[d.outcome_status] < 1.0; })
      .slice().sort(function (a, b) {
        if (b.opportunity_cost !== a.opportunity_cost) return b.opportunity_cost - a.opportunity_cost;
        return a.date < b.date ? -1 : (a.date > b.date ? 1 : 0);
      });
    var overduePending = pending.filter(function (d) { return d.review_date < asOf; })
      .slice().sort(function (a, b) { return a.review_date < b.review_date ? -1 : (a.review_date > b.review_date ? 1 : 0); });
    var upcomingPending = pending.filter(function (d) { return d.review_date >= asOf; });

    return {
      n_total: nTotal, n_scored: nScored, n_pending: pending.length,
      avg_conf: avgConf, accuracy: accuracy, overconfidence_gap: overconfidenceGap, brier: brier,
      total_opportunity_cost: decisions.reduce(function (s, d) { return s + d.opportunity_cost; }, 0),
      missed_opportunity_cost: missedReviews.reduce(function (s, d) { return s + d.opportunity_cost; }, 0),
      hits: decisions.filter(function (d) { return d.outcome_status === "hit"; }).length,
      partials: decisions.filter(function (d) { return d.outcome_status === "partial"; }).length,
      misses: decisions.filter(function (d) { return d.outcome_status === "miss"; }).length,
      buckets: buckets, categories: categories, missed_reviews: missedReviews,
      overdue_pending: overduePending, upcoming_pending: upcomingPending
    };
  }

  // ---------- 보정 곡선 SVG ----------
  function svgCalibration(buckets) {
    var width = 620, height = 400, ml = 58, mr = 26, mt = 22, mb = 54;
    var pw = width - ml - mr, ph = height - mt - mb;
    function X(v) { return ml + pw * v / 100.0; }
    function Y(v) { return mt + ph - ph * v / 100.0; }
    var out = ['<svg viewBox="0 0 ' + width + " " + height + '" width="100%" role="img" ' +
      'aria-label="확신도 대비 실제 적중률 보정 곡선" xmlns="http://www.w3.org/2000/svg">'];
    [0, 25, 50, 75, 100].forEach(function (g) {
      out.push('<line x1="' + X(g).toFixed(1) + '" y1="' + Y(0).toFixed(1) + '" x2="' + X(g).toFixed(1) + '" y2="' + Y(100).toFixed(1) + '" stroke="#eef0f3" stroke-width="1"/>');
      out.push('<line x1="' + X(0).toFixed(1) + '" y1="' + Y(g).toFixed(1) + '" x2="' + X(100).toFixed(1) + '" y2="' + Y(g).toFixed(1) + '" stroke="#eef0f3" stroke-width="1"/>');
      out.push('<text x="' + X(g).toFixed(1) + '" y="' + (Y(0) + 18).toFixed(1) + '" text-anchor="middle" font-size="11" fill="#667085">' + g + "%</text>");
      out.push('<text x="' + (X(0) - 8).toFixed(1) + '" y="' + (Y(g) + 4).toFixed(1) + '" text-anchor="end" font-size="11" fill="#667085">' + g + "%</text>");
    });
    out.push('<line x1="' + X(0).toFixed(1) + '" y1="' + Y(0).toFixed(1) + '" x2="' + X(100).toFixed(1) + '" y2="' + Y(100).toFixed(1) + '" stroke="#98a2b3" stroke-width="1.5" stroke-dasharray="6 5"/>');
    out.push('<text x="' + X(72).toFixed(1) + '" y="' + Y(80).toFixed(1) + '" font-size="11" fill="#98a2b3">완벽한 보정선</text>');
    var pts = [];
    buckets.forEach(function (b) { if (b.n) pts.push([b.avg_conf, b.hit_rate]); });
    if (pts.length >= 2) {
      out.push('<polyline points="' + pts.map(function (p) { return X(p[0]).toFixed(1) + "," + Y(p[1]).toFixed(1); }).join(" ") +
        '" fill="none" stroke="#0d9488" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>');
    }
    buckets.forEach(function (b) {
      if (!b.n) return;
      var x = b.avg_conf, y = b.hit_rate;
      var over = y < x - 1.0;
      var color = over ? "#b42318" : "#067647";
      var r = 7 + Math.min(10, b.n * 1.8);
      out.push('<circle cx="' + X(x).toFixed(1) + '" cy="' + Y(y).toFixed(1) + '" r="' + r.toFixed(1) + '" fill="' + color + '" fill-opacity="0.2" stroke="' + color + '" stroke-width="2"/>');
      out.push('<text x="' + X(x).toFixed(1) + '" y="' + (Y(y) + 4).toFixed(1) + '" text-anchor="middle" font-size="10.5" font-weight="700" fill="' + color + '">' + b.n + "</text>");
      var labelX = X(x), anchor = "middle";
      if (labelX > width - mr - 70) { anchor = "end"; labelX = X(x) - 12; }
      else if (labelX < ml + 50) { anchor = "start"; labelX = X(x) + 12; }
      out.push('<text x="' + labelX.toFixed(1) + '" y="' + (Y(y) - r - 6).toFixed(1) + '" text-anchor="' + anchor + '" font-size="11" fill="#344054">' +
        esc(b.label) + " · 적중 " + Math.round(y) + "%</text>");
    });
    out.push('<text x="' + (ml + pw / 2).toFixed(1) + '" y="' + (height - 12) + '" text-anchor="middle" font-size="12" fill="#475467">예측 확신도 (평균, %)</text>');
    out.push('<text x="16" y="' + (mt + ph / 2).toFixed(1) + '" text-anchor="middle" font-size="12" fill="#475467" transform="rotate(-90 16 ' + (mt + ph / 2).toFixed(1) + ')">실제 적중률 (%)</text>');
    out.push("</svg>");
    return out.join("");
  }

  // ---------- 렌더 ----------
  function render() {
    var decisions = baseDecisions.concat(state.user);
    var a = computeAnalytics(decisions, AS_OF);

    $("cards").innerHTML =
      '<div class="card"><p class="label">총 의사결정</p><p class="value">' + a.n_total + '건</p><p class="sub">평가 완료 ' + a.n_scored + " · 대기 " + a.n_pending + "</p></div>" +
      '<div class="card"><p class="label">실제 적중률</p><p class="value">' + a.accuracy.toFixed(1) + '%</p><p class="sub">적중 ' + a.hits + " · 부분 " + a.partials + " · 빗나감 " + a.misses + "</p></div>" +
      '<div class="card"><p class="label">평균 확신도</p><p class="value">' + a.avg_conf.toFixed(1) + '%</p><p class="sub">평가 완료 결정 기준</p></div>' +
      '<div class="card"><p class="label">과신 갭</p><p class="value ' + gapCls(a.overconfidence_gap) + '">' + (a.overconfidence_gap >= 0 ? "+" : "") + a.overconfidence_gap.toFixed(1) + '%p</p><p class="sub">평균 확신도 − 실제 적중률</p></div>' +
      '<div class="card"><p class="label">Brier Score</p><p class="value">' + a.brier.toFixed(3) + '</p><p class="sub">' + esc(brierGrade(a.brier)) + "</p></div>" +
      '<div class="card"><p class="label">기회비용 합계</p><p class="value">' + esc(wonKrw(a.total_opportunity_cost)) + '</p><p class="sub">놓친 기회비용 ' + esc(wonKrw(a.missed_opportunity_cost)) + "</p></div>";

    $("calSvg").innerHTML = svgCalibration(a.buckets);

    $("calTable").innerHTML = "<div class='table-wrap'><table><thead><tr><th>확신도 구간</th><th class='amount'>결정 수</th><th class='amount'>평균 확신도</th><th class='amount'>실제 적중률</th><th class='amount'>갭 (확신−적중)</th><th>해석</th></tr></thead><tbody>" +
      a.buckets.map(function (b) {
        if (b.n) {
          return "<tr><td><strong>" + esc(b.label) + "</strong></td><td class='amount'>" + b.n + "</td>" +
            "<td class='amount'>" + b.avg_conf.toFixed(1) + "%</td><td class='amount'>" + b.hit_rate.toFixed(1) + "%</td>" +
            "<td class='amount " + gapCls(b.gap) + "'>" + (b.gap >= 0 ? "+" : "") + b.gap.toFixed(1) + "%p</td>" +
            "<td>" + (b.gap > 5 ? "과신 구간" : (b.gap < -5 ? "과소 구간" : "양호")) + "</td></tr>";
        }
        return "<tr><td><strong>" + esc(b.label) + "</strong></td><td class='amount'>0</td><td class='amount'>—</td><td class='amount'>—</td><td class='amount'>—</td><td>데이터 없음</td></tr>";
      }).join("") + "</tbody></table></div>";

    $("catTable").innerHTML = "<div class='table-wrap'><table><thead><tr><th>분야</th><th class='amount'>전체</th><th class='amount'>평균 확신도</th><th class='amount'>적중률</th><th class='amount'>과신 갭</th><th class='amount'>Brier</th><th class='amount'>기회비용 합</th><th class='amount'>놓친 기회비용</th><th>적중/부분/빗/대기</th></tr></thead><tbody>" +
      a.categories.map(function (c) {
        var mix = c.hits + "/" + c.partials + "/" + c.misses + "/" + c.pending;
        if (c.n_scored) {
          return "<tr><td><strong>" + esc(c.label) + "</strong></td><td class='amount'>" + c.n_total + "</td>" +
            "<td class='amount'>" + c.avg_conf.toFixed(1) + "%</td><td class='amount'>" + c.accuracy.toFixed(1) + "%</td>" +
            "<td class='amount " + gapCls(c.gap) + "'>" + (c.gap >= 0 ? "+" : "") + c.gap.toFixed(1) + "%p</td>" +
            "<td class='amount'>" + c.brier.toFixed(3) + "</td>" +
            "<td class='amount'>" + c.opp_cost.toLocaleString("ko-KR") + "원</td>" +
            "<td class='amount'>" + c.missed_cost.toLocaleString("ko-KR") + "원</td>" +
            "<td class='nowrap'>" + mix + "</td></tr>";
        }
        return "<tr><td><strong>" + esc(c.label) + "</strong></td><td class='amount'>" + c.n_total + "</td>" +
          "<td class='amount'>—</td><td class='amount'>—</td><td class='amount'>—</td><td class='amount'>—</td>" +
          "<td class='amount'>" + c.opp_cost.toLocaleString("ko-KR") + "원</td><td class='amount'>—</td>" +
          "<td class='nowrap'>" + mix + "</td></tr>";
      }).join("") + "</tbody></table></div>";

    $("overdueBox").innerHTML = a.overdue_pending.length
      ? "<div class='alert-box'><strong>⚠ 검토 기한이 지난 미평가 결정</strong><ul style='margin:6px 0 0;padding-left:18px'>" +
        a.overdue_pending.map(function (d) {
          return "<li><strong>" + esc(d.id) + "</strong> — 검토일 " + esc(d.review_date) + " (기준일 " + esc(AS_OF) + ") · " + esc(d.hypothesis) + "</li>";
        }).join("") + "</ul></div>"
      : "";

    $("missedList").innerHTML = a.missed_reviews.length
      ? a.missed_reviews.map(function (d) {
          return "<div class='miss-card'><div class='head'><span><strong>" + esc(d.id) + "</strong> · " + esc(d.date) + " · " +
            esc(CATEGORY_LABEL[d.category] || d.category) + " · 확신 " + d.confidence_pct + "%</span>" +
            "<span class='pill " + esc(d.outcome_status) + "'>" + esc(OUTCOME_LABEL[d.outcome_status]) + "</span></div>" +
            "<div class='hyp'>" + esc(d.hypothesis) + "</div>" +
            "<div class='res'>실제 결과: " + esc(d.actual_result || "(미기재)") + "</div>" +
            "<div class='head' style='margin-top:6px'><span>검토일 " + esc(d.review_date) + "</span>" +
            "<span>기회비용 <span class='cost'>" + d.opportunity_cost.toLocaleString("ko-KR") + "원</span></span></div></div>";
        }).join("")
      : "<p class='note'>적중하지 못한 결정이 없습니다.</p>";

    // audit log rows (필터 + 사용자 기록 표시 + 삭제 버튼)
    var q = state.q.trim().toLowerCase();
    var shown = 0;
    var rowsHtml = decisions.map(function (d) {
      var okCat = state.cat === "all" || d.category === state.cat;
      var okSt = state.status === "all" || d.outcome_status === state.status;
      var text = (d.id + " " + d.hypothesis + " " + (d.actual_result || "")).toLowerCase();
      var okQ = !q || text.indexOf(q) !== -1;
      var show = okCat && okSt && okQ;
      if (show) shown++;
      var isUser = !!d._user;
      var del = isUser ? "<button type='button' class='row-del' data-id='" + esc(d.id) + "' title='내 기록 삭제'>삭제</button>" : "—";
      return "<tr data-cat='" + esc(d.category) + "' data-status='" + esc(d.outcome_status) + "'" + (show ? "" : " style='display:none'") + ">" +
        "<td class='nowrap'><strong>" + esc(d.id) + "</strong>" + (isUser ? " <span class='pill user'>내 기록</span>" : "") + "</td>" +
        "<td class='nowrap'>" + esc(d.date) + "</td>" +
        "<td class='nowrap'>" + esc(CATEGORY_LABEL[d.category] || d.category) + "</td>" +
        "<td>" + esc(d.hypothesis) + "</td>" +
        "<td class='amount'>" + d.confidence_pct + "%</td>" +
        "<td class='nowrap'><span class='pill " + esc(d.outcome_status) + "'>" + esc(OUTCOME_LABEL[d.outcome_status]) + "</span></td>" +
        "<td>" + esc(d.actual_result || "—") + "</td>" +
        "<td class='amount'>" + d.opportunity_cost.toLocaleString("ko-KR") + "원</td>" +
        "<td class='nowrap'>" + esc(d.review_date) + "</td>" +
        "<td class='nowrap'>" + del + "</td></tr>";
    }).join("");
    $("logBody").innerHTML = rowsHtml;
    $("logCount").textContent = shown + " / " + decisions.length + "건 표시";
    $("userCount").textContent = state.user.length + "건";

    // 필터 버튼 active 상태
    document.querySelectorAll(".filter-btn").forEach(function (b) {
      var g = b.getAttribute("data-group"), v = b.getAttribute("data-value");
      b.classList.toggle("active", (g === "cat" && v === state.cat) || (g === "status" && v === state.status));
    });
  }

  // ---------- 기록 추가 / 삭제 / 내보내기 / 가져오기 ----------
  function setMsg(text, cls) {
    var el = $("formMsg");
    el.textContent = text;
    el.className = "form-msg" + (cls ? " " + cls : "");
  }

  function nextUserId() {
    var n = state.user.length + 1;
    var id = "USER-" + pad2(n);
    var used = {};
    baseDecisions.concat(state.user).forEach(function (d) { used[d.id] = true; });
    while (used[id]) { n++; id = "USER-" + pad2(n); }
    return id;
  }

  function addEntry(ev) {
    if (ev) ev.preventDefault();
    try {
      var id = $("fId").value.trim() || nextUserId();
      var date = $("fDate").value.trim();
      var category = $("fCategory").value;
      var hypothesis = $("fHypothesis").value.trim();
      var confRaw = $("fConfidence").value.trim();
      var oppRaw = $("fOppCost").value.trim();
      var outcome = $("fOutcome").value;
      var actual = $("fActual").value.trim();
      var review = $("fReview").value.trim() || date;

      if (!isValidDate(date)) throw new Error("결정 날짜가 올바르지 않습니다 (YYYY-MM-DD).");
      if (!isValidDate(review)) throw new Error("검토일이 올바르지 않습니다 (YYYY-MM-DD).");
      if (!hypothesis) throw new Error("가설(Hypothesis)을 입력해 주세요.");
      if (!/^\d+$/.test(confRaw) || +confRaw < 0 || +confRaw > 100) throw new Error("확신도는 0~100 사이 정수여야 합니다.");
      if (!/^\d+$/.test(oppRaw)) throw new Error("기회비용은 0 이상의 정수(원)여야 합니다.");
      if (OUTCOME_LABEL[outcome] === undefined) throw new Error("결과 상태를 선택해 주세요.");
      if (outcome !== "pending" && !actual) throw new Error("평가 완료 상태에는 실제 결과(actual_result)를 적어 주세요.");

      var exists = baseDecisions.concat(state.user).some(function (d) { return d.id === id; });
      if (exists) throw new Error("이미 같은 ID가 있습니다: " + id);

      var entry = {
        id: id, date: date, category: category, hypothesis: hypothesis,
        confidence_pct: +confRaw, opportunity_cost: +oppRaw, outcome_status: outcome,
        actual_result: actual, review_date: review, _user: true
      };
      state.user.push(entry);
      saveUser();
      render();
      $("fHypothesis").value = "";
      $("fActual").value = "";
      $("fId").value = "";
      setMsg("저장됨: " + id + " — localStorage에 보관하고 Brier·보정곡선·감사로그를 즉시 갱신했습니다." + (storageOk ? "" : " (이 브라우저에서는 localStorage를 쓸 수 없어 이번 세션에만 유지됩니다.)"), "ok");
    } catch (err) {
      setMsg("오류: " + (err && err.message ? err.message : err), "err");
    }
  }

  function exportJsonl() {
    var rows = state.user.length ? state.user : baseDecisions;
    var lines = rows.map(function (d) {
      return JSON.stringify({
        id: d.id, date: d.date, category: d.category, hypothesis: d.hypothesis,
        confidence_pct: d.confidence_pct, opportunity_cost: d.opportunity_cost,
        outcome_status: d.outcome_status, actual_result: d.actual_result || "",
        review_date: d.review_date
      });
    });
    var blob = new Blob([lines.join("\n") + "\n"], {type: "application/x-ndjson;charset=utf-8"});
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = (state.user.length ? "decisions_user_" : "decisions_all_") + AS_OF + ".jsonl";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    setMsg("JSONL 내보내기: " + rows.length + "건 — 내려받은 파일을 data/ 에 추가해 커밋할 수 있습니다.", "ok");
  }

  function csvCell(v) {
    var s = (v === null || v === undefined) ? "" : String(v);
    if (/[",\n\r]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function exportCsv() {
    var rows = state.user.length ? state.user : baseDecisions;
    var cols = ["id", "date", "category", "hypothesis", "confidence_pct", "opportunity_cost", "outcome_status", "actual_result", "review_date"];
    var lines = [cols.join(",")];
    rows.forEach(function (d) {
      lines.push(cols.map(function (k) { return csvCell(d[k]); }).join(","));
    });
    var blob = new Blob(["\ufeff" + lines.join("\r\n") + "\r\n"], {type: "text/csv;charset=utf-8"});
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = (state.user.length ? "decisions_user_" : "decisions_all_") + AS_OF + ".csv";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    setMsg("CSV 내보내기: " + rows.length + "건 — Excel·Google Sheets에서 바로 열 수 있습니다 (UTF-8 BOM).", "ok");
  }

  function importJsonl(text, fileName) {
    try {
      var lines = text.split(/\r?\n/);
      var added = 0, skipped = 0, errors = [];
      var used = {};
      baseDecisions.concat(state.user).forEach(function (d) { used[d.id] = true; });
      lines.forEach(function (raw, idx) {
        var line = raw.trim();
        if (!line) return;
        var obj;
        try { obj = JSON.parse(line); }
        catch (e) { errors.push((idx + 1) + "행 JSON 오류"); return; }
        var need = ["id", "date", "category", "hypothesis", "confidence_pct", "opportunity_cost", "outcome_status", "review_date"];
        var missing = need.filter(function (k) { return !(k in obj); });
        if (missing.length) { errors.push((idx + 1) + "행 필드 누락: " + missing.join(", ")); return; }
        var conf = parseInt(obj.confidence_pct, 10);
        if (isNaN(conf) || conf < 0 || conf > 100) { errors.push((idx + 1) + "행 confidence_pct 오류"); return; }
        var opp = parseInt(obj.opportunity_cost, 10);
        if (isNaN(opp) || opp < 0) { errors.push((idx + 1) + "행 opportunity_cost 오류"); return; }
        if (OUTCOME_LABEL[String(obj.outcome_status).toLowerCase()] === undefined) { errors.push((idx + 1) + "행 outcome_status 오류"); return; }
        if (!isValidDate(obj.date) || !isValidDate(obj.review_date)) { errors.push((idx + 1) + "행 날짜 오류"); return; }
        var id = String(obj.id);
        if (used[id]) { skipped++; return; }
        used[id] = true;
        state.user.push({
          id: id, date: obj.date, category: String(obj.category), hypothesis: String(obj.hypothesis),
          confidence_pct: conf, opportunity_cost: opp,
          outcome_status: String(obj.outcome_status).toLowerCase(),
          actual_result: String(obj.actual_result || ""), review_date: obj.review_date, _user: true
        });
        added++;
      });
      saveUser();
      render();
      var msg = "가져오기 완료: " + added + "건 추가" + (skipped ? ", " + skipped + "건 중복 건너뜀" : "") +
        (errors.length ? ", " + errors.length + "건 오류(" + errors.slice(0, 3).join(" / ") + ")" : "") + " — " + fileName;
      setMsg(msg, added ? "ok" : "err");
    } catch (err) {
      setMsg("가져오기 오류: " + (err && err.message ? err.message : err), "err");
    }
  }

  // ---------- 이벤트 ----------
  $("entryForm").addEventListener("submit", addEntry);
  $("clearBtn").addEventListener("click", function () {
    if (!state.user.length) { setMsg("삭제할 내 기록이 없습니다.", ""); return; }
    state.user = [];
    saveUser();
    render();
    setMsg("내 기록을 모두 지웠습니다 (샘플 데이터는 그대로입니다).", "");
  });
  $("exportBtn").addEventListener("click", exportJsonl);
  $("csvExportBtn").addEventListener("click", exportCsv);
  // v0.5 — 샘플 데이터 복원: localStorage의 내 기록을 지우고 쇼케이스 데이터셋으로 되돌린다
  function restoreSample() {
    var removed = state.user.length;
    state.user = [];
    state.cat = "all";
    state.status = "all";
    state.q = "";
    if ($("logSearch")) $("logSearch").value = "";
    try { window.localStorage.removeItem(STORAGE_KEY); } catch (err) { storageOk = false; }
    render();
    setMsg("샘플 데이터로 복원했습니다 — localStorage의 내 기록 " + removed + "건을 지우고 쇼케이스 데이터셋(" + baseDecisions.length + "건)으로 돌아갔습니다.", "ok");
  }
  var restoreBtn = $("restoreBtn");
  if (restoreBtn) restoreBtn.addEventListener("click", restoreSample);
  var importInput = $("importInput");
  $("importBtn").addEventListener("click", function () { importInput.click(); });
  importInput.addEventListener("change", function () {
    var f = importInput.files && importInput.files[0];
    if (!f) return;
    var reader = new FileReader();
    reader.onload = function () { importJsonl(String(reader.result), f.name); };
    reader.readAsText(f, "utf-8");
    importInput.value = "";
  });

  $("filterButtons").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest(".filter-btn") : null;
    if (!btn) return;
    var group = btn.getAttribute("data-group"), val = btn.getAttribute("data-value");
    if (group === "cat") state.cat = val; else state.status = val;
    render();
  });
  $("logSearch").addEventListener("input", function () {
    state.q = $("logSearch").value;
    render();
  });
  $("logBody").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest("button.row-del") : null;
    if (!btn) return;
    var id = btn.getAttribute("data-id");
    state.user = state.user.filter(function (d) { return d.id !== id; });
    saveUser();
    render();
    setMsg("삭제됨: " + id, "");
  });

  // ---------- 초기화 ----------
  state.user = loadUser();
  if (!storageOk) setMsg("이 브라우저에서는 localStorage를 사용할 수 없어, 새 결정은 이번 세션 동안만 유지됩니다.", "err");
  else if (state.user.length) setMsg("localStorage에서 내 기록 " + state.user.length + "건을 불러왔습니다.", "ok");
  $("fDate").value = AS_OF;
  $("fReview").value = AS_OF;
  render();
})();
"""



def esc(v) -> str:
    return html.escape(str(v), quote=True)


def svg_calibration(buckets: list[dict], width: int = 620, height: int = 400) -> str:
    """확신도(예측) vs 실제 적중률 보정 곡선."""
    ml, mr, mt, mb = 58, 26, 22, 54
    pw, ph = width - ml - mr, height - mt - mb

    def X(v: float) -> float:
        return ml + pw * v / 100.0

    def Y(v: float) -> float:
        return mt + ph - ph * v / 100.0

    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
           f'aria-label="확신도 대비 실제 적중률 보정 곡선" xmlns="http://www.w3.org/2000/svg">']
    # grid
    for g in (0, 25, 50, 75, 100):
        out.append(f'<line x1="{X(g):.1f}" y1="{Y(0):.1f}" x2="{X(g):.1f}" y2="{Y(100):.1f}" stroke="#eef0f3" stroke-width="1"/>')
        out.append(f'<line x1="{X(0):.1f}" y1="{Y(g):.1f}" x2="{X(100):.1f}" y2="{Y(g):.1f}" stroke="#eef0f3" stroke-width="1"/>')
        out.append(f'<text x="{X(g):.1f}" y="{Y(0) + 18:.1f}" text-anchor="middle" font-size="11" fill="#667085">{g}%</text>')
        out.append(f'<text x="{X(0) - 8:.1f}" y="{Y(g) + 4:.1f}" text-anchor="end" font-size="11" fill="#667085">{g}%</text>')
    # ideal line
    out.append(f'<line x1="{X(0):.1f}" y1="{Y(0):.1f}" x2="{X(100):.1f}" y2="{Y(100):.1f}" '
               f'stroke="#98a2b3" stroke-width="1.5" stroke-dasharray="6 5"/>')
    out.append(f'<text x="{X(72):.1f}" y="{Y(80):.1f}" font-size="11" fill="#98a2b3">완벽한 보정선</text>')
    # points
    pts = []
    for b in buckets:
        if not b["n"]:
            continue
        x = b["avg_conf"]
        y = b["hit_rate"]
        pts.append((x, y))
    if len(pts) >= 2:
        out.append('<polyline points="' + " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts) +
                   '" fill="none" stroke="#0d9488" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>')
    for b in buckets:
        if not b["n"]:
            continue
        x, y = b["avg_conf"], b["hit_rate"]
        over = y < x - 1.0
        color = "#b42318" if over else "#067647"
        r = 7 + min(10, b["n"] * 1.8)
        out.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{r:.1f}" fill="{color}" fill-opacity="0.2" '
                   f'stroke="{color}" stroke-width="2"/>')
        out.append(f'<text x="{X(x):.1f}" y="{Y(y) + 4:.1f}" text-anchor="middle" font-size="10.5" '
                   f'font-weight="700" fill="{color}">{b["n"]}</text>')
        label_x = X(x)
        anchor = "middle"
        if label_x > width - mr - 70:
            anchor = "end"
            label_x = X(x) - 12
        elif label_x < ml + 50:
            anchor = "start"
            label_x = X(x) + 12
        out.append(f'<text x="{label_x:.1f}" y="{Y(y) - r - 6:.1f}" text-anchor="{anchor}" font-size="11" '
                   f'fill="#344054">{esc(b["label"])} · 적중 {y:.0f}%</text>')
    # axis titles
    out.append(f'<text x="{ml + pw / 2:.1f}" y="{height - 12}" text-anchor="middle" font-size="12" '
               f'fill="#475467">예측 확신도 (평균, %)</text>')
    out.append(f'<text x="16" y="{mt + ph / 2:.1f}" text-anchor="middle" font-size="12" fill="#475467" '
               f'transform="rotate(-90 16 {mt + ph / 2:.1f})">실제 적중률 (%)</text>')
    out.append("</svg>")
    return "".join(out)


def render_html(decisions: list[dict], a: dict) -> str:
    def gap_cls(g):
        return "gap-bad" if (g is not None and g > 5) else "gap-ok"

    cards = f"""
    <section class="cards" id="cards">
      <div class="card"><p class="label">총 의사결정</p><p class="value">{a['n_total']}건</p><p class="sub">평가 완료 {a['n_scored']} · 대기 {a['n_pending']}</p></div>
      <div class="card"><p class="label">실제 적중률</p><p class="value">{a['accuracy']:.1f}%</p><p class="sub">적중 {a['hits']} · 부분 {a['partials']} · 빗나감 {a['misses']}</p></div>
      <div class="card"><p class="label">평균 확신도</p><p class="value">{a['avg_conf']:.1f}%</p><p class="sub">평가 완료 결정 기준</p></div>
      <div class="card"><p class="label">과신 갭</p><p class="value {gap_cls(a['overconfidence_gap'])}">{a['overconfidence_gap']:+.1f}%p</p><p class="sub">평균 확신도 − 실제 적중률</p></div>
      <div class="card"><p class="label">Brier Score</p><p class="value">{a['brier']:.3f}</p><p class="sub">{esc(brier_grade(a['brier']))}</p></div>
      <div class="card"><p class="label">기회비용 합계</p><p class="value">{esc(fmt_won_krw(a['total_opportunity_cost']))}</p><p class="sub">놓친 기회비용 {esc(fmt_won_krw(a['missed_opportunity_cost']))}</p></div>
    </section>"""

    bucket_rows = []
    for b in a["buckets"]:
        if b["n"]:
            bucket_rows.append(
                f"<tr><td><strong>{esc(b['label'])}</strong></td><td class='amount'>{b['n']}</td>"
                f"<td class='amount'>{b['avg_conf']:.1f}%</td><td class='amount'>{b['hit_rate']:.1f}%</td>"
                f"<td class='amount {gap_cls(b['gap'])}'>{b['gap']:+.1f}%p</td>"
                f"<td>{'과신 구간' if b['gap'] > 5 else ('과소 구간' if b['gap'] < -5 else '양호')}</td></tr>"
            )
        else:
            bucket_rows.append(
                f"<tr><td><strong>{esc(b['label'])}</strong></td><td class='amount'>0</td>"
                "<td class='amount'>—</td><td class='amount'>—</td><td class='amount'>—</td><td>데이터 없음</td></tr>"
            )

    cal_table = ("<div class='table-wrap'><table><thead><tr>"
                 "<th>확신도 구간</th><th class='amount'>결정 수</th><th class='amount'>평균 확신도</th>"
                 "<th class='amount'>실제 적중률</th><th class='amount'>갭 (확신−적중)</th><th>해석</th>"
                 "</tr></thead><tbody>" + "".join(bucket_rows) + "</tbody></table></div>")

    cat_rows = []
    for c in a["categories"]:
        if c["n_scored"]:
            cat_rows.append(
                f"<tr><td><strong>{esc(c['label'])}</strong></td><td class='amount'>{c['n_total']}</td>"
                f"<td class='amount'>{c['avg_conf']:.1f}%</td><td class='amount'>{c['accuracy']:.1f}%</td>"
                f"<td class='amount {gap_cls(c['gap'])}'>{c['gap']:+.1f}%p</td>"
                f"<td class='amount'>{c['brier']:.3f}</td>"
                f"<td class='amount'>{c['opp_cost']:,}원</td><td class='amount'>{c['missed_cost']:,}원</td>"
                f"<td class='nowrap'>{c['hits']}/{c['partials']}/{c['misses']}/{c['pending']}</td></tr>"
            )
        else:
            cat_rows.append(
                f"<tr><td><strong>{esc(c['label'])}</strong></td><td class='amount'>{c['n_total']}</td>"
                "<td class='amount'>—</td><td class='amount'>—</td><td class='amount'>—</td><td class='amount'>—</td>"
                f"<td class='amount'>{c['opp_cost']:,}원</td><td class='amount'>—</td>"
                f"<td class='nowrap'>{c['hits']}/{c['partials']}/{c['misses']}/{c['pending']}</td></tr>"
            )

    cat_table = ("<div class='table-wrap'><table><thead><tr>"
                 "<th>분야</th><th class='amount'>전체</th><th class='amount'>평균 확신도</th><th class='amount'>적중률</th>"
                 "<th class='amount'>과신 갭</th><th class='amount'>Brier</th><th class='amount'>기회비용 합</th>"
                 "<th class='amount'>놓친 기회비용</th><th>적중/부분/빗/대기</th>"
                 "</tr></thead><tbody>" + "".join(cat_rows) + "</tbody></table></div>")

    miss_cards = []
    for d in a["missed_reviews"]:
        miss_cards.append(
            "<div class='miss-card'>"
            f"<div class='head'><span><strong>{esc(d['id'])}</strong> · {esc(d['date'])} · "
            f"{esc(CATEGORY_LABEL.get(d['category'], d['category']))} · 확신 {d['confidence_pct']}%</span>"
            f"<span class='pill {esc(d['outcome_status'])}'>{esc(OUTCOME_LABEL[d['outcome_status']])}</span></div>"
            f"<div class='hyp'>{esc(d['hypothesis'])}</div>"
            f"<div class='res'>실제 결과: {esc(d['actual_result'] or '(미기재)')}</div>"
            f"<div class='head' style='margin-top:6px'><span>검토일 {esc(d['review_date'])}</span>"
            f"<span>기회비용 <span class='cost'>{d['opportunity_cost']:,}원</span></span></div>"
            "</div>"
        )
    miss_html = "".join(miss_cards) if miss_cards else "<p class='note'>적중하지 못한 결정이 없습니다.</p>"

    overdue_html = ""
    if a["overdue_pending"]:
        items = "".join(
            f"<li><strong>{esc(d['id'])}</strong> — 검토일 {esc(d['review_date'])} (기준일 {esc(a['as_of'].isoformat())}) · "
            f"{esc(d['hypothesis'])}</li>"
            for d in a["overdue_pending"]
        )
        overdue_html = f"<div class='alert-box'><strong>⚠ 검토 기한이 지난 미평가 결정</strong><ul style='margin:6px 0 0;padding-left:18px'>{items}</ul></div>"

    # audit log table
    log_rows = []
    for d in decisions:
        log_rows.append(
            f"<tr data-cat='{esc(d['category'])}' data-status='{esc(d['outcome_status'])}'>"
            f"<td class='nowrap'><strong>{esc(d['id'])}</strong></td>"
            f"<td class='nowrap'>{esc(d['date'])}</td>"
            f"<td class='nowrap'>{esc(CATEGORY_LABEL.get(d['category'], d['category']))}</td>"
            f"<td>{esc(d['hypothesis'])}</td>"
            f"<td class='amount'>{d['confidence_pct']}%</td>"
            f"<td class='nowrap'><span class='pill {esc(d['outcome_status'])}'>{esc(OUTCOME_LABEL[d['outcome_status']])}</span></td>"
            f"<td>{esc(d['actual_result'] or '—')}</td>"
            f"<td class='amount'>{d['opportunity_cost']:,}원</td>"
            f"<td class='nowrap'>{esc(d['review_date'])}</td>"
            "<td class='nowrap'>—</td>"
            "</tr>"
        )

    cat_buttons = "".join(
        f"<button type='button' class='filter-btn{' active' if c['key'] == 'all' else ''}' "
        f"data-group='cat' data-value='{esc(c['key'])}'>{esc(c['label'])}</button>"
        for c in ([{"key": "all", "label": "전체 분야"}] + a["categories"])
    )
    status_buttons = "".join(
        f"<button type='button' class='filter-btn{' active' if k == 'all' else ''}' "
        f"data-group='status' data-value='{esc(k)}'>{esc(v)}</button>"
        for k, v in [("all", "전체 결과"), ("hit", "적중"), ("partial", "부분 적중"),
                     ("miss", "빗나감"), ("pending", "평가 대기")]
    )

    cal_svg = svg_calibration(a["buckets"])

    public_rows = [{
        "id": d["id"], "date": d["date"], "category": d["category"], "hypothesis": d["hypothesis"],
        "confidence_pct": d["confidence_pct"], "opportunity_cost": d["opportunity_cost"],
        "outcome_status": d["outcome_status"], "actual_result": d["actual_result"],
        "review_date": d["review_date"],
    } for d in decisions]
    payload = json.dumps(public_rows, ensure_ascii=False).replace("</", "<\\/")
    js = (REPORT_JS
          .replace("__CATEGORY_LABEL__", json.dumps(CATEGORY_LABEL, ensure_ascii=False))
          .replace("__OUTCOME_LABEL__", json.dumps(OUTCOME_LABEL, ensure_ascii=False))
          .replace("__AS_OF__", json.dumps(a["as_of"].isoformat())))

    cat_options = "".join(
        f'<option value="{esc(k)}">{esc(v)}</option>' for k, v in CATEGORY_LABEL.items()
    )
    outcome_options = "".join(
        f'<option value="{esc(k)}"{"" if k != "pending" else " selected"}>{esc(v)}</option>'
        for k, v in [("hit", OUTCOME_LABEL["hit"]), ("partial", OUTCOME_LABEL["partial"]),
                     ("miss", OUTCOME_LABEL["miss"]), ("pending", OUTCOME_LABEL["pending"])]
    )

    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>cognitive-ledger — 의사결정 감사로그·편향 리포트</title>
<style>{CSS}</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <p class="eyebrow">Cognitive Ledger — Decision Audit Trail · v0.5</p>
    <h1>의사결정 감사로그 · 인지편향 리포트 <span class="tag">샘플 데이터</span></h1>
    <p class="sub">기준일 {esc(a['as_of'].isoformat())} · 결정 {a['n_total']}건 (평가 완료 {a['n_scored']} · 대기 {a['n_pending']}) · 합성(synthetic) 의사결정 기록</p>
  </div>
</header>
<main class="wrap">
{cards}
  <section class="panel" id="entryPanel">
    <h2>새 결정 기록 <span class="tag" style="background:#e6fffa;color:#0f766e">localStorage · 브라우저에만 저장</span></h2>
    <form id="entryForm" class="entry-form" autocomplete="off">
      <label class="fld"><span>결정 날짜</span><input type="date" id="fDate" required></label>
      <label class="fld"><span>분야</span><select id="fCategory">{cat_options}</select></label>
      <label class="fld wide"><span>가설 (Hypothesis)</span><input type="text" id="fHypothesis" placeholder="예: 주 2회 글을 올리면 3개월 안에 문의가 5건 온다" required></label>
      <label class="fld"><span>확신도 (%)</span><input type="number" id="fConfidence" min="0" max="100" step="1" value="70" required></label>
      <label class="fld"><span>기회비용 (원)</span><input type="number" id="fOppCost" min="0" step="1000" value="0" required></label>
      <label class="fld"><span>결과 상태</span><select id="fOutcome">{outcome_options}</select></label>
      <label class="fld"><span>검토일</span><input type="date" id="fReview"></label>
      <label class="fld wide"><span>실제 결과 (평가 완료 시)</span><input type="text" id="fActual" placeholder="예: 3개월 뒤 문의 6건 · 계약 1건"></label>
      <label class="fld"><span>ID (선택 · 비우면 자동)</span><input type="text" id="fId" placeholder="USER-01"></label>
      <div class="form-actions">
        <button type="submit" class="btn primary">기록 추가 → 지표 즉시 갱신</button>
        <button type="button" class="btn" id="exportBtn">JSONL 내보내기</button>
        <button type="button" class="btn" id="csvExportBtn">CSV 내보내기</button>
        <button type="button" class="btn" id="importBtn">JSONL 가져오기</button>
        <button type="button" class="btn ghost" id="clearBtn">내 기록 전체 삭제</button>
        <button type="button" class="btn ghost" id="restoreBtn" title="localStorage의 내 기록을 지우고 쇼케이스 샘플 데이터셋으로 되돌립니다">샘플 데이터 복원</button>
        <input type="file" id="importInput" class="sr-only" accept=".jsonl,.json,.txt,.ndjson" aria-label="JSONL 파일 가져오기">
        <span class="user-count">내 기록 <strong id="userCount">0</strong>건</span>
      </div>
    </form>
    <p class="form-msg" id="formMsg">기록을 추가하면 Brier score · 과신 갭 · 보정 곡선 · 감사로그가 즉시 다시 계산됩니다. 데이터는 이 브라우저의 localStorage에만 남고 어디로도 전송되지 않습니다.</p>
    <p class="note">내보낸 <code>.jsonl</code> 파일은 <code>data/sample_decisions.jsonl</code> 과 같은 형식이므로 그대로 <code>data/</code> 폴더에 추가해 커밋하면 다음 리포트 생성에 반영됩니다. <code>CSV 내보내기</code> 는 같은 레코드를 UTF-8 BOM CSV로 내려받아 Excel·Google Sheets에서 바로 열 수 있습니다. <code>샘플 데이터 복원</code> 은 localStorage의 내 기록을 지우고 쇼케이스 데이터셋으로 되돌립니다.</p>
  </section>
  <div class="grid2">
    <section class="panel">
      <h2>보정 곡선 (Calibration) — 확신도 vs 실제 적중률</h2>
      <div id="calSvg">{cal_svg}</div>
      <div class="legend">
        <span><i style="background:#b42318"></i>과신(적중률 &lt; 확신도)</span>
        <span><i style="background:#067647"></i>양호/과소</span>
        <span>원 크기 = 구간 내 결정 수 · 점선 = 완벽한 보정선</span>
      </div>
    </section>
    <section class="panel">
      <h2>확신도 구간별 보정 버킷</h2>
      <div id="calTable">{cal_table}</div>
      <p class="note">Brier score = 평균((확신도 − 실제 결과)²), 0에 가까울수록 예측이 정확합니다. 부분 적중은 0.5로 계산합니다.</p>
    </section>
  </div>
  <section class="panel">
    <h2>분야별 정확도 · 기회비용</h2>
    <div id="catTable">{cat_table}</div>
  </section>
  <section class="panel">
    <h2>놓친 기회비용 리뷰 (Missed Opportunity-Cost Review)</h2>
    <div id="overdueBox">{overdue_html}</div>
    <div id="missedList">{miss_html}</div>
    <p class="note">적중하지 못한(빗나감·부분 적중) 결정을 기회비용 내림차순으로 정리했습니다. 다음 의사결정 전에 “무엇이 빗나갔는지”를 확인하는 용도입니다.</p>
  </section>
  <section class="panel">
    <h2>의사결정 감사로그 (Audit Log)</h2>
    <div class="controls">
      <div class="filter-group" id="filterButtons">{cat_buttons}<span style="width:8px"></span>{status_buttons}</div>
      <input id="logSearch" class="search" type="search" placeholder="가설·결과·ID 검색…" aria-label="의사결정 검색">
      <span id="logCount" class="count"></span>
    </div>
    <div class="table-wrap">
      <table id="logTable">
        <thead><tr>
          <th>ID</th><th>날짜</th><th>분야</th><th>가설(Hypothesis)</th><th class="amount">확신도</th>
          <th>결과</th><th>실제 결과</th><th class="amount">기회비용</th><th>검토일</th><th>관리</th>
        </tr></thead>
        <tbody id="logBody">{''.join(log_rows)}</tbody>
      </table>
    </div>
  </section>
  {related_demos_nav("cognitive-ledger")}
  <footer>
    <p>이 리포트는 <code>scripts/audit_decisions.py</code> 가 <code>data/sample_decisions.jsonl</code> 로부터 자동 생성했습니다(표준 라이브러리만 사용, 외부 요청 없음). 데이터는 합성 샘플입니다. 투자·법률 조언이 아닙니다.</p>
  </footer>
</main>
<script id="initialDecisions" type="application/json">{payload}</script>
<script>{js}</script>
</body>
</html>
"""

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="의사결정 감사로그(JSONL)를 분석해 Brier score·보정·편향 리포트를 생성합니다.",
    )
    parser.add_argument("--input", "-i", default=str(DEFAULT_INPUT),
                        help="의사결정 JSONL 경로 (기본: data/sample_decisions.jsonl)")
    parser.add_argument("--output", "-o", default=str(DEFAULT_OUTPUT),
                        help="HTML 리포트 경로 (기본: docs/index.html)")
    parser.add_argument("--as-of", default=date.today().isoformat(),
                        help="기준일 (YYYY-MM-DD, 기본: 오늘) — 검토 기한 경과 판정에 사용")
    parser.add_argument("--no-html", action="store_true", help="HTML 리포트 생성 생략")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        as_of = date.fromisoformat(args.as_of)
    except ValueError:
        print(f"오류: --as-of 날짜 형식(YYYY-MM-DD)이 아닙니다: {args.as_of!r}", file=sys.stderr)
        return 2
    try:
        decisions = load_decisions(Path(args.input))
        a = compute_analytics(decisions, as_of)
    except LedgerError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    print_summary(a, Path(args.input))

    if not args.no_html:
        out_path = Path(args.output)
        try:
            doc = render_html(decisions, a)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(doc, encoding="utf-8")
        except OSError as exc:
            print(f"오류: HTML 리포트를 쓸 수 없습니다: {out_path} ({exc})", file=sys.stderr)
            return 2
        print(f"HTML 리포트 생성: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
