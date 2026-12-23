#!/usr/bin/env python3
"""cognitive-ledger — 개인·투자·사업 의사결정 감사로그 분석기 (표준 라이브러리만 사용).

`data/sample_decisions.jsonl` (의사결정 1건 = JSON 1줄)을 읽어
  · Brier score
  · 과신 갭(평균 확신도 − 실제 적중률)
  · 확신도 구간별 보정(calibration) 버킷
  · 분야별 정확도 / 기회비용
  · 놓친 기회비용(missed opportunity-cost) 리뷰
를 계산하고, 터미널 요약 + `docs/index.html` 리포트를 생성한다.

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
"""

REPORT_JS = r"""
(function () {
  var cat = "all", status = "all";
  var rows = Array.prototype.slice.call(document.querySelectorAll("#logTable tbody tr"));
  var countEl = document.getElementById("logCount");
  var searchEl = document.getElementById("logSearch");
  function apply() {
    var q = searchEl.value.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (tr) {
      var okCat = cat === "all" || tr.getAttribute("data-cat") === cat;
      var okSt = status === "all" || tr.getAttribute("data-status") === status;
      var okQ = !q || tr.textContent.toLowerCase().indexOf(q) !== -1;
      var show = okCat && okSt && okQ;
      tr.style.display = show ? "" : "none";
      if (show) shown++;
    });
    countEl.textContent = shown + " / " + rows.length + "건 표시";
  }
  document.querySelectorAll(".filter-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var group = btn.getAttribute("data-group");
      var all = document.querySelectorAll('.filter-btn[data-group="' + group + '"]');
      Array.prototype.forEach.call(all, function (b) { b.classList.remove("active"); });
      btn.classList.add("active");
      if (group === "cat") { cat = btn.getAttribute("data-value"); }
      else { status = btn.getAttribute("data-value"); }
      apply();
    });
  });
  searchEl.addEventListener("input", apply);
  apply();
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
    <section class="cards">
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
    <p class="eyebrow">Cognitive Ledger — Decision Audit Trail</p>
    <h1>의사결정 감사로그 · 인지편향 리포트 <span class="tag">샘플 데이터</span></h1>
    <p class="sub">기준일 {esc(a['as_of'].isoformat())} · 결정 {a['n_total']}건 (평가 완료 {a['n_scored']} · 대기 {a['n_pending']}) · 합성(synthetic) 의사결정 기록</p>
  </div>
</header>
<main class="wrap">
{cards}
  <div class="grid2">
    <section class="panel">
      <h2>보정 곡선 (Calibration) — 확신도 vs 실제 적중률</h2>
      {cal_svg}
      <div class="legend">
        <span><i style="background:#b42318"></i>과신(적중률 &lt; 확신도)</span>
        <span><i style="background:#067647"></i>양호/과소</span>
        <span>원 크기 = 구간 내 결정 수 · 점선 = 완벽한 보정선</span>
      </div>
    </section>
    <section class="panel">
      <h2>확신도 구간별 보정 버킷</h2>
      {cal_table}
      <p class="note">Brier score = 평균((확신도 − 실제 결과)²), 0에 가까울수록 예측이 정확합니다. 부분 적중은 0.5로 계산합니다.</p>
    </section>
  </div>
  <section class="panel">
    <h2>분야별 정확도 · 기회비용</h2>
    {cat_table}
  </section>
  <section class="panel">
    <h2>놓친 기회비용 리뷰 (Missed Opportunity-Cost Review)</h2>
    {overdue_html}
    {miss_html}
    <p class="note">적중하지 못한(빗나감·부분 적중) 결정을 기회비용 내림차순으로 정리했습니다. 다음 의사결정 전에 “무엇이 빗나갔는지”를 확인하는 용도입니다.</p>
  </section>
  <section class="panel">
    <h2>의사결정 감사로그 (Audit Log)</h2>
    <div class="controls">
      <div class="filter-group">{cat_buttons}</div>
      <div class="filter-group">{status_buttons}</div>
      <input id="logSearch" class="search" type="search" placeholder="가설·결과·ID 검색…" aria-label="의사결정 검색">
      <span id="logCount" class="count"></span>
    </div>
    <div class="table-wrap">
      <table id="logTable">
        <thead><tr>
          <th>ID</th><th>날짜</th><th>분야</th><th>가설(Hypothesis)</th><th class="amount">확신도</th>
          <th>결과</th><th>실제 결과</th><th class="amount">기회비용</th><th>검토일</th>
        </tr></thead>
        <tbody>{''.join(log_rows)}</tbody>
      </table>
    </div>
  </section>
  <footer>
    <p>이 리포트는 <code>scripts/audit_decisions.py</code> 가 <code>data/sample_decisions.jsonl</code> 로부터 자동 생성했습니다(표준 라이브러리만 사용, 외부 요청 없음). 데이터는 합성 샘플입니다. 투자·법률 조언이 아닙니다.</p>
  </footer>
</main>
<script>{REPORT_JS}</script>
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
