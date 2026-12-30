Interactive Content XBlock
==================

|license| |status|

.. |license| image:: https://img.shields.io/badge/license-AGPL--3.0-blue.svg
   :target: https://github.com/blend-ed/interactive-content-xblock/blob/master/LICENSE
.. |status| image:: https://img.shields.io/badge/status-alpha-orange.svg

.. image:: walkthrough/interactive-content-xblock-workflow.gif
   :alt: Interactive Content XBlock workflow walkthrough
   :target: https://www.blend-ed.com/interactive-xblock

A custom Open edX XBlock for creating interactive HTML/CSS/JS content with learner interaction tracking and auto-grading.

This XBlock allows course authors to define custom HTML, CSS, and JavaScript content and automatically captures learner interactions in JSON format for grading, analytics, or state restoration.

Features
--------

* **Custom HTML/CSS/JS Content**: Authors define their own HTML, CSS, and JavaScript content in the Studio editor
* **Learner Interaction Tracking**: Captures learner interactions via the ``submitInteraction(data)`` API
* **Auto-Grading**: Optional automatic grading — either via author JavaScript or server-side answer matching
* **Completion Tracking**: Configurable per block — on submit (default), on view (auto-complete for simulations), or manual via ``window.markComplete()``
* **Feedback Display**: Configurable correct/incorrect feedback with custom messages
* **Previous Response**: Optionally shows learners their previous response on return
* **Test Grading**: Studio includes a "Test Grading" panel to verify grading config before publishing
* **Debug Mode**: Staff-only debug panel showing block state
* **Masquerade Support**: Staff can view individual student state via Open edX's "View as Specific Learner"

Requirements
------------

* Python 3.11+
* Django 4.2 or 5.2
* Open edX (Redwood or later)

Installation
------------

System Administrator
~~~~~~~~~~~~~~~~~~~~

Add to your ``OPENEDX_EXTRA_PIP_REQUIREMENTS``:

.. code-block::

    git+https://github.com/blend-ed/interactive-content-xblock.git@master

Course Staff
~~~~~~~~~~~~

Add ``interactive_content_xblock`` to your course's Advanced Module List:

    Settings → Advanced Settings → Advanced Module List

Usage
-----

Studio View (Authoring)
~~~~~~~~~~~~~~~~~~~~~~~

1. Add the InteractiveContentXBlock component to your course
2. Click "Edit" to open the Studio editor
3. Configure the following:

   - **HTML Content**: The structure of your interactive element
   - **CSS Styles**: Styling for your content
   - **JavaScript Code**: Interactivity logic using ``submitInteraction(data)``
   - **Grading Configuration**: Answer matching mode, correct answer(s), and feedback messages

4. Use the ``submitInteraction(data)`` function in your JavaScript to capture learner interactions:

   .. code-block:: javascript

       function submitAnswer(answer) {
         submitInteraction({
           answer: answer,
           correct: answer === "Paris",
           timeSpent: Math.round((Date.now() - startTime) / 1000)
         });
       }

5. Use the **Test Grading** panel in Studio to verify your grading config works before publishing.

LMS View (Learner)
~~~~~~~~~~~~~~~~~~

Learners see the rendered HTML content with the author's CSS and JavaScript applied. The XBlock automatically provides the ``submitInteraction()`` function for capturing interactions.

Configuration Options
---------------------

* **Display Name**: The title shown to learners
* **Weight**: Points value for grading
* **Enable Debug Mode**: Show debug panel (staff only)
* **Auto Grade Enabled**: Enable automatic grading
* **Show Feedback to Learners**: Show correct/incorrect feedback after submission
* **Show Previous Response**: Show learners their previous response on return
* **Grading Configuration**: Answer matching mode (None / Single Answer / Multiple Fields), correct answer value(s), and feedback messages

Auto-Grading
------------

There are two ways to grade interactions:

**1. Author JavaScript provides correctness directly (for practice, not for work that counts):**

Include a ``correct`` boolean in the data passed to ``submitInteraction()``:

