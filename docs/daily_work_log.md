# SkillCord 일자별 작업 로그 (기능 단위 정리)

> 프로젝트 진행 내역을 일자별·기능 단위로 기록한 로그입니다.  
> 저장소 구성: `SkillCord_Backend` (Django DRF + `ai_engine`), `SkillCord_Frontend` (Vue 3 + TypeScript) 멀티레포 운영

---

## 2026-12-21 (월) — QA 실테스트 피드백 반영 · `Skill.is_public` 공개 검증 도입

### 1. Discord 봇 연결 실테스트 수정 요청 6건 반영 (`dev`)
- **Privileged Intent 타임아웃 Fallback (`bots/discord_runtime.py`)**: `PrivilegedIntentsRequired`뿐 아니라 `TimeoutError`(Portal Intent 미설정 시 무응답) 발생 시에도 기본 Intent(`12s`)로 자동 재연결하고 Developer Portal 설정 경로 안내 문구 추가
- **토큰 검증 & 오류 관리 (`bots/serializers.py`)**: `raw_token.strip()`, 점(`.`) 3파트 형식 검증(`validate_bot_token`), 설정 저장 시 이전 `last_error` 초기화

### 2. `Skill.is_public` 공개 여부 및 공개 전 검증 강제 (`skills/`, `recommendations/`, `agents/`)
- `Skill.is_public` (`BooleanField(default=True)`, `skills/migrations/0002_skill_is_public.py`) 추가
- 공개(`is_public=True`) 생성·수정 및 `POST /api/skills/<id>/publish/` 시 `check_skill_for_publish` 통과 필수화
- 비공개 Skill은 공개 목록·추천·타인 상세 조회에서 제외
- **검증**: `manage.py test` 통과 · `pytest` 통과

---

## 2026-12-20 (일) — AI PR #5~#7 머지 · View 연결 · GMS 실호출 검증 · Discord 봇 실연동 런타임

### 4. 실제 Discord 봇 런타임 · 실행기 · 웹 패널 제어 API 구현 (`dev`)
- **패키지 & 모델 (`requirements.txt`, `bots/models.py`, `bots/migrations/0002_*`)**:
  - `discord.py>=2.4,<3.0` 추가 및 설치
  - `Bot`에 `discord_user_id`, `discord_username`, `owner_discord_id`, `last_error` 추가, `BotInstalledSkill.command_name` 추가, `BotExecutionLog` 실행 이력 모델 생성
- **선언형 Skill Discord 실실행기 (`bots/executor.py`)**:
  - `ALLOWED_TOOLS` 11종(`get_members`, `get_member_by_id`, `get_roles`, `get_members_by_role`, `filter_members_by_join_date`, `send_channel_message`, `assign_role`, `remove_role`, `kick_member`, `ban_member`, `request_user_approval`) 실제 Discord API 호출 매핑
  - `custom_config`(`channel_id`, `role_name`, `user_id`) 자동 주입 및 앞 단계 조회 결과 연쇄 전달
- **멀티-봇 런타임 매니저 (`bots/discord_runtime.py`)**:
  - 슬래시 커맨드(`/skills`, `/run`, `/create_skill` + 장착 Skill 동적 슬래시 커맨드 동기화), `@봇` 멘션 자연어 요청 처리, `!명령어` 접두어 실행(Privileged Intent 미설정 시 기본 Intent 자동 Fallback)
  - Discord 내 `[승인 후 실행]`/`[취소]` 버튼(`ApprovalView`) 및 AI 생성 초안 `[내 봇에 장착]`/`[마켓에 공개 저장]`/`[지금 바로 실행]` 버튼(`GeneratedSkillActionView`) — 관리자 또는 등록된 봇 소유자 권한 검증
- **봇 제어 API (`bots/views.py`, `bots/urls.py`, `bots/serializers.py`)**:
  - `POST /api/bots/me/start/`, `/stop/`, `/sync-commands/`, `GET /api/bots/me/logs/`, `POST /api/bots/me/skills/<id>/execute/`
