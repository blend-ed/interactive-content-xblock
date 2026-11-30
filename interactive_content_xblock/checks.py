"""
Checks on generated interactive content, before an author sees it (product-docs#247 R4).

The generator (``ai.generate_content``) runs these on every draft and sends what fails back to the model to repair.
Each check answers ``{"check", "ok", "message", "advisory"}``; ``ok`` is None for a check that couldn't run (no Node.js
for the syntax check), so a summary never claims more than was checked. An advisory check can be wrong about good code
(an id the script creates itself, a picture's load listener), so it is shown to the author but never sent for a paid
repair.

They follow the block's script scope (``script_scope``): in "block" scope the code runs in a function of its own,
given ``root``, ``submitInteraction`` and ``markComplete`` (public/js/runtime.js), so it is checked as wrapped there,
and inline HTML handlers are wrong there (they can't see the code's functions).
"""
import os
import re
import shutil
import subprocess
import tempfile

NODE_TIMEOUT = 10

_INLINE_HANDLER = re.compile(r'<[^>]+\son[a-z]+\s*=', re.IGNORECASE)
_EMBEDDED_TAG = re.compile(r'<\s*(script|style)\b', re.IGNORECASE)
_HTML_ID = re.compile(r'''\bid\s*=\s*["']([^"']+)["']''', re.IGNORECASE)
_ID_LOOKUP = re.compile(r'''getElementById\(\s*["']([A-Za-z][\w:-]*)["']\s*\)''')
_HASH_LOOKUP = re.compile(r'''querySelector(?:All)?\(\s*["']#([A-Za-z][\w-]*)["']\s*\)''')
_MODULE_SYNTAX = re.compile(r'^\s*(import\s[^(]|export\s)', re.MULTILINE)
_READY_WRAPPERS = re.compile(
    r'''DOMContentLoaded|window\.onload\s*=|window\.addEventListener\(\s*["']load["']|\$\(\s*document\s*\)\.ready|\$\(\s*function'''
)
_SUBMIT_THEN = re.compile(r'submitInteraction\([^;]*?\)\s*\.\s*then\b', re.DOTALL)
_JQUERY = re.compile(r'(?<![\w$.])(\$|jQuery)\s*\(')
_DOCUMENT_WRITE = re.compile(r'document\.write(ln)?\s*\(')


def _result(check, ok, message='', advisory=False):
    return {'check': check, 'ok': ok, 'message': message, 'advisory': advisory}


def wrapped(js):
    """The code as the runtime runs it in block scope (runtime.js ``wrapped``), for the syntax check."""
    return '(function (root, submitInteraction, markComplete) {\n' + js + '\n}).call(null, null, null, null);\n'


