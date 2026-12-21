# SkillCord Backend (Django DRF + AI Engine)

> **SkillCord v2** 백엔드 저장소입니다. (`frontend/`와 별도의 Git Remote 저장소로 독립 관리됩니다.)  
> 사용자가 로그인해 내 Discord 봇을 등록하고, 공개 Skill 카탈로그(500+) 및 AI Agent가 생성한 Skill을 장착·평가·추천받는 REST API와 순수 Python AI 엔진을 제공합니다.

---

## 1. 기술 스택

- **Framework**: Python 3.12, Django 5.2.20, Django REST Framework 3.18.3
- **Auth & Security**: `dj-rest-auth`, `django-allauth`, `djangorestframework-simplejwt` (JWT), `cryptography` (`Fernet` 대칭키 암호화), `python-dotenv`, `django-cors-headers`
- **AI & Recommendation**: `openai` (LLM Tool Calling), `scikit-learn` (추천 고도화용), 순수 Python `ai_engine/`
- **Database & Test**: SQLite3 (개발 초기) → PostgreSQL 전환 가능, `pytest`

---

## 2. 폴더 및 파일 구조 (루트 레벨 앱 구조)

```text
backend/
├── .env.example                 # 환경변수 템플릿 (.env 커밋 금지)
├── .gitignore
├── manage.py
├── pytest.ini                   # ai_engine 단독 pytest 설정 (pythonpath = .)
├── requirements.txt
│
├── my_api/                      # [공통/백엔드] Django 프로젝트 설정
│   ├── settings.py              # .env 로드, JWT, CORS, Throttle, 암호화 키 설정
│   └── urls.py                  # 전체 API 라우팅 진입점
│
├── accounts/                    # [백엔드] 회원(User 확장), 팔로우(UserFollow), 프로필 API
├── bots/                        # [백엔드] 내 봇(Bot), Fernet 토큰 암호화(crypto.py), 장착 Skill
├── skills/                      # [백엔드] Category, Skill, 좋아요/북마크, 권한(permissions.py)
│   └── fixtures/
│       ├── README.md
│       └── skills.json          # 초기 카테고리 + 500+ 수집 Skill Fixture 적재 대상
├── community/                   # [백엔드] Review(1인 1리뷰 · 평점 동기화), ReviewLike, Comment
├── agents/                      # [백엔드] AgentGenerationLog, Throttle(5/min), AI 생성 API
├── recommendations/             # [백엔드] UserActivityLog, 개인화/문답/유사 Skill 추천 API
│
├── ai_engine/                   # [팀원 전담] 순수 Python AI 모듈 (Django ORM 비의존)
│   ├── README.md                # 추천 알고리즘 · 생성/검증 규칙 상세 문서
│   ├── contracts.py             # [공동 합의] ALLOWED_TOOLS 및 입출력 규격
│   ├── skill_generator.py       # 자연어 -> 선언형 Skill JSON 생성 (Fallback · 재생성 포함)
│   ├── skill_validator.py       # 허용 Tool · 인자 검증, 공개 전 검증, risk_level 판별
│   ├── recommender.py           # 문답 · TF-IDF 유사도 · 허브 검색 · 반복 패턴 감지
│   ├── review_summarizer.py     # 리뷰 요약 (LLM / 규칙 기반 Fallback)
│   ├── prompts/
│   │   └── skill_system.txt     # LLM 시스템 프롬프트
│   └── tests/                   # AI 엔진 단위 테스트
│
└── data_pipeline/               # [팀원/공동] 500+ 실데이터 수집 및 Fixture 변환 스크립트
    ├── README.md
    └── collect_skills_template.py
```

---

## 3. 역할 분담 및 협업 경계

| 담당 | 담당 영역 | 주요 책임 |
|---|---|---|
| **Backend 담당 (본인)** | `my_api/`, `accounts/`, `bots/`, `skills/`, `community/`, `agents/`, `recommendations/` | DB 모델·마이그레이션, JWT 인증, Bot Token 암호화, REST API, `ai_engine/` 연동 |
| **AI 담당 (팀원)** | `ai_engine/`, `data_pipeline/`, `skills/fixtures/` | LLM Tool Calling 생성기, 화이트리스트 검증기, 하이브리드 추천 고도화, 500+ 실데이터 수집 |

- **협업 핵심 규칙**: DB 스키마(SSOT)는 Django ORM 한 곳에서 관리하며, 팀원은 Django 내부 코드 없이 `ai_engine/contracts.py` 입출력 규격에 맞춰 순수 Python 함수만 구현합니다.

