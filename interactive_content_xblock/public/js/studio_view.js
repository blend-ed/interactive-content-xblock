function StudioView(runtime, element) {
    'use strict';

    var handlerUrl = runtime.handlerUrl(element, 'studio_submit');

    // ── Test Grading: listen for submitInteraction calls from preview iframe ──

    window.addEventListener('message', function(event) {
        if (!event.data || event.data.type !== 'studio-test-grading') return;
        // Only accept grading messages from this block's own preview iframe, not
        // from any other frame on the page.
        var previewFrame = $(element).find('#test-preview-iframe')[0];
        if (!previewFrame || event.source !== previewFrame.contentWindow) return;
        var data = event.data.payload;
        var weight = parseInt($(element).find('input[name=xb_weight]').val()) || 1;
        var config = buildCorrectAnswersJSON();
        var result = evaluateTestResponse(data, config, weight);
        showTestResult(result, null);
    });

    // ── Grading form: multi-field row management ──

    function addFieldRow(name, value) {
        var row = $(
            '<div class="grading-field-row" style="display:flex;gap:8px;margin-bottom:6px;align-items:center;">' +
              '<input class="input setting-input grading-field-name" type="text" placeholder="Field name" style="flex:1;" />' +
              '<input class="input setting-input grading-field-value" type="text" placeholder="Expected value" style="flex:1;" />' +
              '<a href="#" class="grading-remove-field" title="Remove" style="color:#c00;text-decoration:none;font-weight:bold;padding:0 6px;font-size:1.2em;">&times;</a>' +
            '</div>'
        );
        row.find('.grading-field-name').val(name || '');
        row.find('.grading-field-value').val(value || '');
        $(element).find('#grading-fields-list').append(row);
    }

    $(element).find('#grading-add-field').on('click', function(e) {
        e.preventDefault();
        addFieldRow('', '');
        updateTestInputs();
    });

    $(element).find('#grading-fields-list').on('click', '.grading-remove-field', function(e) {
        e.preventDefault();
        $(this).closest('.grading-field-row').remove();
        updateTestInputs();
    });

    // ── Grading form: show/hide panels ──

    function updateGradingPanels() {
        var mode = $(element).find('#xb_grading_mode').val();
        var autoGrade = $(element).find('#xb_auto_grade_enabled').val() === '1';
        $(element).find('#grading-single-panel').toggle(autoGrade && mode === 'single');
        $(element).find('#grading-multi-panel').toggle(autoGrade && mode === 'multi');
    }

    function updateGradingSectionVisibility() {
        var autoGrade = $(element).find('#xb_auto_grade_enabled').val() === '1';
        $(element).find('#grading-mode-wrapper').toggle(autoGrade);
        updateGradingPanels();
        updateTestInputs();
    }

    $(element).find('#xb_grading_mode').on('change', function() {
        updateGradingPanels();
        updateTestInputs();
    });
    $(element).find('#xb_auto_grade_enabled').on('change', updateGradingSectionVisibility);

    // ── Completion mode: show the view-delay input only for on_view ──

    function updateViewDelayVisibility() {
        var mode = $(element).find('#xb_completion_mode').val();
        $(element).find('#view-delay-wrapper').toggle(mode === 'on_view');
    }
    $(element).find('#xb_completion_mode').on('change', updateViewDelayVisibility);
    updateViewDelayVisibility();

    // ── Grading form: apply a correct_answers config to the form widgets ──

    function applyGradingConfig(data) {
        data = data || {};

        $(element).find('#xb_correct_feedback').val(data.correct_feedback || '');
        $(element).find('#xb_incorrect_feedback').val(data.incorrect_feedback || '');
        $(element).find('#grading-fields-list').empty();

        if (data.fields && typeof data.fields === 'object' && Object.keys(data.fields).length > 0) {
            $(element).find('#xb_grading_mode').val('multi');
            $.each(data.fields, function(name, value) {
                addFieldRow(name, value);
            });
            $(element).find('#xb_single_answer').val('');
        } else if (data.answer !== undefined && data.answer !== '') {
            $(element).find('#xb_grading_mode').val('single');
            $(element).find('#xb_single_answer').val(data.answer);
        } else {
            $(element).find('#xb_grading_mode').val('none');
            $(element).find('#xb_single_answer').val('');
        }

        updateGradingSectionVisibility();
    }

    // ── Grading form: init from existing JSON ──

    (function initGradingForm() {
        var raw = $(element).find('#xb_correct_answers').val().trim();
        var data = {};
        if (raw) {
            try { data = JSON.parse(raw); } catch (e) { /* leave empty */ }
        }
        applyGradingConfig(data);
    })();

    // ── Grading form: build JSON from form fields ──

    function buildCorrectAnswersJSON() {
        var result = {};
        var mode = $(element).find('#xb_grading_mode').val();
        var autoGrade = $(element).find('#xb_auto_grade_enabled').val() === '1';

        var cf = $(element).find('#xb_correct_feedback').val().trim();
        var icf = $(element).find('#xb_incorrect_feedback').val().trim();
        if (cf) result.correct_feedback = cf;
        if (icf) result.incorrect_feedback = icf;

        if (autoGrade && mode === 'single') {
            var answer = $(element).find('#xb_single_answer').val().trim();
            if (answer) result.answer = answer;
        } else if (autoGrade && mode === 'multi') {
            var fields = {};
            $(element).find('.grading-field-row').each(function() {
                var name = $(this).find('.grading-field-name').val().trim();
                var value = $(this).find('.grading-field-value').val().trim();
                if (name) fields[name] = value;
            });
            if (Object.keys(fields).length > 0) result.fields = fields;
        }

        return result;
    }

    // ── Test Grading: client-side evaluation (mirrors _evaluate_response) ──

    function evaluateTestResponse(data, config, weight) {
        // Path 1: JS-provided correct boolean, only where there is no answer key (as the server marks it)
        var keyed = !!config && ('answer' in config || Object.keys(config.fields || {}).length > 0);
        if (!keyed && 'correct' in data && typeof data.correct === 'boolean') {
            var isCorrect = data.correct;
            return {
                isCorrect: isCorrect,
                score: isCorrect ? weight : 0.0,
                feedback: data.feedback || (
                    isCorrect
                        ? (config.correct_feedback || 'Correct!')
                        : (config.incorrect_feedback || 'Incorrect. Try again.')
                )
            };
        }

        // Path 2: no config
        if (!config || Object.keys(config).length === 0) {
            return { isCorrect: false, score: 0.0, feedback: 'No grading configuration.' };
        }

        // Path 3a: single answer match
        if ('answer' in data && 'answer' in config) {
            var userAnswer = String(data.answer).trim().toLowerCase();
            var correctAnswer = String(config.answer).trim().toLowerCase();
            var correct = userAnswer === correctAnswer;
            return {
                isCorrect: correct,
                score: correct ? weight : 0.0,
                feedback: correct
                    ? (config.correct_feedback || 'Correct!')
                    : (config.incorrect_feedback || 'Incorrect. Try again.')
            };
        }

        // Path 3b: multi-field match
        if (config.fields && typeof config.fields === 'object') {
            var totalFields = Object.keys(config.fields).length;
            var correctFields = 0;
            for (var fieldName in config.fields) {
                if (fieldName in data) {
                    var userVal = String(data[fieldName]).trim().toLowerCase();
                    var expected = String(config.fields[fieldName]).trim().toLowerCase();
                    if (userVal === expected) correctFields++;
                }
            }
            var allCorrect = correctFields === totalFields;
            var score = totalFields > 0 ? (correctFields / totalFields) * weight : 0.0;
            return {
                isCorrect: allCorrect,
                score: Math.round(score * 100) / 100,
                feedback: allCorrect
                    ? (config.correct_feedback || 'All answers correct!')
                    : (config.incorrect_feedback || correctFields + '/' + totalFields + ' answers correct.'),
                correctFields: correctFields,
                totalFields: totalFields
            };
        }

        return { isCorrect: false, score: 0.0, feedback: 'No matching answer fields found.' };
    }

    // ── Test Grading: build iframe preview for JS-controlled grading ──

    function buildPreviewIframe() {
        var htmlContent = $(element).find('textarea[name=xb_html_content]').val() || '';
        var cssContent = $(element).find('textarea[name=xb_css_content]').val() || '';
        var jsContent = $(element).find('textarea[name=xb_js_content]').val() || '';

        if (!htmlContent.trim()) return '';

        // The preview runs the learners' runtime (public/js/runtime.js) with the code in its scope, so it behaves as
        // the learner page does. Values go in as JSON, with "</" written "<\/" so nothing can close the <script>.
        var runtimeUrl = $(element).find('#settings-tab').attr('data-runtime-url') || '';
        var scope = $(element).find('#xb_script_scope').val() || 'page';
        var json = function(value) { return JSON.stringify(value).replace(/<\//g, '<\\/'); };

        return '<!DOCTYPE html><html><head></head><body>' +
            '<div id="icx-root">' + htmlContent + '</div>' +
            '<script src="' + runtimeUrl.replace(/"/g, '&quot;') + '"><\/script>' +
            '<script>window.InteractiveContentRuntime.mount(document.getElementById("icx-root"), {' +
                'id: "studio-preview", scope: ' + json(scope) + ', css: ' + json(cssContent) +
                ', js: ' + json(jsContent) + ',' +
                'submit: function (data) { window.parent.postMessage({ type: "studio-test-grading", payload: data }, "*"); },' +
                'markComplete: function () {}' +
            '});<\/script>' +
            '</body></html>';
    }

    // ── Test Grading: update test inputs based on current mode ──

    function updateTestInputs() {
        var container = $(element).find('#test-grading-inputs');
        var mode = $(element).find('#xb_grading_mode').val();
        var autoGrade = $(element).find('#xb_auto_grade_enabled').val() === '1';
        container.empty();

        // Hide result when inputs change
        $(element).find('#test-grading-result').hide();

        if (!autoGrade || mode === 'none') {
            // Show live preview iframe — author interacts with content and JS determines correctness
            var previewHtml = buildPreviewIframe();
            if (!previewHtml) {
                container.append(
                    '<span class="tip setting-help">Add HTML content above to preview grading.</span>'
                );
            } else {
                container.append(
                    '<div style="margin-bottom:8px;">' +
                      '<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">' +
                        '<span class="tip setting-help" style="margin:0;">Interact with the preview below. When your JS calls submitInteraction(), the grading result will appear.</span>' +
                        '<a href="#" id="test-preview-reload" class="button" style="font-size:0.8em;white-space:nowrap;">Reload Preview</a>' +
                      '</div>' +
                      '<iframe id="test-preview-iframe" sandbox="allow-scripts" ' +
                        'style="width:100%;min-height:200px;border:1px solid #ccc;border-radius:4px;background:#fff;" ' +
                        '></iframe>' +
                    '</div>'
                );
                // Set srcdoc via DOM property to avoid HTML-attribute escaping issues
                $(element).find('#test-preview-iframe')[0].srcdoc = previewHtml;
            }
            // Hide "Run Test" button — interaction triggers grading automatically
            $(element).find('#test-grading-btn').hide();
        } else if (mode === 'single') {
            $(element).find('#test-grading-btn').show();
            container.append(
                '<div style="margin-bottom: 4px;">' +
                  '<label class="label setting-label" style="font-size:0.85em;">Test Answer</label>' +
                  '<input class="input setting-input test-single-input" type="text" placeholder="Type a test answer..." />' +
                '</div>'
            );
        } else if (mode === 'multi') {
            $(element).find('#test-grading-btn').show();
            $(element).find('.grading-field-row').each(function() {
                var fieldName = $(this).find('.grading-field-name').val().trim();
                if (fieldName) {
                    // Build with DOM setters, not string concatenation: field names
                    // can originate from AI output and must be treated as untrusted.
                    var row = $('<div style="display:flex;gap:8px;margin-bottom:4px;align-items:center;"></div>');
                    $('<label class="label setting-label" style="font-size:0.85em;min-width:120px;margin:0;"></label>')
                        .text(fieldName)
                        .appendTo(row);
                    $('<input class="input setting-input test-multi-input" type="text" placeholder="Test value..." style="flex:1;" />')
                        .attr('data-field', fieldName)
                        .appendTo(row);
                    container.append(row);
                }
            });
            if (container.children().length === 0) {
                container.append('<span class="tip setting-help">Add answer fields above first.</span>');
            }
        }
    }

    // ── Test Grading: reload preview ──

    $(element).on('click', '#test-preview-reload', function(e) {
        e.preventDefault();
        updateTestInputs();
    });

    // ── Test Grading: run test ──

    $(element).find('#test-grading-btn').on('click', function(e) {
        e.preventDefault();
        var mode = $(element).find('#xb_grading_mode').val();
        var weight = parseInt($(element).find('input[name=xb_weight]').val()) || 1;
        var config = buildCorrectAnswersJSON();
        var data = {};

        if (mode === 'single') {
            var val = $(element).find('.test-single-input').val();
            if (val === undefined || val.trim() === '') {
                showTestResult(null, 'Please enter a test answer.');
                return;
            }
            data = { answer: val.trim() };
        } else if (mode === 'multi') {
            $(element).find('.test-multi-input').each(function() {
                var field = $(this).data('field');
                if (field) data[field] = $(this).val().trim();
            });
        }

        var result = evaluateTestResponse(data, config, weight);
        showTestResult(result, null);
    });

    function showTestResult(result, errorMsg) {
        var container = $(element).find('#test-grading-result');

        if (errorMsg) {
            container.css({ background: '#fff3cd', border: '1px solid #ffc107', color: '#856404' });
            container.html('<strong>Error:</strong> ' + escapeText(errorMsg));
            container.show();
            return;
        }

        var bg = result.isCorrect ? '#d4edda' : '#f8d7da';
        var border = result.isCorrect ? '#28a745' : '#dc3545';
        var color = result.isCorrect ? '#155724' : '#721c24';
        var icon = result.isCorrect ? '\u2713' : '\u2717';
        var status = result.isCorrect ? 'Correct' : 'Incorrect';

        var html = '<div style="margin-bottom:6px;">' +
            '<strong style="font-size:1.1em;">' + icon + ' ' + status + '</strong>' +
            '</div>' +
            '<div>Score: <strong>' + result.score + ' / ' + (parseInt($(element).find('input[name=xb_weight]').val()) || 1) + '</strong></div>';

        if (result.totalFields !== undefined) {
            html += '<div>Fields: ' + result.correctFields + ' / ' + result.totalFields + ' correct</div>';
        }

        if (result.feedback) {
            // result.feedback can originate from AI-authored metadata or from
            // data.feedback posted by the (AI-authored) JS running in the preview
            // iframe — treat it as untrusted and escape before injecting.
            html += '<div style="margin-top:6px;">Feedback: <em>' + escapeText(result.feedback) + '</em></div>';
        }

        container.css({ background: bg, border: '1px solid ' + border, color: color });
        container.html(html);
        container.show();
    }

    // ── AI Content Generation ──

    var aiGenerating = false;

    function showAIResult(kind, html) {
        var container = $(element).find('#ai-generate-result');
        var styles = {
            success: { background: '#d4edda', border: '1px solid #28a745', color: '#155724' },
            error: { background: '#f8d7da', border: '1px solid #dc3545', color: '#721c24' },
            info: { background: '#e7f1ff', border: '1px solid #007bff', color: '#0b3e83' }
        };
        container.css(styles[kind] || styles.info);
        container.html(html);
        container.show();
    }

    function escapeText(text) {
        return $('<div/>').text(text || '').html();
    }

    function applyAIResult(response) {
        $(element).find('textarea[name=xb_html_content]').val(response.html_content || '');
        $(element).find('textarea[name=xb_css_content]').val(response.css_content || '');
        $(element).find('textarea[name=xb_js_content]').val(response.js_content || '');
        // The generator writes for block scope: the scope travels with the code it wrote.
        if (response.script_scope) {
            $(element).find('#xb_script_scope').val(response.script_scope);
        }
        if (response.completion_mode) {
            $(element).find('#xb_completion_mode').val(response.completion_mode).trigger('change');
        }
        if (response.display_name) {
            $(element).find('input[name=xb_display_name]').val(response.display_name);
        }

        var correctAnswers = response.correct_answers || {};
        $(element).find('#xb_auto_grade_enabled').val(response.auto_grade_enabled ? '1' : '0');
        $(element).find('#xb_correct_answers').val(JSON.stringify(correctAnswers));
        applyGradingConfig(correctAnswers);
    }

    $(element).find('#ai-generate-btn').on('click', function(e) {
        e.preventDefault();
        if (aiGenerating) return;

        var prompt = $(element).find('#ai-prompt').val().trim();
        if (!prompt) {
            showAIResult('error', '<strong>Error:</strong> Please describe the content you want to generate.');
            return;
        }

        var payload = { prompt: prompt };

        var btn = $(this);
        var labelEl = btn.find('.ai-generate-label');
        var originalLabel = labelEl.length ? labelEl.text() : btn.text();
        aiGenerating = true;
        if (labelEl.length) { labelEl.text('Generating…'); } else { btn.text('Generating…'); }
        btn.css({ 'pointer-events': 'none', opacity: 0.6 });
        showAIResult('info', 'Generating content — this can take up to a minute…');

        $.ajax({
            type: 'POST',
            url: runtime.handlerUrl(element, 'generate_with_ai'),
            data: JSON.stringify(payload),
            contentType: 'application/json',
            success: function(response) {
                if (response.status === 'ok') {
                    applyAIResult(response);
                    showAIResult('success',
                        '<strong>Content generated.</strong> Review the fields below, ' +
                        'try it in Test Grading, then click Save. Not happy? Adjust your ' +
                        'description and generate again.');
                } else {
                    showAIResult('error', '<strong>Generation failed:</strong> ' + escapeText(response.message));
                }
            },
            error: function(xhr, status, error) {
                showAIResult('error', '<strong>Request failed:</strong> ' + escapeText(error || status));
            },
            complete: function() {
                aiGenerating = false;
                if (labelEl.length) { labelEl.text(originalLabel); } else { btn.text(originalLabel); }
                btn.css({ 'pointer-events': '', opacity: '' });
            }
        });
    });

    // ── Save handler ──

    $(element).find('.save-button').bind('click', function() {
        var formData = {
            display_name: $(element).find('input[name=xb_display_name]').val(),
            html_content: $(element).find('textarea[name=xb_html_content]').val(),
            css_content: $(element).find('textarea[name=xb_css_content]').val(),
            js_content: $(element).find('textarea[name=xb_js_content]').val(),
            script_scope: $(element).find('#xb_script_scope').val() || 'page',
            weight: parseInt($(element).find('input[name=xb_weight]').val()) || 1,
            enable_debug_mode: $(element).find('#xb_enable_debug_mode').val() === '1',
            auto_grade_enabled: $(element).find('#xb_auto_grade_enabled').val() === '1',
            correct_answers: buildCorrectAnswersJSON(),
            show_feedback_to_learners: $(element).find('#xb_show_feedback_to_learners').val() === '1',
            show_previous_response: $(element).find('#xb_show_previous_response').val() === '1',
            completion_mode: $(element).find('#xb_completion_mode').val(),
            view_completion_delay_ms: parseInt($(element).find('#xb_view_completion_delay_ms').val(), 10) || 3000
        };

        // Validate required fields
        if (!formData.html_content.trim()) {
            alert('HTML content cannot be empty');
            return;
        }

        // Validate grading config when auto-grade is enabled
        if (formData.auto_grade_enabled) {
            var mode = $(element).find('#xb_grading_mode').val();
            if (mode === 'single' && !$(element).find('#xb_single_answer').val().trim()) {
                alert('Please enter a correct answer or switch mode to "None".');
                return;
            }
            if (mode === 'multi') {
                var hasFields = $(element).find('.grading-field-row .grading-field-name')
                    .filter(function() { return $(this).val().trim() !== ''; }).length > 0;
                if (!hasFields) {
                    alert('Please add at least one answer field or switch to a different mode.');
                    return;
                }
            }
        }

        // Show loading state
        var saveButton = $(element).find('.save-button');
        var originalText = saveButton.text();
        saveButton.text('Saving...').prop('disabled', true);

        if ('notify' in runtime) {
            runtime.notify('save', { state: 'start' });
        }

        $.ajax({
            type: "POST",
            url: handlerUrl,
            data: JSON.stringify(formData),
            contentType: "application/json",
            success: function(response) {
                saveButton.text(originalText).prop('disabled', false);
                if ('notify' in runtime) {
                    runtime.notify('save', { state: 'end' });
                }
            },
            error: function(xhr, status, error) {
                saveButton.text(originalText).prop('disabled', false);
                alert('Failed to save block: ' + error);
            }
        });
    });

    $(element).find('.cancel-button').bind('click', function() {
        if ('notify' in runtime) {
            runtime.notify('cancel', {});
        }
    });
}
