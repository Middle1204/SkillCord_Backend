"""공개 Discord 봇 저장소에서 실제 명령어를 모아 skills/fixtures/skills.json을 만듭니다.

    python data_pipeline/collect_skills.py

git이 필요합니다. 받은 저장소는 data_pipeline/.cache/에 두며 커밋하지 않습니다.
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai_engine.skill_validator import validate_skill  # noqa: E402
from data_pipeline.cleaning import deduplicate, estimate_risk, to_skill  # noqa: E402
from data_pipeline.extractors import EXTRACTORS  # noqa: E402
from data_pipeline.sources import SOURCES  # noqa: E402

CACHE_DIR = ROOT / 'data_pipeline' / '.cache'
OUTPUT_PATH = ROOT / 'skills' / 'fixtures' / 'skills.json'
# 원문(영어) 설명의 한국어 번역. source_url → {'name', 'en', 'ko'}
TRANSLATIONS_PATH = ROOT / 'data_pipeline' / 'translations_ko.json'
COLLECTED_AT = '2026-12-15T00:00:00Z'
MIN_SKILLS = 500
MAX_URL_LENGTH = 200  # Skill.source_url(URLField) 길이 제한

CATEGORIES = [
    (1, '모더레이션', 'moderation', '서버 멤버 관리, 역할 정리, 자동 경고/강퇴'),
    (2, '유틸리티', 'utility', '멤버/역할 조회, 검색, 서버 정보 요약'),
    (3, '웰컴 · 온보딩', 'welcome', '신규 멤버 환영 메시지 및 초기 역할 부여'),
    (4, '알림 · 공지', 'alert', '일정 알림, 공지 전송, 이벤트 안내'),
    (5, '통계 · 분석', 'analytics', '멤버 분포, 역할별 인원 통계'),
]


def fetch(source: dict) -> Path:
    """저장소를 고정된 커밋으로 받습니다."""
    target = CACHE_DIR / source['repo'].replace('/', '__')

    def git(*args):
        subprocess.run(['git', '-C', str(target), *args], check=True, capture_output=True)

    if not (target / '.git').exists():
        target.mkdir(parents=True, exist_ok=True)
        git('init', '-q')
        git('remote', 'add', 'origin', f"https://github.com/{source['repo']}.git")
    git('fetch', '-q', '--depth', '1', 'origin', source['commit'])
    git('checkout', '-q', '--force', source['commit'])
    return target


def collect() -> list[dict]:
    skills = []
    for source in SOURCES:
        raws = list(EXTRACTORS[source['extractor']](fetch(source)))
        picked = [s for s in (to_skill(raw, source) for raw in raws) if s]
        print(f"{source['repo']}: 명령어 {len(raws)}개 중 {len(picked)}개 선택")
        skills.extend(picked)
    return [s for s in deduplicate(skills) if len(s['source_url']) <= MAX_URL_LENGTH]


def load_translations() -> dict:
    if not TRANSLATIONS_PATH.exists():
        return {}
    return json.loads(TRANSLATIONS_PATH.read_text(encoding='utf-8'))


def to_fixture(skills: list[dict], translations: dict | None = None) -> list[dict]:
    """설명은 번역이 있으면 한국어, 없으면 원문(영어)을 쓴다. 태그는 tags 칸에 넣는다."""
    translations = load_translations() if translations is None else translations
    category_pk = {slug: pk for pk, _, slug, _ in CATEGORIES}
    records = [
        {'model': 'skills.category', 'pk': pk, 'fields': {'name': name, 'slug': slug, 'description': desc}}
        for pk, name, slug, desc in CATEGORIES
    ]
    for pk, skill in enumerate(skills, start=1):
        executable = bool(skill['steps'])
        if executable:
            result = validate_skill({'steps': skill['steps']})
            if not result.is_valid:
                raise ValueError(f"{skill['name']}: {result.errors}")
            risk = result.risk_level
        else:
            risk = estimate_risk(skill['original'])
        records.append(
            {
                'model': 'skills.skill',
                'pk': pk,
                'fields': {
                    'author': None,
                    'category': category_pk[skill['category_slug']],
                    'name': skill['name'],
                    'description': translations.get(skill['source_url'], {}).get('ko') or skill['description'],
                    'tags': skill['tags'],
                    'steps': skill['steps'],
                    'required_tools': skill['required_tools'],
                    'risk_level': risk,
                    'source_type': 'collected',
                    'is_executable': executable,
                    'source_url': skill['source_url'],
                    'avg_rating': '0.00',
                    'view_count': 0,
                    'use_count': 0,
                    'status': 'active',
                    'version': 1,
                    'created_at': COLLECTED_AT,
                    'updated_at': COLLECTED_AT,
                },
            }
        )
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()

    skills = collect()
    if len(skills) < MIN_SKILLS:
        raise SystemExit(f'{len(skills)}건뿐입니다. {MIN_SKILLS}건 이상이어야 합니다.')
    args.output.write_text(
        json.dumps(to_fixture(skills), ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print(f'\n총 {len(skills)}건 → {args.output}')
    print('카테고리:', dict(Counter(s['category_slug'] for s in skills)))
    print('실행 가능:', sum(bool(s['steps']) for s in skills))
    missing = [s['name'] for s in skills if s['source_url'] not in load_translations()]
    if missing:
        print(f'번역 없음 {len(missing)}건 (원문 설명 사용):', ', '.join(missing[:10]))


if __name__ == '__main__':
    main()
