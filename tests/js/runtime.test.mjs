// The block's runtime (public/js/runtime.js) in a DOM: node --test tests/js (needs jsdom: npm i --no-save jsdom).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';

const RUNTIME = readFileSync(new URL('../../interactive_content_xblock/public/js/runtime.js', import.meta.url), 'utf8');

function page(blocks) {
  const dom = new JSDOM(`<body>${blocks.map((b) => `<div id="${b.id}">${b.html}</div>`).join('')}</body>`,
    { runScripts: 'dangerously' });
  const { window } = dom;
  window.addEventListener('error', (event) => event.preventDefault()); // a block's own error, reported as a page would
  const script = window.document.createElement('script');
  script.textContent = RUNTIME;
  window.document.head.appendChild(script);
  const sent = {};
  blocks.forEach((b) => {
    sent[b.id] = [];
    window.InteractiveContentRuntime.mount(window.document.getElementById(b.id), {
      id: b.id, scope: b.scope, css: b.css || '', js: b.js,
      submit: (data) => sent[b.id].push(JSON.parse(JSON.stringify(data))), markComplete: () => sent[b.id].push('complete'),
    });
  });
  return { window, sent, click: (selector) => window.document.querySelector(selector).click() };
}

const pageBlock = (id, answer) => ({
  id, scope: 'page',
  html: `<button class="go-${id}" onclick="pick_${id}()">go</button>`,
  js: `function pick_${id}() { submitInteraction({ answer: '${answer}' }); }`,
});

test('one page-scope block with an inline onclick still works', () => {
  const { sent, click } = page([pageBlock('a', 'A')]);
  click('.go-a');
  assert.deepEqual(sent.a, [{ answer: 'A' }]);
});

test('two page-scope blocks each get their own answers', () => {
  const { sent, click } = page([pageBlock('a', 'A'), pageBlock('b', 'B')]);
  click('.go-a');
  click('.go-b');
  assert.deepEqual(sent, { a: [{ answer: 'A' }], b: [{ answer: 'B' }] });
});

test('two block-scope blocks never meet, even with the same names', () => {
  const blockScoped = (id) => ({
    id, scope: 'block',
    html: '<button class="go">go</button>',
    js: `var answer = '${id}'; root.querySelector('.go').addEventListener('click', function () {
      submitInteraction({ answer: answer }); markComplete(); });`,
  });
  const { window, sent } = page([blockScoped('a'), blockScoped('b')]);
  window.document.querySelector('#b .go').click();
  assert.deepEqual(sent, { a: [], b: [{ answer: 'b' }, 'complete'] });
  assert.equal(window.answer, undefined);
});

test('a block-scope error is contained and the next block still runs', () => {
  const { sent, window } = page([
    { id: 'a', scope: 'block', html: '', js: 'throw new Error("boom");' },
    { id: 'b', scope: 'block', html: '', js: 'submitInteraction({ ran: true });' },
  ]);
  assert.deepEqual(sent.b, [{ ran: true }]);
  assert.ok(window.InteractiveContentRuntime);
});

test('css is added inside the block', () => {
  const { window } = page([{ id: 'a', scope: 'block', html: '<p>x</p>', css: 'p { color: red; }', js: '' }]);
  assert.equal(window.document.querySelector('#a style').textContent, 'p { color: red; }');
});
