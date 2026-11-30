"""
Tests for the AI content generation module (interactive_content_xblock.ai).
"""
import json
import unittest
import urllib.error
from unittest.mock import MagicMock, Mock, patch

from django.test import override_settings

import test_utils
from interactive_content_xblock.ai import (
    AIGenerationError,
    build_generation_prompt,
    call_llm,
    generate_content,
    parse_generation_response,
)
from interactive_content_xblock.xblocks import InteractiveContentXBlock
from test_utils import call_json_handler, install_studio_permissions, make_xblock


def fenced(html='', css='', js='', meta=''):
    """Build an LLM-style response with fenced code blocks."""
    parts = []
    if html:
        parts.append('```html\n' + html + '\n```')
    if css:
        parts.append('```css\n' + css + '\n```')
    if js:
        parts.append('```js\n' + js + '\n```')
    if meta:
        parts.append('```json\n' + meta + '\n```')
    return '\n\n'.join(parts)


# Written for block scope (public/js/runtime.js): events wired in the script, elements found from root.
VALID_HTML = '<div class="qz-quiz"><button type="button" class="qz-opt">A</button></div>'
VALID_JS = (
    'var startTime = Date.now();\n'
    'root.querySelector(".qz-opt").addEventListener("click", function () {\n'
    '  submitInteraction({answer: "A", correct: true,'
    ' timeSpent: Math.round((Date.now() - startTime) / 1000)});\n'
    '});'
)
VALID_CSS = '.quiz { padding: 20px; }'


