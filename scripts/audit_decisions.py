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

v0.6 추가
  · 편향/결과 태그 검색·필터 — 과신 · 과소확신 · 놓친 기회비용 · 검토 지연 · 고확신 태그를
    행에 표시하고, 태그 칩으로 거르거나 검색어로 찾을 수 있다
  · 의사결정 목록 정렬 — 최신순 / 오래된순 / 확신도 높은순 / 확신도 낮은순
  · 빈 상태 안내 — 필터 결과가 0건이면 안내와 ‘필터 초기화’ 버튼 표시
  · 삭제 1회성 확인 + 되돌리기(Undo) — 첫 클릭은 ‘정말 삭제?’, 확인 삭제 뒤에는
    되돌리기 바에서 복구할 수 있다

v0.7 추가
  · JSONL 가져오기 사전 검증 — 전체 줄을 먼저 검증해(필드·확신도·기회비용·결과·날짜·ID)
    오류가 1건이라도 있으면 아무것도 추가하지 않고 오류 행을 알려 준다
  · 중복 ID 방지(기존 샘플·내 기록·같은 파일 내 중복) → 중복 건은 건너뛴다
  · 가져오기 건수 요약 토스트 — 추가 N건 · 중복 건너뜀 M건 · 오류 0건을 화면 아래 토스트로 표시
  · 분야별 · 편향 태그별 집계 요약 카드 패널
  · localStorage 저장 실패/용량 초과 시 안전 안내 배너 (백업·정리 방법 안내)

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


BIAS_TAGS = [
    ("overconfident", "과신"),
    ("underconfident", "과소확신"),
    ("costly", "놓친 기회비용"),
    ("overdue", "검토 지연"),
    ("highconf", "고확신"),
]
BIAS_LABEL = dict(BIAS_TAGS)
SORT_MODES = ("date_desc", "date_asc", "conf_desc", "conf_asc")


def bias_tags(d: dict, as_of: date) -> list[str]:
    """한 결정에 붙는 편향/결과 태그 키 목록 — JS biasTags() 와 같은 규칙 (v0.6)."""
    tags: list[str] = []
    status = d.get("outcome_status", "")
    conf = int(d.get("confidence_pct", 0) or 0)
    scored = status in OUTCOME_SCORE
    if scored and conf >= 70 and OUTCOME_SCORE[status] < 1.0:
        tags.append("overconfident")
    if scored and conf <= 50 and status == "hit":
        tags.append("underconfident")
    if status in ("miss", "partial") and int(d.get("opportunity_cost", 0) or 0) > 0:
        tags.append("costly")
    if status == "pending" and as_of is not None and str(d.get("review_date", "")) < as_of.isoformat():
        tags.append("overdue")
    if conf >= 85:
        tags.append("highconf")
    return tags


def bias_counts(decisions: list[dict], as_of: date) -> dict[str, int]:
    counts = {k: 0 for k, _ in BIAS_TAGS}
    for d in decisions:
        for t in bias_tags(d, as_of):
            counts[t] += 1
    return counts


IMPORT_FIELDS = tuple(f for f in REQUIRED_FIELDS if f != "actual_result")


