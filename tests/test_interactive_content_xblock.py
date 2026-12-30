"""
Tests for InteractiveContentXBlock
"""
import json
import unittest
from unittest.mock import Mock, patch

from xblock.completable import XBlockCompletionMode

from interactive_content_xblock.xblocks import InteractiveContentXBlock
from test_utils import call_json_handler, make_xblock


class TestInteractiveContentXBlock(unittest.TestCase):
    """
    Test cases for InteractiveContentXBlock
    """

    def setUp(self):
        """Set up test fixtures"""
        self.xblock = make_xblock(
            'interactive_content_xblock',
            InteractiveContentXBlock,
            {
                'display_name': 'Test Interactive Block',
                'html_content': '<div>Test HTML</div>',
                'css_content': '.test { color: red; }',
                'js_content': 'console.log("test");',
                'weight': 1,
                'enable_debug_mode': False,
                'auto_grade_enabled': False,
            }
        )

    def test_initialization(self):
        """Test that the XBlock initializes correctly"""
        self.assertEqual(self.xblock.display_name, 'Test Interactive Block')
        self.assertEqual(self.xblock.html_content, '<div>Test HTML</div>')
        self.assertEqual(self.xblock.css_content, '.test { color: red; }')
        self.assertEqual(self.xblock.js_content, 'console.log("test");')
        self.assertEqual(self.xblock.weight, 1)
        self.assertFalse(self.xblock.enable_debug_mode)
        self.assertFalse(self.xblock.auto_grade_enabled)

    def test_max_score(self):
        """Test that max_score returns the correct weight"""
        self.assertEqual(self.xblock.max_score(), 1)

        # Test with different weight
        self.xblock.weight = 5
        self.assertEqual(self.xblock.max_score(), 5)

    def test_student_view(self):
        """Test that student_view renders correctly"""
        fragment = self.xblock.student_view()

        # Check that the fragment contains the expected content
        self.assertIn('<div>Test HTML</div>', fragment.content)
        self.assertIn('.test { color: red; }', fragment.content)
        self.assertIn('console.log("test");', fragment.content)

    def test_studio_view(self):
        """Test that studio_view renders correctly"""
        fragment = self.xblock.studio_view()

        # Check that the fragment contains form elements (assert on the stable
        # field id rather than the label text, which is themeable copy)
        self.assertIn('xb_display_name', fragment.content)
        self.assertIn('Test Interactive Block', fragment.content)
        # Textarea content is HTML-escaped by Django template rendering
        self.assertIn('&lt;div&gt;Test HTML&lt;/div&gt;', fragment.content)

    def test_save_interaction(self):
        """Test that save_interaction handler works correctly"""
        test_data = {
            'answer': 'test answer',
            'correct': True,
            'timeSpent': 30
        }

        # Mock the runtime
        self.xblock.runtime.publish = Mock()

        # Call the handler
        response = call_json_handler(self.xblock.save_interaction, test_data)

        # Check the response
        self.assertEqual(response['status'], 'ok')
        self.assertEqual(response['message'], 'Interaction saved successfully')
        self.assertEqual(response['interaction_count'], 1)

        # Check that the data was saved
        self.assertEqual(self.xblock.learner_response, test_data)
        self.assertEqual(self.xblock.interaction_count, 1)

    def test_save_interaction_invalid_data(self):
        """Test that save_interaction handles invalid data correctly"""
        # Test with non-dict data
        response = call_json_handler(self.xblock.save_interaction, "not a dict")

        self.assertEqual(response['status'], 'error')
        self.assertEqual(response['message'], 'Data must be a JSON object')

    def test_save_interaction_empty_data(self):
        """Test that save_interaction handles empty data"""
        response = call_json_handler(self.xblock.save_interaction, {})

        self.assertEqual(response['status'], 'error')
        self.assertEqual(response['message'], 'No data provided')

    def test_save_interaction_emits_completion(self):
        """Test that save_interaction emits completion"""
        self.xblock.runtime.publish = Mock()

        with patch.object(self.xblock, 'emit_completion') as mock_emit:
            call_json_handler(self.xblock.save_interaction, {'answer': 'test', 'correct': True})
            mock_emit.assert_called_once_with(1.0)

    def test_save_interaction_publishes_grade(self):
        """Test that save_interaction publishes grade when auto-grading is enabled"""
        self.xblock.auto_grade_enabled = True
        self.xblock.weight = 10
        self.xblock.runtime.publish = Mock()

        call_json_handler(self.xblock.save_interaction, {'answer': 'test', 'correct': True})

        # publish is also called for completion, so assert the grade call specifically
        self.xblock.runtime.publish.assert_any_call(
            self.xblock,
            'grade',
            {
                'value': 10.0,
                'max_value': 10,
            }
        )

    def test_evaluate_response_correct_field_true(self):
        """Test evaluation when author JS provides correct=True"""
        self.xblock.weight = 5
        self.xblock.runtime.publish = Mock()

        response = call_json_handler(self.xblock.save_interaction, {'correct': True})

        self.assertEqual(response['is_correct'], True)
        self.assertEqual(response['score'], 5.0)

    def test_evaluate_response_correct_field_false(self):
        """Test evaluation when author JS provides correct=False"""
        self.xblock.weight = 5
        self.xblock.runtime.publish = Mock()

        response = call_json_handler(self.xblock.save_interaction, {'correct': False})

        self.assertEqual(response['is_correct'], False)
        self.assertEqual(response['score'], 0.0)

    def test_evaluate_response_correct_answers_match(self):
        """Test evaluation with correct_answers config - matching answer"""
        self.xblock.auto_grade_enabled = True
        self.xblock.weight = 10
        self.xblock.correct_answers = {
            'answer': '4',
            'correct_feedback': 'Great!',
            'incorrect_feedback': 'Try again.',
        }
        self.xblock.runtime.publish = Mock()

        response = call_json_handler(self.xblock.save_interaction, {'answer': '4'})

        self.assertEqual(response['is_correct'], True)
        self.assertEqual(response['score'], 10.0)
        self.assertEqual(response['feedback_message'], 'Great!')

    def test_evaluate_response_correct_answers_mismatch(self):
        """Test evaluation with correct_answers config - wrong answer"""
        self.xblock.auto_grade_enabled = True
        self.xblock.weight = 10
        self.xblock.correct_answers = {
            'answer': '4',
            'correct_feedback': 'Great!',
            'incorrect_feedback': 'Try again.',
        }
        self.xblock.runtime.publish = Mock()

        response = call_json_handler(self.xblock.save_interaction, {'answer': '5'})

        self.assertEqual(response['is_correct'], False)
        self.assertEqual(response['score'], 0.0)
        self.assertEqual(response['feedback_message'], 'Try again.')

    def _graded(self, correct_answers, data, weight=10):
        """Submit ``data`` to an auto-graded block with this key; returns (response, the published grade)."""
        self.xblock.auto_grade_enabled = True
        self.xblock.weight = weight
        self.xblock.correct_answers = correct_answers
        self.xblock.runtime.publish = Mock()
        response = call_json_handler(self.xblock.save_interaction, data)
        grades = [call.args[2]['value'] for call in self.xblock.runtime.publish.call_args_list
                  if call.args[1] == 'grade']
        return response, grades

    def test_answer_key_wins_over_the_browsers_correct(self):
        """A learner can't mark a wrong answer right by sending correct=True"""
        for data in ({'answer': '5', 'correct': True}, {'correct': True}, {'answer': None, 'correct': True}):
            response, grades = self._graded({'answer': '4', 'incorrect_feedback': 'Try again.'}, data)
            self.assertFalse(response['is_correct'], data)
            self.assertEqual(grades, [0.0], data)
            self.assertEqual(response['feedback_message'], 'Try again.')

    def test_right_answer_counts_whatever_the_browser_says(self):
        """The key decides in the learner's favour too, a falsy key included"""
        for key in ('4', 0):
            response, grades = self._graded({'answer': key}, {'answer': key, 'correct': False})
            self.assertTrue(response['is_correct'], key)
            self.assertEqual(grades, [10.0], key)

    def test_fields_key_wins_over_the_browsers_correct(self):
        """Partial credit is worked out from the fields, not from correct=True"""
        key = {'fields': {'width': '4', 'height': '2'}}
        self.assertEqual(self._graded(key, {'width': '4', 'height': '9', 'correct': True})[1], [5.0])
        self.assertEqual(self._graded(key, {'correct': True})[1], [0.0])
        self.assertEqual(self._graded({'answer': '', **key}, {'answer': '', 'correct': True})[1], [0.0])

    def test_feedback_texts_alone_are_no_key(self):
        """Without a key the author's JavaScript still decides"""
        response, grades = self._graded({'correct_feedback': 'Yes!'}, {'answer': 'x', 'correct': True})
        self.assertTrue(response['is_correct'])
        self.assertEqual(grades, [10.0])
        self.assertEqual(response['feedback_message'], 'Yes!')
        self.assertEqual(self._graded({'answer': ' '}, {'correct': True})[1], [10.0])

    def test_default_completion_mode(self):
        """Test completion config defaults"""
        self.assertEqual(self.xblock.completion_mode, 'on_submit')
        self.assertEqual(self.xblock.view_completion_delay_ms, 3000)
        self.assertFalse(self.xblock.view_completed)

    def test_save_interaction_no_completion_when_on_view(self):
        """on_view blocks must not complete via submit (decoupled from grading)"""
        self.xblock.completion_mode = 'on_view'
        self.xblock.runtime.publish = Mock()

        with patch.object(self.xblock, 'emit_completion') as mock_emit:
            call_json_handler(self.xblock.save_interaction, {'answer': 'test', 'correct': True})
            mock_emit.assert_not_called()

    def test_mark_complete_emits_completion(self):
        """mark_complete emits completion once and sets the guard"""
        self.xblock.completion_mode = 'on_view'

        with patch.object(self.xblock, 'emit_completion') as mock_emit:
            response = call_json_handler(self.xblock.mark_complete, {})
            mock_emit.assert_called_once_with(1.0)

        self.assertEqual(response['status'], 'ok')
        self.assertFalse(response['already_complete'])
        self.assertTrue(self.xblock.view_completed)

    def test_mark_complete_idempotent(self):
        """mark_complete only emits once across repeated calls"""
        self.xblock.completion_mode = 'on_view'

        with patch.object(self.xblock, 'emit_completion') as mock_emit:
            call_json_handler(self.xblock.mark_complete, {})
            response = call_json_handler(self.xblock.mark_complete, {})
            mock_emit.assert_called_once_with(1.0)

        self.assertEqual(response['status'], 'ok')
        self.assertTrue(response['already_complete'])

    def test_mark_complete_rejected_for_on_submit(self):
        """mark_complete is rejected when the block completes on submit"""
        self.assertEqual(self.xblock.completion_mode, 'on_submit')

        with patch.object(self.xblock, 'emit_completion') as mock_emit:
            response = call_json_handler(self.xblock.mark_complete, {})
            mock_emit.assert_not_called()

        self.assertEqual(response['status'], 'error')
        self.assertFalse(self.xblock.view_completed)

    def test_mark_complete_manual_mode(self):
        """manual mode completes via mark_complete (window.markComplete())"""
        self.xblock.completion_mode = 'manual'

        with patch.object(self.xblock, 'emit_completion') as mock_emit:
            response = call_json_handler(self.xblock.mark_complete, {})
            mock_emit.assert_called_once_with(1.0)

        self.assertEqual(response['status'], 'ok')

    def test_student_view_includes_completion_mode(self):
        """student_view exposes completion mode + delay as data-attributes"""
        self.xblock.completion_mode = 'on_view'
        self.xblock.view_completion_delay_ms = 5000

        fragment = self.xblock.student_view()

        self.assertIn('data-completion-mode="on_view"', fragment.content)
        self.assertIn('data-view-delay-ms="5000"', fragment.content)

    def test_student_view_keeps_a_closing_script_tag_inside_the_code(self):
        """A "</script>" in the author's code can't end the view's script element early (product-docs#247 R4)."""
        self.xblock.html_content = '<p>x</p>'
        self.xblock.js_content = 'var tag = "</script><img src=x onerror=alert(1)>"; var half = 1</2;'
        self.xblock.css_content = 'p::after { content: "</style>"; }'
        content = self.xblock.student_view().content
        self.assertIn('var tag = "<\\/script><img src=x onerror=alert(1)>"; var half = 1</2;', content)
        self.assertIn('content: "<\\/style>"', content)
        self.assertNotIn('"</script>', content)

    def test_student_view_carries_the_script_scope(self):
        self.xblock.html_content = '<p>x</p>'
        self.assertIn('data-script-scope="page"', self.xblock.student_view().content)
        self.xblock.script_scope = 'block'
        self.assertIn('data-script-scope="block"', self.xblock.student_view().content)

    def test_studio_submit_saves_the_script_scope_and_refuses_others(self):
        call_json_handler(self.xblock.studio_submit, {'html_content': '<div>x</div>', 'script_scope': 'block'})
        self.assertEqual(self.xblock.script_scope, 'block')
        call_json_handler(self.xblock.studio_submit, {'html_content': '<div>x</div>', 'script_scope': 'global'})
        self.assertEqual(self.xblock.script_scope, 'page')

    def test_studio_submit_persists_completion_mode(self):
        """studio_submit persists completion config"""
        response = call_json_handler(self.xblock.studio_submit, {
            'html_content': '<div>x</div>',
            'completion_mode': 'on_view',
            'view_completion_delay_ms': 5000,
        })

        self.assertEqual(response['result'], 'success')
        self.assertEqual(self.xblock.completion_mode, 'on_view')
        self.assertEqual(self.xblock.view_completion_delay_ms, 5000)

    def test_studio_submit_invalid_completion_mode_falls_back(self):
        """studio_submit falls back to on_submit on an invalid mode, 3000 on bad delay"""
        response = call_json_handler(self.xblock.studio_submit, {
            'html_content': '<div>x</div>',
            'completion_mode': 'bogus',
            'view_completion_delay_ms': 'not-a-number',
        })

        self.assertEqual(response['result'], 'success')
        self.assertEqual(self.xblock.completion_mode, 'on_submit')
        self.assertEqual(self.xblock.view_completion_delay_ms, 3000)

    def test_workbench_scenarios(self):
        """Test that workbench scenarios are defined"""
        scenarios = InteractiveContentXBlock.workbench_scenarios()

        self.assertIsInstance(scenarios, list)
        self.assertGreater(len(scenarios), 0)

        # Check that scenarios have the expected structure
        for title, xml in scenarios:
            self.assertIsInstance(title, str)
            self.assertIsInstance(xml, str)
            self.assertIn('interactive_content_xblock', xml)

    def test_debug_mode_enabled(self):
        """Test that debug mode shows debug information"""
        self.xblock.enable_debug_mode = True
        self.xblock.interaction_count = 5
        self.xblock.last_interaction_time = '2023-01-01T00:00:00Z'

        fragment = self.xblock.student_view()

        # Check that debug information is included
        self.assertIn('Debug Information', fragment.content)
        self.assertIn('5', fragment.content)
        self.assertIn('2023-01-01T00:00:00Z', fragment.content)

    def test_debug_mode_disabled(self):
        """Test that debug mode hides debug information when disabled"""
        self.xblock.enable_debug_mode = False

        fragment = self.xblock.student_view()

        # Check that debug information is not included
        self.assertNotIn('Debug Information', fragment.content)


