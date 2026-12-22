"""수집한 명령어를 SkillCord Skill 형식으로 정제합니다.

설명은 원문을 그대로 두고, 한국어로도 검색되도록 키워드 태그만 덧붙입니다.
평점·조회 수·사용 횟수는 지어내지 않고 모두 0으로 시작합니다.
"""

import re

# 이름만으로 뜻을 알 수 없는 YAGPDB 하위 명령어(Create, List 등)에 붙일 앞말
NAME_PREFIXES = {
    'automod/': 'automod', 'rolecommands/': 'rolemenu', 'rsvp/': 'event',
    'tickets/': 'ticket', 'customcommands/': 'customcommand', 'timezonecompanion/': 'timezone',
    'reputation/': 'reputation', 'src/giveaway/': 'giveaway',
}
PREFIX_EXCEPT = {'rolecommands/': {'role'}}

# 같은 기능을 다시 정의한 파일(슬래시 명령어용 사본 등)
EXCLUDED_PATHS = (
    'retrigger/slash', 'bot/exts/info/doc/', 'bot/exts/utils/snekbox/', 'bot/exts/utils/internal',
    'bot/exts/utils/extensions', 'bot/exts/utils/bot.py', 'bot/exts/info/patreon',
    'bot/exts/info/pep', 'bot/exts/info/pypi', 'bot/exts/info/source', 'bot/exts/info/resources',
    'bot/exts/moderation/metabase',
)

# 봇 개발자·소유자 전용이거나 서버 운영과 무관한 명령어
EXCLUDED_NAMES = re.compile(
    r'(^|_)(eval|creds|credentials|monkeypatch|addeval|rmeval|testing|appid|handler|minified|'
    r'fixscheduledccs|struct|cc2file|zen|8ball|bitcoin|covid|pokedex|proxies|urban|ud|github|paste|'
    r'hastebin|isit|math|presence|source|about|feedback|checkcheater|topservers|newservers|'
    r'getguilds?|setguildjoin|removeguildjoin|ownercleanup|cogstats|newssetup|migratealias|'
    r'migratecustomcom|tagsettings|global|guilds|botinvite|invite|birthday|loudsudo|sudo|clyde|'
    r'bypass|forgetme|repo|leave_feed|raw_json|patreon|bot|stateinfo)($|_)'
)
EXCLUDED_DESCRIPTIONS = re.compile(
    r'not implemented|bot owner|api (key|token|version)|client_id|for debugging|^pong|through discord$', re.I
)

# (카테고리, 이름에 대한 정규식) — 폴더 기본값보다 먼저 적용
CATEGORY_RULES = [
    ('welcome', r'welcome|farewell|goodbye|greeting|joinmessage|^autorole|^leave$|^verify|^sticky$'),
    ('analytics', r'(^|_)(stats|leaderboard|rank|usage)($|_)|^(serverstats|channelstats|nummembers|topmembers|counter)$'
                  r'|^cmd_|uniquemembers'),
    ('moderation', r'^(anti|autodelete|automod|maxwarn|modlog|snipe|ghostping|flag_message|pruneroles)'),
    ('alert', r'^(embed|echo|send|embedsay|remind)($|_)'),
]

KEYWORDS = [
    (r'\bunban', '차단해제'), (r'\b(temp|soft|hack|clean|shadow_?)?ban(s|ned)?\b', '차단'),
    (r'\bkick(s|ed)?\b', '강퇴'), (r'\b(un)?mutes?\b|\btimeouts?\b|silence', '뮤트'),
    (r'\bwarn', '경고'), (r'infraction|violation', '제재기록'),
    (r'\broles?\b|autorole|selfrole', '역할'), (r'\b(members?|users?)\b', '멤버'),
    (r'\bchannels?\b', '채널'), (r'\b(servers?|guilds?)\b', '서버'),
    (r'welcom|greeting|join message|joinmessage', '환영'), (r'goodbye|farewell|\bleaves?\b', '퇴장'),
    (r'giveaway', '추첨'), (r'\bevents?\b', '이벤트'), (r'remind', '리마인더'),
    (r'notif|announce|alert', '알림'), (r'\bembeds?\b', '임베드'),
    (r'\bmessages?\b', '메시지'), (r'delete|remove|purge|clear|clean', '삭제'),
    (r'\b(add|adds|create|creates|start|starts)\b', '추가'), (r'\bedit|change|modify|rename', '수정'),
    (r'\b(list|lists|show|shows|view|views|display|displays|get|gets|info|information)\b', '조회'),
    (r'\b(set|sets|setup|toggle|toggles|enable|disable|configure)\b', '설정'),
    (r'\bstats?\b|statistic|leaderboard|\brank|\bcount\b|\bnumber of (members|users|messages)', '통계'),
    (r'\blogs?\b|logging|modlog', '로그'), (r'ticket', '티켓'), (r'suggest', '건의'),
    (r'\bpolls?\b|\bvot', '투표'), (r'translat', '번역'), (r'weather', '날씨'),
    (r'starboard', '스타보드'), (r'\btags?\b|slashtag', '태그'), (r'trigger', '자동응답'),
    (r'reaction|emoji', '이모지'), (r'\binvites?\b|invite link', '초대'), (r'verif', '인증'),
    (r'\bthreads?\b', '스레드'), (r'permission', '권한'), (r'\block|lockdown|shut down', '잠금'),
    (r'slowmode', '슬로우모드'), (r'nickname|\bnick\b', '닉네임'), (r'\bvoice\b', '음성'),
    (r'spam|raid|filter|blocklist|blacklist', '차단목록·필터'), (r'twitch', '트위치'),
    (r'twitter|tweet', '트위터'), (r'reddit', '레딧'), (r'\bnews\b|headline', '뉴스'),
    (r'webhook', '웹훅'), (r'time ?zone|timestamp|\btime\b', '시간'), (r'avatar', '아바타'),
    (r'highlight', '키워드알림'), (r'\bxp\b|level(ing|up| of)', '레벨'), (r'prefix', '접두사'),
]

