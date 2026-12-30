Change Log
##########

..
   All enhancements and patches to interactive_content_xblock will be documented
   in this file.  It adheres to the structure of https://keepachangelog.com/ ,
   but in reStructuredText instead of Markdown (for ease of incorporation into
   Sphinx documentation and the PyPI description).

   This project adheres to Semantic Versioning (https://semver.org/).

.. There should always be an "Unreleased" section for changes pending release.

Unreleased
**********

Security
========

* **A graded block with an answer key is marked against the key.** A
  ``correct`` in the submitted data used to win over the key, so any learner
  could send ``correct: true`` and get full marks. It is now ignored when *Auto
  Grade Enabled* is on and a Single Answer or Multiple Fields key is set. A block
  whose script sends an answer that differs from its key is now marked wrong, so
  check those with *Test Grading*. Blocks with no key ("None (JS controls
  grading)") still take the script's word and can't be protected this way: give
  them a key where the grade counts. The AI generator now prefers a key.

Fixed
=====

* **A block that is not auto-graded no longer holds back the grade.** The block
  was always ``has_score = True`` but published a grade only with *Auto Grade
  Enabled*, so with it off the block's weight counted in the subsection and
  nothing could earn it, capping learners below full marks. ``has_score`` now
  follows *Auto Grade Enabled* (true on the class, so the grades app still lists
  the block type). **After deploying**, existing courses need block structures
  rebuilt and grades recalculated; see "Scoring and the gradebook" in the README
  and ``scripts/list_scored_courses.py`` to find the courses.
* **Completion is recorded.** No learner was ever marked complete on this block.
  The author's setting ``completion_mode`` has the name Open edX reads as a
  block's completion mode, so ``CompletableXBlockMixin.emit_completion`` refused
  every call and the handlers only logged "Could not emit completion". The block
  now publishes its completion itself. A learner who submitted before this fix
  is completed by submitting again; ``on_view`` and ``manual`` blocks complete
  at the learner's next view (blend-ed/blendxapi#1596).

1.2.0 (2026-11-30)
******************

Added
=====

* **Block script scope** (``script_scope``). ``"block"`` runs the JavaScript in a
  function of its own, given ``root`` (this block's element), ``submitInteraction``
  and ``markComplete``, so two blocks on a page never meet. ``"page"`` (the default,
  every existing block) runs it at the top level as before.
* **One runtime** (``public/js/runtime.js``) for the learner view and the editors'
  previews (Studio's, and Blend-ed v5's sandboxed frame), so a preview runs what
  learners get.
* **Checked AI drafts** (``checks.py``): syntax (``node --check``, as the code
  runs), element ids, block-scope rules, grading keys and completion calls; up to
  two repair rounds. A draft that still fails comes back with its failures, and
  one whose repair call fails keeps the draft already made.
* **A better prompt**: the instructions go as the system message, at temperature
  0.2, with worked examples and the lesson the block is in (its titles, and the
  unit's reading when the caller passes it). A provider that takes ``messages``
  gets the conversation.

Fixed
=====

* With several page-scope blocks on one page, every answer went to the block
  mounted last: ``window.submitInteraction`` and ``window.markComplete`` now find
  the block the learner's event happened in.
* A ``</script>`` in the JavaScript (or ``</style>`` in the CSS) could end the
  learner view's element early; it is written ``<\/script>`` (``<\/style>``).
* The learner view no longer adds the author's CSS twice.


Added
=====

* **Configurable completion mode.** A new ``completion_mode`` setting controls
  how the block is marked complete: ``on_submit`` (default, unchanged — completes
  when author JS calls ``submitInteraction()``), ``on_view`` (auto-completes after
  the learner views the block for ``view_completion_delay_ms``, default 3000ms —
  use for simulations with no submission), or ``manual`` (completes only when
  author JS calls the new ``window.markComplete()`` API). A new ``mark_complete``
  handler emits completion only and is idempotent per learner; on_view/manual
  completion is decoupled from grading, so simulations complete without a score.

* **AI content generation in the Studio editor** (opt-in). When the platform
  configures ``XBLOCK_SETTINGS["InteractiveContentXBlock"]["ai"]``, the Studio
  editor shows a "Generate with AI" section: describe the interactive content
  you need and the HTML, CSS, JavaScript and grading fields are filled in for
  review. Supports refining the current content and unlimited regeneration —
  nothing is persisted until Save. The LLM is reached over plain HTTP (stdlib
  ``urllib``) against any OpenAI-compatible endpoint, or through an optional
  ``provider`` callable for deployments with their own AI stack — no new
  dependencies of any kind. On platforms without the configuration the editor
  is unchanged and no AI code runs.

Security
========

* AI generation is authorized through the CMS ``studio_user_permissions``
  service (``can_write``), so the handler is Studio-author-only and fails closed
  in the LMS, the workbench and third-party runtimes — important because the CMS
  handler dispatcher itself only enforces ``@login_required``.
* The Studio "Test Grading" panel now HTML-escapes feedback messages and builds
  multi-field test rows with DOM setters instead of string concatenation, since
  those values can originate from AI output or from the sandboxed preview iframe.
  The preview-grading ``postMessage`` listener now only accepts messages from the
  block's own preview iframe.
* The generation handler caps prompt and refine-content size to bound LLM cost.

Fixed
=====

* ``is_staff()`` now reads the correct user opt-attr key
  (``edx-platform.user_is_staff``); the previous ``edx-platform.is_staff`` never
  matched, so the staff-only debug panel never appeared in the LMS.
* AI-generated components now enable grade publication (``auto_grade_enabled``)
  so JS-controlled-grading quizzes actually reach the gradebook, matching the
  Studio UI's "None (JS controls grading)" state.
* Refining existing content no longer wipes the author's grading configuration or
  display name: the current state is shown to the model and preserved when a
  refinement returns no new grading config.
* The response parser anchors closing code fences to a line start (a triple
  backtick inside a string literal no longer truncates a block) and validates
  that ``correct_answers.fields`` is an object.
* The LLM read timeout default was raised to 120s for non-streaming generations,
  and a non-JSON success body now surfaces a clear "unexpected response format"
  error.
* Repaired the test suite: replaced the nonexistent ``xblock.test.tools.make_xblock``
  import with a local ``test_utils.make_xblock`` helper, fixed handler tests to
  call ``@XBlock.json_handler`` handlers with real webob requests, fixed
  ``Fragment.body`` → ``Fragment.content``, and removed a dead cookiecutter
  test module (``tests/test_interactive_html_xblock.py``).

1.0.0 – 2026-04-03
*******************

Added
=====

* Interactive HTML/CSS/JS content rendering with ``submitInteraction(data)`` API
* Auto-grading with two modes: author JS-provided ``correct`` field, or server-side answer matching
* Server-side answer matching: single answer and multi-field with partial credit
* Friendly Studio grading form replacing raw JSON textarea (mode selector, text inputs, add/remove rows)
* Test Grading panel in Studio for instant client-side verification of grading config
* Completion tracking via ``CompletableXBlockMixin.emit_completion()``
* Configurable correct/incorrect feedback messages
* Previous response display for returning learners
* Staff debug panel (gated by debug mode setting)
* Masquerade support via ``show_in_read_only_mode = True``
* Default sample quiz (geography question) for new blocks
* Django 4.2 and 5.2 support
* Python 3.11+ support

0.1.0 – 2025-08-05
*******************

Added
=====

* First release on PyPI.