class TestParseGenerationResponse(unittest.TestCase):
    """Tests for parse_generation_response()."""

    def test_parses_all_four_blocks(self):
        """A complete response yields all XBlock field values."""
        meta = (
            '{"display_name": "Capital Quiz",'
            ' "correct_answers": {"answer": "A",'
            ' "correct_feedback": "Yes!", "incorrect_feedback": "No."}}'
        )
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))

        self.assertEqual(result['html_content'], VALID_HTML)
        self.assertEqual(result['css_content'], VALID_CSS)
        self.assertEqual(result['js_content'], VALID_JS)
        self.assertEqual(result['display_name'], 'Capital Quiz')
        self.assertEqual(result['correct_answers']['answer'], 'A')
        self.assertEqual(result['correct_answers']['correct_feedback'], 'Yes!')

    def test_auto_grade_enabled_when_answer_present(self):
        """correct_answers with an answer key enables auto-grading."""
        meta = '{"correct_answers": {"answer": "A"}}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertTrue(result['auto_grade_enabled'])

    def test_auto_grade_enabled_when_fields_present(self):
        """correct_answers with a fields dict enables auto-grading."""
        meta = '{"correct_answers": {"fields": {"city": "Paris"}}}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertTrue(result['auto_grade_enabled'])

    def test_auto_grade_enabled_for_js_controlled_grading(self):
        """A submitInteraction-driven component publishes grades even with feedback-only metadata.

        The XBlock is always scored (has_score=True) and the generated JS always
        calls submitInteraction with a ``correct`` boolean, so grade publication
        must be on — matching the Studio UI's "None (JS controls grading)" state.
        """
        meta = '{"correct_answers": {"correct_feedback": "Nice"}}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertTrue(result['auto_grade_enabled'])

    def test_auto_grade_enabled_with_no_metadata(self):
        """Even with no JSON block, a valid interactive block grades via its JS."""
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS))
        self.assertTrue(result['auto_grade_enabled'])

    def test_javascript_fence_alias(self):
        """A ```javascript fence is accepted in place of ```js."""
        text = (
            '```html\n' + VALID_HTML + '\n```\n\n'
            '```javascript\n' + VALID_JS + '\n```'
        )
        result = parse_generation_response(text)
        self.assertEqual(result['js_content'], VALID_JS)

    def test_css_block_optional(self):
        """Missing CSS block yields empty css_content rather than an error."""
        result = parse_generation_response(fenced(VALID_HTML, '', VALID_JS))
        self.assertEqual(result['css_content'], '')

    def test_metadata_block_optional(self):
        """Missing JSON block yields empty correct_answers and display_name."""
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS))
        self.assertEqual(result['correct_answers'], {})
        self.assertEqual(result['display_name'], '')

    def test_surrounding_prose_ignored(self):
        """Prose before/between/after the fences does not break parsing."""
        text = (
            'Sure! Here is your component:\n\n'
            + fenced(VALID_HTML, VALID_CSS, VALID_JS)
            + '\n\nLet me know if you need anything else.'
        )
        result = parse_generation_response(text)
        self.assertEqual(result['html_content'], VALID_HTML)

    def test_missing_html_block_raises(self):
        """No HTML block is a hard error the author can retry."""
        with self.assertRaises(AIGenerationError):
            parse_generation_response('```js\n' + VALID_JS + '\n```')

    def test_missing_js_block_raises(self):
        """No JS block is a hard error — the XBlock needs submitInteraction()."""
        with self.assertRaises(AIGenerationError):
            parse_generation_response('```html\n' + VALID_HTML + '\n```')

    def test_parsing_leaves_the_content_rules_to_the_checks(self):
        """A draft that breaks a rule (no submitInteraction, a <script> in the HTML) parses: checks.py says why."""
        result = parse_generation_response(fenced('<div><script>alert(1)</script></div>', VALID_CSS, 'var x = 1;'))
        self.assertEqual(result['js_content'], 'var x = 1;')

    def test_grading_none_turns_auto_grade_off(self):
        meta = json.dumps({'grading': 'none', 'completion_mode': 'manual'})
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, 'markComplete();', meta))
        self.assertEqual((result['auto_grade_enabled'], result['completion_mode']), (False, 'manual'))

    def test_malformed_metadata_is_dropped(self):
        """An unparseable JSON block degrades to empty metadata, not an error."""
        result = parse_generation_response(
            fenced(VALID_HTML, VALID_CSS, VALID_JS, '{not json at all')
        )
        self.assertEqual(result['correct_answers'], {})

    def test_metadata_with_control_characters(self):
        """Raw control characters in the JSON block are stripped before parsing."""
        meta = '{"display_name": "Quiz\x07", "correct_answers": {"answer": "A"}}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertEqual(result['correct_answers']['answer'], 'A')

    def test_stringified_correct_answers_normalized(self):
        """A correct_answers value accidentally emitted as a JSON string is re-parsed."""
        meta = '{"correct_answers": "{\\"answer\\": \\"A\\"}"}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertEqual(result['correct_answers'], {'answer': 'A'})
        self.assertTrue(result['auto_grade_enabled'])

    def test_non_dict_correct_answers_dropped(self):
        """A correct_answers that is not an object degrades to empty dict."""
        meta = '{"correct_answers": [1, 2, 3]}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertEqual(result['correct_answers'], {})

    def test_list_shaped_fields_dropped(self):
        """A fields value that is a list (not a name->value map) is discarded."""
        meta = '{"correct_answers": {"fields": ["Paris", "London"]}}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertNotIn('fields', result['correct_answers'])

    def test_empty_css_block_does_not_swallow_next_block(self):
        """An empty CSS block yields '' and does not consume the following JS block."""
        text = (
            '```html\n' + VALID_HTML + '\n```\n\n'
            '```css\n```\n\n'
            '```js\n' + VALID_JS + '\n```'
        )
        result = parse_generation_response(text)
        self.assertEqual(result['css_content'], '')
        self.assertEqual(result['js_content'], VALID_JS)
        self.assertNotIn('submitInteraction', result['css_content'])

    def test_embedded_triple_backtick_in_js_not_truncated(self):
        """A triple backtick inside a JS string literal does not truncate the block."""
        js = (
            'var startTime = Date.now();\n'
            'var marker = "```";\n'
            'function go() { submitInteraction({answer: "A", correct: true, timeSpent: 1}); }'
        )
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, js))
        self.assertIn('submitInteraction(', result['js_content'])
        self.assertIn('```', result['js_content'])

    def test_non_string_display_name_dropped(self):
        """A display_name that is not a string degrades to empty string."""
        meta = '{"display_name": 42, "correct_answers": {"answer": "A"}}'
        result = parse_generation_response(fenced(VALID_HTML, VALID_CSS, VALID_JS, meta))
        self.assertEqual(result['display_name'], '')