HIGH_ACTION = re.compile(
    r'\b(ban|bans|kick|kicks|softban|purge|lockdown|shut down)\b'
    r'|^(delete|deletes|remove|removes) (a role|all messages|messages|multiple roles|roles'
    r'|a number of messages|the specified amount of messages)'
    r'|^delete all (messages|webhooks)',
    re.I,
)
# 위 단어가 있어도 설정을 켜고 끄거나 제재를 푸는 명령어는 high가 아님
NOT_HIGH = re.compile(r'^(toggle|set|prematurely|unbans?|creates? a ban chart)\b|blacklist', re.I)
LOW_ACTION = re.compile(
    r'^(view|views|show|shows|list|lists|get|gets|display|displays|check|checks|info|information|search|returns?'
    r'|preview|explain|instructions|see|current|leaderboard|details|fetch|find)\b', re.I,
)


def _step(tool: str, **args) -> dict:
    return {'tool': tool, 'args': args}


def _approved(tool: str, **args) -> list[dict]:
    return [_step('request_user_approval', action=tool), _step(tool, **args)]


_MEMBER = {'user_id': '대상멤버ID'}
_USER = [_step('get_member_by_id', **_MEMBER)]
_KICK = _approved('kick_member', **_MEMBER, reason='사유')
_BAN = _approved('ban_member', **_MEMBER, reason='사유')
_MESSAGE = [_step('send_channel_message', channel_id='대상채널ID', content='보낼 내용')]

# 허용 Tool만으로 원래 기능을 그대로 할 수 있는 명령어. 하나씩 눈으로 확인해 넣었습니다.
TOOL_STEPS = {
    ('python-discord/bot', 'kick'): _KICK,
    ('python-discord/bot', 'roles'): [_step('get_roles')],
    ('python-discord/bot', 'echo'): _MESSAGE,
    ('botlabs-gg/yagpdb', 'whois'): _USER,
    ('botlabs-gg/yagpdb', 'listroles'): [_step('get_roles')],
    ('yagpdb-cc/yagpdb-cc', 'user'): _USER,
    ('Kkrypt0nn/Python-Discord-Bot-Template', 'hackban'): _BAN,
    ('AlexFlipnote/discord_bot.py', 'member'): _USER,
    ('AlexFlipnote/discord_bot.py', 'joinedat'): _USER,
    ('TrustyJAID/Trusty-cogs', 'getroles'): [_step('get_roles')],
    ('phenom4n4n/phen-cogs', 'role_members'): [_step('get_members_by_role', role_name='대상역할')],
    ('phenom4n4n/phen-cogs', 'role_add'): [_step('assign_role', **_MEMBER, role_name='대상역할')],
    ('phenom4n4n/phen-cogs', 'role_remove'): _approved('remove_role', **_MEMBER, role_name='대상역할'),
    # 12/21 추가: 역할 멤버 수 보기, 서버 멤버 수 보기, 모든 멤버에게 역할 부여
    ('botlabs-gg/yagpdb', 'roleinfo'): [
        _step('get_members_by_role', role_name='대상역할'),
        _step('send_channel_message', summary=True),
    ],
    ('TrustyJAID/Trusty-cogs', 'nummembers'): [
        _step('get_members', limit=500),
        _step('send_channel_message', summary=True),
    ],
    ('phenom4n4n/phen-cogs', 'role_all'): [
        _step('get_members', limit=500),
        _step('assign_role', role_name='대상역할'),
    ],
}