---

## 4. 설치 및 실행 방법

### 1) 가상환경 생성 및 패키지 설치
```powershell
cd backend
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
```

### 2) 환경변수(`.env`) 설정
`.env.example`을 복사해 `backend/.env`를 생성한 뒤 값을 채웁니다.

```powershell
Copy-Item .env.example .env
```

`BOT_TOKEN_MASTER_KEY` 생성 예시:
```powershell
.\venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 3) DB 마이그레이션 · 초기 데이터 적재 · 서버 실행
```powershell
.\venv\Scripts\python.exe manage.py makemigrations
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py loaddata skills.json
# 실시간 Discord 봇 연결 기능 사용 시 중복 게이트웨이 실행 방지를 위해 --noreload 권장
# ⚠️ 봇을 사용하는 동안에는 백엔드 서버(runserver) 터미널을 켜 두어야 Discord 봇이 온라인으로 유지됩니다.
.\venv\Scripts\python.exe manage.py runserver --noreload
```

### 4) 점검 및 테스트
```powershell
# Django 시스템 설정 검사
.\venv\Scripts\python.exe manage.py check

# AI 엔진 단위 테스트 (Django 서버 없이 단독 실행 가능)
.\venv\Scripts\pytest.exe -v
```

---

## 5. 주요 API 엔드포인트 요약

| 도메인 | Method & URL | 설명 | 인증 |
|---|---|---|---|
| **Auth** | `POST /api/auth/signup/`, `POST /api/auth/login/`, `POST /api/auth/token/refresh/` | 회원가입, JWT 발급/갱신 | 공개 / Refresh |
| **Profile** | `GET/PATCH /api/auth/me/`, `GET /api/users/{username}/`, `POST /api/users/{username}/follow/` | 내 프로필, 타인 프로필, 팔로우 토글 | JWT / 공개 |
| **Bots** | `GET/POST/DELETE /api/bots/me/`, `POST /api/bots/me/start/`, `POST /api/bots/me/stop/`, `POST /api/bots/me/sync-commands/`, `GET /api/bots/me/logs/`, `GET/POST /api/bots/me/skills/`, `PATCH/DELETE /api/bots/me/skills/{id}/`, `POST /api/bots/me/skills/{id}/execute/` | 내 봇 토큰 암호화 관리, 실시간 Discord 연결/중지·명령어 동기화, 장착 Skill 실행·이력 조회 | JWT (본인) |
| **Skills** | `GET /api/categories/`, `GET/POST /api/skills/`, `GET/PUT/DELETE /api/skills/{id}/`, `POST /api/skills/publish-check/`, `POST /api/skills/{id}/publish/` | 카탈로그 조회/필터, 생성/수정/삭제, 공개 전 검증·비공개 Skill 공개 전환 | 공개 / JWT |
| **Interact** | `POST /api/skills/{id}/like/`, `POST /api/skills/{id}/bookmark/` | Skill 좋아요 · 북마크 토글 | JWT |
| **Community** | `GET/POST /api/skills/{id}/reviews/`, `GET /api/skills/{id}/review-summary/`, `PUT/DELETE /api/reviews/{id}/`, `POST /api/reviews/{id}/like/`, `GET/POST /api/reviews/{id}/comments/`, `DELETE /api/comments/{id}/` | 별점 리뷰, 리뷰 요약, 좋아요, 댓글 CRUD | 공개 / JWT |
| **AI & Rec** | `POST /api/agents/generate-skill/`, `GET /api/recommendations/personal/`, `POST /api/recommendations/survey/`, `GET /api/recommendations/hub-search/`, `GET /api/skills/{id}/similar/` | AI Skill 생성(5/min 제한 · 반복 패턴 제안), 개인화·문답·허브 검색·유사 추천 | JWT / 공개 |

> 추천 알고리즘(TF-IDF + 베이지안 평점 + 인기 점수), Skill 생성/검증 규칙, 에러 코드 상세는 [ai_engine/README.md](./ai_engine/README.md)를 참고하세요.

---

## 6. 보안 설계 요약

- **API Key 분리**: `DJANGO_SECRET_KEY`, `BOT_TOKEN_MASTER_KEY`, `OPENAI_API_KEY`, `GMS_KEY`는 `.env`에만 저장하고 Git 커밋을 금지합니다.
- **Discord Bot Token 보호**: DB 저장 시 `cryptography.fernet.Fernet`로 양방향 암호화하며, 조회 API는 원본/암호문을 반환하지 않고 `has_token`, `token_preview`만 노출합니다(Write-Only).
- **선언형 Skill 화이트리스트**: 임의 JS/Python 코드 저장·실행을 금지하며, `ALLOWED_TOOLS`에 정의된 Tool만 허용하고 `kick_member`, `ban_member`, `remove_role` 포함 시 자동으로 `risk_level="high"`로 태깅합니다.
- **요청 제한 및 CORS**: `POST /api/agents/generate-skill/`에 `UserRateThrottle(5/min)`을 적용하고, `CORS_ALLOWED_ORIGINS`로 허용된 프론트엔드 출처만 접근을 허용합니다.

---

## 7. Git 협업 규칙 (브랜치 & 커밋 컨벤션)

### 브랜치 전략
- `master`: 안정/제출용 브랜치 (**직접 push 금지**)
- `dev`: 통합 개발 브랜치 (**직접 push 금지**, MR/PR로 병합)
- 작업 브랜치 네이밍: `<type>/<영역>-<작업내용>`
  - 백엔드: `feat/be-bot-crypto`, `fix/be-review-rating`, `db/be-initial-models`
  - AI/데이터: `feat/ai-skill-engine`, `feat/ai-hub-pattern`, `feat/data-500-fixture`
  - 공통/문서: `docs/backend-readme`, `chore/be-requirements`
- 병합 방식: 작업 브랜치 → `dev` (**Squash and merge**), `dev` → `master` (**Merge commit**)

### 커밋 컨벤션
`<type>: <한국어 한 줄 요약>` *(50자 이내, 마침표 생략)*
- `feat`: 새로운 기능 추가 (`feat: 봇 토큰 Fernet 암호화 저장 구현`)
- `fix`: 버그 수정 (`fix: 리뷰 삭제 시 평균 별점 재계산 누락 수정`)
- `db`: 모델 또는 마이그레이션 변경 (`db: Skill 모델에 is_executable 필드 추가`)
- `ai`: 프롬프트, 추천, 데이터 수집 (`ai: TF-IDF 기반 유사 Skill 추천 로직 구현`)
- `docs`: 문서 수정 (`docs: 백엔드 README 및 API 명세 정리`)
- `chore`: 패키지·환경 설정 (`chore: python-dotenv 및 pytest 설정 추가`)

### 충돌 방지 절대 규칙
1. **공통 파일(`my_api/settings.py`, `my_api/urls.py`, `requirements.txt`, `ai_engine/contracts.py`)** 변경 시 기능 코드와 섞지 않고 단독 MR/PR로 먼저 머지합니다.
2. **`.env`, `db.sqlite3`, `venv/`, `__pycache__/`** 는 절대 커밋하지 않습니다.

---

## 8. 트러블슈팅 & 회고

### 트러블슈팅 기록
1. **SQLite `JSONField` 한글 태그 검색 누락 (`skills/views.py`)**: SQLite가 JSON 내 한글을 `\uXXXX`로 이스케이프 저장해 `tags__icontains`가 실패하던 문제를 유니코드 이스케이프 문자열 병행 검색으로 해결했습니다.
2. **`OPENAI_BASE_URL=` 빈 문자열 프로토콜 오류 (`my_api/settings.py`, `ai_engine/_llm_client.py`)**: `.env`에 값이 비어 있을 때 `openai` SDK가 `''`를 URL로 읽어 `UnsupportedProtocol`이 발생하던 문제를 환경변수 정리 및 `GMS_KEY` 전용 기본 프록시(`https://gms.ssafy.io/gmsapi/api.openai.com/v1`) 폴백으로 해결했습니다.
3. **고위험 도구 프롬프트 오탐 (`ai_engine/prompts/skill_system.txt`)**: 승인 단계 자동 삽입 규칙 때문에 LLM이 `kick_member` 요청을 `cannot_build`로 거절하던 문제를 규칙 5·8 보완으로 해결했습니다.
4. **Discord Privileged Intent 미설정 시 연결 실패 (`bots/discord_runtime.py`)**: `Message Content` / `Server Members` Intent가 꺼진 테스트 봇에서도 슬래시 커맨드가 동작하도록 기본 Intent 자동 Fallback을 적용했습니다.

### 협업 & 회고 요약
- `ai_engine/contracts.py`로 Django ORM과 AI 엔진의 입출력을 분리해 Backend·AI 병렬 개발 중 충돌을 최소화했습니다.
- *(최종 GitLab `12-pjt` 제출 시 팀원별 회고 문단과 커밋 히스토리 캡처를 추가해 주세요.)*
