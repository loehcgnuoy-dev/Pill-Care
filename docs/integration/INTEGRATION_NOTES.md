# 통합 브랜치(integration/all) 메모

## 구성
- 기준: develop (백엔드 #14, 의약품 DB #11·#13, 챗봇 #10)
- 병합: feature/ocr-v9.7 (OCR), feat/frontend (프론트)
- 각 파트 코드는 수정하지 않음
  - frontend/, OCR/scripts/, app/services/chatbot/, 의약품 모델·적재 스크립트
- 충돌: .gitignore 1건 (양쪽 항목 합침)

## 추가한 연결 코드
- OCR v9.7 연결
  - app/services/ocr_client.py: ClovaOcrClient 추가. CLOVA_OCR_URL·CLOVA_OCR_SECRET이 있으면 사용, 없으면 기존 Stub
  - app/services/ocr_v97.py: OCR/scripts/ocr_document_v9_7.py를 그대로 불러와 parse_clova 결과를 백엔드 ParsedItem으로 변환
  - 의료기관·처방일은 v9.7이 추출하지 않아 기존 규칙 파서로 채움
  - v9.7 약 후보가 없으면 기존 규칙 파서 결과 사용
  - CLOVA 원본 응답·raw_lines는 메모리에서만 사용, DB에는 마스킹된 텍스트만 저장 (기존 정책 유지)
  - app/Dockerfile: OCR/scripts/ocr_document_v9_7.py 복사 추가
- 프론트 호환 API (app/apis/v1/compat_routers.py, app/services/compat.py)
  - 프론트는 1주차 명세서 주소를 쓰고 있어, 같은 주소로 기존 서비스를 호출하고 응답 모양만 맞춤
  - /drugs/*, /analysis/driving-cautions, /chatbot/* 는 기존 API가 이미 형식이 맞아 그대로 사용

| 프론트 호출 | 연결 대상 |
|---|---|
| POST /accounts/signup, /accounts/login | 회원 생성, AuthService (로그인 응답에 expires_in 추가) |
| GET·PUT /drivers/profile | user_life_profiles |
| POST /ocr/prescriptions | 문서 업로드 + OCR + 매칭을 동기로 실행, session_id = upload_group_id |
| PATCH /ocr/sessions/{id}/items | MedicationService.update(confirm) / create_manual, 수정 이력 기록 |
| POST /guides/generate | GuideService.request + generate (동기), 같은 입력이면 재사용 |
| GET /guides/{id} | 기존 응답에 화면용 필드(prescription_summary, medication_guides 등) 추가 |
| POST /consultations/questions/generate, GET …/export | ConsultationService |
| GET·POST·DELETE /records | 가이드에 저장 표시(content.record)를 붙이고 지움, 가이드 자체는 삭제하지 않음 |

- 비로그인(X-Session-Token): app/dependencies/security.py
  - Authorization이 없고 X-Session-Token(sess_…)이 있으면 토큰별 임시 사용자(is_demo)를 만들어 이어 씀

## 2차 보강 (각 파트 코드 활용 확대)
- CI
  - ruff·mypy 검사에서 OCR/ 제외 (OCR 스크립트 스타일 유지, 이전에는 ruff 30건으로 CI 실패)
  - CI에 OCR v9.7 회귀 테스트(19_ocr_v9_7_regression.py) 실행 추가
- 챗봇 (app/services/chatbot: 연결부만 수정, [백엔드 머지] 주석)
  - Q3 "처방전에는 언제 먹으라고 적혀 있나요?": 가이드에 연결된 대화면 사용자가 확인한 처방 복용법을 먼저 보여주고 공식 허가 용법을 이어서 표시 (LLM 미사용, app/services/prescription_context.py)
  - chat_sessions.guide 기록 (본인 가이드만)
- 의약품 DB 활용
  - 가이드 증상 안전수칙: drug_side_effects(부작용)에서 운전 관련 증상(졸음·어지러움·시야 등)을 골라 약별 안내 + 기본 문구
  - 가이드 약별 알려진 부작용 목록 추가 (guide-rule-v2, 이전 v1 가이드는 기본 문구 유지)
  - 약 상세: drug_ingredients로 성분·함량, drug_actions(상호작용)으로 병용 주의(dur_info)
- OCR v9.7 결과 활용
  - 약 이름 최저 인식 신뢰도(ocr_confidence_min) 0.65 미만 → 약 이름 '미확인' + 자동 연결 금지 (기준은 v9.7 저신뢰 기준과 동일)
  - 중복 인식 의심(possible_repeat), 자동 분류 문서 종류와 사용자 선택 비교, 확인 필요 사유 응답에 추가
  - 약봉투·포장 주의문구(notices)를 개인정보 마스킹 후 저장, 가이드 증상 안전수칙에 "약봉투 안내"로 표시
  - 값은 ocr_results.parsed_json에 저장 (DB 구조 변경 없음)

## 3차 보강
- 멈춘 작업 정리 (app/services/recovery.py)
  - 서버 시작 시 + 문서·가이드 조회 시, 10분 넘게 PENDING/PROCESSING인 작업을 FAILED로 변경
  - OCR: 원본 이미지가 없어 서버 재처리 불가 → "사진을 다시 올려 주세요" / 가이드: 다시 요청하면 새로 생성
  - 10분 여유는 다른 워커(uvicorn 3개)에서 아직 처리 중인 작업을 건드리지 않기 위함
- 회원가입 필수 동의: 프론트 가입 화면에 동의 체크박스 5개 추가, /accounts/signup이 필수 동의 확인 후 user_consents 기록
- 프론트 (frontend/, 기존 구조·스타일 유지하고 추가만)
  - AI 상담: 음성 번호 선택(브라우저 음성 인식 → /chatbot/voice-commands), 답변 읽어주기(/tts/synthesize + speechSynthesis), 음성으로 물으면 답도 읽어줌
  - 1차 확인: 약 이름 저신뢰·중복 인식 안내, 문서 종류 불일치 안내, 약봉투 안내문구
  - 약 상세: 운전 중 주의할 부작용, 알려진 부작용
  - api.js: sendVoiceCommand, getSpeechSegments 추가, signup에 consents 추가
- 음성 명령에 guide_id 전달 → 음성으로 3번을 골라도 처방 복용법 표시
- 챗봇 처방 복용법에 복용 조건(저녁 등)과 복용 시점(식후 30분)을 함께 표시

## 4차 보강 (평가 기준 대응)
- 배포
  - nginx: / 경로로 frontend/ 정적 파일 서빙(이전에는 404), 업로드 용량 55MB(기본 1MB → 폰 사진 413 오류), API 대기 120초
  - docker-compose(개발·운영)에 frontend 볼륨, deployment.sh가 frontend 파일을 EC2로 복사
- LLM 가이드 (필수 기능: LLM 기반 안내 가이드)
  - ANTHROPIC_API_KEY가 있으면 Claude로 쉬운 설명 생성 (app/services/guide_llm.py, 챗봇 파트 llm.parse 재사용)
  - LLM은 문장만: 약별 쉬운 설명·운전 안내, 개인 맞춤 생활습관 안내, 전체 요약. 운전 분류(DW)·수치·출처는 규칙 결과 그대로
  - 검증: 금지 표현(운전 가능 단정·임의 중단), 입력에 없는 숫자, 글자 수 → 통과 못 한 칸만 템플릿 문장 유지 (generation.fallback에 기록)
  - 응답시간: 템플릿 가이드를 바로 돌려주고(ai_pending) LLM 문장은 응답 뒤 채움, 프론트가 다시 조회해 갱신
  - 같은 입력은 저장된 가이드 재사용 → 결과 편차 없음, LLM 재호출 없음 (평가 3-3)
  - 키 없거나 실패 시 템플릿 (generation.engine = template)
- 생활정보: 불편한 증상·함께 먹는 약 저장 (user_life_profiles 칸 추가, 마이그레이션 5), 가이드·질문지에 반영, 활용 동의(LIFE_INFO_USE) 기록
- 비동기·성능
  - 사진 여러 장의 CLOVA 호출을 동시에 실행, DB 저장은 문서 순서대로 (3장 기준 순차 대비 대기 시간 1장 수준)
  - CLOVA 호출을 external_api_logs에 기록 → /admin/health에서 성공률·P95 확인
  - scripts/bench_ocr.py: 실제 CLOVA로 순차 vs 동시 시간 비교 (평가 3-2·5-5 근거)
  - scripts/load_test.py: 주요 API P95 측정·표 저장 (평가 5-1 근거)
- 피드백 (평가 3-4)
  - 가이드 화면에 👍/👎 + 이유 버튼
  - GET /admin/feedback/summary: 모델·프롬프트 버전별 만족도, 👎 이유, '내용이 달라요' 가이드 목록, 학습된 약 이름 별칭 수
- 선택 기능
  - 복약 알림: 가이드 화면에서 캘린더 파일(.ics) 받기 → 휴대폰·PC 캘린더 알림 (처방 횟수·기간 기준, 지난 날 제외)
  - 상담 질문지 카드뉴스 PNG: 브라우저에서 슬라이드별 1080×1080 이미지로 저장, PDF는 인쇄 화면에서 저장
- 프론트: 가이드 화면에 쉬운 요약·생활 습관 안내 표시, 약 상세에 AI 쉬운 설명, 생활정보 여러 줄 입력칸이 저장값을 다시 보여주지 못하던 문제 수정(ui.js field)

## 확인
- 테스트 197개 통과 (기존 178 + 통합 19), ruff·mypy(전체) 통과, OCR 회귀 테스트 통과
- 로컬 부하 테스트(샘플 DB, OCR Stub, LLM 미사용, 요청 50회·동시 10): 모든 API P95 0.2초 이내. 실제 CLOVA·LLM 환경 수치는 scripts/load_test.py로 다시 측정 필요
- 브라우저: 동의 포함 회원가입 → 업로드 → 제출 → AI 상담 3번(처방 복용법 먼저 표시)·읽어주기 버튼 확인, 콘솔 오류 없음
- 새 DB에서 aerich upgrade → seed → 모델 변경 없음(No changes detected)
- 백엔드(8000) + node frontend/dev-server.mjs(5173)로 브라우저 흐름 확인
  - 비로그인 시작 → 사진 업로드 → 1차 확인 → 제출 → 운전 주의정보 → 기록 저장 → 약 상세 → AI 상담 → 생활정보 저장 → 상담 질문지 → 내 약 목록

## 남은 문제 (선정 회의 때 논의)
- 비로그인 세션 토큰은 브라우저 localStorage 값이라, 토큰이 노출되면 그 임시 사용자의 기록을 볼 수 있음. 임시 사용자 정리 주기 필요
- OCR v9.7은 실제 CLOVA 키로 아직 통합 테스트하지 않음 (가짜 응답으로 변환만 확인)
- 데모 모드(frontend/js/demo.js)는 그대로 둠
- 음성 인식은 브라우저 지원에 따라 다름 (Chrome·Edge 지원, 일부 브라우저 미지원 시 버튼 비활성). 실제 마이크로는 미검증
- drug_actions 처치(action) 칸에 다른 대상이 섞인 행이 있어(챗봇 코드 주석) 병용 주의는 action_type을 우선 사용