class TestBuildGenerationPrompt(unittest.TestCase):
    """Tests for build_generation_prompt()."""

    def test_includes_author_description(self):
        """The author's free-form description is embedded in the prompt."""
        prompt = build_generation_prompt('A drag-and-drop quiz about planets')
        self.assertIn('A drag-and-drop quiz about planets', prompt)

    def test_states_the_submit_interaction_contract(self):
        """The prompt mandates the submitInteraction() grading API."""
        prompt = build_generation_prompt('anything')
        self.assertIn('submitInteraction', prompt)
        self.assertIn('startTime', prompt)
        self.assertIn('timeSpent', prompt)

    def test_states_the_runtime_rules(self):
        """The prompt says how the code really runs: block scope, root, no inline handlers, no ready wrappers."""
        prompt = build_generation_prompt('anything')
        self.assertIn('(function (root, submitInteraction, markComplete)', prompt)
        self.assertIn('NEVER use inline', prompt)
        self.assertIn('DOMContentLoaded', prompt)
        self.assertIn('returns nothing', prompt)

    def test_the_lesson_reaches_the_prompt(self):
        prompt = build_generation_prompt('a quiz', context={'unit_title': 'Handling complaints',
                                                            'reading': 'Acknowledge, apologise, act.'})
        self.assertIn('Unit: Handling complaints', prompt)
        self.assertIn('Acknowledge, apologise, act.', prompt)

    def test_requests_four_fenced_blocks(self):
        """The prompt demands the exact output format the parser expects."""
        prompt = build_generation_prompt('anything')
        for fence in ('```html', '```css', '```js', '```json'):
            self.assertIn(fence, prompt)

    def test_states_correct_answers_schema(self):
        """The prompt documents the correct_answers keys the XBlock supports."""
        prompt = build_generation_prompt('anything')
        self.assertIn('correct_answers', prompt)
        self.assertIn('correct_feedback', prompt)
        self.assertIn('incorrect_feedback', prompt)
        self.assertIn('display_name', prompt)

    def test_generate_mode_has_no_refinement_section(self):
        """Without current content the prompt is a fresh generation."""
        prompt = build_generation_prompt('anything')
        self.assertNotIn('CURRENT CONTENT', prompt)

    def test_refine_mode_includes_current_content(self):
        """With current content the prompt becomes a refinement request."""
        prompt = build_generation_prompt(
            'Make the buttons larger',
            current_content={
                'html_content': '<div id="quiz-xyz"></div>',
                'css_content': '.quiz-xyz { color: red; }',
                'js_content': 'var startTime = Date.now();',
            },
        )
        self.assertIn('CURRENT CONTENT', prompt)
        self.assertIn('<div id="quiz-xyz"></div>', prompt)
        self.assertIn('.quiz-xyz { color: red; }', prompt)
        self.assertIn('var startTime = Date.now();', prompt)
        self.assertIn('Make the buttons larger', prompt)

    def test_refine_mode_preserves_grading_config(self):
        """Refinement shows the model the current grading config and display name.

        Otherwise a cosmetic change ("make the buttons blue") would return empty
        metadata and wipe the author's configured answers/feedback.
        """
        prompt = build_generation_prompt(
            'Make the buttons blue',
            current_content={
                'html_content': '<div></div>',
                'css_content': '',
                'js_content': 'var startTime = Date.now();',
                'display_name': 'My Volcano Quiz',
                'correct_answers': {'answer': 'lava', 'correct_feedback': 'Hot!'},
            },
        )
        self.assertIn('My Volcano Quiz', prompt)
        self.assertIn('lava', prompt)
        self.assertIn('Hot!', prompt)


def urlopen_response(raw_bytes):
    """A mock urlopen context manager whose read() returns ``raw_bytes``."""
    response = MagicMock()
    response.read.return_value = raw_bytes
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    return response


def openai_style_response(text):
    """A mock HTTP response shaped like an OpenAI chat completion."""
    return urlopen_response(
        json.dumps({'choices': [{'message': {'content': text}}]}).encode('utf-8')
    )


def sent_request(mock_urlopen):
    """Return (urllib Request, decoded JSON payload) of the last urlopen call."""
    request = mock_urlopen.call_args[0][0]
    return request, json.loads(request.data.decode('utf-8'))