class TestCompletionReachesTheRuntime(unittest.TestCase):
    """
    The block's completion, as the platform receives it (blend-ed/blendxapi#1596).

    The tests above replace ``emit_completion`` with a mock, so they pass whether
    or not the real one can publish. These leave it in place and read what
    reaches ``runtime.publish``, which is where the LMS records a completion.
    """

    def setUp(self):
        """A block with the real ``emit_completion`` and a recording runtime"""
        self.xblock = make_xblock(
            'interactive_content_xblock',
            InteractiveContentXBlock,
            {'display_name': 'Safe or unsafe?', 'weight': 1, 'auto_grade_enabled': False},
        )
        self.xblock.runtime.publish = Mock()

    def published(self, event_type):
        """The payloads published for ``event_type``, in order"""
        return [call.args[2] for call in self.xblock.runtime.publish.call_args_list if call.args[1] == event_type]

    def test_the_authors_setting_is_what_open_edx_reads_as_the_mode(self):
        """Why the block publishes for itself: its setting has the name Open edX reads"""
        for mode in ('on_submit', 'on_view', 'manual'):
            self.xblock.completion_mode = mode
            # Never "completable", which is what CompletableXBlockMixin.emit_completion insists on.
            self.assertEqual(XBlockCompletionMode.get_mode(self.xblock), mode)
        self.assertTrue(self.xblock.has_custom_completion)

    def test_a_submit_publishes_completion(self):
        """on_submit: the submit reaches the runtime as a completion of 1.0"""
        response = call_json_handler(self.xblock.save_interaction, {'answer': 'unsafe', 'correct': True})

        self.assertEqual(response['status'], 'ok')
        self.assertEqual(self.published('completion'), [{'completion': 1.0}])
        self.assertEqual(self.published('grade'), [])

    def test_a_graded_submit_publishes_the_grade_and_completion(self):
        """A score alone doesn't complete this block (it has custom completion), so both are published"""
        self.xblock.auto_grade_enabled = True

        call_json_handler(self.xblock.save_interaction, {'answer': 'unsafe', 'correct': True})

        self.assertEqual(self.published('grade'), [{'value': 1.0, 'max_value': 1}])
        self.assertEqual(self.published('completion'), [{'completion': 1.0}])

    def test_every_submit_publishes_completion(self):
        """A learner whose earlier submit was not recorded is completed by submitting again"""
        call_json_handler(self.xblock.save_interaction, {'answer': 'safe', 'correct': False})
        call_json_handler(self.xblock.save_interaction, {'answer': 'unsafe', 'correct': True})

        self.assertEqual(self.published('completion'), [{'completion': 1.0}, {'completion': 1.0}])

    def test_mark_complete_publishes_completion_once(self):
        """on_view and manual: mark_complete reaches the runtime, once per learner"""
        for mode in ('on_view', 'manual'):
            with self.subTest(mode=mode):
                self.setUp()
                self.xblock.completion_mode = mode

                first = call_json_handler(self.xblock.mark_complete, {})
                second = call_json_handler(self.xblock.mark_complete, {})

                self.assertEqual(first, {'status': 'ok', 'already_complete': False})
                self.assertEqual(second, {'status': 'ok', 'already_complete': True})
                self.assertTrue(self.xblock.view_completed)
                self.assertEqual(self.published('completion'), [{'completion': 1.0}])

    def test_a_submit_does_not_complete_an_on_view_or_manual_block(self):
        """Those modes complete through mark_complete only"""
        for mode in ('on_view', 'manual'):
            with self.subTest(mode=mode):
                self.setUp()
                self.xblock.completion_mode = mode

                call_json_handler(self.xblock.save_interaction, {'answer': 'unsafe', 'correct': True})

                self.assertEqual(self.published('completion'), [])

    def test_completion_outside_zero_to_one_is_refused(self):
        """The range check the mixin made is kept"""
        for value in (None, -0.1, 1.5):
            with self.assertRaises(ValueError):
                self.xblock.emit_completion(value)
        self.assertEqual(self.published('completion'), [])

        self.xblock.emit_completion(0.0)
        self.assertEqual(self.published('completion'), [{'completion': 0.0}])

    def test_a_runtime_that_cannot_record_completion_keeps_the_answer(self):
        """A failing completion write is logged; the learner's submit is still saved and answered"""
        def publish(_block, event_type, _event):
            if event_type == 'completion':
                raise RuntimeError('completion store is away')

        self.xblock.runtime.publish = Mock(side_effect=publish)

        with self.assertLogs('interactive_content_xblock.views', level='ERROR') as logs:
            response = call_json_handler(self.xblock.save_interaction, {'answer': 'unsafe', 'correct': True})

        self.assertEqual(response['status'], 'ok')
        self.assertEqual(self.xblock.learner_response, {'answer': 'unsafe', 'correct': True})
        self.assertIn('Could not emit completion', logs.output[0])

    def test_mark_complete_that_cannot_record_is_not_remembered_as_done(self):
        """A failed mark_complete leaves the guard open, so the next view tries again"""
        self.xblock.completion_mode = 'on_view'
        self.xblock.runtime.publish = Mock(side_effect=RuntimeError('completion store is away'))

        with self.assertLogs('interactive_content_xblock.views', level='ERROR'):
            response = call_json_handler(self.xblock.mark_complete, {})

        self.assertEqual(response['status'], 'error')
        self.assertFalse(self.xblock.view_completed)


