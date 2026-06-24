/* InteractiveContentXBlock JavaScript */

function InteractiveContentXBlockView(runtime, element) {
    'use strict';

    // Completion configuration, read from the rendered root element.
    var root = element.querySelector('.interactive-content-xblock');
    var completionMode = (root && root.getAttribute('data-completion-mode')) || 'on_submit';
    var viewDelayMs = parseInt(root && root.getAttribute('data-view-delay-ms'), 10);
    if (isNaN(viewDelayMs)) {
        viewDelayMs = 3000;
    }
    var completionSent = false;

    // Initialize the view
    function initializeView() {
        // Set up global APIs BEFORE author JS runs
        window.submitInteraction = submitInteraction;
        window.markComplete = markComplete;

        // Initialize author's CSS and JS
        initializeAuthorContent();

        // Auto-complete on view for simulation-style blocks
        startViewTracker();
    }

    // Initialize author's CSS and JavaScript content
    function initializeAuthorContent() {
        var cssElement = element.querySelector('#author-css');
        var jsElement = element.querySelector('#author-js');

        if (cssElement && cssElement.textContent.trim()) {
            var style = document.createElement('style');
            style.textContent = cssElement.textContent;
            element.appendChild(style);
        }

        if (jsElement && jsElement.textContent.trim()) {
            try {
                // Append as a <script> to document.head so function
                // declarations land in true global scope — accessible
                // to onclick handlers in both LMS and Studio iframe.
                var script = document.createElement('script');
                script.textContent = jsElement.textContent;
                document.head.appendChild(script);
            } catch (e) {
                console.error('InteractiveContentXBlock: Error executing author JavaScript:', e);
            }
        }
    }

    // Global submitInteraction function
    function submitInteraction(data) {
        if (!runtime || !runtime.handlerUrl) {
            console.error('InteractiveContentXBlock: Runtime not available - cannot save interaction');
            return;
        }

        var handlerUrl = runtime.handlerUrl(element, 'save_interaction');

        $.ajax({
            type: 'POST',
            url: handlerUrl,
            data: JSON.stringify(data),
            success: function(response) {
                if (response.status === 'ok') {
                    // Update debug info
                    updateDebugInfo(response);

                    // Show feedback if enabled
                    if (response.show_feedback) {
                        showFeedback(response);
                    }
                } else {
                    console.error('InteractiveContentXBlock Error:', response.message);
                }
            },
            error: function(xhr, status, error) {
                console.error('InteractiveContentXBlock: Error saving interaction:', error);
            }
        });
    }

    // Mark the block complete without submitting/grading a response. Used by the
    // on_view tracker and exposed to author JS as window.markComplete().
    function markComplete() {
        if (completionSent) return;
        if (!runtime || !runtime.handlerUrl) {
            console.error('InteractiveContentXBlock: Runtime not available - cannot mark complete');
            return;
        }
        completionSent = true;
        $.ajax({
            type: 'POST',
            url: runtime.handlerUrl(element, 'mark_complete'),
            data: JSON.stringify({}),
            contentType: 'application/json',
            error: function() {
                // Allow a retry (e.g. next viewport intersection) on network failure
                completionSent = false;
            }
        });
    }

    // For on_view mode, auto-complete after the block stays in view for the delay.
    function startViewTracker() {
        if (completionMode !== 'on_view' || !root) return;

        var timerId = null;
        function startTimer() {
            if (timerId || completionSent) return;
            timerId = setTimeout(markComplete, viewDelayMs);
        }
        function stopTimer() {
            if (timerId) {
                clearTimeout(timerId);
                timerId = null;
            }
        }

        if ('IntersectionObserver' in window) {
            var observer = new IntersectionObserver(function(entries) {
                entries.forEach(function(entry) {
                    if (entry.isIntersecting) {
                        startTimer();
                    } else {
                        stopTimer();
                    }
                });
                if (completionSent) {
                    stopTimer();
                    observer.disconnect();
                }
            }, { threshold: 0.5 });
            observer.observe(root);
        } else {
            // Legacy runtimes without IntersectionObserver: start immediately.
            startTimer();
        }
    }

    // Update debug information
    function updateDebugInfo(response) {
        var interactionCount = element.querySelector('#debug-interaction-count');
        var lastInteraction = element.querySelector('#debug-last-interaction');
        var isCorrect = element.querySelector('#debug-is-correct');
        var score = element.querySelector('#debug-score');

        if (interactionCount) interactionCount.textContent = response.interaction_count || 0;
        if (lastInteraction) lastInteraction.textContent = response.last_interaction_time || '';
        if (isCorrect) isCorrect.textContent = response.is_correct ? 'Yes' : 'No';
        if (score) {
            var weight = response.weight || 1;
            score.textContent = (response.score || 0) + '/' + weight;
        }
    }

    // Show feedback to learner
    function showFeedback(response) {
        var feedbackDisplay = element.querySelector('#feedback-display');
        var statusIcon = element.querySelector('#status-icon');
        var statusText = element.querySelector('#status-text');
        var scoreValue = element.querySelector('#score-value');
        var feedbackMessageText = element.querySelector('#feedback-message-text');
        var feedbackStatus = element.querySelector('#feedback-status');

        if (feedbackDisplay && response.is_correct !== undefined) {
            // Update status
            if (response.is_correct) {
                statusIcon.textContent = '\u2713';
                statusText.textContent = 'Correct';
                feedbackStatus.className = 'feedback-status correct';
            } else {
                statusIcon.textContent = '\u2717';
                statusText.textContent = 'Incorrect';
                feedbackStatus.className = 'feedback-status incorrect';
            }

            // Update score
            if (scoreValue && response.score !== undefined) {
                var weight = response.weight || 1;
                scoreValue.textContent = response.score + '/' + weight;
            }

            // Update feedback message
            if (feedbackMessageText && response.feedback_message) {
                feedbackMessageText.textContent = response.feedback_message;
            }

            // Show the feedback display
            feedbackDisplay.style.display = 'block';

            // Hide after 5 seconds
            setTimeout(function() {
                feedbackDisplay.style.display = 'none';
            }, 5000);
        }
    }

    // Initialize when DOM is ready
    $(document).ready(function() {
        initializeView();
    });

    // Public API
    return {
        submitInteraction: submitInteraction,
        markComplete: markComplete
    };
}
