# 필케어 프론트엔드 구현 정리

약 처방전을 사진으로 찍으면 약별 운전 주의정보를 안내하는 반응형 웹 앱입니다.
빌드 도구 없이 순수 HTML + CSS + JavaScript(ES 모듈)로 만들었습니다.

## 1. 개요

- **규모**: JS 약 1,500줄(`js/`), CSS 약 300줄(`css/`)
- **레이아웃**: 모바일은 하단 탭, 900px 이상은 좌측 사이드바
- **라우팅**: 해시 라우터(`#/경로/인자`) 기반 SPA. 시작 전에는 메뉴를 숨기고, 화면 전환이 겹치면 마지막 요청만 반영
- **실행**

```bash
cd frontend
node dev-server.mjs
```

- 화면: http://localhost:5173
- `/api/*`는 백엔드(`http://localhost:8000`)로 프록시되어 CORS 설정이 필요 없음
- 주소 변경: `BACKEND=http://localhost:8000 PORT=5173 node dev-server.mjs`

## 2. 화면과 API (API 명세서 기준)

| 주소 | 화면 | 주요 API |
|---|---|---|
| `#/` | 시작 화면(로그인 / 로그인 없이 시작 / 회원가입), 업로드 홈 | `POST /ocr/prescriptions` |
| `#/scan` | 1차 확인(인식 결과 수정, 제품 선택)과 제출 | `PATCH /ocr/sessions/{id}/items`, `POST /analysis/driving-cautions`, `POST /guides/generate`, `GET /drugs/search` |
| `#/guide/:id` | 운전 주의정보(약별 DW-01~04 분류) | `GET /guides/{id}`, `POST /records` |
| `#/drug/:item_seq/:guide_id` | 약 상세(원문 키워드 강조, 복용법 카드) | `GET /drugs/{item_seq}` |
| `#/meds` | 내 약(저장한 기록) | `GET /records`, `DELETE /records/{id}` |
| `#/search/:이름` | 약 검색 | `GET /drugs/search` |
| `#/chat/:guide_id` | AI 상담, 답변 👍/👎 | `GET /chatbot/presets`, `POST /chatbot/messages`, `POST /chatbot/messages/{id}/feedback` |
| `#/consult/:guide_id` | 의료진 상담 질문지 | `POST /consultations/questions/generate`, `GET .../export` |
| `#/me` | 내 정보(생활정보) | `GET·PUT /drivers/profile` |
| `#/login`, `#/signup` | 로그인·회원가입 | `POST /accounts/login`, `POST /accounts/signup` |

## 3. 사용 흐름

```
홈(문서 종류 선택 + 사진 촬영·업로드)
 → 1차 확인(사진을 보며 인식 결과 수정, 처방 의료기관·처방일, 제품 선택)
 → 제출하기 (인식 결과 확정 → 운전 주의 분석 → 가이드 생성)
 → 운전 주의정보(처방 요약, 약별 DW 분류)
 → 약 상세(원문, 키워드 강조, 복용법 카드)
 → AI 상담 / 의료진 상담 질문지 / 복약 기록 저장
```

## 4. 파일 구조

```
frontend/
├── index.html          # 앱 틀, 아이콘 스프라이트
├── dev-server.mjs      # 개발 서버 + /api 프록시
├── css/                # tokens(색·간격) / base(레이아웃) / components
└── js/
    ├── main.js         # 해시 라우터, 메뉴
    ├── api.js          # 백엔드 호출은 전부 여기 (명세서 기준)
    ├── state.js        # 화면 간 임시 값(OCR 확인 데이터, 분석·가이드 결과) + 변환 함수
    ├── ui.js           # DOM 헬퍼, 배지, 준비중 안내
    ├── demo.js         # [임시] 데모 + 샘플 데이터 (삭제 가능)
    └── pages/          # landing, auth, home, scan, guide, drug, meds, search, chat, consult, me
```

## 5. 핵심 설계

### 인증
- 로그인하면 `access_token`을 탭의 sessionStorage에만 저장하고 `Authorization: Bearer ...`로 전송 (토큰 갱신 API가 없어 탭을 닫으면 로그아웃)
- "로그인 없이 바로 시작"은 임의의 `X-Session-Token`을 만들어 모든 요청에 첨부

### 오류 처리
`js/api.js`의 `NotReadyError` / `ApiError`로 구분합니다.

| 상황 | 표시 |
|---|---|
| 백엔드 꺼짐 / 프록시 502 | 🚧 준비중입니다. (백엔드 서버에 연결할 수 없습니다.) |
| 서버에 API 없음(404·405) | 🚧 준비중입니다. (서버에 이 API가 아직 구현되지 않았습니다.) |
| 서버 5xx | 🚧 준비중입니다. (서버 내부 오류, HTTP 500) |
| 입력 오류, 401, 409 | 준비중이 아닌 일반 오류 메시지 |

OCR이 준비되지 않아도 1차 확인 화면으로 넘어가 사진을 보며 직접 입력할 수 있습니다.

### 임시 데모
- 시작 화면의 "데모 계정으로 둘러보기" 버튼 또는 `?demo=1`로 서버 없이 가상 샘플 데이터로 모든 화면 확인 (`?demo=0`으로 끄기)
- **삭제 방법**: `js/demo.js` 파일 삭제 + `js/main.js` 맨 위 `import "./demo.js";` 한 줄 삭제

## 6. 디자인 원칙 (요구사항 정의서 기준)

- DW-01~04는 색 + 아이콘 + 글자를 함께 써서 색만으로 구분하지 않음
- '안전'을 뜻하는 초록색을 쓰지 않음. 주의문구가 없으면 "확인 필요"로 표시하고 안전하다는 뜻이 아님을 안내
- OCR 원문 / 공식 정보 / AI 설명 / 개인 처방 출처 라벨을 구분 표시, 공식 원문은 펼쳐 보기 및 키워드 강조
- 개인 처방 복용법과 제품 허가 용법을 따로 표시
- 읽지 못한 항목은 "미확인", 제품 후보가 여러 개면 선택 전 제출 불가
- 모든 주요 화면에 "운전 중 사용 금지, 정차 후 이용" 및 의료진 상담 안내

## 7. 미구현 / 주의사항

- **미구현**: 의약품 비교(`GET /drugs/compare`, P1), 음성 명령·TTS(2차), 관리자(`/admin/*`)
- **제외**: 가이드 좋아요/싫어요 피드백(사용하지 않기로 결정, 챗봇 답변 👍/👎만 있음)
- **백엔드 불일치**: 현재 로컬 백엔드(템플릿)는 `/auth/*`, `/users/*`이고 명세서는 `/accounts/*`. 백엔드가 명세서대로 바뀌어야 실제 로그인 가능
- **git**: `frontend/`는 아직 커밋 이력이 없는 untracked 상태