class TestHasScoreFollowsAutoGrade(unittest.TestCase):
    """
    has_score is true only while the block publishes a grade (auto-grade on).

    A scored block that never publishes a grade leaves its weight in the
    subsection's possible points with nothing to earn it, so learners cannot
    reach full marks. The platform reads ``has_score`` on the instance (grades
    transformer, subsection grade, Studio) and on the class (the grades app's
    set of block types that can hold a score), so both reads are covered.
    """

    def make(self, auto_grade_enabled):
        block = make_xblock('interactive_content_xblock', InteractiveContentXBlock, {
            'html_content': '<div>Test</div>', 'weight': 5, 'auto_grade_enabled': auto_grade_enabled})
        block.runtime.publish = Mock()
        return block

    def test_default_block_is_not_scored(self):
        """auto_grade_enabled defaults to False, so a new block adds nothing to the subsection"""
        block = make_xblock('interactive_content_xblock', InteractiveContentXBlock)
        self.assertFalse(block.auto_grade_enabled)
        self.assertIs(block.has_score, False)

    def test_auto_graded_block_is_scored(self):
        self.assertIs(self.make(True).has_score, True)

    def test_instance_follows_the_setting_both_ways(self):
        block = self.make(False)
        block.auto_grade_enabled = True
        self.assertIs(block.has_score, True)
        block.auto_grade_enabled = False
        self.assertIs(block.has_score, False)

    def test_class_level_read_stays_true(self):
        """
        grades.scores._block_types_possibly_scored() uses getattr(class, 'has_score').

        A falsy value there would drop the block type from grading altogether,
        including the blocks that do publish a grade.
        """
        self.assertIs(getattr(InteractiveContentXBlock, 'has_score', False), True)

    def test_class_level_read_survives_platform_mixins(self):
        """The runtime mixes platform classes in (XModuleMixin sets has_score = False); ours wins"""
        class PlatformMixin:  # stands in for xmodule's XModuleMixin / LmsBlockMixin
            has_score = False

        mixed = type('InteractiveContentXBlockWithMixins', (InteractiveContentXBlock, PlatformMixin), {})
        self.assertIs(getattr(mixed, 'has_score', False), True)

        block = make_xblock('interactive_content_xblock', mixed, {'auto_grade_enabled': False})
        self.assertIs(block.has_score, False)
        block.auto_grade_enabled = True
        self.assertIs(block.has_score, True)

    def test_getattr_default_is_not_used_for_an_unscored_block(self):
        """The platform's ``getattr(block, 'has_score', False)`` reads the value, not the default"""
        self.assertIs(getattr(self.make(True), 'has_score', False), True)
        self.assertIs(getattr(self.make(False), 'has_score', True), False)

    def test_max_score_is_unchanged(self):
        """The weight is still reported; the grades transformer only collects it for scored blocks"""
        self.assertEqual(self.make(False).max_score(), 5)
        self.assertEqual(self.make(True).max_score(), 5)

    def test_unscored_block_publishes_no_grade(self):
        block = self.make(False)
        call_json_handler(block.save_interaction, {'answer': 'unsafe', 'correct': True})
        self.assertEqual([c for c in block.runtime.publish.call_args_list if c.args[1] == 'grade'], [])

    def test_scored_block_publishes_a_grade(self):
        block = self.make(True)
        call_json_handler(block.save_interaction, {'answer': 'unsafe', 'correct': True})
        grades = [c.args[2] for c in block.runtime.publish.call_args_list if c.args[1] == 'grade']
        self.assertEqual(grades, [{'value': 5.0, 'max_value': 5}])

    def test_studio_save_switches_has_score(self):
        """Saving the Studio form with auto-grade on/off flips has_score for the next block structure"""
        block = self.make(False)
        payload = {'display_name': 'x', 'html_content': '<div>x</div>', 'weight': 5}

        self.assertEqual(call_json_handler(block.studio_submit, dict(payload, auto_grade_enabled=True))['result'],
                         'success')
        self.assertIs(block.has_score, True)

        self.assertEqual(call_json_handler(block.studio_submit, dict(payload, auto_grade_enabled=False))['result'],
                         'success')
        self.assertIs(block.has_score, False)


