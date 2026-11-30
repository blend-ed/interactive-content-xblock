/*
 * The Interactive Content XBlock's runtime: how an author's (or AI's) HTML, CSS and JavaScript run.
 *
 * One file, used by the learner view (student_view) and by the editors' live previews (Studio's, and Blend-ed v5's
 * sandboxed srcdoc frame, which loads this file from /xblock/resource/interactive_content_xblock/public/js/), so the
 * preview runs exactly what learners get. The caller injects the transport: `submit(data)` sends a learner's answer
 * and `markComplete()` completes the block; the runtime never talks to the server itself and needs no jQuery.
 *
 * Two scopes (the block's `script_scope` field):
 *
 * - "block" (new content): the code runs once the block's HTML is on the page, inside a function of its own,
 *       (function (root, submitInteraction, markComplete) { ...the code... })
 *   `root` is this block's element, and the two functions are this block's. Nothing the code declares is page-wide,
 *   so two blocks on one page never meet. Inline HTML handlers (onclick="...") can't see the code's functions: wire
 *   events with root.querySelector(...).addEventListener.
 *
 * - "page" (content written before block scope existed, the field's default): the code runs at the page's top level,
 *   as it always did, so its top-level functions serve inline handlers. window.submitInteraction and
 *   window.markComplete are shared by every page-scope block, so they find their block: the one the learner's event
 *   happened in, else the one whose code is running, else the last one mounted (which is the only one on a page
 *   with one block, as before).
 */
(function () {
    'use strict';

    if (window.InteractiveContentRuntime) {
        return;
    }

    var blocks = {};
    var order = [];
    var running = null;

    function blockOf(target) {
        var el = target && target.closest ? target.closest('[data-icx-id]') : null;
        var id = el && el.getAttribute('data-icx-id');
        return id && blocks[id] ? blocks[id] : null;
    }

    // The page-scope block a shared call belongs to.
    function currentBlock() {
        var event = window.event;
        var found = blockOf(event && event.target);
        if (found && found.scope === 'page') {
            return found;
        }
        if (running && running.scope === 'page') {
            return running;
        }
        for (var i = order.length - 1; i >= 0; i -= 1) {
            if (blocks[order[i]].scope === 'page') {
                return blocks[order[i]];
            }
        }
        return null;
    }

    function sharedSubmit(data) {
        var block = currentBlock();
        if (block) {
            block.submit(data);
        }
    }

    function sharedMarkComplete() {
        var block = currentBlock();
        if (block) {
            block.markComplete();
        }
    }

    function run(block, code) {
        var script = document.createElement('script');
        script.textContent = code;
        running = block;
        try {
            document.head.appendChild(script);
        } finally {
            running = null;
        }
    }

    /** The code as it runs in block scope: its own function, given this block's root and calls. */
    function wrapped(id, js) {
        return '(function (icx) {\n(function (root, submitInteraction, markComplete) {\n'
            + js
            + '\n}).call(icx.root, icx.root, icx.submit, icx.markComplete);\n})(window.InteractiveContentRuntime.block('
            + JSON.stringify(id) + '));';
    }

    /**
     * Run a block's content. `root` already holds its HTML.
     * options: { id, css, js, scope ("block" | "page"), submit(data), markComplete() }
     */
    function mount(root, options) {
        var id = String(options.id);
        var scope = options.scope === 'block' ? 'block' : 'page';
        var block = {
            id: id,
            root: root,
            scope: scope,
            submit: function (data) { options.submit(data); },
            markComplete: function () { options.markComplete(); },
        };
        root.setAttribute('data-icx-id', id);
        if (!blocks[id]) {
            order.push(id);
        }
        blocks[id] = block;

        if (options.css && options.css.trim()) {
            var style = document.createElement('style');
            style.textContent = options.css;
            root.appendChild(style);
        }
        if (scope === 'page') {
            window.submitInteraction = sharedSubmit;
            window.markComplete = sharedMarkComplete;
        }
        if (options.js && options.js.trim()) {
            // Each block's code is a script of its own: an error it throws is reported by the browser (window.onerror)
            // and stops that block only, never the next one.
            run(block, scope === 'block' ? wrapped(id, options.js) : options.js);
        }
        return block;
    }

    window.InteractiveContentRuntime = {
        mount: mount,
        block: function (id) { return blocks[id]; },
        wrapped: wrapped,
    };
}());