def _import_int(v):
    """JSONL 가져오기 숫자 검사 — JS Number() 와 비슷하게 숫자·숫자 문자열을 정수로 받는다."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        num = float(v)
    elif isinstance(v, str) and v.strip():
        try:
            num = float(v.strip())
        except ValueError:
            return None
    else:
        return None
    if num != int(num):
        return None
    return int(num)


def validate_jsonl_import(text: str, existing_ids=None) -> dict:
    """v0.7: 브라우저 JSONL 가져오기 사전 검증 — JS validateImportLines() 와 같은 규칙.

    전체 줄을 먼저 검증한다. errors 가 1건이라도 있으면 아무것도 가져오지 않는다.
    이미 있는 ID(샘플 · 내 기록 · 같은 파일 안 중복)는 duplicates 로 건너뛴다.
    """
    seen = set(existing_ids or ())
    valid: list[dict] = []
    duplicates: list[str] = []
    errors: list[dict] = []
    total = 0
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        total += 1
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            errors.append({"line": line_no, "message": "JSON 파싱 오류"})
            continue
        if not isinstance(obj, dict):
            errors.append({"line": line_no, "message": "JSON 객체가 아닙니다"})
            continue
        missing = [k for k in IMPORT_FIELDS if k not in obj]
        if missing:
            errors.append({"line": line_no, "message": "필드 누락: " + ", ".join(missing)})
            continue
        ident = str(obj.get("id") if obj.get("id") is not None else "").strip()
        if not ident:
            errors.append({"line": line_no, "message": "id가 비어 있습니다"})
            continue
        try:
            date.fromisoformat(str(obj["date"]))
            date.fromisoformat(str(obj["review_date"]))
        except ValueError:
            errors.append({"line": line_no, "message": "날짜 오류 (YYYY-MM-DD)"})
            continue
        conf = _import_int(obj["confidence_pct"])
        if conf is None or conf < 0 or conf > 100:
            errors.append({"line": line_no, "message": "confidence_pct 오류 (0~100 정수)"})
            continue
        opp = _import_int(obj["opportunity_cost"])
        if opp is None or opp < 0:
            errors.append({"line": line_no, "message": "opportunity_cost 오류 (0 이상 정수)"})
            continue
        outcome = str(obj["outcome_status"]).lower()
        if outcome not in VALID_OUTCOMES:
            errors.append({"line": line_no, "message": "outcome_status 오류 (hit/partial/miss/pending)"})
            continue
        if not isinstance(obj["hypothesis"], str) or not obj["hypothesis"].strip():
            errors.append({"line": line_no, "message": "hypothesis가 비어 있습니다"})
            continue
        if ident in seen:
            duplicates.append(ident)
            continue
        seen.add(ident)
        valid.append({
            "id": ident, "date": str(obj["date"]), "category": str(obj["category"]),
            "hypothesis": str(obj["hypothesis"]), "confidence_pct": conf,
            "opportunity_cost": opp, "outcome_status": outcome,
            "actual_result": str(obj.get("actual_result", "") or ""),
            "review_date": str(obj["review_date"]),
        })
    return {"total": total, "valid": valid, "duplicates": duplicates, "errors": errors}


def bias_summary_items(decisions: list[dict], as_of: date) -> list[dict]:
    """v0.7: 편향 태그별 집계 요약 카드 데이터 (건수 · 전체 결정 대비 비율)."""
    counts = bias_counts(decisions, as_of)
    total = len(decisions)
    return [{"key": k, "label": label, "count": counts[k],
             "share": (counts[k] / total * 100.0) if total else 0.0} for k, label in BIAS_TAGS]


def sort_decisions(decisions: list[dict], mode: str = "date_desc") -> list[dict]:
    """의사결정 목록 정렬 — JS sortedDecisions() 와 같은 규칙 (v0.6)."""
    rows = list(decisions)
    if mode == "date_asc":
        rows.sort(key=lambda d: (d.get("date", ""), d.get("id", "")))
    elif mode == "conf_desc":
        rows.sort(key=lambda d: (-int(d.get("confidence_pct", 0) or 0), d.get("date", "")))
    elif mode == "conf_asc":
        rows.sort(key=lambda d: (int(d.get("confidence_pct", 0) or 0), d.get("date", "")))
    else:  # date_desc
        rows.sort(key=lambda d: (d.get("date", ""), d.get("id", "")), reverse=True)
    return rows


def filter_decisions(decisions: list[dict], cat: str = "all", status: str = "all",
                     q: str = "", bias: str = "all", as_of: date | None = None) -> list[dict]:
    """분야·결과·편향 태그·검색어 조합 필터 — JS render() 의 필터와 같은 규칙 (v0.6)."""
    needle = (q or "").strip().lower()
    out = []
    for d in decisions:
        tags = bias_tags(d, as_of) if as_of is not None else []
        if cat != "all" and d.get("category") != cat:
            continue
        if status != "all" and d.get("outcome_status") != status:
            continue
        if bias != "all" and bias not in tags:
            continue
        text = " ".join([
            str(d.get("id", "")), str(d.get("hypothesis", "")), str(d.get("actual_result", "") or ""),
            " ".join(BIAS_LABEL.get(t, t) for t in tags),
        ]).lower()
        if needle and needle not in text:
            continue
        out.append(d)
    return out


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
.row-del.confirm{background:#b42318;color:#fff;border-color:#b42318}
.row-del-cancel{border:1px solid #d0d5dd;background:#fff;color:#344054;border-radius:6px;padding:2px 8px;font-size:11.5px;font-weight:600;cursor:pointer;margin-left:4px}
.bias-tag{display:inline-block;padding:1px 7px;border-radius:999px;font-size:10.5px;font-weight:700;background:#eef2f7;color:#475467;margin:1px 2px 1px 0;white-space:nowrap}
.bias-tag.overconfident{background:#fdecea;color:#b42318}
.bias-tag.underconfident{background:#eef2ff;color:#3538cd}
.bias-tag.costly{background:#fef4e6;color:#b54708}
.bias-tag.overdue{background:#fdecea;color:#b42318}
.bias-tag.highconf{background:#e7f6ee;color:#067647}
.empty-row td{text-align:center!important;padding:22px 10px;color:#667085;font-size:13px}
.link-btn{border:none;background:none;color:#0d9488;font-weight:700;cursor:pointer;text-decoration:underline;font-size:13px;padding:0}
.undo-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 12px;padding:10px 12px;border:1px solid #99f6e4;background:#f0fdfa;border-radius:10px;font-size:12.5px;color:#134e4a}
.undo-bar[hidden]{display:none}
.undo-bar .btn{padding:5px 10px;font-size:12px}
.sort-select{padding:7px 10px;border:1px solid #d0d5dd;border-radius:8px;font-size:13px;background:#fff;color:#101828;font-family:inherit}
.bias-group{margin:0 0 12px}
.tb-label{font-size:12px;font-weight:700;color:#667085;margin-right:4px}
.pill.user{background:#ccfbf1;color:#0f766e;margin-left:4px}
.storage-alert{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0;padding:12px 14px;border:1px solid #fecdca;background:#fef3f2;color:#912018;border-radius:12px;font-size:12.5px}
.storage-alert[hidden]{display:none}
.storage-alert strong{color:#b42318}
.storage-alert .btn{margin-left:auto}
.toast{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:60;max-width:min(560px,92vw);padding:12px 16px;border-radius:12px;background:#101828;color:#fff;font-size:13px;font-weight:600;box-shadow:0 10px 28px rgba(16,24,40,.25)}
.toast[hidden]{display:none}
.toast.ok{background:#067647}
.toast.warn{background:#b54708}
.toast.err{background:#b42318}
.sum-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px}
.sum-card{border:1px solid #e4e7ec;border-radius:12px;padding:12px 14px;background:#f9fafb}
.sum-card .sc-title{margin:0;font-size:12px;font-weight:700;color:#475467}
.sum-card .sc-value{margin:4px 0 2px;font-size:20px;font-weight:700}
.sum-card .sc-sub{margin:0;font-size:11.5px;color:#667085}
.sub-h{margin:14px 0 8px;font-size:13px;color:#344054}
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
@media print{body{background:#fff}.top{background:#fff;color:#101828;padding:14px 0 10px;border-bottom:2px solid #101828}.top .eyebrow,.top .sub{color:#475467}.related-demos,.storage-alert,.toast{display:none!important}.panel,.card{box-shadow:none;border-color:#98a2b3;break-inside:avoid}main{padding:12px 0}.table-wrap{overflow:visible}}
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

  var state = { user: [], cat: "all", status: "all", q: "", bias: "all", sort: "date_desc", pendingConfirmId: null, lastDeleted: null };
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

  // ---------- v0.6 편향/결과 태그 · 정렬 ----------
  var BIAS_TAGS = [["overconfident", "과신"], ["underconfident", "과소확신"], ["costly", "놓친 기회비용"], ["overdue", "검토 지연"], ["highconf", "고확신"]];
  var BIAS_LABEL = {};
  BIAS_TAGS.forEach(function (t) { BIAS_LABEL[t[0]] = t[1]; });
  function biasTags(d) {
    var tags = [], status = d.outcome_status, conf = +d.confidence_pct || 0;
    var scored = isScored(d);
    if (scored && conf >= 70 && OUTCOME_SCORE[status] < 1.0) tags.push("overconfident");
    if (scored && conf <= 50 && status === "hit") tags.push("underconfident");
    if ((status === "miss" || status === "partial") && (+d.opportunity_cost || 0) > 0) tags.push("costly");
    if (status === "pending" && d.review_date && d.review_date < AS_OF) tags.push("overdue");
    if (conf >= 85) tags.push("highconf");
    return tags;
  }
  function sortedDecisions(rows) {
    var out = rows.slice();
    function cmpDate(a, b) { return a.date < b.date ? -1 : (a.date > b.date ? 1 : (a.id < b.id ? -1 : (a.id > b.id ? 1 : 0))); }
    if (state.sort === "date_asc") {
      out.sort(cmpDate);
    } else if (state.sort === "conf_desc") {
      out.sort(function (a, b) { return (b.confidence_pct - a.confidence_pct) || -cmpDate(a, b); });
    } else if (state.sort === "conf_asc") {
      out.sort(function (a, b) { return (a.confidence_pct - b.confidence_pct) || -cmpDate(a, b); });
    } else {
      out.sort(function (a, b) { return -cmpDate(a, b); });
    }
    return out;
  }
  function pad2(n) { return n < 10 ? "0" + n : String(n); }
  function isValidDate(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    if (!m) return false;
    var d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
    return d.getUTCFullYear() === +m[1] && d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3];
  }

  // ---------- localStorage (v0.7: 저장 실패·용량 초과 안전 안내) ----------
  var storageIssue = null;
  var toastTimer = null;
  function showToast(text, cls, ms) {
    var el = $("toast");
    if (!el) return;
    el.textContent = text;
    el.className = "toast" + (cls ? " " + cls : "");
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, ms || 6000);
  }
  function storageErrorKind(err) {
    if (!err) return "unknown";
    var name = err.name || "";
    var code = err.code;
    if (name === "QuotaExceededError" || name === "NS_ERROR_DOM_QUOTA_REACHED" || code === 22 || code === 1014) return "quota";
    if (name === "SecurityError" || code === 18) return "denied";
    return "unknown";
  }
  function storageIssueText(kind) {
    if (kind === "quota") return "브라우저 저장 공간(localStorage)이 가득 찼습니다 — 방금 바꾼 내 기록은 새로고침하면 사라질 수 있습니다. ‘JSONL 내보내기’로 먼저 백업한 뒤 ‘내 기록 전체 삭제’ 또는 ‘샘플 데이터 복원’으로 공간을 비워 주세요.";
    if (kind === "denied") return "이 브라우저에서는 localStorage를 사용할 수 없습니다 (시크릿 모드·저장 차단 등) — 새 기록은 이 탭을 닫을 때까지 이번 세션에만 유지됩니다. ‘JSONL 내보내기’로 백업해 두세요.";
    return "localStorage 저장에 실패했습니다 — 새 기록이 이번 세션에만 유지될 수 있습니다. ‘JSONL 내보내기’로 백업해 두세요.";
  }
  function updateStorageAlert() {
    var box = $("storageAlert");
    if (!box) return;
    if (storageIssue) {
      var txt = $("storageAlertText");
      if (txt) txt.textContent = storageIssueText(storageIssue);
      box.hidden = false;
    } else {
      box.hidden = true;
    }
  }
  function flagStorageIssue(kind) {
    storageIssue = kind || "unknown";
    storageOk = false;
    updateStorageAlert();
  }
  function loadUser() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      var arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return [];
      storageOk = true;
      return arr.filter(function (d) { return d && typeof d === "object" && d.id && d.outcome_status; });
    } catch (err) { flagStorageIssue(storageErrorKind(err)); return []; }
  }
  function saveUser() {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state.user));
      storageOk = true;
      if (storageIssue) { storageIssue = null; updateStorageAlert(); }
      return true;
    } catch (err) { flagStorageIssue(storageErrorKind(err)); return false; }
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

    // v0.6 편향 태그 필터 칩 (클릭한 태그만, 다시 클릭하면 전체)
    var bcounts = {};
    BIAS_TAGS.forEach(function (t) { bcounts[t[0]] = 0; });
    decisions.forEach(function (d) { biasTags(d).forEach(function (t) { bcounts[t] += 1; }); });
    var biasHtml = '<span class="tb-label">편향 태그</span>' +
      '<button type="button" class="filter-btn' + (state.bias === "all" ? " active" : "") + '" data-group="bias" data-value="all" data-bias="all" aria-pressed="' + (state.bias === "all") + '">전체</button>';
    BIAS_TAGS.forEach(function (t) {
      biasHtml += '<button type="button" class="filter-btn' + (state.bias === t[0] ? " active" : "") + '" data-group="bias" data-value="' + t[0] + '" data-bias="' + t[0] + '" aria-pressed="' + (state.bias === t[0]) + '">' + esc(t[1]) + " (" + bcounts[t[0]] + ")</button>";
    });
    $("biasFilters").innerHTML = biasHtml;

    // v0.7: 분야별 · 편향 태그별 집계 요약 카드
    $("catSummaryCards").innerHTML = a.categories.map(function (c) {
      var acc = c.n_scored ? c.accuracy.toFixed(1) + "%" : "—";
      var gap = c.n_scored ? ((c.gap >= 0 ? "+" : "") + c.gap.toFixed(1) + "%p") : "—";
      return '<div class="sum-card" data-sum-cat="' + esc(c.key) + '"><p class="sc-title">' + esc(c.label) + '</p>' +
        '<p class="sc-value">' + c.n_total + '건</p>' +
        '<p class="sc-sub">평가 ' + c.n_scored + ' · 적중률 ' + acc + ' · 과신 갭 ' + gap + '</p>' +
        '<p class="sc-sub">놓친 기회비용 ' + esc(wonKrw(c.missed_cost)) + ' · 대기 ' + c.pending + '건</p></div>';
    }).join("");
    $("biasSummaryCards").innerHTML = BIAS_TAGS.map(function (t) {
      var n = bcounts[t[0]] || 0;
      var share = decisions.length ? (n / decisions.length * 100) : 0;
      return '<div class="sum-card bias" data-sum-bias="' + t[0] + '"><p class="sc-title">' + esc(t[1]) +
        ' <span class="bias-tag ' + t[0] + '">' + esc(t[1]) + '</span></p><p class="sc-value">' + n + '건</p>' +
        '<p class="sc-sub">전체 결정의 ' + share.toFixed(1) + '%</p></div>';
    }).join("");

    // audit log rows (필터 + 정렬 + 사용자 기록 표시 + 1회성 삭제 확인 버튼)
    var q = state.q.trim().toLowerCase();
    var shown = 0;
    var rowsHtml = sortedDecisions(decisions).map(function (d) {
      var tags = biasTags(d);
      var okCat = state.cat === "all" || d.category === state.cat;
      var okSt = state.status === "all" || d.outcome_status === state.status;
      var okBias = state.bias === "all" || tags.indexOf(state.bias) !== -1;
      var text = (d.id + " " + d.hypothesis + " " + (d.actual_result || "") + " " +
        tags.map(function (t) { return BIAS_LABEL[t]; }).join(" ")).toLowerCase();
      var okQ = !q || text.indexOf(q) !== -1;
      var show = okCat && okSt && okBias && okQ;
      if (show) shown++;
      var isUser = !!d._user;
      var del = "—";
      if (isUser) {
        if (state.pendingConfirmId === d.id) {
          del = "<button type='button' class='row-del confirm' data-id='" + esc(d.id) + "'>정말 삭제?</button>" +
            "<button type='button' class='row-del-cancel' data-id='" + esc(d.id) + "'>취소</button>";
        } else {
          del = "<button type='button' class='row-del' data-id='" + esc(d.id) + "' title='내 기록 삭제'>삭제</button>";
        }
      }
      var tagBadges = tags.map(function (t) { return "<span class='bias-tag " + t + "'>" + esc(BIAS_LABEL[t]) + "</span>"; }).join(" ");
      return "<tr data-cat='" + esc(d.category) + "' data-status='" + esc(d.outcome_status) + "' data-bias='" + esc(tags.join(" ")) + "'" + (show ? "" : " style='display:none'") + ">" +
        "<td class='nowrap'><strong>" + esc(d.id) + "</strong>" + (isUser ? " <span class='pill user'>내 기록</span>" : "") + "</td>" +
        "<td class='nowrap'>" + esc(d.date) + "</td>" +
        "<td class='nowrap'>" + esc(CATEGORY_LABEL[d.category] || d.category) + "</td>" +
        "<td>" + esc(d.hypothesis) + "</td>" +
        "<td class='amount'>" + d.confidence_pct + "%</td>" +
        "<td class='nowrap'><span class='pill " + esc(d.outcome_status) + "'>" + esc(OUTCOME_LABEL[d.outcome_status]) + "</span></td>" +
        "<td>" + esc(d.actual_result || "—") + "</td>" +
        "<td class='amount'>" + d.opportunity_cost.toLocaleString("ko-KR") + "원</td>" +
        "<td class='nowrap'>" + esc(d.review_date) + "</td>" +
        "<td>" + (tagBadges || "—") + "</td>" +
        "<td class='nowrap'>" + del + "</td></tr>";
    }).join("");
    $("logBody").innerHTML = shown ? rowsHtml
      : "<tr class='empty-row'><td colspan='11'>조건에 맞는 결정이 없습니다 — 필터·검색을 바꾸거나 <button type='button' class='link-btn' id='clearFiltersBtn'>필터 초기화</button> 를 눌러 주세요.</td></tr>";
    $("logCount").textContent = shown + " / " + decisions.length + "건 표시";
    $("userCount").textContent = state.user.length + "건";

    // 정렬 select · 되돌리기 바
    var sortSel = $("logSort");
    if (sortSel) sortSel.value = state.sort;
    var undoBar = $("undoBar");
    if (undoBar) {
      if (state.lastDeleted) {
        undoBar.hidden = false;
        var utext = $("undoText");
        if (utext) utext.textContent = "삭제됨: " + state.lastDeleted.entry.id + " — 되돌리기할 수 있습니다.";
      } else {
        undoBar.hidden = true;
      }
    }

    // 필터 버튼 active 상태
    document.querySelectorAll(".filter-btn").forEach(function (b) {
      var g = b.getAttribute("data-group"), v = b.getAttribute("data-value");
      b.classList.toggle("active", (g === "cat" && v === state.cat) || (g === "status" && v === state.status) ||
        (g === "bias" && v === state.bias));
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

  // ---------- v0.7: JSONL 가져오기 사전 검증 (오류 1건이라도 있으면 아무것도 추가하지 않는다) ----------
  var IMPORT_FIELDS = ["id", "date", "category", "hypothesis", "confidence_pct", "opportunity_cost", "outcome_status", "review_date"];
  function validateImportLines(text, existingIds) {
    var lines = String(text).split(/\r?\n/);
    var valid = [], duplicates = [], errors = [], seen = {}, total = 0;
    Object.keys(existingIds || {}).forEach(function (k) { seen[k] = true; });
    lines.forEach(function (raw, idx) {
      var line = raw.trim();
      if (!line) return;
      total++;
      var lineNo = idx + 1;
      function err(msg) { errors.push({ line: lineNo, message: msg }); }
      var obj;
      try { obj = JSON.parse(line); }
      catch (e) { err("JSON 파싱 오류"); return; }
      if (!obj || typeof obj !== "object" || Array.isArray(obj)) { err("JSON 객체가 아닙니다"); return; }
      var missing = IMPORT_FIELDS.filter(function (k) { return !(k in obj); });
      if (missing.length) { err("필드 누락: " + missing.join(", ")); return; }
      var id = String(obj.id === null || obj.id === undefined ? "" : obj.id).trim();
      if (!id) { err("id가 비어 있습니다"); return; }
      if (!isValidDate(String(obj.date)) || !isValidDate(String(obj.review_date))) { err("날짜 오류 (YYYY-MM-DD)"); return; }
      var conf = Number(obj.confidence_pct);
      if (obj.confidence_pct === "" || obj.confidence_pct === null || !isFinite(conf) || Math.floor(conf) !== conf || conf < 0 || conf > 100) {
        err("confidence_pct 오류 (0~100 정수)"); return;
      }
      var opp = Number(obj.opportunity_cost);
      if (obj.opportunity_cost === "" || obj.opportunity_cost === null || !isFinite(opp) || Math.floor(opp) !== opp || opp < 0) {
        err("opportunity_cost 오류 (0 이상 정수)"); return;
      }
      var outcome = String(obj.outcome_status).toLowerCase();
      if (OUTCOME_LABEL[outcome] === undefined) { err("outcome_status 오류 (hit/partial/miss/pending)"); return; }
      if (typeof obj.hypothesis !== "string" || !obj.hypothesis.trim()) { err("hypothesis가 비어 있습니다"); return; }
      if (seen[id]) { duplicates.push(id); return; }
      seen[id] = true;
      valid.push({
        id: id, date: String(obj.date), category: String(obj.category), hypothesis: String(obj.hypothesis),
        confidence_pct: conf, opportunity_cost: opp, outcome_status: outcome,
        actual_result: String(obj.actual_result || ""), review_date: String(obj.review_date), _user: true
      });
    });
    return { total: total, valid: valid, duplicates: duplicates, errors: errors };
  }

  function importJsonl(text, fileName) {
    try {
      var existing = {};
      baseDecisions.concat(state.user).forEach(function (d) { existing[d.id] = true; });
      var report = validateImportLines(text, existing);
      if (report.errors.length) {
        var shown = report.errors.slice(0, 5).map(function (e) { return e.line + "행 " + e.message; }).join(" / ");
        var emsg = "가져오기 중단: " + report.errors.length + "건 오류 — 아무것도 추가하지 않았습니다 (" + shown + (report.errors.length > 5 ? " …" : "") + ") — " + fileName;
        setMsg(emsg, "err");
        showToast("JSONL 가져오기 중단 — 오류 " + report.errors.length + "건 · 추가 0건", "err");
        return;
      }
      report.valid.forEach(function (d) { state.user.push(d); });
      if (report.valid.length) saveUser();
      render();
      var dupText = report.duplicates.length ? "" + report.duplicates.length + "건 중복 건너뜀" : "중복 0건";
      var msg = "가져오기 완료: 추가 " + report.valid.length + "건 · " + dupText + " · 오류 0건 — " + fileName;
      setMsg(msg, report.valid.length ? "ok" : "");
      showToast("JSONL 가져오기 — 추가 " + report.valid.length + "건 · 중복 건너뜀 " + report.duplicates.length + "건 · 오류 0건", report.valid.length ? "ok" : "warn");
      if (!storageOk) setMsg(msg + " (localStorage 저장 실패 — 아래 안내 참고: 이번 세션에만 유지됩니다)", "err");
    } catch (err) {
      setMsg("가져오기 오류: " + (err && err.message ? err.message : err), "err");
      showToast("JSONL 가져오기 실패", "err");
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
    state.bias = "all";
    state.pendingConfirmId = null;
    state.lastDeleted = null;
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
    var clearBtn = ev.target.closest ? ev.target.closest("button#clearFiltersBtn") : null;
    if (clearBtn) {
      state.cat = "all"; state.status = "all"; state.q = ""; state.bias = "all";
      if ($("logSearch")) $("logSearch").value = "";
      render();
      return;
    }
    var cancelBtn = ev.target.closest ? ev.target.closest("button.row-del-cancel") : null;
    if (cancelBtn) { state.pendingConfirmId = null; render(); return; }
    var btn = ev.target.closest ? ev.target.closest("button.row-del") : null;
    if (!btn) return;
    var id = btn.getAttribute("data-id");
    if (state.pendingConfirmId !== id) { state.pendingConfirmId = id; render(); return; }
    var idx = -1;
    for (var i = 0; i < state.user.length; i++) if (state.user[i].id === id) { idx = i; break; }
    if (idx === -1) { state.pendingConfirmId = null; render(); return; }
    var entry = state.user[idx];
    state.user.splice(idx, 1);
    state.pendingConfirmId = null;
    state.lastDeleted = { entry: entry, index: idx };
    saveUser();
    render();
    setMsg("삭제됨: " + id + " — 아래 ‘되돌리기’ 버튼으로 복구할 수 있습니다.", "");
  });

  // ---------- v0.6 되돌리기(Undo) · 편향 태그 필터 · 정렬 ----------
  var undoBtn = $("undoBtn");
  if (undoBtn) undoBtn.addEventListener("click", function () {
    if (!state.lastDeleted) return;
    var pos = Math.max(0, Math.min(state.lastDeleted.index, state.user.length));
    state.user.splice(pos, 0, state.lastDeleted.entry);
    var id = state.lastDeleted.entry.id;
    state.lastDeleted = null;
    saveUser();
    render();
    setMsg("되돌렸습니다: " + id + " — 다시 내 기록에 복원했습니다.", "ok");
  });
  var undoDismiss = $("undoDismiss");
  if (undoDismiss) undoDismiss.addEventListener("click", function () {
    state.lastDeleted = null;
    render();
  });
  var biasFiltersEl = $("biasFilters");
  if (biasFiltersEl) biasFiltersEl.addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest(".filter-btn") : null;
    if (!btn) return;
    var val = btn.getAttribute("data-bias") || "all";
    state.bias = (val !== "all" && state.bias === val) ? "all" : val;
    render();
  });
  var logSortEl = $("logSort");
  if (logSortEl) logSortEl.addEventListener("change", function () {
    state.sort = logSortEl.value || "date_desc";
    render();
  });

  // ---------- 초기화 ----------
  var storageAlertClose = $("storageAlertClose");
  if (storageAlertClose) storageAlertClose.addEventListener("click", function () {
    storageIssue = null;
    updateStorageAlert();
  });
  state.user = loadUser();
  updateStorageAlert();
  if (!storageOk) setMsg(storageIssue === "quota"
    ? "localStorage 저장 공간이 가득 차 내 기록을 불러오지 못했습니다 — 아래 안내를 확인하세요."
    : "이 브라우저에서는 localStorage를 사용할 수 없어, 새 결정은 이번 세션 동안만 유지됩니다.", "err");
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
        tags = bias_tags(d, a["as_of"])
        badges = " ".join(f"<span class='bias-tag {t}'>{esc(BIAS_LABEL[t])}</span>" for t in tags) or "—"
        log_rows.append(
            f"<tr data-cat='{esc(d['category'])}' data-status='{esc(d['outcome_status'])}' data-bias='{esc(' '.join(tags))}'>"
            f"<td class='nowrap'><strong>{esc(d['id'])}</strong></td>"
            f"<td class='nowrap'>{esc(d['date'])}</td>"
            f"<td class='nowrap'>{esc(CATEGORY_LABEL.get(d['category'], d['category']))}</td>"
            f"<td>{esc(d['hypothesis'])}</td>"
            f"<td class='amount'>{d['confidence_pct']}%</td>"
            f"<td class='nowrap'><span class='pill {esc(d['outcome_status'])}'>{esc(OUTCOME_LABEL[d['outcome_status']])}</span></td>"
            f"<td>{esc(d['actual_result'] or '—')}</td>"
            f"<td class='amount'>{d['opportunity_cost']:,}원</td>"
            f"<td class='nowrap'>{esc(d['review_date'])}</td>"
            f"<td>{badges}</td>"
            "<td class='nowrap'>—</td>"
            "</tr>"
        )

    bcounts = bias_counts(decisions, a["as_of"])
    bias_buttons = (
        "<span class='tb-label'>편향 태그</span>"
        "<button type='button' class='filter-btn active' data-group='bias' data-value='all' data-bias='all' aria-pressed='true'>전체</button>"
        + "".join(
            f"<button type='button' class='filter-btn' data-group='bias' data-value='{k}' data-bias='{k}' aria-pressed='false'>{esc(label)} ({bcounts[k]})</button>"
            for k, label in BIAS_TAGS
        )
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

    # v0.7: 분야 · 편향 태그별 집계 요약 카드 (JS render() 와 같은 마크업)
    cat_cards = []
    for c in a["categories"]:
        acc = f"{c['accuracy']:.1f}%" if c["n_scored"] else "—"
        gap = f"{c['gap']:+.1f}%p" if c["n_scored"] else "—"
        cat_cards.append(
            f'<div class="sum-card" data-sum-cat="{esc(c["key"])}"><p class="sc-title">{esc(c["label"])}</p>'
            f'<p class="sc-value">{c["n_total"]}건</p>'
            f'<p class="sc-sub">평가 {c["n_scored"]} · 적중률 {acc} · 과신 갭 {gap}</p>'
            f'<p class="sc-sub">놓친 기회비용 {esc(fmt_won_krw(c["missed_cost"]))} · 대기 {c["pending"]}건</p></div>'
        )
    cat_summary_cards = "".join(cat_cards)
    bias_cards = []
    for b in bias_summary_items(decisions, a["as_of"]):
        bias_cards.append(
            f'<div class="sum-card bias" data-sum-bias="{esc(b["key"])}"><p class="sc-title">{esc(b["label"])} '
            f'<span class="bias-tag {esc(b["key"])}">{esc(b["label"])}</span></p>'
            f'<p class="sc-value">{b["count"]}건</p>'
            f'<p class="sc-sub">전체 결정의 {b["share"]:.1f}%</p></div>'
        )
    bias_summary_cards = "".join(bias_cards)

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
    <p class="eyebrow">Cognitive Ledger — Decision Audit Trail · v0.7</p>
    <h1>의사결정 감사로그 · 인지편향 리포트 <span class="tag">샘플 데이터</span></h1>
    <p class="sub">기준일 {esc(a['as_of'].isoformat())} · 결정 {a['n_total']}건 (평가 완료 {a['n_scored']} · 대기 {a['n_pending']}) · 합성(synthetic) 의사결정 기록</p>
  </div>
</header>
<main class="wrap">
<div class="storage-alert" id="storageAlert" role="alert" hidden>
  <strong>저장 공간 안내</strong>
  <span id="storageAlertText"></span>
  <button type="button" class="btn" id="storageAlertClose">닫기</button>
</div>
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
  <section class="panel" id="summaryPanel">
    <h2>분야 · 편향 태그별 집계 요약 카드</h2>
    <h3 class="sub-h">분야별</h3>
    <div class="sum-cards" id="catSummaryCards">{cat_summary_cards}</div>
    <h3 class="sub-h">편향 태그별</h3>
    <div class="sum-cards" id="biasSummaryCards">{bias_summary_cards}</div>
    <p class="note">편향 태그는 한 결정에 여러 개 붙을 수 있어 비율 합이 100%를 넘을 수 있습니다. 내 기록을 추가·삭제·가져오기하면 카드도 즉시 다시 계산됩니다.</p>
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
      <input id="logSearch" class="search" type="search" placeholder="가설·결과·ID·태그 검색…" aria-label="의사결정 검색">
      <select id="logSort" class="sort-select" aria-label="의사결정 목록 정렬">
        <option value="date_desc">최신순</option>
        <option value="date_asc">오래된순</option>
        <option value="conf_desc">확신도 높은순</option>
        <option value="conf_asc">확신도 낮은순</option>
      </select>
      <span id="logCount" class="count"></span>
    </div>
    <div class="filter-group bias-group" id="biasFilters" role="group" aria-label="편향 태그 필터">{bias_buttons}</div>
    <div class="undo-bar" id="undoBar" role="status" aria-live="polite" hidden>
      <span id="undoText"></span>
      <button type="button" class="btn" id="undoBtn">되돌리기</button>
      <button type="button" class="btn ghost" id="undoDismiss">닫기</button>
    </div>
    <div class="table-wrap">
      <table id="logTable">
        <thead><tr>
          <th>ID</th><th>날짜</th><th>분야</th><th>가설(Hypothesis)</th><th class="amount">확신도</th>
          <th>결과</th><th>실제 결과</th><th class="amount">기회비용</th><th>검토일</th><th>편향 태그</th><th>관리</th>
        </tr></thead>
        <tbody id="logBody">{''.join(log_rows)}</tbody>
      </table>
    </div>
  </section>
  {related_demos_nav("cognitive-ledger")}
  <footer>
    <p>이 리포트는 <code>scripts/audit_decisions.py</code> 가 <code>data/sample_decisions.jsonl</code> 로부터 자동 생성했습니다(표준 라이브러리만 사용, 외부 요청 없음). 데이터는 합성 샘플입니다. 투자·법률 조언이 아닙니다. <strong>편향 태그</strong>는 확신도·결과·기회비용에서 자동으로 붙는 필터용 라벨이며, <strong>내 기록 삭제</strong>는 한 번 더 확인한 뒤 되돌리기(Undo)로 복구할 수 있습니다.</p>
  </footer>
</main>
<script id="initialDecisions" type="application/json">{payload}</script>
<div class="toast" id="toast" role="status" aria-live="polite" hidden></div>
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
