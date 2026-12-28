// Exercise both XPath dependencies through their actual CommonJS resolution.
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const { JSDOM } = require("jsdom");
const dom = new JSDOM("<main><p>VisionLab</p></main><iframe></iframe>");
const doc = dom.window.document;
const root = doc.querySelector("main");
const frame = doc.querySelector("iframe").contentDocument;
for (const name of ["xpath-range", "simple-xpath-position"]) {
  const parent = createRequire(require.resolve(name));
  const owner = parent("get-document");
  assert.equal(parent("get-document/package.json").name, "@visionlab/owner-document");
  for (const d of [doc, frame]) {
    assert.equal(owner(d), d);
    assert.equal(owner(d.body), d);
    assert.equal(owner(d.createTextNode("Учебный текст")), d);
  }
}
const range = doc.createRange();
range.setStart(root.firstChild.firstChild, 1);
range.setEnd(root.firstChild.firstChild, 6);
globalThis.Node = dom.window.Node;
globalThis.NodeFilter = dom.window.NodeFilter;
globalThis.XPathResult = dom.window.XPathResult;
const xpath = require("xpath-range");
const saved = xpath.fromRange(range, root);
assert.equal(xpath.toRange(saved.start, saved.startOffset, saved.end, saved.endOffset, root).toString(), "ision");
dom.window.close();
console.log("VisionLab XPath round trip OK");
