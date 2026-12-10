"""
Handle data access logic for the InteractiveContentXBlock
"""
from django.utils.translation import gettext_lazy as _
from xblock.fields import Boolean, Float, Integer, JSONField, Scope, String

from .answers import CorrectAnswersField


class _ScoredWhenAutoGraded:
    """
    Descriptor behind ``has_score``: an instance is scored only when it grades.

    The platform reads ``has_score`` in two ways, and both must keep working:

    * on the **instance** (grades transformer, subsection grade, content gating,
      Studio's graded/weight display, ...): ``True`` only while
      ``auto_grade_enabled`` is on, because only then does the block publish a
      grade. A block that is never graded must not add its weight to the
      subsection's possible points.
    * on the **class** (``lms.djangoapps.grades.scores`` builds the set of block
      types that can hold a score from ``XBlock.load_classes()``): always
      ``True``. If it were falsy here the whole block type would be dropped from
      grading, including the blocks that do publish grades.
    """

    def __get__(self, instance, owner=None):
        if instance is None:
            return True
        return bool(instance.auto_grade_enabled)


class InteractiveContentXBlockModelMixin(object):
    """
    Handle data access for InteractiveContentXBlock instances
    """

    # Author content fields
    html_content = String(
        display_name=_('HTML Content'),
        help=_('HTML content to render in the interactive block'),
        default=(
            '<div class="quiz">\n'
            '  <h3>Sample Quiz</h3>\n'
            '  <p>What is the capital of France?</p>\n'
            '  <div class="options">\n'
            '    <button onclick="submitAnswer(\'Paris\')">Paris</button>\n'
            '    <button onclick="submitAnswer(\'London\')">London</button>\n'
            '    <button onclick="submitAnswer(\'Berlin\')">Berlin</button>\n'
            '  </div>\n'
            '  <div id="result"></div>\n'
            '</div>'
        ),
        scope=Scope.content,
        multiline_editor=True,
    )

    css_content = String(
        display_name=_('CSS Content'),
        help=_('CSS styles for the interactive content'),
        default=(
            '.quiz {\n'
            '  padding: 20px;\n'
            '  border: 2px solid #007bff;\n'
            '  border-radius: 8px;\n'
            '  background: #f8f9fa;\n'
            '}\n'
            '.options {\n'
            '  display: flex;\n'
            '  gap: 10px;\n'
            '  margin-top: 12px;\n'
            '}\n'
            '.options button {\n'
            '  padding: 10px 20px;\n'
            '  border: 1px solid #007bff;\n'
            '  border-radius: 4px;\n'
            '  background: white;\n'
            '  cursor: pointer;\n'
            '  font-size: 14px;\n'
            '}\n'
            '.options button:hover {\n'
            '  background: #007bff;\n'
            '  color: white;\n'
            '}'
        ),
        scope=Scope.content,
        multiline_editor=True,
    )

    js_content = String(
        display_name=_('JavaScript Content'),
        help=_('JavaScript code for interactivity. Use submitInteraction(data) to send data to the XBlock.'),
        default=(
            'var startTime = Date.now();\n'
            '\n'
            'function submitAnswer(answer) {\n'
            '  submitInteraction({\n'
            '    answer: answer,\n'
            '    correct: answer === "Paris",\n'
            '    timeSpent: Math.round((Date.now() - startTime) / 1000)\n'
            '  });\n'
            '}'
        ),
        scope=Scope.content,
        multiline_editor=True,
    )

    # How the JavaScript runs (public/js/runtime.js). "block": in a function of its own, given this block's root,
    # submitInteraction and markComplete, after the HTML is on the page. "page": at the page's top level, as content
    # written before block scope did (its top-level functions serve inline onclick handlers). The default keeps
    # existing blocks as they are; new content (Blend-ed v5, the AI generator) is written for block scope.
    script_scope = String(
        display_name=_('Script scope'),
        help=_(
            '"Block": the JavaScript runs inside this block only; use root, submitInteraction and markComplete. '
            '"Page": it runs at the top level of the page, as before; inline onclick handlers can call its functions.'
        ),
        default='page',
        values=[
            {'display_name': _('Block (this block only)'), 'value': 'block'},
            {'display_name': _('Page (top level, as before)'), 'value': 'page'},
        ],
        scope=Scope.content,
    )

    # Configuration fields
    enable_debug_mode = Boolean(
        display_name=_('Enable Debug Mode'),
        help=_('Show debug information and console logs'),
        default=False,
        scope=Scope.content,
    )

    auto_grade_enabled = Boolean(
        display_name=_('Enable Auto-Grading'),
        help=_('Enable automatic grading based on JS response'),
        default=False,
        scope=Scope.content,
    )

    completion_mode = String(
        display_name=_('Completion Mode'),
        help=_(
            'How this block is marked complete. '
            '"On submit" completes when your JavaScript calls submitInteraction(). '
            '"On view" auto-completes after the learner views the block for the '
            'configured delay (use for simulations with no submission). '
            '"Manual" completes only when your JavaScript calls window.markComplete().'
        ),
        default='on_submit',
        values=[
            {'display_name': _('On submit (when interaction is submitted)'), 'value': 'on_submit'},
            {'display_name': _('On view (auto-complete after viewing)'), 'value': 'on_view'},
            {'display_name': _('Manual (author JS calls markComplete())'), 'value': 'manual'},
        ],
        scope=Scope.content,
    )

    view_completion_delay_ms = Integer(
        display_name=_('View Completion Delay (ms)'),
        help=_('Milliseconds the block must be viewed before auto-completing in "On view" mode.'),
        default=3000,
        values={'min': 0},
        scope=Scope.content,
    )

    weight = Integer(
        display_name=_('Weight'),
        help=_('Weight for grading purposes'),
        default=1,
        values={'min': 0},
        scope=Scope.content,
    )

    display_name = String(
        display_name=_('Display Name'),
        help=_('Display name for this interactive block'),
        default='Interactive Content XBlock',
        scope=Scope.content,
    )

    # New fields for correct answers and feedback
    # Always a dict, even from an import whose OLX held it as a JSON string (answers.py).
    correct_answers = CorrectAnswersField(
        display_name=_('Correct Answers'),
        help=_('JSON object defining correct answers for auto-grading'),
        default={},
        scope=Scope.content,
    )

    show_feedback_to_learners = Boolean(
        display_name=_('Show Feedback to Learners'),
        help=_('Show correct/incorrect feedback to learners'),
        default=True,
        scope=Scope.content,
    )

    show_previous_response = Boolean(
        display_name=_('Show Previous Response'),
        help=_('Show learner their previous response when they return'),
        default=True,
        scope=Scope.content,
    )

    # Learner data fields
    learner_response = JSONField(
        help=_('Captured learner interaction data'),
        default={},
        scope=Scope.user_state,
    )

    interaction_count = Integer(
        help=_('Number of interactions submitted'),
        default=0,
        scope=Scope.user_state,
    )

    last_interaction_time = String(
        help=_('Timestamp of last interaction'),
        default='',
        scope=Scope.user_state,
    )

    # New learner state fields
    is_correct = Boolean(
        help=_('Whether the learner response is correct'),
        default=False,
        scope=Scope.user_state,
    )

    score = Float(
        help=_('Score for the learner response'),
        default=0.0,
        scope=Scope.user_state,
    )

    feedback_message = String(
        help=_('Feedback message shown to learner'),
        default='',
        scope=Scope.user_state,
    )

    view_completed = Boolean(
        help=_('Whether on-view/manual completion has already been emitted'),
        default=False,
        scope=Scope.user_state,
    )

    # XBlock configuration
    # Scored only when it publishes a grade (see _ScoredWhenAutoGraded).
    has_score = _ScoredWhenAutoGraded()
    show_in_read_only_mode = True

    def is_staff(self):
        """
        Return True if the current user is staff
        """
        user_service = self.runtime.service(self, 'user')
        if user_service:
            user = user_service.get_current_user()
            if user:
                # The platform's DjangoXBlockUserService exposes the staff flag
                # under this exact opt-attr key (xblock_django.constants
                # ATTR_KEY_USER_IS_STAFF); the earlier 'edx-platform.is_staff'
                # never matched and always read as False.
                return user.opt_attrs.get('edx-platform.user_is_staff', False)
        # In workbench and similar settings, always return true
        return True

    def get_score(self):
        """
        Return the current score
        """
        return self.score

    def max_score(self):
        """
        Return the maximum possible score
        """
        return self.weight
