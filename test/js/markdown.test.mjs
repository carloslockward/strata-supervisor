// The chat's Markdown (app/frontend/js/markdown.js with the checked-in markdown-it). Run: node --test test/js/
import { test } from "node:test";
import assert from "node:assert/strict";
import { renderMarkdown } from "../../app/frontend/js/markdown.js";

test("raw HTML in an answer stays text", () => {
  const html = renderMarkdown('Hi <script>alert(1)</script> <img src=x onerror="alert(2)">');
  assert.ok(!html.includes("<script"));
  assert.ok(!html.includes("<img"));
  assert.ok(html.includes("&lt;script&gt;"));
});

test("unsafe links are dropped, others open in a new tab", () => {
  assert.ok(!renderMarkdown("[x](javascript:alert(1))").includes("href"));
  assert.ok(!renderMarkdown("[x](vbscript:msgbox)").includes("href"));
  const ok = renderMarkdown("[docs](https://example.com/a)");
  assert.match(ok, /<a href="https:\/\/example\.com\/a" target="_blank" rel="noopener noreferrer">docs<\/a>/);
});

test("code blocks, tables and lists", () => {
  const html = renderMarkdown("# T\n\n- a\n- b\n\n```js\nlet x = 1 < 2;\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n");
  assert.match(html, /<h1>T<\/h1>/);
  assert.match(html, /<ul>\s*<li>a<\/li>/);
  assert.match(html, /<pre><code class="language-js">let x = 1 &lt; 2;/);
  assert.match(html, /<table>/);
});
