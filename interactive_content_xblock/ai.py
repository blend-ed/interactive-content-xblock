"""
AI content generation for the InteractiveContentXBlock Studio editor.

This module is intentionally dependency-free: the LLM is reached over plain
HTTP (stdlib ``urllib``) against any OpenAI-compatible chat-completions
endpoint, or through an optional provider callable supplied via deployment
settings. Nothing here imports an AI SDK or third-party library, and nothing
runs unless the platform has configured AI generation (see
``InteractiveContentXBlockViewMixin.get_ai_config``).
"""
import importlib
import inspect
import json
import logging
import re
import urllib.error
import urllib.request

from . import checks

log = logging.getLogger(__name__)

# Non-streaming completions return nothing until the whole response is built, so
# the read timeout must cover a full multi-block generation, not a first byte.
DEFAULT_TIMEOUT = 120
# Code wants little randomness (product-docs#247 R4); a deployment's `temperature` still wins.
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 8192

# Characters the LLM may leak into JSON strings that json.loads rejects.
_CONTROL_CHARS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _fence(lang):
    """
    Compile a fenced-code-block pattern whose closing ``` is anchored to a line.

    Anchoring the closing fence to the start of a line means a triple backtick
    that appears inside a code string literal (e.g. ``var s = "```";``) does not
    truncate the block.
    """
    return re.compile(
        r'^```' + lang + r'[ \t]*\r?\n([\s\S]*?)^```[ \t]*$',
        re.IGNORECASE | re.MULTILINE,
    )


_FENCE_PATTERNS = {
    'html': _fence('html'),
    'css': _fence('css'),
    'js': _fence('(?:js|javascript)'),
    'json': _fence('json'),
}


class AIGenerationError(Exception):
    """Raised when AI generation fails for a reason the author should see."""


