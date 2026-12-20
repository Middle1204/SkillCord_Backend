# ai_engine — 추천 알고리즘과 Skill 생성

`ai_engine/`은 Django를 import하지 않는 순수 Python 모듈입니다. View가 DB에서 Skill을 읽어 후보 목록(`RecommendationCandidate`, `contracts.py`)으로 넘기면, 이 모듈이 점수를 매겨 돌려줍니다.

## 1. 추천 알고리즘 (`recommender.py`)

| 함수 | 쓰는 곳 | 방식 |
|---|---|---|
| `recommend_by_text` | `POST /api/agents/generate-skill/` (생성 전 비슷한 Skill 찾기) | 콘텐츠 유사도 + 평점 + 인기 |
| `recommend_similar` | `GET /api/skills/{id}/similar/` | 콘텐츠 유사도 + 평점 + 인기, 이미 장착한 Skill 제외 |
| `recommend_by_survey` | `POST /api/recommendations/survey/` | 문답(서버 목적·선호 카테고리·고위험 제외) 규칙 점수 |
| `recommend_personal` | `GET /api/recommendations/personal/` | 활동 로그(보기·좋아요·장착 등) 가중치로 관심 카테고리 점수 |
| `search_hub` | 허브 자연어 검색 | `recommend_by_text`와 같은 점수, 이미 장착한 Skill 제외, 상위 10개 |
| `recommend_after_install` | 허브에서 Skill을 장착한 직후 | `recommend_similar`로 함께 쓰기 좋은 Skill 3개 |
| `detect_repeated_patterns` | Skill 생성 응답 | 반복해서 만든 Tool 순서를 찾아 저장 제안 (아래 1-5) |

### 1-1. 콘텐츠 유사도 (TF-IDF + 코사인 유사도)

한국어는 조사가 붙어 단어가 자주 바뀌므로(`강퇴`, `강퇴해`, `강퇴를`), 단어가 아니라 **글자 2~3개 단위**(`char_wb`, n-gram 2~3)로 TF-IDF 벡터를 만듭니다. TF-IDF 벡터는 길이가 1이라 내적이 곧 코사인 유사도입니다.

Skill을 필드 묶음으로 나눠 따로 비교한 뒤 가중치를 곱해 더합니다.

| 필드 묶음 | 내용 | 요청 글 → Skill | Skill → Skill |
|---|---|---|---|
| text | 이름 + 설명 | 0.6 | 0.5 |
| tags | 태그 (`Skill.tags`) | 0.4 | 0.3 |
| meta | 카테고리 + 사용 Tool | 쓰지 않음 | 0.2 |

요청 글은 한국어 문장이고 Tool 이름은 영어라서, 요청 글 → Skill에서는 meta를 비교하지 않습니다.

### 1-2. 최종 점수

```
최종 점수 = 0.6 × 유사도 + 0.25 × 평점 점수 + 0.15 × 인기 점수

평점 점수 = 베이지안 평균 ÷ 5
베이지안 평균 = (C × 전체 평균 평점 + 리뷰 수 × 이 Skill 평점) ÷ (C + 리뷰 수),  C = 5
인기 점수 = log(1 + 사용 횟수) ÷ log(1 + 후보 중 최대 사용 횟수)
```

- **베이지안 평균**: 리뷰 1개짜리 5점 Skill이 리뷰 50개짜리 4.6점 Skill보다 위로 가지 않도록, 리뷰가 적으면 전체 평균 쪽으로 당깁니다.
- **log 인기 점수**: 사용 횟수가 아주 많은 Skill 하나가 점수를 독차지하지 않게 합니다.
- **유사도 0.2 미만은 제외**합니다. 평점·인기만 높고 요청과 상관없는 Skill이 추천되지 않게 하기 위해서입니다.
- 유사도가 0.5 이상이면 추천 이유를 "비슷한 Skill이 이미 있어요"로 보여줍니다.

### 1-3. 생성과 연결

`/api/agents/generate-skill/`은 Skill을 만들기 전에 `recommend_by_text`로 비슷한 Skill을 찾습니다.

1. 상위 5개를 LLM 프롬프트에 참고 자료로 넣습니다 (이미 있는 구성을 따라 만들도록).
2. 화면에는 상위 3개를 `similar_skills`로 함께 보여줍니다 (새로 만들지 않고 가져다 쓸 수 있도록).

### 1-4. 확인 결과

실데이터 820건(`skills/fixtures/skills.json`)에 요청 문장 23개를 넣어 확인했습니다.

| 기준 | 결과 |
|---|---|
| 1위가 정답 Skill | 16 / 23 |
| 상위 3개 안에 정답 Skill | 19 / 23 |