class TestCallLLM(unittest.TestCase):
    """Tests for call_llm()."""

    def setUp(self):
        self.config = {
            'api_url': 'https://gateway.example.com/v1/chat/completions',
            'api_key': 'test-key',
            'model': 'test-model',
        }

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_posts_openai_compatible_payload(self, mock_urlopen):
        """The request carries model, user message, bearer auth and a timeout."""
        mock_urlopen.return_value = openai_style_response('generated text')

        result = call_llm(self.config, 'the prompt')

        self.assertEqual(result, 'generated text')
        request, sent = sent_request(mock_urlopen)
        self.assertEqual(request.full_url, 'https://gateway.example.com/v1/chat/completions')
        self.assertEqual(sent['model'], 'test-model')
        self.assertEqual(sent['messages'], [{'role': 'user', 'content': 'the prompt'}])
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-key')
        self.assertEqual(mock_urlopen.call_args[1]['timeout'], 120)

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_extra_headers_merged(self, mock_urlopen):
        """extra_headers from config (e.g. Portkey x-portkey-*) reach the request."""
        mock_urlopen.return_value = openai_style_response('ok')
        self.config['extra_headers'] = {'x-portkey-provider': '@azure-test'}

        call_llm(self.config, 'p')

        request = mock_urlopen.call_args[0][0]
        self.assertEqual(request.get_header('X-portkey-provider'), '@azure-test')

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_timeout_and_sampling_overridable(self, mock_urlopen):
        """timeout, temperature and max_tokens can be tuned via config."""
        mock_urlopen.return_value = openai_style_response('ok')
        self.config.update({'timeout': 30, 'temperature': 0.2, 'max_tokens': 4096})

        call_llm(self.config, 'p')

        _, sent = sent_request(mock_urlopen)
        self.assertEqual(mock_urlopen.call_args[1]['timeout'], 30)
        self.assertEqual(sent['temperature'], 0.2)
        self.assertEqual(sent['max_tokens'], 4096)

    def test_default_timeout_allows_for_slow_generations(self):
        """The default read timeout is generous enough for a full non-streaming generation."""
        from interactive_content_xblock import ai
        self.assertGreaterEqual(ai.DEFAULT_TIMEOUT, 120)

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_non_json_200_body_raises_format_error(self, mock_urlopen):
        """A 200 response whose body is not JSON is a format error, not a network error."""
        mock_urlopen.return_value = urlopen_response(b'<html>gateway error page</html>')

        with self.assertRaises(AIGenerationError) as ctx:
            call_llm(self.config, 'p')
        self.assertIn('format', str(ctx.exception).lower())

    def test_missing_api_url_raises(self):
        """An unconfigured endpoint is an author-visible error."""
        with self.assertRaises(AIGenerationError):
            call_llm({}, 'p')

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_http_error_raises_without_leaking_url(self, mock_urlopen):
        """HTTP errors surface as AIGenerationError without the endpoint URL."""
        mock_urlopen.side_effect = urllib.error.HTTPError(
            'https://gateway.example.com/secret', 401, 'Unauthorized', None, None
        )

        with self.assertRaises(AIGenerationError) as ctx:
            call_llm(self.config, 'p')
        self.assertNotIn('gateway.example.com', str(ctx.exception))
        self.assertIn('401', str(ctx.exception))

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_network_error_raises(self, mock_urlopen):
        """Connection failures surface as AIGenerationError."""
        mock_urlopen.side_effect = urllib.error.URLError('boom')
        with self.assertRaises(AIGenerationError):
            call_llm(self.config, 'p')

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_unexpected_body_shape_raises(self, mock_urlopen):
        """A body without choices[0].message.content is an error, not a crash."""
        mock_urlopen.return_value = urlopen_response(
            json.dumps({'unexpected': True}).encode('utf-8')
        )

        with self.assertRaises(AIGenerationError):
            call_llm(self.config, 'p')


