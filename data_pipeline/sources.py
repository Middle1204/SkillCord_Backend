"""수집 출처 목록.

- license: 각 저장소의 LICENSE 파일에서 직접 확인한 값 (2026-12-15)
- commit: 수집 기준 커밋. 고정해 두어 언제 다시 돌려도 같은 결과가 나옵니다.
- folders: 서버 운영에 쓰는 폴더만 고르고 기본 카테고리를 정합니다.
  여기 없는 폴더(게임, 밈, 개발자 도구 등)는 수집하지 않습니다.
"""

SOURCES = [
    {
        'repo': 'botlabs-gg/yagpdb', 'license': 'MIT', 'extractor': 'yagpdb', 'commit': '9ecd56ac8ec80cfe94c56928369e6e95f63cc26a',
        'folders': {
            'automod/': 'moderation', 'logs/': 'analytics', 'moderation/': 'moderation',
            'reminders/': 'alert', 'rolecommands/': 'utility', 'rsvp/': 'alert',
            'reputation/': 'utility', 'serverstats/': 'analytics', 'tickets/': 'utility',
            'customcommands/': 'utility', 'timezonecompanion/': 'utility',
            'stdcommands/customembed/': 'alert', 'stdcommands/simpleembed/': 'alert',
            'stdcommands/listroles/': 'utility', 'stdcommands/roleinfo/': 'utility',
            'stdcommands/poll/': 'utility', 'stdcommands/undelete/': 'moderation',
            'stdcommands/viewperms/': 'utility', 'stdcommands/currenttime/': 'utility',
            'stdcommands/invite/': 'utility', 'stdcommands/weather/': 'utility',
        },
    },
    {
        'repo': 'yagpdb-cc/yagpdb-cc', 'license': 'MIT', 'extractor': 'yagpdb_cc', 'commit': 'fa723dd351a96454f05e51e68d281cbda197e6ee',
        'folders': {
            'src/afk/': 'utility', 'src/birthday/': 'alert', 'src/giveaway/': 'alert',
            'src/info/': 'utility', 'src/leveling/': 'analytics', 'src/moderation/': 'moderation',
            'src/suggestion/': 'utility', 'src/tags/': 'utility', 'src/utilities/': 'utility',
            'src/fun/qotd/': 'alert', 'src/fun/starboard_v2/': 'utility',
        },
    },
    {
        'repo': 'python-discord/bot', 'license': 'MIT', 'extractor': 'python', 'commit': '669a8d7f8ddf5def30bd05a8ce51e984d722c6c8',
        'folders': {
            'bot/exts/filtering/': 'moderation', 'bot/exts/moderation/': 'moderation',
            'bot/exts/recruitment/': 'moderation', 'bot/exts/help_channels/': 'utility',
            'bot/exts/info/': 'utility', 'bot/exts/utils/': 'utility',
        },
    },
    {
        'repo': 'saiteja-madha/discord-js-bot', 'license': 'MIT', 'extractor': 'js', 'commit': '4ecd8c7b03165f70c7cf3db3a22935e14fcad0e7',
        'folders': {
            'src/commands/admin/': 'utility', 'src/commands/giveaways/': 'alert',
            'src/commands/information/': 'utility', 'src/commands/invites/': 'analytics',
            'src/commands/moderation/': 'moderation', 'src/commands/stats/': 'analytics',
            'src/commands/suggestions/': 'utility', 'src/commands/ticket/': 'utility',
            'src/commands/utility/': 'utility', 'src/commands/social/': 'utility',
        },
    },
    {
        'repo': 'Kkrypt0nn/Python-Discord-Bot-Template', 'license': 'Apache-2.0', 'extractor': 'python',
        'commit': '043fa1d64bd4595170ad86044ab2ee80369bc4df',
        'folders': {'cogs/moderation.py': 'moderation', 'cogs/general.py': 'utility'},
    },
    {
        'repo': 'AlexFlipnote/discord_bot.py', 'license': 'MIT', 'extractor': 'python', 'commit': 'e616ff8bde8794c2d5eaaf583818a4d58dd7da33',
        'folders': {'cogs/mod.py': 'moderation', 'cogs/discord.py': 'utility', 'cogs/info.py': 'utility'},
    },
    {
        'repo': 'cree-py/RemixBot', 'license': 'MIT', 'extractor': 'python', 'commit': '74517e90d88cf102e7a0787a098d1de6ea4a6e08',
        'folders': {
            'cogs/mod.py': 'moderation', 'cogs/config.py': 'utility',
            'cogs/info.py': 'utility', 'cogs/utility.py': 'utility',
        },
    },
    {
        'repo': 'TrustyJAID/Trusty-cogs', 'license': 'MIT', 'extractor': 'python', 'commit': '9cb481c9845d345859da263ed21f3ca734ec8be6',
        'folders': {
            'automod/': 'moderation', 'extendedmodlog/': 'moderation', 'inviteblocklist/': 'moderation',
            'retrigger/': 'moderation', 'roletools/': 'utility', 'serverstats/': 'utility',
            'starboard/': 'utility', 'eventposter/': 'alert', 'twitch/': 'alert', 'tweets/': 'alert',
            'reddit/': 'alert', 'welcome/': 'welcome', 'translate/': 'utility', 'timestamp/': 'utility',
            'weather/': 'utility',
        },
    },
    {
        'repo': 'flaree/flare-cogs', 'license': 'MIT', 'extractor': 'python', 'commit': 'd51525d33ca99022a6da773fcc884809eaf8c559',
        'folders': {
            'antispam/': 'moderation', 'mod/': 'moderation', 'snipe/': 'moderation',
            'commandstats/': 'analytics', 'voicetracker/': 'analytics', 'rolehistory/': 'analytics',
            'emailverify/': 'welcome', 'joinmessage/': 'welcome', 'giveaways/': 'alert',
            'highlight/': 'alert', 'redditpost/': 'alert', 'news/': 'alert', 'tips/': 'alert',
            'permchecker/': 'utility', 'userinfo/': 'utility', 'threadbumper/': 'utility',
            'trigger/': 'utility', 'forward/': 'utility',
        },
    },
    {
        'repo': 'phenom4n4n/phen-cogs', 'license': 'MIT', 'extractor': 'python', 'commit': '5b12bd42831bded0e52a67a4eef19616f10bbe25',
        'folders': {
            'altdentifier/': 'moderation', 'lock/': 'moderation',
            'permissionslocker/': 'moderation', 'disboardreminder/': 'alert', 'embedutils/': 'alert',
            'webhook/': 'alert', 'linkquoter/': 'utility', 'prefix/': 'utility',
            'roleutils/': 'utility', 'slashtags/': 'utility', 'tags/': 'utility',
            'forcemention/': 'alert', 'banchart/': 'analytics',
        },
    },
]