SYSTEM_PROMPT = """You write interactive learning activities for the Open edX Interactive Content XBlock on Blend-ed.
Each activity is one small HTML, CSS and JavaScript component inside a lesson.

## How your code runs (exactly)
- Your HTML is placed inside the block's own element. Your CSS is added after it.
- Your JavaScript then runs ONCE, after the HTML is on the page, inside a function of its own:
      (function (root, submitInteraction, markComplete) { YOUR CODE })
  - `root` is this block's element. Find your elements with root.querySelector(...), never document.getElementById:
    the same activity may appear twice on a page.
  - Nothing you declare is visible outside the block, and the HTML can't call your functions: NEVER use inline
    handlers (onclick=, onchange=, oninput= ...). Wire every event with element.addEventListener(...).
  - The page has already loaded: do NOT wait for DOMContentLoaded, window.onload or $(document).ready.
  - No jQuery, no import/export, no document.write, nothing loaded from the network (no images, fonts or scripts
    from other sites).

## Sending the learner's answer
submitInteraction(data) sends the learner's answer. It returns nothing (no promise: never `.then` on it), and the
platform shows its own Correct / Incorrect panel with the score and feedback, so do NOT draw a second result panel
of your own; small in-place cues (highlighting the chosen option, disabling buttons) are fine.

Grade in exactly ONE of these ways, and say which in the JSON block's "grading":
- "activity": your code decides. Send {answer: "<what they chose>", correct: true|false}. A boolean `correct`
  always wins over any configured answer.
- "answer": the platform compares one answer. Send {answer: "<value>"} with NO `correct` key, and put the right
  value in correct_answers.answer.
- "fields": several inputs, partial credit. Send each field as a TOP-LEVEL key, {width: "4", height: "2"} (not
  nested), with NO `correct` key, and put the expected values in correct_answers.fields.
- "none": nothing to grade (an exploration or simulation). Call markComplete() once the learner has done enough,
  and set "completion_mode": "manual"; or set "completion_mode": "on_view" and call neither.
Optional keys: feedback (a message that replaces the configured one), timeSpent (seconds since the code started).

## Make it good
- One focused interaction, tied to the lesson and the author's request. Accurate content: correct facts and a
  right answer that really is right. Wrong options plausible, not silly.
- Small and inline: it sits in the flow of a lesson. Container padding 12-20px, text 14-16px, headings 16-20px;
  no full-height layouts, hero banners or splash screens.
- Prefix EVERY class and id with a short prefix of your own (for example "cr-") so nothing clashes with the
  platform's styles or ids; never use ids such as feedback-display, interactive-content, author-css or author-js.
- Usable with a keyboard: real <button> and <input> elements, visible focus, labels on inputs.

## Example: graded by the activity
```html
<div class="cr-quiz">
  <p class="cr-q">Which reply calms the customer down?</p>
  <div class="cr-opts">
    <button type="button" class="cr-opt" data-i="0">I understand. Let me look at your order now.</button>
    <button type="button" class="cr-opt" data-i="1">That isn't our department.</button>
    <button type="button" class="cr-opt" data-i="2">You should have read the policy.</button>
  </div>
</div>
```
```css
.cr-quiz { padding: 16px; border: 1px solid #e4e4e7; border-radius: 12px; font-size: 15px; }
.cr-opts { display: grid; gap: 8px; margin-top: 10px; }
.cr-opt { text-align: left; padding: 10px 12px; border: 1px solid #d4d4d8; border-radius: 10px; background: #fff; cursor: pointer; }
.cr-opt:focus-visible { outline: 2px solid #4f46e5; }
.cr-opt.cr-picked { border-color: #4f46e5; background: #eef2ff; }
```
```js
var startTime = Date.now();
var options = root.querySelectorAll('.cr-opt');
options.forEach(function (button) {
  button.addEventListener('click', function () {
    options.forEach(function (other) { other.classList.remove('cr-picked'); });
    button.classList.add('cr-picked');
    submitInteraction({
      answer: button.textContent.trim(),
      correct: button.getAttribute('data-i') === '0',
      timeSpent: Math.round((Date.now() - startTime) / 1000)
    });
  });
});
```
```json
{"display_name": "Pick the calming reply", "grading": "activity", "completion_mode": "on_submit",
 "correct_answers": {"correct_feedback": "Right: it acknowledges the problem and takes ownership.",
                     "incorrect_feedback": "Not quite: that reply pushes the problem back to the customer."}}
```

## Example: nothing to grade
```js
var steps = root.querySelectorAll('.ex-step');
var seen = 0;
steps.forEach(function (step) {
  step.addEventListener('click', function () {
    if (!step.classList.contains('ex-open')) { step.classList.add('ex-open'); seen += 1; }
    if (seen === steps.length) { markComplete(); }
  });
});
```
(with "grading": "none" and "completion_mode": "manual")

## OUTPUT FORMAT
Exactly four fenced blocks, in this order, and nothing else: ```html, ```css, ```js, ```json. The JSON block:
{"display_name": "...", "grading": "activity" | "answer" | "fields" | "none",
 "completion_mode": "on_submit" | "on_view" | "manual",
 "correct_answers": {"answer": "...", "fields": {"name": "value"}, "correct_feedback": "...", "incorrect_feedback": "..."}}
Include only the correct_answers keys your grading uses. Valid JSON: no comments, no trailing commas.
"""

REFINE_INSTRUCTION = """## CURRENT CONTENT
The component below already exists. Apply the author's change to it and keep everything else (its title, grading
and completion) unless the change asks otherwise. Return the COMPLETE updated component in the four-block format.
If its code was written for page scope (inline handlers, top-level functions), rewrite it for block scope as
described above.

Current display_name: {display_name}

```html
{html_content}
```

```css
{css_content}
```

```js
{js_content}
```

Current correct_answers (keep these unless the change asks otherwise):
{correct_answers}
"""

# The lesson around the block, so the activity fits it (blendxapi passes these).
CONTEXT_FIELDS = (
    ('course_title', 'Course'),
    ('section_title', 'Section'),
    ('subsection_title', 'Subsection'),
    ('unit_title', 'Unit'),
)
MAX_READING_CHARS = 4000


