# Skills Fixtures

`data_pipeline/`에서 수집·정제한 실제 Skill 820건(실행 가능 15건)과 카테고리 5건입니다.
설명은 한국어 번역, 검색용 태그는 `tags` 칸에 있습니다.
직접 고치지 말고 `data_pipeline/`의 규칙을 바꾼 뒤 다시 생성하세요.

```bash
python manage.py loaddata skills.json
```

출처와 라이선스는 [`data_pipeline/README.md`](../../data_pipeline/README.md)에 있습니다.

## 시연용 Skill (`demo_skills.json`)

가입일 필터를 보여주려고 직접 만든 Skill 2건입니다. 수집 데이터가 아니라서 파일을 나눴고, 번호(9001~)도 겹치지 않습니다.
`skills.json`을 먼저 넣은 뒤 실행하세요.

```bash
python manage.py loaddata demo_skills.json
```

- `demo_recent_joiners`: 2026-12-01 이후 가입한 멤버 목록
- `demo_role_recent_joiners`: 선택한 역할 + 2026-12-01 이후 가입 (장착할 때 역할 이름을 설정해야 합니다)
