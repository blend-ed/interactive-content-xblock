"""
The shape of ``correct_answers``: one place that decides it, for every way a value arrives.

A value can come from Studio's grading form (a JSON string), the AI generator, the block's own storage, or a course
import, whose OLX attribute may hold a JSON string of the object (a block that once stored a string exports it that
way, and every later import copied it). ``CorrectAnswersField`` gives the block a dict whatever it was given, so
grading never sees anything else.
"""
import json
import re

from xblock.fields import JSONField

_CONTROL_CHARS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def normalize_correct_answers(value):
    """Coerce a correct_answers value into a dict the XBlock understands, or {}."""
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


def has_answer_key(correct_answers):
    """Whether correct_answers holds something to mark an answer against, not only feedback texts."""
    answer = correct_answers.get('answer')
    return bool(correct_answers.get('fields')) or (answer is not None and str(answer).strip() != '')


class CorrectAnswersField(JSONField):
    """A JSON field that always reads as a correct_answers dict (see ``normalize_correct_answers``)."""

    def from_json(self, value):
        """Read from storage or an import: always the dict."""
        return normalize_correct_answers(value)

    def __set__(self, xblock, value):
        """Assigned in code (Studio save, AI apply, a test): stored as the dict too."""
        super().__set__(xblock, normalize_correct_answers(value))