def _lesson_context(context):
    """The lesson the block is in, for the prompt: its titles and the unit's nearby reading text."""
    context = context or {}
    lines = ['%s: %s' % (label, context[key]) for key, label in CONTEXT_FIELDS if context.get(key)]
    reading = (context.get('reading') or '').strip()
    if reading:
        lines.append('Reading in this unit (the activity should practise it):\n"""\n%s\n"""'
                     % reading[:MAX_READING_CHARS])
    if context.get('graded') is True:
        lines.append('The author wants it graded.')
    elif context.get('graded') is False:
        lines.append('The author does not want it graded: use "grading": "none".')
    return ('## THE LESSON\n' + '\n'.join(lines)) if lines else ''


def build_messages(description, current_content=None, context=None):
    """
    The chat messages for a generation or refinement: the instructions as the system message, then the lesson, the
    current content (when refining) and the author's request.
    """
    parts = []
    lesson = _lesson_context(context)
    if lesson:
        parts.append(lesson)
    if current_content:
        correct_answers = current_content.get('correct_answers') or {}
        parts.append(REFINE_INSTRUCTION.format(
            html_content=current_content.get('html_content', ''),
            css_content=current_content.get('css_content', ''),
            js_content=current_content.get('js_content', ''),
            display_name=current_content.get('display_name', ''),
            correct_answers=json.dumps(correct_answers),
        ))
        parts.append('## AUTHOR REQUEST\n' + description.strip())
    else:
        parts.append('## AUTHOR REQUEST\nWrite an interactive activity for: ' + description.strip())
    return [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': '\n\n'.join(parts)},
    ]


def build_generation_prompt(description, current_content=None, context=None):
    """The messages as one prompt, for a provider that takes a single prompt (before messages existed)."""
    return '\n\n'.join(message['content'] for message in build_messages(description, current_content, context))


_ROLE_LABELS = {'system': 'INSTRUCTIONS', 'user': 'AUTHOR', 'assistant': 'YOUR EARLIER ANSWER'}


def _as_prompt(messages):
    """The conversation as one prompt, each turn labelled, for a provider that takes a single prompt."""
    if len(messages) <= 2:
        return '\n\n'.join(message['content'] for message in messages)
    return '\n\n'.join('=== %s ===\n%s' % (_ROLE_LABELS.get(message['role'], message['role'].upper()), message['content'])
                       for message in messages)


def _extract_block(text, kind):
    """Return the contents of the first fenced block of ``kind``, or ''."""
    match = _FENCE_PATTERNS[kind].search(text)
    return match.group(1).strip() if match else ''


def _parse_metadata(raw):
    """
    Parse the optional ```json metadata block.

    Malformed metadata degrades to ``{}`` — the code blocks are still usable,
    so a broken sidecar should not fail the whole generation.
    """
    if not raw:
        return {}
    cleaned = _CONTROL_CHARS.sub('', raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r'\{[\s\S]*\}', cleaned)
        if not match:
            return {}
        try:
            data = json.loads(match.group())
        except json.JSONDecodeError:
            log.warning("AI metadata block was not valid JSON; ignoring it")
            return {}
    return data if isinstance(data, dict) else {}


def _normalize_correct_answers(value):
    """Coerce the metadata's correct_answers into a dict the XBlock understands, or {}."""
    if isinstance(value, str):
        try:
            value = json.loads(_CONTROL_CHARS.sub('', value))
        except json.JSONDecodeError:
            return {}
    if not isinstance(value, dict):
        return {}
    # ``fields`` must be a name -> expected-value map; drop other shapes (e.g. a
    # bare list) so the Studio grading form and _evaluate_response stay consistent.
    if 'fields' in value and not isinstance(value['fields'], dict):
        value = {k: v for k, v in value.items() if k != 'fields'}
    return value


