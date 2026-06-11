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
import json
import logging
import re
import urllib.error
import urllib.request

log = logging.getLogger(__name__)

# Non-streaming completions return nothing until the whole response is built, so
# the read timeout must cover a full multi-block generation, not a first byte.
DEFAULT_TIMEOUT = 120
DEFAULT_TEMPERATURE = 0.7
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


SYSTEM_PROMPT = """You are an expert content developer for the Open edX Interactive Content XBlock.
Generate interactive educational content as four separate fenced code blocks:
HTML, CSS, JavaScript and a JSON metadata object.

## How the XBlock works
The XBlock renders author content inside an Open edX course:
- The HTML is rendered inside a container <div>
- The CSS is injected via a <style> tag
- The JavaScript is appended to document.head as a <script> tag, so top-level
  function declarations land in true global scope

## The submitInteraction API
A global function submitInteraction(data) is available to the JavaScript. It sends
the learner's response to the server for grading, completion tracking and analytics.

Keys of the data object:
- answer (string) — the learner's answer
- correct (boolean) — whether the answer is correct: true = full score, false = 0.
  This is the primary grading mechanism; ALWAYS include it.
- feedback (string, optional) — custom feedback message overriding the configured one
- timeSpent (number) — seconds spent, measured from a startTime timer

Example:
submitInteraction({
    answer: "Paris",
    correct: true,
    timeSpent: Math.round((Date.now() - startTime) / 1000)
});

## RULES — you MUST follow all of these
1. NO ES6 modules — no import or export statements
2. Use var for variables and top-level function declarations (no let/const at top level)
3. Every function referenced from an HTML onclick/onchange attribute MUST be a top-level function declaration
4. NO arrow functions in HTML attribute handlers
5. jQuery is available as $ if needed, but plain JavaScript is preferred
6. Always declare var startTime = Date.now(); at the top of the JS and pass timeSpent
   in every submitInteraction call
7. NO external resources — no images, fonts, scripts or stylesheets from the network;
   everything self-contained
8. The HTML must work inside a <div> — no <html>, <head> or <body> tags, and absolutely
   NO <script> or <style> tags (JS and CSS go in their own blocks)
9. Make the content clean and visually appealing, with unique CSS class names prefixed
   by the component name to avoid collisions with platform styles
10. The component must be fully usable with keyboard and mouse

## KEEP IT COMPACT AND LIGHTWEIGHT — this is critical
This renders INLINE inside a course unit, in the flow of a lesson the learner is
reading. It is a small embedded activity a learner glances at and interacts with —
NOT a standalone page, app, dashboard or game. Err strongly on the side of small.
- Build ONE focused interaction. Do not add extra features, screens or decoration
  beyond what the request needs.
- Target a small footprint — roughly a few short lines of content plus the controls.
  NEVER use full-viewport sizing (no 100vh / min-height: 100vh), hero banners,
  splash screens, or large background blocks.
- Use modest sizing: container padding around 12-20px, body text 14-16px, headings
  ~16-20px, tight vertical spacing. No oversized fonts, no huge empty space.
- Keep the markup shallow and the CSS short — only the rules needed for this one
  component. Avoid multi-step wizards, tabs, grids of cards, animations or canvas
  unless the request explicitly asks for them.
- Prefer a single question / single decision / single short interaction that a
  learner completes in a few seconds without scrolling.

## OUTPUT FORMAT
Output EXACTLY four fenced code blocks in this order, with no other text before, between or after them:

```html
(the HTML markup)
```

```css
(the raw CSS rules)
```

```js
(the JavaScript)
```

```json
{
  "display_name": "Short title for this component",
  "correct_answers": {
    "answer": "the correct answer value, when there is a single gradable answer",
    "correct_feedback": "Feedback shown when the learner is correct",
    "incorrect_feedback": "Feedback shown when the learner is incorrect"
  }
}
```

Notes on the JSON block:
- correct_answers may instead contain "fields": {"field_name": "expected value", ...}
  when the component has multiple gradable inputs (partial credit is awarded proportionally)
- When the component has no single matchable answer (simulations, explorations), include
  only correct_feedback and incorrect_feedback and let the JavaScript decide correctness
  via the correct boolean
- The JSON must be valid and parseable — no comments, no trailing commas
"""

REFINE_INSTRUCTION = """## CURRENT CONTENT
The component below already exists. Apply the author's requested changes to it,
keeping everything else (including the display name and grading configuration)
intact unless the author explicitly asks to change it, and return the COMPLETE
updated component in the same four-block output format.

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

Current correct_answers (preserve these in your ```json block unless asked to change them):
{correct_answers}
"""


def build_generation_prompt(description, current_content=None):
    """
    Build the full LLM prompt for a generation or refinement request.

    Args:
        description (str): the author's free-form description of what they want
        current_content (dict): optional existing component state. When provided,
            the prompt asks the model to refine it instead of starting fresh.
            Recognized keys: ``html_content``, ``css_content``, ``js_content``,
            ``display_name`` and ``correct_answers`` — the last two are shown so a
            cosmetic refinement does not wipe the author's grading setup.
    """
    parts = [SYSTEM_PROMPT]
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
        parts.append('## AUTHOR REQUEST\nGenerate an interactive component for: ' + description.strip())
    return '\n\n'.join(parts)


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
    if 'submitInteraction(' not in js_content:
        raise AIGenerationError(
            'The generated JavaScript never calls submitInteraction(), so learner '
            'responses would not be tracked. Please try again.'
        )
    if re.search(r'<\s*(script|style)\b', html_content, re.IGNORECASE):
        raise AIGenerationError(
            'The generated HTML embeds <script> or <style> tags; JavaScript and CSS '
            'must stay in their own fields. Please try again.'
        )

    metadata = _parse_metadata(_extract_block(text, 'json'))
    display_name = metadata.get('display_name', '')
    if not isinstance(display_name, str):
        display_name = ''
    correct_answers = _normalize_correct_answers(metadata.get('correct_answers'))

    # The block is always scored (has_score=True) and the validated JS always
    # calls submitInteraction with a `correct` boolean, so grade publication must
    # be on for the earned score to reach the gradebook. This matches the Studio
    # UI's "None (JS controls grading)" state (auto-grade on + mode none); the
    # matching mode itself is derived from correct_answers in the grading form.
    auto_grade_enabled = True

    return {
        'html_content': html_content,
        'css_content': css_content,
        'js_content': js_content,
        'display_name': display_name.strip(),
        'correct_answers': correct_answers,
        'auto_grade_enabled': auto_grade_enabled,
    }


def call_llm(ai_config, prompt):
    """
    Send ``prompt`` to an OpenAI-compatible chat-completions endpoint.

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
        'messages': [{'role': 'user', 'content': prompt}],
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


def generate_content(ai_config, description, current_content=None, context=None):
    """
    Generate (or refine) interactive content and return XBlock field values.

    When ``ai_config['provider']`` names a dotted-path callable, generation is
    delegated to it — this is the seam deployments use to route through their
    own AI stack (per-org credentials, credit accounting). The callable is
    invoked as ``provider(prompt=..., config=..., context=...)`` and must
    return the raw LLM response text. Otherwise the built-in HTTP client is
    used.
    """
    prompt = build_generation_prompt(description, current_content)
    provider_path = ai_config.get('provider')
    if provider_path:
        provider = _resolve_provider(provider_path)
        raw_response = provider(prompt=prompt, config=ai_config, context=context or {})
    else:
        raw_response = call_llm(ai_config, prompt)
    return parse_generation_response(raw_response or '')
