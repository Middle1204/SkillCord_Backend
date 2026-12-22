import sys
import types
import unittest
from unittest import mock

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.skill_generator import (
    ERROR_EMPTY_STEPS,
    ERROR_LLM_AUTH,
    ERROR_LLM_CALL,
    ERROR_PARSE_FAILED,
    ERROR_UNSUPPORTED,
    MAX_TAGS,
    SkillGenerationError,
    generate_skill,
)


def _fake_openai(contents, raise_exc=None):
    """contents 순서대로 응답하는 가짜 openai 모듈. calls에 호출 기록이 쌓인다."""
    calls = []

    class _Completions:
        def create(self, **kwargs):
            calls.append(kwargs)
            if raise_exc:
                raise raise_exc
            content = contents[len(calls) - 1]
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))],
                usage=types.SimpleNamespace(total_tokens=10),
            )

    class OpenAI:
        def __init__(self, **kwargs):
            self.chat = types.SimpleNamespace(completions=_Completions())

    return types.SimpleNamespace(OpenAI=OpenAI), calls


GOOD = '{"name": "x", "description": "d", "category_slug": "utility", "steps": [{"order": 1, "tool": "get_members", "args": {}}]}'


class GeneratorTests(unittest.TestCase):
    def _run(self, contents, raise_exc=None, **kwargs):
        module, calls = _fake_openai(contents, raise_exc)
        with mock.patch.dict(sys.modules, {'openai': module}):
            return generate_skill('멤버 보여줘', ALLOWED_TOOLS, api_key='k', **kwargs), calls

    def test_success_first_try(self):
        draft, calls = self._run([GOOD])
        self.assertEqual(len(calls), 1)
        self.assertEqual(draft['token_usage'], 10)

    def test_retries_once_on_bad_json(self):
        draft, calls = self._run(['not json', GOOD])
        self.assertEqual(len(calls), 2)
        self.assertEqual(draft['token_usage'], 20)

    def test_parse_failed_after_retry(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run(['bad', '[1,2]'])
        self.assertEqual(ctx.exception.code, ERROR_PARSE_FAILED)
        self.assertEqual(ctx.exception.token_usage, 20)

    def test_empty_steps(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            # 빈 steps는 한 번 다시 요청하므로 두 번 다 비어 있어야 실패한다
            self._run(['{"name": "x", "steps": []}', '{"name": "x", "steps": []}'])
        self.assertEqual(ctx.exception.code, ERROR_EMPTY_STEPS)

    def test_llm_call_failure(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run([], raise_exc=RuntimeError('401'))
        self.assertEqual(ctx.exception.code, ERROR_LLM_CALL)

    def test_llm_auth_failure_raises_key_required(self):
        class FakeAuthError(Exception):
            status_code = 401

        with self.assertRaises(SkillGenerationError) as ctx:
            self._run([], raise_exc=FakeAuthError('Invalid API key'))
        self.assertEqual(ctx.exception.code, ERROR_LLM_AUTH)
        self.assertIn('유효한 API 키', ctx.exception.message)

    def test_empty_openai_base_url_env_does_not_break_client(self):
        import os
        from ai_engine._llm_client import create_openai_client

        with mock.patch.dict(os.environ, {'OPENAI_BASE_URL': ''}):
            client = create_openai_client(api_key='sk-test')
            self.assertTrue(str(client.base_url).startswith('https://'))

    def test_similar_skills_go_into_system_prompt(self):
        _, calls = self._run([GOOD], similar_skills=[{'name': 'welcome_role', 'description': 'd', 'steps': []}])
        self.assertIn('welcome_role', calls[0]['messages'][0]['content'])

    def test_at_most_five_similar_skills_go_into_prompt(self):
        similar = [{'name': f'similar_{i}', 'description': 'd', 'steps': []} for i in range(1, 8)]
        _, calls = self._run([GOOD], similar_skills=similar)
        prompt = calls[0]['messages'][0]['content']
        self.assertIn('similar_5', prompt)
        self.assertNotIn('similar_6', prompt)


class TagTests(GeneratorTests.__base__):
    _run = GeneratorTests._run

    def _with_tags(self, tags):
        body = '{"name": "x", "steps": [{"order": 1, "tool": "get_members", "args": {}}], "tags": %s}'
        return self._run([body % tags])[0]['tags']

    def test_tags_are_cleaned(self):
        self.assertEqual(self._with_tags('["#강퇴", " 신입 ", "강퇴", 3]'), ['강퇴', '신입'])

    def test_tags_given_as_text(self):
        self.assertEqual(self._with_tags('"#환영, 인사"'), ['환영', '인사'])

    def test_tags_are_capped(self):
        many = '[' + ','.join(f'"t{i}"' for i in range(9)) + ']'
        self.assertEqual(len(self._with_tags(many)), MAX_TAGS)

    def test_missing_tags_become_empty_list(self):
        self.assertEqual(self._run([GOOD])[0]['tags'], [])

    def test_fallback_draft_has_tags(self):
        self.assertTrue(generate_skill('멤버 보여줘', ALLOWED_TOOLS)['tags'])
        self.assertTrue(generate_skill('신입 강퇴해줘', ALLOWED_TOOLS)['tags'])

    def test_prompt_asks_for_tags(self):
        _, calls = self._run([GOOD])
        self.assertIn('tags', calls[0]['messages'][0]['content'])


class UnsupportedRequestTests(GeneratorTests.__base__):
    _run = GeneratorTests._run

    def test_cannot_build_raises_without_retry(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run(['{"cannot_build": true, "reason": "음성 채널 기능이 없어요."}', GOOD])
        self.assertEqual(ctx.exception.code, ERROR_UNSUPPORTED)
        self.assertIn('음성 채널 기능이 없어요.', ctx.exception.message)
        self.assertEqual(ctx.exception.token_usage, 10)  # 한 번만 호출

    def test_cannot_build_without_reason(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run(['{"cannot_build": true}'])
        self.assertEqual(ctx.exception.message, '지금 있는 기능으로는 만들 수 없는 요청이에요.')

    def test_cannot_build_false_is_normal(self):
        body = '{"cannot_build": false, "name": "x", "steps": [{"order": 1, "tool": "get_members", "args": {}}]}'
        self.assertEqual(self._run([body])[0]['name'], 'x')

    def test_prompt_explains_cannot_build(self):
        _, calls = self._run([GOOD])
        self.assertIn('cannot_build', calls[0]['messages'][0]['content'])


class RegenerateOnValidationTests(GeneratorTests.__base__):
    _run = GeneratorTests._run
    BAD_TOOL = '{"name": "x", "steps": [{"order": 1, "tool": "eval_js", "args": {}}]}'
    BAD_ARGS = '{"name": "x", "steps": [{"order": 1, "tool": "get_members", "args": {"limit": "많이"}}]}'

    def test_regenerates_once_with_errors(self):
        draft, calls = self._run([self.BAD_TOOL, GOOD])
        self.assertEqual(len(calls), 2)
        self.assertIn('eval_js', calls[1]['messages'][-1]['content'])
        self.assertEqual(draft['token_usage'], 20)

    def test_unknown_tool_after_retry(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run([self.BAD_TOOL, self.BAD_TOOL])
        self.assertEqual(ctx.exception.code, 'UNKNOWN_TOOL')
        self.assertEqual(ctx.exception.message, '지원하지 않는 기능이 들어 있어 Skill을 만들지 못했어요.')

    def test_invalid_args_after_retry(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run([self.BAD_ARGS, self.BAD_ARGS])
        self.assertEqual(ctx.exception.code, 'INVALID_ARGS')

    def test_retry_is_shared_with_parse_failure(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run(['not json', self.BAD_ARGS, GOOD])
        self.assertEqual(ctx.exception.code, 'INVALID_ARGS')
        self.assertEqual(ctx.exception.token_usage, 20)  # 2번만 호출


if __name__ == '__main__':
    unittest.main()