- **검증**: `manage.py test` **20/20 통과** · `pytest` **88/88 통과**

### 3. GMS 실호출 검증 · 프롬프트 튜닝 · 만료 키 예외 처리 (`dev`)
- **GMS 프록시 자동 연동 보완 (`my_api/settings.py`, `ai_engine/_llm_client.py`)**:
  - `.env`에서 `OPENAI_BASE_URL=`가 빈 문자열일 때 `openai` SDK가 `UnsupportedProtocol` 오류를 일으키는 문제 해결
  - `OPENAI_API_KEY` 없이 `GMS_KEY`만 설정하면 기본 GMS 프록시(`https://gms.ssafy.io/gmsapi/api.openai.com/v1`)를 자동 사용하도록 구성
- **비필수 키 + 만료/오류 키 예외 처리**:
  - 키 미설정 시 기존 Fallback 초안(`generate_skill`) · 규칙 요약(`summarize_reviews`) 유지
  - 키가 만료되거나 잘못된 경우 `ERROR_LLM_AUTH` (`LLM_AUTH_REQUIRED`, HTTP `503`)로 `"LLM API 키가 만료되었거나 유효하지 않습니다. 유효한 API 키 설정이 필요합니다."` 예외 반환 (`review_summarizer`는 규칙 요약 fallback + `warning`/`error_code` 포함)
- **실호출 프롬프트 보완 (`ai_engine/prompts/skill_system.txt`)**:
  - 위험 도구(`kick_member` 등)를 `cannot_build`로 오인 거절하던 문제와 역할명 미지정 시 실패하던 문제를 규칙 5·8 보완으로 해결
  - 실제 `GMS_KEY` (`gpt-4o-mini`) 실호출 검증: 신입 환영, 미활동 멤버 강퇴(승인 자동 삽입), 역할 부여, 지원 불가 요청 거절(`UNSUPPORTED_REQUEST`), 리뷰 LLM 요약(`source='llm'`), 잘못된 키 `LLM_AUTH_REQUIRED` 예외 모두 통과
- **테스트 격리 및 재검증**: `agents/tests.py` · `recommendations/test_ai_links.py`에 `@override_settings` 적용, `manage.py test` **18/18 통과** · `pytest` **88/88 통과**

### 1. 팀원 AI PR 리뷰 및 `dev` 머지 (`SkillCord_Backend`)
- **PR #5** (`feat/ai-skill-engine` → `dev`, Squash `74c6ed0`): 태그 생성, `cannot_build`(`UNSUPPORTED_REQUEST`) 거절, 인자 JSON Schema 검증(`check_args`), 검증 실패 시 1회 재생성, 공개 전 검증(`check_skill_for_publish`), 고정 ID 감지(`find_hardcoded_ids`)
- **PR #6** (`feat/ai-hub-pattern` → `dev`, Squash `41e1c7b`): 허브 자연어 검색(`search_hub`), 장착 후 연관 추천(`recommend_after_install`), 7일 내 반복 패턴 감지(`detect_repeated_patterns`), 리뷰 요약(`summarize_reviews`)
- **PR #7** (`docs/ai-engine-readme` → `dev`, Squash `3188644`): `ai_engine/README.md`, `docs/팀원_공유_1218.md`, `docs/ai_views_integration.patch`

### 2. View 연결 패치 · 계약 통일 · 문서 현행화 (`dev`)
- **`docs/ai_views_integration.patch` 적용**:
  - 신규 API 3종 연결: `GET /api/recommendations/hub-search/`, `POST /api/skills/publish-check/`, `GET /api/skills/<id>/review-summary/`
  - 기존 API 응답 확장 2종: `POST /api/agents/generate-skill/`(`pattern_suggestions`), `POST /api/bots/me/skills/`(`recommended_next` 3개)
  - API 연결 테스트 `recommendations/test_ai_links.py` (5개) 반영