def parse_generation_response(text):
    """
    Parse an LLM response into InteractiveContentXBlock field values.

    The expected response format is four fenced code blocks: ```html,
    ```css, ```js (or ```javascript) and ```json. Code arrives as code —
    no JSON string escaping — which is why the format is fenced blocks
    rather than one large JSON object.

    Returns a dict with keys: ``html_content``, ``css_content``,
    ``js_content``, ``display_name``, ``correct_answers`` and
    ``auto_grade_enabled``.

    Raises AIGenerationError when the response cannot produce a working
    block (missing HTML/JS, no submitInteraction call, embedded
    script/style tags).
    """
    html_content = _extract_block(text, 'html')
    css_content = _extract_block(text, 'css')
    js_content = _extract_block(text, 'js')

    if not html_content:
        raise AIGenerationError(
            'The AI response did not contain an HTML block. Please try again.'
        )
    if not js_content:
        raise AIGenerationError(
            'The AI response did not contain a JavaScript block. Please try again.'
        )
    # Everything else (submitInteraction or markComplete called, no <script>/<style> in the HTML, ...) is a check in
    # checks.py, which the generator repairs.

    metadata = _parse_metadata(_extract_block(text, 'json'))
    display_name = metadata.get('display_name', '')
    if not isinstance(display_name, str):
        display_name = ''
    correct_answers = _normalize_correct_answers(metadata.get('correct_answers'))
    grading = metadata.get('grading') if metadata.get('grading') in ('activity', 'answer', 'fields', 'none') else None
    completion = metadata.get('completion_mode')
    completion = completion if completion in ('on_submit', 'on_view', 'manual') else 'on_submit'

    # The block is always scored (has_score=True) and the validated JS always
    # calls submitInteraction with a `correct` boolean, so grade publication must
    # be on for the earned score to reach the gradebook. This matches the Studio
    # UI's "None (JS controls grading)" state (auto-grade on + mode none); the
    # matching mode itself is derived from correct_answers in the grading form.
    # "grading": "none" (an exploration) is the one way it isn't.
    auto_grade_enabled = grading != 'none'

    return {
        'html_content': html_content,
        'css_content': css_content,
        'js_content': js_content,
        'display_name': display_name.strip(),
        'correct_answers': correct_answers,
        'auto_grade_enabled': auto_grade_enabled,
        'completion_mode': completion,
        'metadata': {'correct_answers': correct_answers, 'completion_mode': completion, 'grading': grading},
    }


def call_llm(ai_config, messages):
    """
    Send ``messages`` (or one prompt) to an OpenAI-compatible chat-completions endpoint.

    ``ai_config`` keys: ``api_url`` (required), ``api_key``, ``model``,
    ``extra_headers`` (e.g. Portkey routing headers), ``timeout``,
    ``temperature``, ``max_tokens``.

    Returns the assistant message text. Raises AIGenerationError on any
    transport or response-shape failure; error messages are safe to show
    to course authors (no endpoint URL, no credentials).
    """
    api_url = ai_config.get('api_url')
    if not api_url:
        raise AIGenerationError('AI generation is not configured on this platform.')

    headers = {'Content-Type': 'application/json'}
    if ai_config.get('api_key'):
        headers['Authorization'] = 'Bearer %s' % ai_config['api_key']
    headers.update(ai_config.get('extra_headers') or {})

    payload = {
        'model': ai_config.get('model', ''),
        # A prompt (str) is one user message, as before.
        'messages': [{'role': 'user', 'content': messages}] if isinstance(messages, str) else messages,
        'temperature': ai_config.get('temperature', DEFAULT_TEMPERATURE),
        'max_tokens': ai_config.get('max_tokens', DEFAULT_MAX_TOKENS),
    }

    request = urllib.request.Request(
        api_url,
        data=json.dumps(payload).encode('utf-8'),
        headers=headers,
        method='POST',
    )
    try:
        with urllib.request.urlopen(
            request, timeout=ai_config.get('timeout', DEFAULT_TIMEOUT)
        ) as response:
            raw_body = response.read()
    except urllib.error.HTTPError as exc:
        status = getattr(exc, 'code', 'unknown')
        log.exception("AI service returned HTTP %s", status)
        raise AIGenerationError(
            'The AI service request failed (HTTP %s).' % status
        ) from exc
    except (OSError, ValueError) as exc:
        # OSError covers URLError (DNS/connection failures), socket timeouts
        # and connection resets; ValueError covers malformed endpoint URLs.
        log.exception("AI service request failed")
        raise AIGenerationError(
            'Could not reach the AI service (%s).' % exc.__class__.__name__
        ) from exc

    try:
        body = json.loads(raw_body.decode('utf-8'))
    except ValueError as exc:
        # Includes UnicodeDecodeError (a ValueError subclass).
        log.error("AI service returned a non-JSON body")
        raise AIGenerationError(
            'The AI service returned an unexpected response format.'
        ) from exc

    try:
        return body['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError) as exc:
        log.error("Unexpected AI service response shape: %s", list(body) if isinstance(body, dict) else type(body))
        raise AIGenerationError(
            'The AI service returned an unexpected response format.'
        ) from exc


def _resolve_provider(dotted_path):
    """Import and return the provider callable at ``dotted_path``."""
    module_path, _, attr = dotted_path.rpartition('.')
    try:
        module = importlib.import_module(module_path)
        return getattr(module, attr)
    except (ImportError, AttributeError, ValueError) as exc:
        log.exception("Could not load AI provider %r", dotted_path)
        raise AIGenerationError(
            'The configured AI provider could not be loaded. '
            'Please contact your platform administrator.'
        ) from exc


MAX_REPAIRS = 2


def _accepts_messages(provider):
    """Whether a provider takes ``messages`` (blendxai since product-docs#247 R4); an older one takes a prompt only."""
    try:
        parameters = inspect.signature(provider).parameters
    except (TypeError, ValueError):
        return False
    return 'messages' in parameters or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values())