.. code-block:: javascript

    submitInteraction({
      answer: "Paris",
      correct: true,
      timeSpent: 45
    });

With no answer key set, the XBlock uses this directly. The value comes from the learner's browser, so a learner can
send ``correct: true`` whatever they chose: use server-side answer matching wherever the grade matters. If you've set feedback messages in Grading Configuration, they'll be shown automatically.

**2. Server-side answer matching (recommended for graded work):**

The server marks the answer against the key, and ignores any ``correct`` in the data.

Set "Auto Grade Enabled" to True and configure the Grading Configuration in Studio:

- **Single Answer**: Set the correct answer value. The server compares case-insensitively.
- **Multiple Fields**: Add field name / expected value pairs. Partial credit is awarded proportionally.

Configure feedback messages (Correct Feedback / Incorrect Feedback) to show custom responses.

Completion Modes
----------------

The **Completion Mode** setting controls when the component is marked complete.
This is independent of grading — a block can complete without producing a score.

- **On submit** (default): completes when your JavaScript calls
  ``submitInteraction()``. This is the original behavior; existing blocks are
  unaffected.
- **On view**: auto-completes after the learner keeps the block in view for the
  **View Completion Delay** (default 3000ms), the same way a text/HTML component
  completes. Use this for simulations and explorations that have no submission.
- **Manual**: completes only when your JavaScript calls ``window.markComplete()``
  — call it at the point your simulation considers the learner "done".

.. code-block:: javascript

    // Manual mode: mark complete when the learner finishes the simulation
    function onSimulationFinished() {
      window.markComplete();
    }

On-view and manual completion emit completion only (value ``1.0``) and never
publish a grade. They are idempotent — completion is recorded once per learner.

Scoring and the gradebook
-------------------------

A block counts as **scored** (Open edX ``has_score``) only while **Auto Grade
Enabled** is on, because only then does it publish a grade. With auto-grading
off the block is not scored: its **Weight** adds nothing to the subsection's
possible points, so a learner can still reach full marks. Completion
(``completion_mode``) is independent of this.

Open edX reads ``has_score`` from the block structure, and keeps each learner's
subsection grade as stored when it was last calculated. After you switch
**Auto Grade Enabled** on a block that learners have already used, publish the
course (this rebuilds the block structure) and then recalculate its grades::

    ./manage.py lms compute_grades --courses <course-id>

Upgrading to the release that introduced this (existing courses)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Before this release every block was scored whether or not it graded, so courses
with blocks in graded subsections hold block structures and persisted grades
that still include the unscored blocks. After deploying, run these once, in
this order, from the platform checkout (Tutor: ``tutor <local|k8s> run lms ...``
or ``exec lms ...``). Celery workers must be running for step 3.

1. List the courses that need it (read-only). Copy ``scripts/list_scored_courses.py``
   from this repository into the LMS container first (for example to
   ``/tmp/list_scored_courses.py``)::

    ./manage.py lms shell -c "exec(open('/tmp/list_scored_courses.py').read())"

   The last line printed is the course ids, space separated. Courses not listed
   are unaffected.

2. Rebuild their block structures (``--force_update`` is needed, otherwise the
   cached structure of an unedited course is kept)::

    ./manage.py lms generate_course_blocks --courses <course-id> [<course-id> ...] --force_update

3. Recalculate the persisted subsection and course grades::

    ./manage.py lms compute_grades --courses <course-id> [<course-id> ...]

``--all_courses`` works for both commands if you prefer not to list courses.
Learner scores already stored for a block that is not auto-graded are kept but
no longer count; they count again if auto-grading is switched back on.

AI Content Generation (optional)
--------------------------------

The Studio editor can generate (and refine) the HTML, CSS, JavaScript and
grading configuration from a natural-language description. The feature is
**off by default** and entirely invisible until the platform configures it —
no AI SDK is installed, no extra dependencies are pulled in, and unconfigured
instances behave exactly as before.