- **`ai_engine/contracts.py` 스키마 통일**: `kick_member` · `ban_member`에도 `required: ['user_id']` 추가 (`assign_role` · `remove_role`과 일관화)
- **`README.md` 현행화**: 브랜치 전략 표기(`main`/`develop` → `master`/`dev`) 수정, 신규 API 3종 및 `ai_engine/README.md` 링크 추가
- **전체 검증 통과**: `manage.py check` 이슈 없음 · `manage.py test` **18/18 통과** · `pytest` **86/86 통과**

---

## 2026-12-16 (수) — AI/추천 API 연동 완성 · 검색/필터 보완 · 백엔드 통합 테스트 구축

### 1. AI 생성 & 하이브리드 추천 API 연동 (`feat/be-agents-recommend-tests`)
- **공용 후보 직렬화 분리 (`recommendations/services.py`)**: `build_recommendation_candidates()`로 `tags`와 `review_count=Count('reviews')`를 함께 조회하도록 통합(중복 제거)
- **`agents/views.py` 고도화 (`views_recommend.patch` 반영 + 보완)**:
  - 생성 전 `recommend_by_text`로 유사 Skill 최대 5개 프롬프트 주입 및 응답 `similar_skills`(상위 3개) 반환
  - `SkillGenerationError` (`PARSE_FAILED`, `EMPTY_STEPS`, `LLM_CALL_FAILED`) 및 `VALIDATION_FAILED` 예외 처리 분기 추가, `AgentGenerationLog`에 `error_code`, `token_usage`, `tool_sequence` 기록
- **`recommendations/views.py` 보완**: 로그인 유저가 `/api/skills/<id>/similar/` 호출 시 내 봇에 이미 장착된 Skill 제외 처리
- **`skills/views.py` 검색·필터 보완**: SQLite `JSONField` 한글 유니코드 이스케이프 대응 태그 검색(`tags__icontains`) 및 `author` 필터 추가

### 2. Django API & 보안 통합 테스트 (13개 추가 · 총 51개 통과)
- `accounts/tests.py`, `bots/tests.py`, `skills/tests.py`, `community/tests.py`, `agents/tests.py`, `recommendations/tests.py` 작성
- JWT 인증/권한(`401`/`403`), Bot Token `Fernet` 암복호화 및 Write-Only 마스킹, 고위험 Tool 승인 자동 삽입, 리뷰 평균 별점 동기화, `AgentGenerateThrottle(5/min -> 429)` 검증
- `manage.py test` **13/13 통과** + `pytest` **38/38 통과**

---

## 2026-12-15 (화) — 820건 실데이터·추천 통합 · `dev` 브랜치 전환 · 모델/마이그레이션 확정

### 1. Git 운영 & PR 통합 (`master` / `dev` 분리)
- `backend`, `frontend` 양쪽 저장소에 `master` 기준 `dev` 통합 개발 브랜치 생성 및 원격 Push
- 팀원 PR #1~#3 Close (내용이 PR #4에 모두 포함됨)
- **PR #4 (`feat/ai-recommend-data`)** Base를 `dev`로 변경 → 팀원 확인 질문 5건 답변 코멘트 작성 → `dev`로 Squash Merge 완료 (`ac5bf65`)
- 기존 로컬 파일럿 작업(`feat/data-collection-pilot`)은 로컬 커밋(`3ccd8ff`)으로 백업 후 `dev` 동기화

### 2. 백엔드 DB 모델 · AI 계약 스키마 · 실데이터 적재 (`feat/be-models-contracts`)
- **DB 모델 & 시리얼라이저 보완**:
  - `skills.Skill.tags` (`JSONField`) 추가 및 `SkillListSerializer` · `SkillCreateUpdateSerializer` 반영
  - `SkillCreateUpdateSerializer.validate()`에서 검증기가 자동 삽입한 승인 단계(`request_user_approval`)가 `steps`에 유지되도록 보완
  - `agents.AgentGenerationLog.error_code`, `tool_sequence` 필드 추가
