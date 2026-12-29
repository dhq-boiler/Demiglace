// This adapter runs only inside the disposable, network-disabled diagram sandbox.
// Mermaid builds a stylesheet and D3 sets SVG style attributes while measuring text.
// Keep the workspace's nonce policy instead of allowing inline styles in the page.
;(() => {
  const nonce = document.currentScript.nonce
  const create = document.createElement.bind(document)
  document.createElement = (name, options) => {
    const element = create(name, options)
    if (name === 'style') element.nonce = nonce
    return element
  }
  const set = SVGElement.prototype.setAttribute
  SVGElement.prototype.setAttribute = function (name, value) {
    if (name === 'style') this.style.cssText = value
    else set.call(this, name, value)
  }
})()
