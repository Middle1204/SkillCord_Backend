import sys
import types
import unittest
from unittest import mock

from ai_engine.contracts import ALLOWED_TOOLS
from ai_engine.skill_generator import (
    ERROR_EMPTY_STEPS,
    ERROR_LLM_CALL,
    ERROR_PARSE_FAILED,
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
            self._run(['{"name": "x", "steps": []}'])
        self.assertEqual(ctx.exception.code, ERROR_EMPTY_STEPS)

    def test_llm_call_failure(self):
        with self.assertRaises(SkillGenerationError) as ctx:
            self._run([], raise_exc=RuntimeError('401'))
        self.assertEqual(ctx.exception.code, ERROR_LLM_CALL)

    def test_similar_skills_go_into_system_prompt(self):
        _, calls = self._run([GOOD], similar_skills=[{'name': 'welcome_role', 'description': 'd', 'steps': []}])
        self.assertIn('welcome_role', calls[0]['messages'][0]['content'])

    def test_at_most_five_similar_skills_go_into_prompt(self):
        similar = [{'name': f'similar_{i}', 'description': 'd', 'steps': []} for i in range(1, 8)]
        _, calls = self._run([GOOD], similar_skills=similar)
        prompt = calls[0]['messages'][0]['content']
        self.assertIn('similar_5', prompt)
        self.assertNotIn('similar_6', prompt)


if __name__ == '__main__':
    unittest.main()