def _ask(ai_config, messages, context):
    """One model call with the whole conversation; the raw text back."""
    provider_path = ai_config.get('provider')
    if provider_path:
        # A dotted path (deployment settings) or, for a caller in-process, the callable itself.
        provider = provider_path if callable(provider_path) else _resolve_provider(provider_path)
        if _accepts_messages(provider):
            return provider(prompt=_as_prompt(messages), config=ai_config, context=context, messages=messages) or ''
        return provider(prompt=_as_prompt(messages), config=ai_config, context=context) or ''
    return call_llm(ai_config, messages) or ''


def generate_content(ai_config, description, current_content=None, context=None):
    """
    Generate (or refine) interactive content and return XBlock field values, with the checks it was given.

    The draft is checked (``checks.check_content``: syntax as the runtime runs it, element ids, block-scope rules,
    grading keys) and anything that fails goes back to the model, up to MAX_REPAIRS times. A draft that still fails
    is returned all the same, with its failing checks, for the author to fix or discard (the user's call, 30 Nov:
    it is shown, and its credits are charged like any other).

    When ``ai_config['provider']`` names a dotted-path callable, each call goes to it: the seam deployments use to
    route through their own AI stack (per-org credentials, credit accounting). It is called as
    ``provider(prompt=..., config=..., context=..., messages=...)``, or without ``messages`` when it doesn't take
    them, and returns the raw response text. Otherwise the built-in HTTP client is used.

    ``context`` is the request (usage_id, user_id, username) and, optionally, the lesson: course_title,
    section_title, subsection_title, unit_title, reading, graded.
    """
    context = context or {}
    messages = build_messages(description, current_content, context)
    rounds = 0
    best = None  # the last draft that parsed, with its checks: what the author gets if a repair can't be had

    def finish(draft, problems):
        draft = dict(draft)
        draft.pop('metadata', None)
        draft.update({'script_scope': 'block', 'checks': problems, 'repairs': rounds})
        return draft

    while True:
        try:
            raw = _ask(ai_config, messages, context)
        except AIGenerationError:
            # A repair call that fails (the credits ran out, the service is down) doesn't lose the draft already made.
            if best is None:
                raise
            return finish(*best)
        try:
            result = parse_generation_response(raw)
        except AIGenerationError as error:
            if rounds >= MAX_REPAIRS:
                if best is None:
                    raise
                return finish(*best)
            problems = [{'check': 'format', 'ok': False, 'message': str(error)}]
        else:
            problems = checks.check_content(result['html_content'], result['css_content'], result['js_content'],
                                            result['metadata'], scope='block')
            best = (result, problems)
            if not checks.failures(problems) or rounds >= MAX_REPAIRS:
                return finish(result, problems)
        rounds += 1
        messages = messages + [{'role': 'assistant', 'content': raw},
                               {'role': 'user', 'content': checks.repair_request(problems)}]
