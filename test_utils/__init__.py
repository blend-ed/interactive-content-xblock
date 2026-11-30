"""
Test utilities.

Since pytest discourages putting __init__.py into test directory
(i.e. making tests a package) one cannot import from anywhere
under tests folder. However, some utility classes/methods might be useful
in multiple test modules (i.e. factoryboy factories, base test classes).

So this package is the place to put them.
"""
import json
from unittest.mock import Mock

from webob import Request
from xblock.fields import ScopeIds
from xblock.test.toy_runtime import ToyRuntime

USAGE_KEY = 'block-v1:TestOrg+T101+2026+type@%s+block@test'
COURSE_KEY = 'course-v1:TestOrg+T101+2026'


class FakeUsageKey(str):
    """
    A ``str`` subclass that also exposes ``.course_key``.

    Stands in for an Open edX ``UsageKey`` without pulling ``opaque_keys`` into
    the standalone XBlock test environment: ``str(location)`` still works for
    the views that render the block id, and ``location.course_key`` works for
    the author-authorization check.
    """

    @property
    def course_key(self):
        return COURSE_KEY


def make_xblock(block_type, block_class, attributes=None):
    """
    Instantiate ``block_class`` with a ToyRuntime and initial field values.

    Args:
        block_type (str): the XBlock tag, e.g. ``interactive_content_xblock``
        block_class (type): the XBlock subclass to instantiate
        attributes (dict): initial field values to set on the block

    Returns:
        XBlock: the instantiated block
    """
    runtime = ToyRuntime()
    scope_ids = ScopeIds('user_id', block_type, 'def_id', 'usage_id')
    xblock = block_class(runtime, scope_ids=scope_ids)
    xblock.location = FakeUsageKey(USAGE_KEY % block_type)
    for key, value in (attributes or {}).items():
        setattr(xblock, key, value)
    return xblock


def install_studio_permissions(xblock, can_write=True):
    """
    Register a mock ``studio_user_permissions`` service on ``xblock``.

    Mirrors how the CMS Studio runtime exposes ``StudioPermissionsService``;
    used to exercise the author-authorization path. Returns the mock service.
    """
    perm = Mock()
    perm.can_write.return_value = can_write
    original_service = xblock.runtime.service

    def service(block, name):
        if name == 'studio_user_permissions':
            return perm
        return original_service(block, name)

    xblock.runtime.service = service
    return perm


# Recorded calls to fake_ai_provider, for assertions. Cleared by tests.
FAKE_PROVIDER_CALLS = []

# What fake_ai_provider returns. Tests may override.
FAKE_PROVIDER_RESPONSE = (
    '```html\n'
    '<div class="qz-quiz"><button type="button" class="qz-opt">A</button></div>\n'
    '```\n\n'
    '```css\n'
    '.quiz { padding: 20px; }\n'
    '```\n\n'
    '```js\n'
    'var startTime = Date.now();\n'
    'root.querySelector(".qz-opt").addEventListener("click", function () {\n'
    '  submitInteraction({answer: "A", correct: true,'
    ' timeSpent: Math.round((Date.now() - startTime) / 1000)});\n'
    '});\n'
    '```'
)


def fake_ai_provider(prompt, config, context):
    """Record the call and return a canned response, like a deployment AI provider would."""
    FAKE_PROVIDER_CALLS.append({'prompt': prompt, 'config': config, 'context': context})
    return FAKE_PROVIDER_RESPONSE


def make_json_request(data, method='POST'):
    """
    Build a webob request suitable for ``@XBlock.json_handler`` handlers.
    """
    request = Request.blank('/')
    request.method = method
    request.body = json.dumps(data).encode('utf-8')
    return request


def call_json_handler(handler, data):
    """
    Call a ``@XBlock.json_handler``-decorated handler and return the parsed JSON response.
    """
    response = handler(make_json_request(data))
    return json.loads(response.body.decode('utf-8'))
