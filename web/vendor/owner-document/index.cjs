// SPDX-License-Identifier: Apache-2.0
// Resolve the DOM context for XPath, including nodes from an iframe.
module.exports = function ownerDocument(root) {
  if (root?.nodeType === 9) return root;
  return root?.ownerDocument ?? root?.document ?? globalThis.document;
};
