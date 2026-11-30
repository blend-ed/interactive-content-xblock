"""Tests for the generated-content checks (interactive_content_xblock.checks)."""
import shutil
import unittest
import unittest.mock

from interactive_content_xblock import checks

HTML = '<div class="qz"><button type="button" id="qz-go" class="qz-opt">A</button></div>'
JS = 'root.querySelector("#qz-go").addEventListener("click", function () { submitInteraction({answer: "A"}); });'


def failed(results):
    return [result['check'] for result in results if result['ok'] is False]


class TestChecks(unittest.TestCase):

    def test_good_block_scope_content_passes(self):
        self.assertEqual(failed(checks.check_content(HTML, '', JS, {'correct_answers': {'answer': 'A'}})), [])

    def test_inline_handlers_fail_in_block_scope_only(self):
        html = '<button onclick="go()">A</button>'
        self.assertIn('no_inline_handlers', failed(checks.check_content(html, '', JS)))
        self.assertNotIn('no_inline_handlers', failed(checks.check_content(html, '', JS, scope='page')))

    def test_missing_ids_ready_wrappers_jquery_and_then(self):
        js = ('document.addEventListener("DOMContentLoaded", function () { $("#x").hide(); '
              'document.getElementById("nope"); submitInteraction({a: 1}).then(function () {}); });')
        found = set(failed(checks.check_content(HTML, '', js))) - {'syntax'}
        self.assertEqual(found, {'element_ids', 'no_jquery', 'no_ready_wrapper', 'submit_returns_nothing'})

    def test_completion_decides_what_must_be_called(self):
        self.assertIn('sends_answer', failed(checks.check_content(HTML, '', 'var x = 1;')))
        self.assertIn('sends_answer', failed(checks.check_content(HTML, '', JS, {'completion_mode': 'manual'})))
        self.assertNotIn('sends_answer', failed(checks.check_content(HTML, '', 'var x;', {'completion_mode': 'on_view'})))

    def test_grading_fields_must_be_sent_as_keys(self):
        results = checks.check_content(HTML, '', JS, {'correct_answers': {'fields': {'width': '4'}}})
        self.assertIn('grading_fields', failed(results))

    @unittest.skipIf(shutil.which('node') is None, 'Node.js is not installed')
    def test_syntax_is_checked_as_wrapped(self):
        # A top-level return is legal in block scope (the code runs in a function), a stray brace isn't.
        self.assertTrue(checks.syntax('if (!root) { return; }')['ok'])
        self.assertFalse(checks.syntax('function () {')['ok'])

    def test_syntax_is_not_checked_without_node(self):
        with unittest.mock.patch('interactive_content_xblock.checks.shutil.which', return_value=None):
            self.assertIsNone(checks.syntax('anything')['ok'])

    def test_summary_and_repair_request(self):
        results = checks.check_content('<b onclick="x()">x</b>', '', 'var x;')
        self.assertEqual(checks.summary(results)['failed'], len(failed(results)))
        self.assertIn('inline handlers', checks.repair_request(results))