def syntax(js, scope='block'):
    """``node --check`` on the code as it runs; ok None when Node.js isn't installed."""
    node = shutil.which('node')
    if not node:
        return _result('syntax', None, 'Not checked: Node.js is not installed on this server.')
    source = wrapped(js) if scope == 'block' else js
    handle, path = tempfile.mkstemp(suffix='.js')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(source)
        found = subprocess.run([node, '--check', path], capture_output=True, text=True, timeout=NODE_TIMEOUT,
                               check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return _result('syntax', None, 'Not checked: %s.' % exc.__class__.__name__)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if found.returncode == 0:
        return _result('syntax', True)
    # Node's message names the temp file and a line in the wrapped code: keep the error itself.
    lines = [line for line in (found.stderr or '').splitlines() if line.strip() and path not in line]
    message = next((line for line in lines if 'Error' in line), lines[0] if lines else 'Syntax error.')
    return _result('syntax', False, 'JavaScript syntax error: %s' % message.strip())


def check_content(html, css, js, metadata=None, scope='block'):  # pylint: disable=unused-argument
    """Every check on one draft, in order; the syntax check first."""
    metadata = metadata if isinstance(metadata, dict) else {}
    answers = metadata.get('correct_answers') if isinstance(metadata.get('correct_answers'), dict) else {}
    completion = metadata.get('completion_mode') or 'on_submit'
    results = [syntax(js, scope)]

    ids = set(_HTML_ID.findall(html))
    missing = sorted({name for name in _ID_LOOKUP.findall(js) + _HASH_LOOKUP.findall(js) if name not in ids})
    results.append(_result(
        'element_ids', not missing,
        'The script looks for ' + ', '.join('#' + name for name in missing) + ', which the HTML doesn\'t have '
        '(fine if the script makes them itself).' if missing else '', advisory=True))

    if scope == 'block':
        results.append(_result(
            'no_inline_handlers', not _INLINE_HANDLER.search(html),
            'The HTML has inline handlers (onclick=...), which can\'t reach the script in block scope: use '
            'root.querySelector(...).addEventListener(...) instead.' if _INLINE_HANDLER.search(html) else ''))

    results.append(_result(
        'html_only', not _EMBEDDED_TAG.search(html),
        'The HTML has <script> or <style> tags: JavaScript and CSS go in their own blocks.'
        if _EMBEDDED_TAG.search(html) else ''))
    results.append(_result(
        'no_modules', not _MODULE_SYNTAX.search(js),
        'The script uses import or export, which a block\'s script can\'t.' if _MODULE_SYNTAX.search(js) else ''))
    results.append(_result(
        'no_ready_wrapper', not _READY_WRAPPERS.search(js),
        'The script waits for the page to load (DOMContentLoaded, onload, $(document).ready), but it runs once '
        'the block is on the page and those events have passed: run the code directly.'
        if _READY_WRAPPERS.search(js) else ''))
    results.append(_result(
        'no_jquery', not _JQUERY.search(js),
        'The script uses jQuery ($), which a block can\'t rely on: use plain JavaScript.'
        if _JQUERY.search(js) else ''))
    results.append(_result(
        'no_document_write', not _DOCUMENT_WRITE.search(js),
        'The script calls document.write, which wipes the page: change the block\'s own elements instead.'
        if _DOCUMENT_WRITE.search(js) else ''))
    results.append(_result(
        'submit_returns_nothing', not _SUBMIT_THEN.search(js),
        'The script chains .then on submitInteraction(), which returns nothing.' if _SUBMIT_THEN.search(js) else ''))

    calls_submit = 'submitInteraction(' in js
    calls_complete = 'markComplete(' in js
    if completion == 'manual':
        ok, why = calls_complete, 'Completion is manual, but the script never calls markComplete().'
    elif completion == 'on_view':
        ok, why = True, ''
    else:
        ok, why = calls_submit, 'The script never calls submitInteraction(), so the learner\'s answer is never sent.'
    results.append(_result('sends_answer', ok, '' if ok else why))

    fields = answers.get('fields') if isinstance(answers.get('fields'), dict) else None
    if fields:
        absent = sorted(name for name in fields if not re.search(r'''["']?\b%s\b["']?\s*:''' % re.escape(name), js))
        results.append(_result(
            'grading_fields', not absent,
            'Grading matches the fields ' + ', '.join(absent) + ', but the script never sends them as top-level '
            'keys of submitInteraction({...}).' if absent else ''))
    elif 'answer' in answers:
        sends = re.search(r'''["']?\banswer\b["']?\s*:''', js) is not None
        results.append(_result(
            'grading_answer', sends,
            '' if sends else 'Grading matches an answer, but the script never sends an "answer" key.'))
    return results


def failures(results):
    """The checks that failed and need a repair (not the ones that couldn't run, nor advisory ones)."""
    return [result for result in results if result['ok'] is False and not result.get('advisory')]


def summary(results):
    """{passed, failed, not_checked, total} of a check run."""
    return {
        'passed': sum(1 for result in results if result['ok'] is True),
        'failed': sum(1 for result in results if result['ok'] is False and not result.get('advisory')),
        'advisory': sum(1 for result in results if result['ok'] is False and result.get('advisory')),
        'not_checked': sum(1 for result in results if result['ok'] is None),
        'total': len(results),
    }


def repair_request(results):
    """What the model is told to fix: each failed check's message."""
    problems = '\n'.join('- ' + result['message'] for result in failures(results))
    return (
        'Your component failed these checks:\n' + problems + '\n\nFix every one of them and return the complete '
        'component again, in the same four-block format. Keep everything else as it is.'
    )

