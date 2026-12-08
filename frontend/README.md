# 필케어 프론트엔드

순수 HTML + CSS + JavaScript(ES 모듈)로 만든 반응형 웹 화면입니다. 빌드 도구가 필요 없습니다.
모바일은 하단 탭, 넓은 화면(900px 이상)은 좌측 사이드바로 바뀝니다.
기준 문서: 요구사항 정의서, **API 명세서(03_필케어_API명세서)**. 호출 형식은 모두 명세서를 따릅니다.

## 실행

```bash
cd frontend
node dev-server.mjs
```

- 화면: http://localhost:5173
- `/api/*` 요청은 백엔드(`http://localhost:8000`)로 전달됩니다. 같은 도메인처럼 동작하므로 CORS 설정이 필요 없습니다.
- 백엔드 주소 변경: `BACKEND=http://localhost:8000 PORT=5173 node dev-server.mjs`

## 사용 흐름

시작 화면: **로그인 / 로그인 없이 바로 시작 / 회원가입** (+ 임시 데모 버튼)

```
홈(문서 종류 선택 + 사진 촬영·업로드)
 → 1차 확인(사진을 보며 인식 결과 수정, 처방 의료기관·처방일, 제품 선택)
 → 제출하기 (인식 결과 확정 → 운전 주의 분석 → 가이드 생성)
 → 운전 주의정보(처방 요약, 약별 DW 분류) → 약 상세(원문, 키워드 강조, 복용법 카드)
 → AI 상담 / 의료진 상담 질문지 / 복약 기록 저장
```

| 주소 | 화면 | 사용하는 API |
|---|---|---|
| `#/` | 시작 화면 / 업로드 홈 | `POST /ocr/prescriptions` |
| `#/scan` | 1차 확인 → 제출 | `PATCH /ocr/sessions/{id}/items`, `POST /analysis/driving-cautions`, `POST /guides/generate`, `GET /drugs/search` |
| `#/guide/:id` | 운전 주의정보 | `GET /guides/{id}`, `POST /records` |
| `#/drug/:item_seq/:guide_id` | 약 상세 | `GET /drugs/{item_seq}` |
| `#/meds` | 내 약(저장한 기록) | `GET /records`, `DELETE /records/{id}` |
| `#/search/:이름` | 약 검색 | `GET /drugs/search` |
| `#/chat/:guide_id` | AI 상담 | `GET /chatbot/presets`, `POST /chatbot/messages`, `POST /chatbot/messages/{id}/feedback` |
| `#/consult/:guide_id` | 의료진 상담 질문지 | `POST /consultations/questions/generate`, `GET .../export` |
| `#/me` | 내 정보(생활정보) | `GET·PUT /drivers/profile` |
| `#/login`, `#/signup` | 로그인·회원가입 | `POST /accounts/login`, `POST /accounts/signup` |

아직 화면이 없는 것: 의약품 비교(`GET /drugs/compare`, P1), 음성 명령·TTS(2차), 관리자(`/admin/*`).
가이드 좋아요/싫어요 피드백은 사용하지 않기로 해서 만들지 않았습니다.(챗봇 답변 👍/👎는 있음)

## "준비중입니다" 처리

프론트엔드·API 영역 밖의 문제는 화면에서 **"🚧 준비중입니다. (구체적 원인)"** 으로 보여줍니다. (`js/api.js`의 `NotReadyError`)

| 상황 | 표시되는 원인 |
|---|---|
| 백엔드가 꺼져 있음 / 프록시 502 | 백엔드 서버에 연결할 수 없습니다. |
| 서버에 해당 API 없음(FastAPI 기본 404·405) | 서버에 이 API가 아직 구현되지 않았습니다. |
| 서버 5xx | 서버 내부 오류로 처리하지 못했습니다. (HTTP 500) DB 연결 등 서버 준비 상태를 확인해야 합니다. |

입력 오류, 401, 409 같은 **사용자가 고칠 수 있는 오류**는 준비중이 아니라 일반 오류 메시지로 보여줍니다.
OCR이 준비되지 않아도 사진을 올리면 1차 확인 화면으로 이어지고, 사진을 보면서 직접 입력할 수 있습니다.

## 임시 데모 (나중에 삭제용)

시작 화면의 **"데모 계정으로 둘러보기 (임시)"** 를 누르거나 주소에 `?demo=1`을 붙이면, 서버 없이 가상의 샘플 데이터로 모든 화면을 볼 수 있습니다. 끄려면 상단 배너의 "끄기" 또는 `?demo=0`.

**지우는 방법: `js/demo.js` 파일을 삭제하고, `js/main.js` 맨 위의 `import "./demo.js";` 한 줄만 지우면 됩니다.**
(데모 버튼·배너·샘플 데이터가 모두 `demo.js`에서만 만들어지고, 다른 파일은 데모를 모릅니다.)

## 파일 구조

```
frontend/
├── index.html          # 앱 틀, 아이콘 스프라이트
├── dev-server.mjs      # 개발 서버 + /api 프록시
├── css/                # tokens(색·간격) / base(레이아웃) / components
└── js/
    ├── main.js         # 해시 라우터, 메뉴
    ├── api.js          # ★ 백엔드 호출은 전부 여기 (명세서 기준)
    ├── state.js        # 화면 간 임시 값(OCR 확인 데이터, 분석·가이드 결과) + 변환 함수
    ├── ui.js           # DOM 헬퍼, 배지, 준비중 안내
    ├── demo.js         # [임시] 데모 + 샘플 데이터 (삭제 가능)
    └── pages/          # landing, auth, home, scan, guide, drug, meds, search, chat, consult, me
```

## 인증

- 로그인하면 `access_token`을 **이 탭의 sessionStorage**에만 저장합니다(명세서에 토큰 갱신 API가 없어 탭을 닫으면 로그아웃).
- "로그인 없이 바로 시작"은 브라우저에 임의의 `X-Session-Token`을 만들어 모든 요청에 붙입니다.
- 로그인 상태면 `Authorization: Bearer ...`, 아니면 `X-Session-Token` 헤더를 보냅니다.
- ⚠ 현재 로컬 백엔드(템플릿)는 `/auth/*`, `/users/*`이고 명세서는 `/accounts/*`입니다. 백엔드가 명세서대로 바뀌어야 실제 로그인이 됩니다.

## 디자인 원칙 (요구사항 정의서 기준)

- 운전 주의 분류 DW-01~04는 색 + 아이콘 + 글자를 함께 써서 색만으로 구분하지 않습니다.
- **'안전'을 뜻하는 초록색을 쓰지 않습니다.** 주의문구가 없으면 "확인 필요"로 표시하고 "안전하다는 뜻이 아니에요"를 함께 알립니다.
- OCR 원문 / 공식 정보 / AI 설명 / 개인 처방 출처 라벨을 구분해 표시하고, 공식 원문은 펼쳐서 볼 수 있습니다(탐지된 키워드는 강조).
- 개인 처방 복용법과 제품 허가 용법을 따로 표시합니다.
- 읽지 못한 항목은 "미확인"으로 두고, 제품 후보가 여러 개면 사용자가 고르기 전에는 제출할 수 없습니다.
- 모든 주요 화면에 "운전 중 사용 금지, 정차 후 이용" 안내와 의료진 상담 안내를 둡니다.