Enable it by adding deployment settings (LMS/CMS ``XBLOCK_SETTINGS``):

.. code-block:: yaml

    XBLOCK_SETTINGS:
      InteractiveContentXBlock:
        ai:
          api_url: "https://api.openai.com/v1/chat/completions"   # any OpenAI-compatible endpoint
          api_key: "sk-..."
          model: "gpt-4.1"
          # optional:
          extra_headers: {}        # extra request headers
          timeout: 60              # seconds
          temperature: 0.7
          max_tokens: 8192

With this in place, the Studio editor shows a **Generate with AI** section:
describe the content you want, click Generate, review the filled-in fields
(use the Test Grading panel to verify), and Save. Check **Refine current
content** to iterate on what's already in the editor instead of starting
over. Nothing is persisted until Save, so you can regenerate freely. Only
course staff can invoke the generation handler, and the API key never leaves
the server.

Deployments with their own AI stack (gateway routing, per-organisation
credentials, credit accounting) can set ``provider`` to a dotted path of a
callable instead of ``api_url``:

.. code-block:: yaml

    XBLOCK_SETTINGS:
      InteractiveContentXBlock:
        ai:
          provider: "myplugin.ai.generate_for_interactive_xblock"

The callable is invoked as ``provider(prompt=..., config=..., context=...)``
(``context`` carries ``usage_id``, ``user_id`` and ``username``) and must
return the raw LLM response text.

Staff Data Access
-----------------

Staff can view individual student state using the platform's built-in **masquerade** feature ("View as Specific Learner"). This works because the XBlock sets ``show_in_read_only_mode = True``. Bulk data exports are available through the Open edX instructor dashboard.

Development
-----------

Setup
~~~~~

.. code-block:: bash

    pip install -e .                     # development install
    make requirements                    # full dev environment

Testing
~~~~~~~

.. code-block:: bash

    tox -e py312-django52                # Django 5.2
    tox -e py312-django42                # Django 4.2
    pytest tests/test_interactive_content_xblock.py  # specific file
    pytest tests/test_interactive_content_xblock.py::TestInteractiveContentXBlock::test_method_name  # single test

Quality
~~~~~~~

.. code-block:: bash

    tox -e quality                       # pylint, pycodestyle, pydocstyle, isort

Development with Tutor
~~~~~~~~~~~~~~~~~~~~~~

1. Install in development mode:

   .. code-block:: bash

       cd interactive-content-xblock
       pip install -e .

2. Add to Tutor mounts:

   .. code-block:: bash

       tutor mounts add /path/to/interactive-content-xblock

3. Create a Tutor plugin (``touch $(tutor plugins printroot)/mount_interactive_content_xblock.py``):

   .. code-block:: python

       from tutor import hooks
       hooks.Filters.MOUNTED_DIRECTORIES.add_item(("openedx", "interactive_content_xblock"))

4. Enable and build:

   .. code-block:: bash

       tutor plugins enable mount_interactive_content_xblock
       tutor images build openedx-dev
       tutor dev start -d

Example
-------

This is the default content when you add a new block:

.. code-block:: html

    <div class="quiz">
      <h3>Sample Quiz</h3>
      <p>What is the capital of France?</p>
      <div class="options">
        <button onclick="submitAnswer('Paris')">Paris</button>
        <button onclick="submitAnswer('London')">London</button>
        <button onclick="submitAnswer('Berlin')">Berlin</button>
      </div>
    </div>

.. code-block:: javascript

    var startTime = Date.now();

    function submitAnswer(answer) {
      submitInteraction({
        answer: answer,
        correct: answer === "Paris",
        timeSpent: Math.round((Date.now() - startTime) / 1000)
      });
    }

License
-------

Copyright © 2026 Blend-ed.

Interactive Content XBlock is free software: you can redistribute it and/or modify it under the terms of the `GNU Affero General Public License <LICENSE>`_ as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. See the ``LICENSE`` file in this repository for the full license text.

Maintainer: zameel7.
