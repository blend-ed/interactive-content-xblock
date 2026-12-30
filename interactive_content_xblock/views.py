"""
Handle view logic for the InteractiveContentXBlock
"""
import json
import datetime
import logging
import re

from django.conf import settings as django_settings
from xblock.core import XBlock
from web_fragments.fragment import Fragment

from .ai import AIGenerationError, generate_content
from .answers import has_answer_key, normalize_correct_answers
try:
    # Older Open edX releases (Redwood and earlier) install a backported version of
    # importlib.resources: https://pypi.org/project/importlib-resources/
    import importlib_resources
except ModuleNotFoundError:
    # Starting with Sumac, Open edX drops importlib-resources in favor of the standard library:
    # https://docs.python.org/3/library/importlib.resources.html#module-importlib.resources
    from importlib import resources as importlib_resources
try:
    from xblock.utils.resources import ResourceLoader
    from xblock.utils.studio_editable import StudioEditableXBlockMixin
except ModuleNotFoundError:  # pragma: no cover
    from xblockutils.resources import ResourceLoader
    from xblockutils.studio_editable import StudioEditableXBlockMixin

# Initialize logger
log = logging.getLogger(__name__)

_CLOSING_SCRIPT = re.compile(r'</(script)', re.IGNORECASE)
_CLOSING_STYLE = re.compile(r'</(style)', re.IGNORECASE)


