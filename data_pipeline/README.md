# Data Pipeline (F1204 — 500+ 실데이터 수집)

공개 오픈소스 Discord 봇 저장소의 실제 명령어를 모아 `skills/fixtures/skills.json`으로 변환합니다.
모든 데이터에는 원본 코드 위치(`source_url`)가 있으며, 임의로 만든 Skill은 없습니다.

## 실행

```bash
python data_pipeline/collect_skills.py   # git 필요, 커밋이 고정돼 있어 결과가 항상 같음
python manage.py loaddata skills.json
```

## 파일

| 파일 | 역할 |
|---|---|
| `sources.py` | 출처 저장소, 라이선스, 기준 커밋, 수집할 폴더와 카테고리 |
| `extractors.py` | 소스 코드에서 명령어 이름·설명·줄 번호 추출 (코드를 실행하지 않고 읽기만 함) |
| `cleaning.py` | 이름·설명 정리, 제외 규칙, 카테고리·키워드·위험도·Tool 매핑, 중복 제거 |
| `collect_skills.py` | 전체 실행 → fixture 저장 (설명은 `translations_ko.json`의 한국어 번역을 씀) |
| `translations_ko.json` | 원문(영어) 설명의 한국어 번역. `source_url`을 키로 `name`·`en`(원문)·`ko`(번역)를 저장 |

## 정제 규칙

- **원본 그대로인 값**: 명령어 이름(소문자·`_`로 통일, 일부는 기능 이름을 앞에 붙임), 출처 URL
- **설명**: 원문 첫 문단을 한국어로 번역한 문장 (12/21). 한국어 요청과 비교하는 검색·추천 정확도를 높이려고 번역했고, 원문은 `translations_ko.json`의 `en`에 그대로 남아 있습니다. 번역은 AI(Claude)로 만들었으며 긴 원문은 기능이 드러나게 줄였습니다. 번역이 없는 명령어는 원문을 씁니다
- **규칙으로 붙인 값**
  - 카테고리: 원본 폴더 기준, 일부는 이름 규칙으로 조정
  - 한국어 키워드: `tags` 칸에 `["강퇴", "멤버"]` 형태로 저장. 한국어 검색·추천용. 규칙에 걸리지 않는 20건은 `cleaning.EXTRA_TAGS`에 직접 붙임
  - 위험도: 조회 `low` / 변경 `medium` / 강퇴·차단·대량 삭제 `high`
- **실행 가능(`is_executable=true`)**: 허용 Tool만으로 같은 기능을 할 수 있는 것만 직접 확인해 `steps`를 넣음 (15건, 12/21에 `roleinfo`·`nummembers`·`role_all` 추가). 나머지는 탐색·추천용이며 `steps`가 비어 있음
- **평점·조회 수·사용 횟수**: 지어내지 않고 모두 0
- **제외**: 봇 소유자·개발자 전용, 게임·밈, 미구현 명령어, 이름이나 설명이 겹치는 명령어

## 출처와 라이선스 (2026-12-15 확인)

| 저장소 | 라이선스 | 저작권 표시 | 커밋 | 건수 |
|---|---|---|---|---|
| [botlabs-gg/yagpdb](https://github.com/botlabs-gg/yagpdb) | [MIT](https://github.com/botlabs-gg/yagpdb/blob/9ecd56ac8ec80cfe94c56928369e6e95f63cc26a/LICENSE) | Copyright (c) 2019 jonas747 | `9ecd56a` | 47 |
| [yagpdb-cc/yagpdb-cc](https://github.com/yagpdb-cc/yagpdb-cc) | [MIT](https://github.com/yagpdb-cc/yagpdb-cc/blob/fa723dd351a96454f05e51e68d281cbda197e6ee/LICENSE.md) | Copyright © 2021 YAGPDB-CC contributors | `fa723dd` | 43 |
| [python-discord/bot](https://github.com/python-discord/bot) | [MIT](https://github.com/python-discord/bot/blob/669a8d7f8ddf5def30bd05a8ce51e984d722c6c8/LICENSE) | Copyright (c) 2018 Python Discord | `669a8d7` | 113 |
| [saiteja-madha/discord-js-bot](https://github.com/saiteja-madha/discord-js-bot) | [MIT](https://github.com/saiteja-madha/discord-js-bot/blob/4ecd8c7b03165f70c7cf3db3a22935e14fcad0e7/LICENSE) | Copyright (c) 2025 Saiteja Madha | `4ecd8c7` | 54 |
| [Kkrypt0nn/Python-Discord-Bot-Template](https://github.com/Kkrypt0nn/Python-Discord-Bot-Template) | [Apache-2.0](https://github.com/Kkrypt0nn/Python-Discord-Bot-Template/blob/043fa1d64bd4595170ad86044ab2ee80369bc4df/LICENSE.md) | Copyright 2021 Krypton | `043fa1d` | 7 |
| [AlexFlipnote/discord_bot.py](https://github.com/AlexFlipnote/discord_bot.py) | [MIT](https://github.com/AlexFlipnote/discord_bot.py/blob/e616ff8bde8794c2d5eaaf583818a4d58dd7da33/LICENSE) | Copyright (c) 2023 AlexFlipnote | `e616ff8` | 4 |
| [cree-py/RemixBot](https://github.com/cree-py/RemixBot) | [MIT](https://github.com/cree-py/RemixBot/blob/74517e90d88cf102e7a0787a098d1de6ea4a6e08/LICENSE) | Copyright (c) 2017-2018 Cree-Py | `74517e9` | 8 |
| [TrustyJAID/Trusty-cogs](https://github.com/TrustyJAID/Trusty-cogs) | [MIT](https://github.com/TrustyJAID/Trusty-cogs/blob/9cb481c9845d345859da263ed21f3ca734ec8be6/LICENSE.txt) | Copyright (c) 2017-present TrustyJAID | `9cb481c` | 286 |
| [flaree/flare-cogs](https://github.com/flaree/flare-cogs) | [MIT](https://github.com/flaree/flare-cogs/blob/d51525d33ca99022a6da773fcc884809eaf8c559/LICENSE) | Copyright (c) 2022 - Present Jamie | `d51525d` | 122 |
| [phenom4n4n/phen-cogs](https://github.com/phenom4n4n/phen-cogs) | [MIT](https://github.com/phenom4n4n/phen-cogs/blob/5b12bd42831bded0e52a67a4eef19616f10bbe25/LICENSE) | Copyright (c) 2020-present phenom4n4n | `5b12bd4` | 136 |
