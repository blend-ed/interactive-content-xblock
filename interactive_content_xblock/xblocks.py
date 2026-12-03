"""
This is the core logic for the InteractiveContentXBlock
"""
from xblock.core import XBlock
try:
    from xblock.completable import CompletableXBlockMixin
except ImportError:
    # Fallback for older XBlock versions
    class CompletableXBlockMixin:
        pass

from .models import InteractiveContentXBlockModelMixin
from .views import InteractiveContentXBlockViewMixin


@XBlock.wants('user')
@XBlock.wants('i18n')
@XBlock.wants('settings')
@XBlock.wants('studio_user_permissions')
class InteractiveContentXBlock(
        InteractiveContentXBlockModelMixin,
        InteractiveContentXBlockViewMixin,
        CompletableXBlockMixin,
        XBlock,
):
    """
    XBlock for creating interactive HTML/CSS/JS content with learner interaction tracking.

    This XBlock allows authors to define custom HTML, CSS, and JavaScript content
    and automatically captures learner interactions in JSON format for analytics,
    grading, or state restoration.
    """

    def emit_completion(self, completion_percent):
        """
        Publish this block's completion (0.0 to 1.0) to the runtime.

        ``CompletableXBlockMixin.emit_completion`` refuses to publish unless the
        attribute ``completion_mode`` reads ``"completable"``. On this block that
        name is the author's setting (``on_submit``, ``on_view`` or ``manual``),
        so the mixin's version raised on every call and no learner was ever
        marked complete (blend-ed/blendxapi#1596). The block is completable in
        every one of those modes, so it publishes the event itself.

        The setting keeps its name: course content, the editors and Blend-ed's
        API all store and send it as ``completion_mode``.
        """
        if completion_percent is None or not 0.0 <= completion_percent <= 1.0:
            raise ValueError(f"Completion percent must be in [0.0; 1.0] interval, {completion_percent} given")

        self.runtime.publish(self, 'completion', {'completion': completion_percent})

    @staticmethod
    def workbench_scenarios():
        """Create canned scenarios for display in the workbench."""
        return [
            ("InteractiveContentXBlock",
             """<interactive_content_xblock/>
             """),
            ("Multiple InteractiveContentXBlock",
             """<vertical_demo>
                <interactive_content_xblock/>
                <interactive_content_xblock/>
                <interactive_content_xblock/>
                </vertical_demo>
             """),
            ("InteractiveContentXBlock with Quiz",
             """<interactive_content_xblock>
                <html_content>
                <div class="quiz">
                  <h3>Geography Quiz</h3>
                  <p>What is the capital of France?</p>
                  <div class="options">
                    <button onclick="submitAnswer('Paris')">Paris</button>
                    <button onclick="submitAnswer('London')">London</button>
                    <button onclick="submitAnswer('Berlin')">Berlin</button>
                  </div>
                  <div id="result"></div>
                </div>
                </html_content>
                <css_content>
                .quiz {
                  padding: 20px;
                  border: 2px solid #007bff;
                  border-radius: 8px;
                  background: #f8f9fa;
                }
                .options {
                  display: flex;
                  gap: 10px;
                  margin-top: 12px;
                }
                .options button {
                  padding: 10px 20px;
                  border: 1px solid #007bff;
                  border-radius: 4px;
                  background: white;
                  cursor: pointer;
                  font-size: 14px;
                }
                .options button:hover {
                  background: #007bff;
                  color: white;
                }
                </css_content>
                <js_content>
                var startTime = Date.now();

                function submitAnswer(answer) {
                  submitInteraction({
                    answer: answer,
                    correct: answer === "Paris",
                    timeSpent: Math.round((Date.now() - startTime) / 1000)
                  });
                }
                </js_content>
                </interactive_content_xblock>
             """),
        ]