class InteractiveContentXBlockViewMixin(StudioEditableXBlockMixin):
    """
    Handle view logic for InteractiveContentXBlock instances
    """

    loader = ResourceLoader(__name__)
    static_js_init = 'InteractiveContentXBlockView'

    # Cost guards for the AI generation handler.
    MAX_PROMPT_CHARS = 8000
    MAX_CONTENT_CHARS = 40000
    MAX_TITLE_CHARS = 1000

    def resource_string(self, path):
        """Handy helper for getting resources from our kit."""
        try:
            data = importlib_resources.files(__name__).joinpath(path).read_bytes()
        except TypeError:
            data = importlib_resources.files(__package__).joinpath(path).read_bytes()
        return data.decode("utf8")

    # Define editable fields for StudioEditableXBlockMixin
    editable_fields = [
        'display_name',
        'html_content',
        'css_content',
        'js_content',
        'script_scope',
        'enable_debug_mode',
        'auto_grade_enabled',
        'weight',
        'correct_answers',
        'show_feedback_to_learners',
        'show_previous_response',
        'completion_mode',
        'view_completion_delay_ms',
    ]

    def get_editable_fields(self):
        """
        Return the list of editable fields for StudioEditableXBlockMixin
        """
        return self.editable_fields

    def get_editable_fields_names(self):
        """
        Return the list of editable field names for StudioEditableXBlockMixin
        """
        return self.editable_fields

    def student_view(self, context=None):
        """
        The primary view of the InteractiveContentXBlock, shown to students
        within the LMS.
        """
        if context is None:
            context = {}

        # Get user information via user service
        user_service = self.runtime.service(self, 'user')
        user = user_service.get_current_user() if user_service else None
        user_id = user.opt_attrs.get('edx-platform.user_id') if user else None
        username = user.opt_attrs.get('edx-platform.username') if user else None

        # Prepare context
        context.update({
            'block_id': str(self.location),
            'display_name': self.display_name,
            'html_content': self.html_content,
            # They sit in a <style> and a <script type="text/plain">, so a "</style" or "</script" in them would end
            # that element early: written "<\/style" / "<\/script", the same CSS and JavaScript wherever they appear.
            'css_content': _CLOSING_STYLE.sub(r'<\\/\1', self.css_content or ''),
            'js_content': _CLOSING_SCRIPT.sub(r'<\\/\1', self.js_content or ''),
            'script_scope': self.script_scope if self.script_scope in ('block', 'page') else 'page',
            'enable_debug_mode': self.enable_debug_mode,
            'show_feedback_to_learners': self.show_feedback_to_learners,
            'show_previous_response': self.show_previous_response,
            'weight': self.weight,
            'completion_mode': self.completion_mode,
            'view_completion_delay_ms': self.view_completion_delay_ms,

            # Learner state
            'learner_response': self.learner_response,
            'interaction_count': self.interaction_count,
            'last_interaction_time': self.last_interaction_time,
            'is_correct': self.is_correct,
            'score': self.score,
            'feedback_message': self.feedback_message,

            # User information
            'user_id': user_id,
            'username': username,

            # Staff information
            'is_staff': self.is_staff(),
        })

        # Render the template
        template = self.render_template('static/html/student_view.html', context)

        # Create fragment
        frag = Fragment(template)
        frag.add_css(self.resource_string("static/css/interactive_content_xblock.css"))
        frag.add_javascript(self.resource_string("public/js/runtime.js"))
        frag.add_javascript(self.resource_string("public/js/interactive_content_xblock.js"))
        frag.initialize_js('InteractiveContentXBlockView')

        return frag

    def get_ai_config(self):
        """
        Read the AI generation configuration for this deployment.

        Sources, in order of precedence:
        1. The XBlock settings service bucket (``XBLOCK_SETTINGS["InteractiveContentXBlock"]``
           served by the platform), key ``ai``.
        2. ``django.conf.settings.XBLOCK_SETTINGS["InteractiveContentXBlock"]["ai"]``.

        Returns ``{}`` when AI generation is not configured — the studio
        editor then renders without the AI section and the platform behaves
        exactly as if this feature did not exist.
        """
        settings_service = self.runtime.service(self, 'settings')
        if settings_service:
            bucket = settings_service.get_settings_bucket(self)
            if isinstance(bucket, dict):
                ai_config = bucket.get('ai') or {}
                if isinstance(ai_config, dict) and ai_config:
                    return ai_config

        xblock_settings = getattr(django_settings, 'XBLOCK_SETTINGS', {}) or {}
        ai_config = (xblock_settings.get('InteractiveContentXBlock') or {}).get('ai') or {}
        return ai_config if isinstance(ai_config, dict) else {}

    def studio_view(self, context=None):
        """
        Create the studio view for editing the InteractiveContentXBlock
        """
        context = context or {}
        context = dict(context)

        ai_config = self.get_ai_config()

        # Prepare the context for studio editing
        context.update({
            'ai_enabled': bool(ai_config.get('api_url') or ai_config.get('provider')),
            'block_id': str(self.location),
            # The preview runs the learners' runtime (public/js/runtime.js), not a copy of it.
            'runtime_url': self.runtime.local_resource_url(self, 'public/js/runtime.js'),
            'display_name': self.display_name,
            'html_content': self.html_content,
            'css_content': self.css_content,
            'js_content': self.js_content,
            'script_scope': self.script_scope if self.script_scope in ('block', 'page') else 'page',
            'enable_debug_mode': self.enable_debug_mode,
            'auto_grade_enabled': self.auto_grade_enabled,
            'weight': self.weight,
            'correct_answers': json.dumps(self.correct_answers),
            'show_feedback_to_learners': self.show_feedback_to_learners,
            'show_previous_response': self.show_previous_response,
            'completion_mode': self.completion_mode,
            'view_completion_delay_ms': self.view_completion_delay_ms,
        })

        # Load the studio template
        template = self.render_template('static/html/studio_view.html', context)

        # Create fragment
        frag = Fragment(template)
        frag.add_javascript(self.resource_string("public/js/studio_view.js"))
        frag.initialize_js('StudioView')

        return frag

    def render_template(self, template_path, context):
        """
        Render a template with the given context. The template is translated
        according to the user's language.

        Args:
            template_path (str): The path to the template
            context(dict, optional): The context to render in the template

        Returns:
            str: The rendered template
        """
        return self.loader.render_django_template(
            template_path,
            context,
            i18n_service=self.runtime.service(self, 'i18n'),
        )

    def _evaluate_response(self, data):
        """
        Evaluate the learner response and determine if it's correct.

        A graded block with an answer key is marked here, against the key: a ``correct`` in the data is ignored,
        because it comes from the learner's browser and anyone can send it. Only a block without a key (Studio's
        "None (JS controls grading)") takes the author's JavaScript at its word.
        """
        # If author's JavaScript provides a 'correct' field and there is no key to mark against, use it
        keyed = self.auto_grade_enabled and has_answer_key(self.correct_answers)
        if not keyed and 'correct' in data and isinstance(data['correct'], bool):
            is_correct = data['correct']
            score = self.weight if is_correct else 0.0
            feedback = data.get('feedback', '') or (
                self.correct_answers.get('correct_feedback', 'Correct!') if is_correct
                else self.correct_answers.get('incorrect_feedback', 'Incorrect. Try again.')
            )
            return is_correct, score, feedback

        # If auto-grading is not enabled or no correct answers configured, return defaults
        if not self.auto_grade_enabled or not self.correct_answers:
            return False, 0.0, ""

        try:
            is_correct = False
            score = 0.0
            feedback = ""

            # Simple evaluation - check if answer field matches. An answer left out is a wrong one; with fields set
            # too, they are what is marked then. A blank answer in the key is no key.
            fields = self.correct_answers.get('fields')
            if has_answer_key({'answer': self.correct_answers.get('answer')}) and ('answer' in data or not fields):
                user_answer = str(data.get('answer', '')).strip().lower()
                correct_answer = str(self.correct_answers['answer']).strip().lower()
                is_correct = user_answer == correct_answer

                if is_correct:
                    score = self.weight
                    feedback = self.correct_answers.get('correct_feedback', 'Correct!')
                else:
                    feedback = self.correct_answers.get('incorrect_feedback', 'Incorrect. Try again.')

            # Multi-field evaluation
            elif 'fields' in self.correct_answers:
                total_fields = len(self.correct_answers['fields'])
                correct_fields = 0

                for field_name, expected_value in self.correct_answers['fields'].items():
                    if field_name in data:
                        user_value = str(data[field_name]).strip().lower()
                        expected = str(expected_value).strip().lower()
                        if user_value == expected:
                            correct_fields += 1

                is_correct = correct_fields == total_fields
                score = (correct_fields / total_fields) * self.weight if total_fields > 0 else 0.0

                if is_correct:
                    feedback = self.correct_answers.get('correct_feedback', 'All answers correct!')
                else:
                    feedback = self.correct_answers.get(
                        'incorrect_feedback',
                        f'{correct_fields}/{total_fields} answers correct.'
                    )

            return is_correct, score, feedback

        except (KeyError, TypeError, ValueError) as e:
            log.exception("Error evaluating response")
            return False, 0.0, "Error evaluating response"

    @XBlock.json_handler
    def save_interaction(self, data, suffix=''):
        """
        Save learner interaction data from JavaScript.
        """
        # Validate that data is provided
        if not data:
            return {'status': 'error', 'message': 'No data provided'}

        if not isinstance(data, dict):
            return {'status': 'error', 'message': 'Data must be a JSON object'}

        # Evaluate the response
        is_correct, score, feedback = self._evaluate_response(data)

        # Update learner state
        self.learner_response = data
        self.interaction_count += 1
        self.last_interaction_time = datetime.datetime.utcnow().isoformat()
        self.is_correct = is_correct
        self.score = score
        self.feedback_message = feedback

        # Publish grade if auto-grading is enabled
        if self.auto_grade_enabled:
            try:
                self.runtime.publish(
                    self,
                    'grade',
                    {
                        'value': self.score,
                        'max_value': self.max_score()
                    }
                )
            except Exception:
                log.exception("Could not publish grade")

        # Emit completion only when this block completes on submit. on_view /
        # manual modes own completion via the mark_complete handler.
        if self.completion_mode == 'on_submit':
            try:
                self.emit_completion(1.0)
            except Exception:
                log.exception("Could not emit completion")

        return {
            'status': 'ok',
            'message': 'Interaction saved successfully',
            'interaction_count': self.interaction_count,
            'is_correct': self.is_correct,
            'score': self.score,
            'weight': self.weight,
            'feedback_message': self.feedback_message,
            'show_feedback': self.show_feedback_to_learners,
        }

    @XBlock.json_handler
    def mark_complete(self, data, suffix=''):
        """
        Emit completion (1.0) WITHOUT evaluating, grading, or storing a response.

        Used by the on_view auto-complete tracker and the window.markComplete()
        author API. Idempotent: only emits once per learner via the
        ``view_completed`` guard, so repeated viewport/markComplete calls are cheap.
        """
        if self.completion_mode not in ('on_view', 'manual'):
            return {'status': 'error', 'message': 'Completion mode does not allow mark_complete'}

        if self.view_completed:
            return {'status': 'ok', 'already_complete': True}

        try:
            self.emit_completion(1.0)
            self.view_completed = True
        except Exception:
            log.exception("Could not emit completion in mark_complete")
            return {'status': 'error', 'message': 'Could not emit completion'}

        return {'status': 'ok', 'already_complete': False}

    def _can_author(self):
        """
        Return True only for users allowed to author this block (Studio authors).

        Authorization is the ``studio_user_permissions`` service, which the CMS
        Studio runtimes register (``StudioPermissionsService.can_write``). That
        service is absent in the LMS, third-party runtimes and the workbench, so
        this check fails closed everywhere except real Studio — which is correct,
        since generation is a Studio-only, cost-incurring action and the CMS
        handler dispatcher itself only enforces ``@login_required``.
        """
        perm = self.runtime.service(self, 'studio_user_permissions')
        if perm is None:
            return False
        try:
            return bool(perm.can_write(self.location.course_key))
        except Exception:  # pylint: disable=broad-except
            log.exception("studio_user_permissions.can_write failed for %s", str(self.location))
            return False

    @XBlock.json_handler
    def generate_with_ai(self, data, suffix=''):
        """
        Generate (or refine) interactive content with the configured LLM.

        Request body::

            {
                "prompt": "describe what you want",        # required
                "refine": true,                             # optional
                "html_content": "...",                      # editor's live content,
                "css_content": "...",                       #   sent when refine=true
                "js_content": "...",
                "display_name": "...",                      # current grading state,
                "correct_answers": {...}                    #   forwarded when refine=true
            }

        Returns the generated field values for the Studio editor to fill in.
        Nothing is persisted — the author reviews and clicks Save.
        """
        if not self._can_author():
            return {'status': 'error', 'message': 'You do not have permission to generate content here.'}

        ai_config = self.get_ai_config()
        if not (ai_config.get('api_url') or ai_config.get('provider')):
            return {'status': 'error', 'message': 'AI generation is not configured on this platform.'}

        data = data if isinstance(data, dict) else {}
        prompt = (data.get('prompt') or '').strip()
        if not prompt:
            return {'status': 'error', 'message': 'Please describe the content you want to generate.'}
        if len(prompt) > self.MAX_PROMPT_CHARS:
            return {'status': 'error', 'message': 'Your description is too long. Please shorten it.'}

        current_content = None
        if data.get('refine'):
            # Bound every field that reaches the prompt so the cost guard cannot
            # be bypassed via the refine payload.
            correct_answers = data.get('correct_answers')
            if not isinstance(correct_answers, dict) or len(json.dumps(correct_answers)) > self.MAX_CONTENT_CHARS:
                correct_answers = {}
            current_content = {
                'html_content': (data.get('html_content') or '')[:self.MAX_CONTENT_CHARS],
                'css_content': (data.get('css_content') or '')[:self.MAX_CONTENT_CHARS],
                'js_content': (data.get('js_content') or '')[:self.MAX_CONTENT_CHARS],
                'display_name': (data.get('display_name') or '')[:self.MAX_TITLE_CHARS],
                'correct_answers': correct_answers,
            }

        try:
            user_service = self.runtime.service(self, 'user')
            user = user_service.get_current_user() if user_service else None
            request_context = {
                'usage_id': str(self.location),
                'user_id': user.opt_attrs.get('edx-platform.user_id') if user else None,
                'username': user.opt_attrs.get('edx-platform.username') if user else None,
            }
            request_context.update(self._lesson())
            result = generate_content(ai_config, prompt, current_content, request_context)
        except AIGenerationError as exc:
            return {'status': 'error', 'message': str(exc)}
        except Exception:  # pylint: disable=broad-except
            log.exception("AI generation failed unexpectedly for block %s", str(self.location))
            return {'status': 'error', 'message': 'AI generation failed unexpectedly. Please try again.'}

        result['status'] = 'ok'
        return result

    def _lesson(self):
        """The titles of the course, section, subsection and unit this block is in, for the AI prompt."""
        found = {}
        names = {'vertical': 'unit_title', 'sequential': 'subsection_title', 'chapter': 'section_title',
                 'course': 'course_title'}
        try:
            block = self.get_parent()
            while block is not None:
                key = names.get(getattr(block.location, 'block_type', None))
                if key and getattr(block, 'display_name', None):
                    found[key] = block.display_name
                block = block.get_parent()
        except Exception:  # pylint: disable=broad-except
            log.debug("No lesson context for %s", str(self.location))
        return found

    @XBlock.json_handler
    def studio_submit(self, data, suffix=''):
        """
        Handle studio form submission for saving block settings.
        Access control is handled by Studio itself — only users with
        course edit permissions can reach this handler.
        """

        # Update block fields
        self.display_name = data.get('display_name', 'Interactive Content XBlock')
        self.html_content = data.get('html_content', '')
        self.css_content = data.get('css_content', '')
        self.js_content = data.get('js_content', '')
        scope = data.get('script_scope', self.script_scope)
        self.script_scope = scope if scope in ('block', 'page') else 'page'
        self.weight = int(data.get('weight', 1))
        self.enable_debug_mode = data.get('enable_debug_mode', False)
        self.auto_grade_enabled = data.get('auto_grade_enabled', False)
        self.show_feedback_to_learners = data.get('show_feedback_to_learners', True)
        self.show_previous_response = data.get('show_previous_response', True)

        # Completion configuration
        mode = data.get('completion_mode', 'on_submit')
        self.completion_mode = mode if mode in ('on_submit', 'on_view', 'manual') else 'on_submit'
        try:
            self.view_completion_delay_ms = max(0, int(data.get('view_completion_delay_ms', 3000)))
        except (TypeError, ValueError):
            self.view_completion_delay_ms = 3000

        # Handle correct_answers
        self.correct_answers = normalize_correct_answers(data.get('correct_answers', {}))

        # Validate required fields
        if not self.html_content.strip():
            return {'result': 'error', 'message': 'HTML content cannot be empty'}

        log.info("Studio settings saved successfully for block %s", str(self.location))

        return {'result': 'success'}