# 키워드 규칙에 걸리지 않는 명령어에 직접 붙인 검색용 태그 (12/21, 태그 없는 20건)
EXTRA_TAGS = {
    'reputation_take': ['평판', '점수'],
    'rolemenu_update': ['역할', '메뉴', '설정'],
    'rolemenu_complete': ['역할', '메뉴'],
    'report_system_cancel_report': ['신고', '취소'],
    'report_system_custom_report': ['신고'],
    'ghostping_v1': ['고스트핑', '멘션', '감지'],
    'ghostping_v2': ['고스트핑', '멘션', '감지'],
    'preview': ['색상', '변환'],
    'send': ['임베드', '메시지', '전송'],
    'world_clock': ['시간', '세계시계'],
    'help_forum_close': ['도움', '포럼', '닫기'],
    'defcon_status': ['비상모드', '서버', '상태'],
    'modpings_on': ['운영진', '호출'],
    'talentpool_append_reason': ['후보', '추천'],
    'automod': ['자동관리', '설정'],
    'uptime': ['봇', '가동시간'],
    'tinyurl': ['링크', '단축'],
    'wiki': ['위키', '검색'],
    'cmd_csv': ['통계', '명령어', '내보내기'],
    'pm': ['DM', '메시지'],
}


def normalize_name(name: str) -> str:
    return re.sub(r'[^0-9a-z가-힣]+', '_', name.lower()).strip('_')


def clean_description(text: str) -> str:
    text = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    text = text.replace('\\n', ' ').replace('`[p]', '`')
    text = re.sub(r'\s+', ' ', text).strip(' -:')
    if len(text) > 300:
        text = text[:300].rsplit(' ', 1)[0] + '…'
    return text[:1].upper() + text[1:]


def keywords_for(name: str, description: str) -> list[str]:
    text = f"{name.replace('_', ' ')} {description}".lower()
    words = [word for pattern, word in KEYWORDS if re.search(pattern, text)]
    if '차단해제' in words and '차단' in words:  # 밴 해제가 '차단' 요청에 걸리지 않게
        words.remove('차단')
    return words[:6]


def estimate_risk(description: str) -> str:
    """Tool이 없는 카탈로그용 Skill의 위험도 추정 (조회 low / 변경 medium / 강퇴·차단·대량 삭제 high)."""
    if LOW_ACTION.search(description):
        return 'low'
    if HIGH_ACTION.search(description) and not NOT_HIGH.search(description):
        return 'high'
    return 'medium'


def to_skill(raw: dict, source: dict) -> dict | None:
    """명령어 한 건을 Skill로 바꿉니다. 수집 대상이 아니면 None."""
    path = raw['path']
    category = next((c for f, c in source['folders'].items() if path.startswith(f)), None)
    if category is None or path.startswith(EXCLUDED_PATHS):
        return None

    name = normalize_name(raw['name'])
    for folder, prefix in NAME_PREFIXES.items():
        if path.startswith(folder) and prefix not in name and name not in PREFIX_EXCEPT.get(folder, ()):
            name = f'{prefix}_{name}'
    description = clean_description(raw['description'])
    if EXCLUDED_NAMES.search(name) or EXCLUDED_DESCRIPTIONS.search(description):
        return None
    if len(description) < 10 or len(name) > 100:
        return None

    for rule_category, pattern in CATEGORY_RULES:
        if re.search(pattern, name):
            category = rule_category
            break

    steps = [{'order': i, **s} for i, s in enumerate(TOOL_STEPS.get((source['repo'], name), []), start=1)]
    tools = list(dict.fromkeys(s['tool'] for s in steps))
    tags = keywords_for(name, description) or EXTRA_TAGS.get(name, [])
    return {
        'name': name,
        'original': description,
        'description': description,
        'tags': tags,
        'category_slug': category,
        'steps': steps,
        'required_tools': tools,
        'source_url': f"https://github.com/{source['repo']}/blob/{source['commit']}/{path}#L{raw['line']}",
    }


def deduplicate(skills: list[dict]) -> list[dict]:
    """이름이 같거나, 같은 저장소에서 설명까지 같은 Skill은 먼저 나온 것만 남깁니다."""
    names, texts, result = set(), set(), []
    for skill in skills:
        repo = '/'.join(skill['source_url'].split('/')[3:5])
        text_key = (repo, skill['original'].lower())
        # 실행 가능한 Skill이 다른 저장소의 같은 이름에 밀리지 않도록 이름만 확인
        if skill['name'] in names or (text_key in texts and not skill['steps']):
            continue
        names.add(skill['name'])
        texts.add(text_key)
        result.append(skill)
    return result