class TestGenerateContent(unittest.TestCase):
    """Tests for generate_content() orchestration."""

    def setUp(self):
        self.config = {
            'api_url': 'https://gateway.example.com/v1/chat/completions',
            'api_key': 'k',
            'model': 'm',
        }
        self.valid_response = fenced(VALID_HTML, VALID_CSS, VALID_JS)
        test_utils.FAKE_PROVIDER_CALLS.clear()

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_happy_path_returns_parsed_fields(self, mock_urlopen):
        """Description in, validated XBlock field values out."""
        mock_urlopen.return_value = openai_style_response(self.valid_response)

        result = generate_content(self.config, 'a quiz')

        self.assertEqual(result['html_content'], VALID_HTML)
        self.assertEqual(result['js_content'], VALID_JS)

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_description_reaches_the_prompt(self, mock_urlopen):
        """The author description is part of the posted prompt."""
        mock_urlopen.return_value = openai_style_response(self.valid_response)

        generate_content(self.config, 'a quiz about volcanoes')

        _, sent = sent_request(mock_urlopen)
        self.assertEqual([m['role'] for m in sent['messages']], ['system', 'user'])
        self.assertIn('a quiz about volcanoes', sent['messages'][1]['content'])
        self.assertEqual(sent['temperature'], 0.2)

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_provider_callable_bypasses_http(self, mock_urlopen):
        """A configured provider dotted path is called instead of HTTP."""
        self.config['provider'] = 'test_utils.fake_ai_provider'

        result = generate_content(self.config, 'a quiz', context={'user_id': 7})

        mock_urlopen.assert_not_called()
        self.assertEqual(result['html_content'], VALID_HTML)
        self.assertEqual(len(test_utils.FAKE_PROVIDER_CALLS), 1)
        recorded = test_utils.FAKE_PROVIDER_CALLS[0]
        self.assertIn('a quiz', recorded['prompt'])
        self.assertEqual(recorded['context'], {'user_id': 7})
        self.assertEqual(result['script_scope'], 'block')

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_a_failing_draft_goes_back_for_repair(self, mock_urlopen):
        """A draft with an inline handler is sent back with why; the repaired one is returned with its checks."""
        bad = fenced('<button onclick="go()" class="qz-opt">A</button>', VALID_CSS, VALID_JS)
        mock_urlopen.side_effect = [openai_style_response(bad), openai_style_response(self.valid_response)]
        result = generate_content(self.config, 'a quiz')
        self.assertEqual(mock_urlopen.call_count, 2)
        _, repair = sent_request(mock_urlopen)
        self.assertEqual([m['role'] for m in repair['messages']], ['system', 'user', 'assistant', 'user'])
        self.assertIn('inline handlers', repair['messages'][3]['content'])
        self.assertEqual(result['repairs'], 1)
        self.assertFalse([check for check in result['checks'] if check['ok'] is False])

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_a_draft_still_failing_after_two_repairs_is_returned_with_its_failures(self, mock_urlopen):
        bad = fenced('<button onclick="go()" class="qz-opt">A</button>', VALID_CSS, VALID_JS)
        mock_urlopen.side_effect = [openai_style_response(bad) for _ in range(3)]
        result = generate_content(self.config, 'a quiz')
        self.assertEqual((mock_urlopen.call_count, result['repairs']), (3, 2))
        self.assertIn('no_inline_handlers', [check['check'] for check in result['checks'] if check['ok'] is False])

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_a_repair_call_that_fails_keeps_the_draft(self, mock_urlopen):
        """The credits run out (or the service fails) during a repair: the draft already made is still returned."""
        bad = fenced('<button onclick="go()" class="qz-opt">A</button>', VALID_CSS, VALID_JS)
        mock_urlopen.side_effect = [openai_style_response(bad), urllib.error.URLError('down')]
        result = generate_content(self.config, 'a quiz')
        self.assertEqual((result['repairs'], result['html_content']),
                         (1, '<button onclick="go()" class="qz-opt">A</button>'))

    @patch('interactive_content_xblock.ai.urllib.request.urlopen')
    def test_an_advisory_check_never_pays_for_a_repair(self, mock_urlopen):
        """An id the script makes itself fails the advisory element check, which isn't sent back to the model."""
        js = ('var box = document.createElement("div"); box.id = "qz-made"; root.appendChild(box);\n'
              'document.getElementById("qz-made");\n' + VALID_JS)
        mock_urlopen.return_value = openai_style_response(fenced(VALID_HTML, VALID_CSS, js))
        result = generate_content(self.config, 'a quiz')
        self.assertEqual(mock_urlopen.call_count, 1)
        self.assertTrue(any(c['check'] == 'element_ids' and c['ok'] is False and c['advisory']
                            for c in result['checks']))

    def test_a_single_prompt_labels_each_turn_of_a_repair(self):
        from interactive_content_xblock.ai import _as_prompt
        prompt = _as_prompt([{'role': 'system', 'content': 'S'}, {'role': 'user', 'content': 'U'},
                             {'role': 'assistant', 'content': 'A'}, {'role': 'user', 'content': 'fix'}])
        self.assertIn('=== YOUR EARLIER ANSWER ===\nA', prompt)

    def test_a_provider_can_be_the_callable_itself(self):
        calls = []
        generate_content({'provider': lambda prompt, config, context: calls.append(prompt) or self.valid_response},
                         'a quiz')
        self.assertEqual(len(calls), 1)

    def test_a_provider_that_takes_messages_gets_them(self):
        calls = []

        def provider(prompt, config, context, messages=None):
            calls.append(messages)
            return self.valid_response

        with patch('interactive_content_xblock.ai._resolve_provider', return_value=provider):
            generate_content({'provider': 'x.y'}, 'a quiz')
        self.assertEqual(calls[0][0]['role'], 'system')

    def test_unresolvable_provider_raises(self):
        """A bad provider path is an author-visible error."""
        self.config['provider'] = 'nonexistent_module.not_a_function'
        with self.assertRaises(AIGenerationError):
            generate_content(self.config, 'a quiz')