class TestCorrectAnswersFromImport(unittest.TestCase):
    """correct_answers held as a JSON string (a course import's OLX, Demo105 on Cloud) still grades (7 Dec 2026)."""

    STORED = '{"fields":{"lift_knees":"pass","cpr_rate":"pass"},"correct_feedback":"All checks passed."}'

    def make(self, correct_answers):
        block = make_xblock('interactive_content_xblock', InteractiveContentXBlock, {
            'html_content': '<div>Test</div>', 'auto_grade_enabled': True, 'weight': 6,
            'correct_answers': correct_answers})
        block.runtime.publish = Mock()
        return block

    def test_string_reads_as_dict(self):
        block = self.make(self.STORED)
        self.assertEqual(block.correct_answers['fields'], {'lift_knees': 'pass', 'cpr_rate': 'pass'})

    def test_string_grades_instead_of_crashing(self):
        block = self.make(self.STORED)
        response = call_json_handler(block.save_interaction, {'lift_knees': 'pass', 'cpr_rate': 'pass'})
        self.assertTrue(response['is_correct'])
        self.assertEqual(response['feedback_message'], 'All checks passed.')

    def test_double_encoded_olx_attribute_imports_as_dict(self):
        field = InteractiveContentXBlock.fields['correct_answers']
        olx = json.dumps(self.STORED)  # how a block that held a string exports it
        self.assertEqual(field.from_json(field.from_string(olx))['fields']['cpr_rate'], 'pass')

    def test_unusable_values_read_as_empty(self):
        for value in ('not json', '[1, 2]', None, 7):
            self.assertEqual(self.make(value).correct_answers, {})


if __name__ == '__main__':
    unittest.main()