- **AI 계약 스키마 확정 (`ai_engine/contracts.py`)**:
  - `ALLOWED_TOOLS` 11종에 Tool별 `parameters` JSON Schema 정의 추가
  - `RecommendationCandidate`에 `tags`, `review_count` 선택 필드 추가
- **마이그레이션 & 실데이터 적재 검증**:
  - 6개 앱(`accounts`, `bots`, `skills`, `community`, `agents`, `recommendations`) `0001_initial.py` 생성
  - `migrate` + `loaddata skills.json` 실행 → **825개 객체(카테고리 5건 + 실데이터 Skill 820건)** 정상 적재 확인
  - `manage.py check` 이슈 없음 + `pytest -v` **38/38 통과**

---

## 2026-12-14 (월) — AI 엔진 1차 구현 코드리뷰

### AI 엔진 PR #1~#3 리뷰 (`SkillCord_Backend`)
- **검증기 (`feat/ai-skill-validator`)**: 고위험 Tool 앞 `request_user_approval` 단계 자동 삽입 및 프롬프트 규칙 분리 검토
- **생성기 (`feat/ai-skill-generator`)**: JSON 파싱 재시도(`MAX_PARSE_RETRIES=1`), `SkillGenerationError` 코드, 유사 Skill 프롬프트 주입 검토
- **추천기 (`feat/ai-recommender`)**: 자연어 요청 기반 유사 Skill 추천(`recommend_by_text`) 검토

---

## 2026-12-11 (금) — 멀티레포 스켈레톤 구축 & 개발 환경 세팅

### 1. 인프라 · 협업 환경
- `frontend/` · `backend/` 독립 Git Remote(멀티레포) 구조 확정, 각 `.gitignore` · `.env.example` · `README.md` 작성
- `backend/venv` 가상환경 생성 및 `requirements.txt` 패키지 설치 (`pytest.ini` 설정 포함)

### 2. Backend 스켈레톤 (`Django 5.2 + DRF`, `master` 초기 Push `ea25709`)
- 기존 샘플 `articles/` 제거 후 **루트 레벨 Django 앱 6종**(`accounts`, `bots`, `skills`, `community`, `agents`, `recommendations`) 구축
- `bots/crypto.py` (`Fernet` 양방향 암호화 + Write-Only 마스킹), JWT 인증(`simplejwt`), `AgentGenerateThrottle(5/min)` 구현
- 팀원 전용 순수 Python `ai_engine/` 및 `data_pipeline/` 골격 구성

### 3. Frontend 스켈레톤 (`Vue 3 + TypeScript + Vite`, `master` 초기 Push `5596d67`)
- 기존 JS 샘플 제거 후 TypeScript 전환 (`tsconfig*.json`, `vite.config.ts`)
- `src/types/api.ts`, `src/api/client.ts`(Axios JWT Refresh 인터셉터), Pinia 스토어(`auth.ts`, `bot.ts`), 9개 뷰(`Home`, `SkillExplore`, `SkillDetail`, `MyBot`, `AgentBuilder`, `Recommend`, `Profile`, `LogIn`, `SignUp`) 구현

---

## 2026-12-10 (목) — 통합 기획 · 아키텍처 전환 · ERD 설계

### 기획 & 설계 문서화
- 12회차 명세서 필수요건(`Django + Vue`, 500+ 실데이터, 커뮤니티, 추천, 보안, 5+ 페이지)에 맞춰 **개인 Discord 봇 등록 + Skill 마켓/평가/추천 플랫폼**으로 기획 통합
- Notion Agent 작업 공간 허브 및 01~06 하위 설계 페이지 작성, 통합 ERD 이미지(`skillcord_v2_erd.jpg`) 생성 및 첨부
