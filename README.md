# cognitive-ledger

> **Audit-trail engine for personal & investment decisions** — 가설(hypothesis) · 확신도(confidence) · 인지편향(bias)을 기록하고 감사하는 원본(original) 오픈소스 도구

[![Demo](https://img.shields.io/badge/demo-GitHub%20Pages-0d9488)](https://leeyoungjin-git.github.io/cognitive-ledger/)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Dependencies](https://img.shields.io/badge/dependencies-none-12b76a)
![Tests](https://img.shields.io/badge/tests-unittest%2029%20passing-12b76a)

**라이브 데모** → <https://leeyoungjin-git.github.io/cognitive-ledger/>
*(GitHub Pages — `main` 브랜치 `/docs` 폴더에서 자동 배포. `python3 scripts/audit_decisions.py` 로 `docs/index.html` 을 다시 만들고 커밋하면 사이트에 반영됩니다.)*

### v0.3 — 브라우저에서 직접 기록하는 감사로그

| 기능 | 설명 |
|---|---|
| **새 결정 기록 폼** | 날짜·분야·가설·확신도·기회비용·결과·검토일을 입력하면 **localStorage**에 저장되고 Brier score · 과신 갭 · 보정 곡선 · 분야별 표 · 감사로그가 즉시 다시 계산 |
| **JSONL 내보내기 / 가져오기** | 내 기록을 `.jsonl`로 내려받아 `data/` 에 그대로 추가해 커밋하거나, 기존 JSONL을 가져와 합치기 (중복 ID 건너뜀·필드 검증) |
| **내 기록 관리** | 감사로그에서 행 단위 삭제 / 전체 삭제, 필터·검색과 연동 |
| **테스트** | `python3 -m unittest discover -s tests` — 19개 테스트 (기존 15 + v0.3 인터랙티브 3 + v0.4 CSV·관련 데모 1) |

### v0.4 — CSV 내보내기 + Related Open-Source Demos

| 기능 | 설명 |
|---|---|
| **CSV 내보내기** | `CSV 내보내기` 버튼으로 같은 레코드를 UTF-8 BOM CSV로 내려받아 Excel·Google Sheets에서 바로 열기 (쉼표·따옴표·줄바꿈 자동 이스케이프) |
| **Related Open-Source Demos 바닥글** | 같은 시리즈의 공개 데모 6종 상호 링크 (현재 페이지는 `aria-current` 로 표시) |
| **모바일 보정** | ≤480px 폭에서 검색 입력·제목·카드 크기를 조정해 가로 스크롤이 없습니다 |

### v0.5 — 샘플 데이터 복원

| 기능 | 설명 |
|---|---|
| **샘플 데이터 복원 버튼** | `샘플 데이터 복원` 을 누르면 localStorage에 쌓인 내 기록을 지우고 필터·검색을 초기화해 쇼케이스 데이터셋으로 한 번에 되돌아갑니다. localStorage를 직접 고치거나 지운 뒤에도 바로 원본 데모 상태로 돌아갈 수 있습니다 |
| **테스트** | `python3 -m unittest discover -s tests` — 20개 테스트 (v0.5 복원 버튼 1개 포함) |

### v0.6 — 편향 태그 필터 · 정렬 · 빈 상태 · 삭제 되돌리기

| 기능 | 설명 |
|---|---|
| **편향/결과 태그 필터** | 각 결정에 확신도·결과·기회비용에서 자동으로 붙는 태그(과신 · 과소확신 · 놓친 기회비용 · 검토 지연 · 고확신)를 표시하고, `편향 태그` 칩으로 해당 태그만 거릅니다. 검색어에도 태그 이름이 포함됩니다 |
| **의사결정 목록 정렬** | `최신순` / `오래된순` / `확신도 높은순` / `확신도 낮은순` 선택(**`#logSort`**) |
| **빈 상태 안내** | 필터 결과가 0건이면 안내 문구와 `필터 초기화` 버튼을 보여 줍니다 |
| **삭제 1회성 확인 + 되돌리기** | 내 기록의 `삭제`를 누르면 먼저 `정말 삭제?` 로 한 번 더 확인하고, 삭제 후에는 `되돌리기` 바(**`#undoBar`**)에서 복구할 수 있습니다 |
| **테스트** | `python3 -m unittest discover -s tests` — 25개 테스트 (v0.6 편향 태그·정렬·빈 상태·되돌리기 5개 포함) |

### v0.7 — JSONL 가져오기 사전 검증 · 요약 토스트 · 분야/편향 태그 요약 카드 · 저장 공간 안내

| 기능 | 설명 |
|---|---|
| **JSONL 가져오기 사전 검증** | `JSONL 가져오기`가 파일 전체를 먼저 검사합니다(JSON 형식 · 필수 필드 · ID · 날짜 · 확신도 0~100 정수 · 기회비용 0 이상 정수 · 결과 상태 · 가설). 오류가 1건이라도 있으면 **아무것도 추가하지 않고** 오류 행 번호와 사유를 보여 줍니다 |
| **중복 ID 방지** | 샘플 데이터 · 내 기록 · 같은 파일 안에서 이미 나온 ID는 건너뛰고 건수를 알려 줍니다(중복 건너뜀 N건) |
| **건수 요약 토스트** | 가져오기 결과를 화면 아래 토스트(`#toast`)로 `추가 N건 · 중복 건너뜀 M건 · 오류 0건` 요약으로 표시합니다 |
| **분야 · 편향 태그별 집계 요약 카드** | 분야별 카드(전체 건수 · 평가 건수 · 적중률 · 과신 갭 · 놓친 기회비용 · 대기)와 편향 태그별 카드(건수 · 전체 결정 대비 비율)를 새 패널에 표시합니다. 내 기록을 바꾸면 즉시 다시 계산됩니다 |
| **localStorage 저장 실패/용량 초과 안내** | 저장 공간이 가득 차거나(QuotaExceededError) localStorage를 쓸 수 없을 때(시크릿 모드 등) 상단 안내 배너(`#storageAlert`)에 백업(`JSONL 내보내기`)·정리(`내 기록 전체 삭제`/`샘플 데이터 복원`) 방법을 안전하게 안내합니다 |
| **테스트** | `python3 -m unittest discover -s tests` — 29개 테스트 (v0.7 사전 검증·요약 카드·저장 안내 4개 포함) |

---

## 아이디어 — 내부통제의 "감사 추적(Audit Trail)"을 개인 의사결정에

재무보고 내부통제(ICFR)는 모든 처리를 **근거·승인·사후 검토**로 추적합니다.
그런데 정작 우리의 투자·사업·커리어·학습 결정은 이렇게 남지 않습니다.

> "그때 내가 그렇게 판단한 이유가 뭐였지? 얼마나 확신했었지? 결과는 어땠지?"

`cognitive-ledger` 는 의사결정 1건을 **JSON 한 줄(JSONL)** 로 남기고,
나중에 **예측의 정확성(calibration)** 과 **편향(bias)** 을 감사합니다.

### 무엇을 계산하나요?

| 지표 | 정의 | 읽는 법 |
|---|---|---|
| **Brier Score** | 평균((확신도 − 실제 결과)²) — 적중 1 · 부분 적중 0.5 · 빗나감 0 | 0에 가까울수록 예측이 정확. `<0.10` 우수, `<0.20` 양호, `<0.25` 보통 |
| **과신 갭 (Overconfidence Gap)** | 평균 확신도 − 실제 적중률 | `+`면 과신, `−`면 과소. ±5%p 안이면 양호 |
| **Calibration Buckets** | 확신도 구간 `0–50 / 50–70 / 70–85 / 85–100%` 별 결정 수·평균 확신도·실제 적중률·갭 | 각 구간에서 "확신도 ≈ 적중률"이면 보정이 잘 된 것 |
| **분야별 정확도** | 투자·사업·커리어·학습 별 확신도·적중률·갭·Brier·기회비용 | 어느 영역에서 특히 과신하는지 |
| **Missed Opportunity-Cost Review** | 적중하지 못한 결정(빗나감·부분 적중)을 기회비용 내림차순으로 정리 | "무엇이 빗나갔고, 그 대가는 얼마였나" |
| **검토 기한 경과 알림** | 평가 대기(pending) 중 검토일이 지난 결정 | 결과를 기록할 때가 된 결정 |

- 리포트: 요약 카드 + **인라인 SVG 보정 곡선(calibration curve)** + 구간별 표 + 분야별 표 +
  놓친 기회비용 리뷰 + **필터·검색 가능한 의사결정 감사로그 테이블**
- 산출물은 외부 CSS·JS·폰트 요청이 없는 **단일 HTML**(`docs/index.html`)입니다.

---

## 빠른 시작

```bash
# 1) 샘플 데이터(15건)로 즉시 실행 — 표준 라이브러리만 사용
python3 scripts/audit_decisions.py --as-of 2026-12-23

# 2) 경로 지정 + 기준일 지정
python3 scripts/audit_decisions.py \
  --input data/sample_decisions.jsonl \
  --output docs/index.html \
  --as-of 2026-12-23

# 3) 단위 테스트
python3 -m unittest discover -s tests -v
```

실행 결과(샘플, 기준일 2026-12-23):

```text
입력: sample_decisions.jsonl | 결정 15건 (평가 완료 13 · 대기 2) | 기준일 2026-12-23
평균 확신도 66.5% | 실제 적중률 50.0% | 과신 갭 +16.5%p
Brier score 0.198 (양호 (<0.20)) | 기회비용 합계 5,800,000원 | 놓친 기회비용 3,020,000원

[보정(Calibration) 버킷]
  구간           결정      평균 확신도      실제 적중률         갭
  0–50%          1        45.0%        0.0%    +45.0%p
  50–70%         6        58.3%       33.3%    +25.0%p
  70–85%         4        73.5%       87.5%    -14.0%p
  85–100%        2        87.5%       50.0%    +37.5%p
...
```

- 종료코드: `0` 정상, `2` 입력·필드 오류 (몇 번째 줄, 어떤 필드인지 stderr에 출력)

---

## 입력 스키마 (`data/sample_decisions.jsonl`)

의사결정 1건 = JSON 1줄. 모든 필드가 필수입니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `id` | string | 결정 ID (예: `CL-2026-001`) |
| `date` | `YYYY-MM-DD` | 결정한 날짜 |
| `category` | string | `investment` / `business` / `career` / `learning` (그 외 라벨도 허용) |
| `hypothesis` | string | 검증 가능한 가설 ("~하면 ~할 것이다") |
| `confidence_pct` | int 0–100 | 그때의 확신도(%) |
| `opportunity_cost` | int ≥ 0 | 다른 선택을 포기한 비용 추정(원) |
| `outcome_status` | string | `hit` / `partial` / `miss` / `pending` |
| `actual_result` | string | 실제로 일어난 일 (평가 대기면 빈 문자열) |
| `review_date` | `YYYY-MM-DD` | 결과를 검토할 날짜 |

```json
{"id":"CL-2026-001","date":"2026-01-15","category":"investment","hypothesis":"변동성이 커질 때 지수 ETF 분할매수 유지가 현금 대기보다 유리하다","confidence_pct":72,"opportunity_cost":450000,"outcome_status":"hit","actual_result":"6개월 후 지수 +9.4%, 분할매수 수익률 +6.1%","review_date":"2026-07-15"}
```

- 샘플 데이터 **15건**은 투자 4 · 사업 4 · 커리어 3 · 학습 4 로 구성된 **합성(synthetic)** 기록입니다.
  실존 거래·계좌·개인 정보는 없습니다.

---

## 프로젝트 구조

```text
cognitive-ledger/
├── data/
│   └── sample_decisions.jsonl    # 합성 의사결정 15건 (투자·사업·커리어·학습)
├── scripts/
│   └── audit_decisions.py        # 분석 + SVG 보정곡선 + HTML 리포트 (stdlib only)
├── tests/
│   └── test_audit.py             # 단위 테스트 15개 (unittest)
├── docs/
│   └── index.html                # 생성된 리포트 (GitHub Pages 루트)
├── .gitignore
└── README.md
```

---

## 테스트

```text
$ python3 -m unittest discover -s tests -v
...
Ran 29 tests in 0.011s

OK
```

검증 항목: 버킷 경계(0/50/70/85/100), JSONL 로딩·필드 검증, 평균 확신도/적중률/과신 갭,
Brier score 계산(알려진 값 0.14), 구간별 보정 집계, 분야별 집계, 놓친 기회비용 정렬,
검토 기한 경과 판정, HTML 산출물 요소, CLI 종료코드(오류 2 / 정상 0).

---

## 로드맵

- [ ] 다중 사용자/팀 모드: 결정 리뷰 회의(decision review)용 주간 요약
- [ ] `pending` 결정 자동 알림 (검토일 기준)
- [ ] 보정 곡선에 신뢰구간(표본 수 기반) 표시
- [ ] CSV 가져오기·Notion 내보내기 (CSV 내보내기는 v0.4에 추가)
- [ ] 다국어 UI(영어 라벨 병기)

---

## 관련 오픈소스 데모 (Related Open-Source Demos)

같은 시리즈의 무의존(zero-dependency) 공개 데모 6종입니다 — 모두 GitHub Pages에서 바로 열립니다.

| 데모 | 한 줄 소개 |
|---|---|
| [G2B·B2B KPI Dashboard](https://leeyoungjin-git.github.io/g2b-b2b-kpi-template/) | 주간 KPI·실적 대시보드 템플릿 |
| [ICFR Control Tester](https://leeyoungjin-git.github.io/icfr-control-tester/) | 전표 이상치·SoD 내부통제 테스트 |
| **Cognitive Ledger** (이 저장소) | 의사결정 감사로그·인지편향 분석 |
| [Personal Stress Engine](https://leeyoungjin-git.github.io/personal-stress-engine/) | 금리·환율·물가 → 현금흐름 스트레스 테스트 |
| [Sākṣin Motion Diff](https://leeyoungjin-git.github.io/saksin-motion-diff/) | 프라이버시 우선 모션 델타 라이브러리 |
| [Yoga Pose Check PoC](https://leeyoungjin-git.github.io/yoga-pose-check-poc/) | 온디바이스 요가 자세 각도 PoC |

---

## 주의 / 라이선스

- MIT License — [LICENSE](LICENSE)
- 이 도구는 기록·성찰 보조 도구이며 투자·법률·세무 조언이 아닙니다.
- 샘플 데이터는 전부 합성이며 실존 개인·기업 정보를 포함하지 않습니다.