"차단을 해제해줘"처럼 비슷한 Skill이 없는 요청은 유사도 0.2 기준 때문에 결과가 비어 있을 수 있습니다. 이때는 추천 없이 바로 생성합니다. 가중치와 기준값은 처음 값이며, 팀 설계 문서 「유사도 계산 방식」을 따릅니다.

### 1-5. 반복 패턴 감지

같은 사용자가 **7일 안에 같은 Tool 순서를 3번 이상** 만들었는데 아직 저장·장착하지 않았으면 "자주 만드는 작업이에요. Skill로 저장해 둘까요?"를 제안합니다.

- 비교 기준: `AgentGenerationLog.tool_sequence`의 Tool 이름 순서가 완전히 같을 때 (인자는 무시)
- 이미 저장했거나 장착한 Skill과 Tool 순서가 같으면 제안하지 않습니다.
- 실패한 생성 기록, Skill로 저장된 기록은 세지 않습니다.

## 2. Skill 생성과 검증

| 파일 | 하는 일 |
|---|---|
| `skill_generator.py` | 요청 글 + 허용 Tool + 비슷한 Skill로 LLM을 불러 Skill JSON 초안을 만듭니다. JSON을 못 읽으면 1번 다시 시도합니다. |
| `skill_validator.py` | 허용 Tool인지, 인자가 `contracts.py`의 형식에 맞는지 확인하고, 위험도(low / medium / high)를 정하고, 위험 Tool(강퇴·차단·역할 제거) 바로 앞에 승인 단계(`request_user_approval`)를 자동으로 넣습니다. |
| `skill_validator.check_skill_for_publish` | 커뮤니티 공개 전 검증 (아래 2-2) |
| `review_summarizer.py` | 리뷰 3개 이상이면 요약. 키가 있으면 LLM 두 문장, 없으면 평균·좋은/아쉬운 리뷰 수·자주 나온 말 |
| `prompts/skill_system.txt` | 생성 규칙 프롬프트 |
| `contracts.py` | 허용 Tool 11개와 인자 형식, 입출력 형식 (백엔드와 공동 관리) |

**다시 만들기:** JSON을 못 읽거나 검증에 실패하면(`UNKNOWN_TOOL`, `INVALID_ARGS`) 문제를 LLM에 알려 주고 1번 다시 만듭니다. 두 경우가 1번을 함께 씁니다.

**대상 인자:** `user_id`를 비워 두면 바로 앞 단계 결과 전체가 대상입니다. 그래서 앞 단계가 있으면 `user_id`가 필수여도 비워 둘 수 있습니다. 첫 단계에서는 비울 수 없습니다.

생성 실패 시 `SkillGenerationError`의 `code`:

| code | 뜻 |
|---|---|
| `LLM_CALL_FAILED` | API 호출 실패 (키, 네트워크, 한도) |
| `PARSE_FAILED` | 다시 시도한 뒤에도 JSON을 읽지 못함 |
| `EMPTY_STEPS` | JSON은 받았지만 단계가 비어 있음 |
| `UNSUPPORTED_REQUEST` | 허용 Tool로는 만들 수 없는 요청 (다시 시도하지 않음) |
| `UNKNOWN_TOOL` | 다시 만든 뒤에도 허용되지 않은 Tool이 들어 있음 |
| `INVALID_ARGS` | 다시 만든 뒤에도 인자가 형식에 맞지 않음 |
| `VALIDATION_FAILED` | 검증 실패 (View에서 기록) |

API 키가 없으면 LLM을 부르지 않고 연동 테스트용 기본 초안을 돌려줍니다.

### 2-2. 커뮤니티 공개 전 검증

`check_skill_for_publish(skill)` → `{ok, errors, warnings, fixed_skill}`

| 규칙 | 걸리면 |
|---|---|
| 1. steps가 있고 order가 1부터 빠짐없이 이어짐 | 공개 불가 (`EMPTY_STEPS`, `INVALID_ORDER`) |
| 2. 모든 Tool이 허용 목록에 있음 | 공개 불가 (`UNKNOWN_TOOL`) |
| 3. 인자가 형식에 맞음 | 공개 불가 (`INVALID_ARGS`) |
| 4. required_tools가 실제 단계와 같음 | 고치고 경고 (`REQUIRED_TOOLS_FIXED`) |
| 5·6. 위험도와 승인 단계가 맞음 | 고치고 경고 (`RISK_ADJUSTED`) |
| 7. 채널·멤버·역할 ID가 고정돼 있지 않음 | 경고 (`HARDCODED_ID`). `items`에 가져갈 때 다시 골라야 하는 값 목록 |

## 3. 테스트

```
pytest -v
```