AI_SETTINGS = {
    'InteractiveContentXBlock': {
        'ai': {
            'api_url': 'https://gateway.example.com/v1/chat/completions',
            'api_key': 'k',
            'model': 'm',
        },
    },
}


class TestXBlockAIIntegration(unittest.TestCase):
    """Tests for get_ai_config, studio gating and the generate_with_ai handler."""

    def setUp(self):
        self.xblock = make_xblock(
            'interactive_content_xblock',
            InteractiveContentXBlock,
            {'display_name': 'Test Block', 'html_content': '<div>x</div>'},
        )
        # By default, simulate an authorized Studio author.
        self.perm = install_studio_permissions(self.xblock, can_write=True)

    # ── get_ai_config ──

    def test_get_ai_config_empty_when_unconfigured(self):
        """No settings service, no Django settings — config is empty."""
        self.assertEqual(self.xblock.get_ai_config(), {})

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    def test_get_ai_config_from_django_settings(self):
        """XBLOCK_SETTINGS['InteractiveContentXBlock']['ai'] is the fallback source."""
        config = self.xblock.get_ai_config()
        self.assertEqual(config['api_url'], 'https://gateway.example.com/v1/chat/completions')

    def test_get_ai_config_prefers_settings_service(self):
        """The XBlock settings service bucket wins over Django settings."""
        settings_service = Mock()
        settings_service.get_settings_bucket.return_value = {'ai': {'api_url': 'http://from-service'}}
        self.xblock.runtime.service = Mock(return_value=settings_service)

        config = self.xblock.get_ai_config()
        self.assertEqual(config['api_url'], 'http://from-service')

    # ── studio_view gating ──

    def test_studio_view_hides_ai_section_when_unconfigured(self):
        """Vanilla instance: the AI section markup does not render at all.

        Asserts on rendered-element markers (``id="..."``) rather than bare ids,
        since the always-present <style> block references those ids as selectors.
        """
        fragment = self.xblock.studio_view()
        self.assertNotIn('id="ai-generation-section"', fragment.content)
        self.assertNotIn('id="ai-prompt"', fragment.content)

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    def test_studio_view_shows_ai_section_when_configured(self):
        """Configured instance: the AI prompt box and button render."""
        fragment = self.xblock.studio_view()
        self.assertIn('id="ai-generation-section"', fragment.content)
        self.assertIn('id="ai-prompt"', fragment.content)
        self.assertIn('id="ai-generate-btn"', fragment.content)
        # Unrendered Django syntax (e.g. a multi-line {# #} comment, which the
        # engine does not support) must never leak into the editor as text.
        self.assertNotIn('{#', fragment.content)
        self.assertNotIn('{%', fragment.content)

    # ── generate_with_ai handler ──

    def test_handler_rejects_when_unconfigured(self):
        """Calling the handler on a vanilla instance is a clean JSON error."""
        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'a quiz'})
        self.assertEqual(response['status'], 'error')
        self.assertIn('not configured', response['message'])

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    def test_handler_rejects_non_author(self):
        """A user without course write access cannot generate content."""
        self.perm.can_write.return_value = False
        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'a quiz'})
        self.assertEqual(response['status'], 'error')
        self.assertIn('permission', response['message'].lower())

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    def test_handler_denies_outside_studio(self):
        """Without the Studio permissions service (LMS, workbench) the handler fails closed."""
        # Remove the permissions service: bare runtime with no studio_user_permissions.
        self.xblock.runtime.service = lambda block, name: None
        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'a quiz'})
        self.assertEqual(response['status'], 'error')
        self.assertIn('permission', response['message'].lower())

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    def test_handler_rejects_empty_prompt(self):
        """A blank description is rejected before any LLM call."""
        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': '   '})
        self.assertEqual(response['status'], 'error')

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    @patch('interactive_content_xblock.views.generate_content')
    def test_handler_happy_path_returns_fields_without_saving(self, mock_generate):
        """Generated fields are returned to the editor; nothing is persisted."""
        mock_generate.return_value = {
            'html_content': VALID_HTML,
            'css_content': VALID_CSS,
            'js_content': VALID_JS,
            'display_name': 'Quiz',
            'correct_answers': {'answer': 'A'},
            'auto_grade_enabled': True,
        }

        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'a quiz'})

        self.assertEqual(response['status'], 'ok')
        self.assertEqual(response['html_content'], VALID_HTML)
        self.assertTrue(response['auto_grade_enabled'])
        # The block's stored fields are untouched until the author saves.
        self.assertEqual(self.xblock.html_content, '<div>x</div>')

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    @patch('interactive_content_xblock.views.generate_content')
    def test_handler_passes_current_content_when_refining(self, mock_generate):
        """Refine mode forwards the editor's live content AND grading config to the prompt."""
        mock_generate.return_value = {
            'html_content': VALID_HTML, 'css_content': '', 'js_content': VALID_JS,
            'display_name': '', 'correct_answers': {}, 'auto_grade_enabled': True,
        }

        call_json_handler(self.xblock.generate_with_ai, {
            'prompt': 'make it blue',
            'refine': True,
            'html_content': '<div id="live"></div>',
            'css_content': '.live {}',
            'js_content': 'var startTime = 1;',
            'display_name': 'Live Quiz',
            'correct_answers': {'answer': 'B', 'correct_feedback': 'Yes'},
        })

        current = mock_generate.call_args[0][2]
        self.assertEqual(current['html_content'], '<div id="live"></div>')
        self.assertEqual(current['display_name'], 'Live Quiz')
        self.assertEqual(current['correct_answers'], {'answer': 'B', 'correct_feedback': 'Yes'})

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    @patch('interactive_content_xblock.views.generate_content')
    def test_handler_rejects_oversized_prompt(self, mock_generate):
        """An oversized prompt is rejected before any LLM call (cost guard)."""
        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'x' * 100000})
        self.assertEqual(response['status'], 'error')
        mock_generate.assert_not_called()

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    @patch('interactive_content_xblock.views.generate_content')
    def test_handler_caps_refine_fields(self, mock_generate):
        """Oversized refine display_name / correct_answers do not reach the LLM uncapped."""
        mock_generate.return_value = {
            'html_content': VALID_HTML, 'css_content': '', 'js_content': VALID_JS,
            'display_name': '', 'correct_answers': {}, 'auto_grade_enabled': True,
        }

        call_json_handler(self.xblock.generate_with_ai, {
            'prompt': 'tweak',
            'refine': True,
            'html_content': '<div></div>',
            'css_content': '',
            'js_content': 'var startTime = 1;',
            'display_name': 'x' * 100000,
            'correct_answers': {'answer': 'y' * 100000},
        })

        current = mock_generate.call_args[0][2]
        self.assertLessEqual(len(current['display_name']), self.xblock.MAX_TITLE_CHARS)
        # An oversized correct_answers payload is dropped rather than forwarded.
        self.assertEqual(current['correct_answers'], {})

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    @patch('interactive_content_xblock.views.generate_content')
    def test_handler_maps_generation_error_to_message(self, mock_generate):
        """AIGenerationError text is surfaced to the author."""
        mock_generate.side_effect = AIGenerationError('The AI response did not contain an HTML block.')

        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'a quiz'})

        self.assertEqual(response['status'], 'error')
        self.assertIn('HTML block', response['message'])

    @override_settings(XBLOCK_SETTINGS=AI_SETTINGS)
    @patch('interactive_content_xblock.views.generate_content')
    def test_handler_wraps_unexpected_errors(self, mock_generate):
        """Unexpected exceptions never escape as a 500 — generic JSON error."""
        mock_generate.side_effect = RuntimeError('boom')

        response = call_json_handler(self.xblock.generate_with_ai, {'prompt': 'a quiz'})

        self.assertEqual(response['status'], 'error')
        self.assertNotIn('boom', response['message'])


if __name__ == '__main__':
    unittest.main()
