// Markdown of the model's answers in the Chat tab (js/pages/chat.js).
//
// markdown-it (vendor/markdown-it.js, MIT, NOTICE.md) is checked in as published on npm (dist/browser/
// markdown-it.esm.min.mjs, byte for byte); its version is checked at every Strata update (IMPLEMENTATION.md section 15). The answer is
// untrusted text: `html: false` turns raw HTML in it into text, markdown-it's validateLink drops javascript:,
// vbscript:, file: and data: links (data: only for pictures), and the page's CSP (web/server.py) runs no inline
// script even if something slipped through.
import MarkdownIt from "./vendor/markdown-it.js";

export const MARKDOWN_IT_VERSION = "15.0.3";

const md = new MarkdownIt({ html: false, linkify: true, breaks: false });

// links open in a new tab without access to this page
const linkOpen = md.renderer.rules.link_open || ((tokens, idx, options, env, self) => self.renderToken(tokens, idx, options));
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet("target", "_blank");
  tokens[idx].attrSet("rel", "noopener noreferrer");
  return linkOpen(tokens, idx, options, env, self);
};

/** The answer as HTML (markdown-it's output, safe to set as innerHTML for the reasons above). */
export const renderMarkdown = (text) => md.render(String(text || ""));
