(() => {
  const instances = new WeakMap();
  const diagrams = new Set((
    "flowchart graph sequenceDiagram classDiagram stateDiagram stateDiagram-v2 erDiagram gantt pie " +
    "journey gitGraph mindmap timeline quadrantChart requirementDiagram C4Context C4Container " +
    "C4Component C4Dynamic C4Deployment sankey-beta xychart-beta block-beta packet-beta " +
    "architecture-beta kanban radar-beta treemap-beta treeView-beta venn-beta cynefin-beta " +
    "swimlane-beta wardley-beta ishikawa-beta railroad-beta railroad-abnf-beta railroad-ebnf-beta " +
    "railroad-peg-beta eventmodeling info"
  ).split(" "));
  const keywords = new Set((
    "TD TB BT RL LR subgraph end direction class classDef style linkStyle participant actor " +
    "activate deactivate alt else opt par and loop rect critical break Note over as state " +
    "section title dateFormat axisFormat excludes todayMarker showData commit branch checkout " +
    "merge cherry-pick service group junction requirement element columns block"
  ).split(" "));
  const tokens = /(?<comment>%%.*)|(?<string>"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?)|(?<arrow><\|--|--\|>|<-->|-\.->|==>|--?>>?|--[ox)]|--|\|\|--[o|][{}|])|(?<word>[a-zA-Z_]\w*(?:-[a-zA-Z0-9]+\b)*)/g;

  function element(className) {
    const node = document.createElement("div");
    node.className = className;
    return node;
  }

  function paint(row, line) {
    const fragment = document.createDocumentFragment();
    let offset = 0;
    for (const match of line.matchAll(tokens)) {
      const value = match[0];
      let kind;
      if (match.groups.word) {
        if (diagrams.has(value)) kind = "diagram";
        else if (keywords.has(value)) kind = "keyword";
        else continue;
      } else {
        kind = match.groups.comment ? "comment" : match.groups.string ? "string" : "arrow";
      }
      fragment.append(line.slice(offset, match.index));
      const span = document.createElement("span");
      span.className = "pmd-token-" + kind;
      span.textContent = value;
      fragment.append(span);
      offset = match.index + value.length;
    }
    fragment.append(line.slice(offset));
    row.replaceChildren(fragment);
  }

  function attach(input) {
    if (instances.has(input)) return instances.get(input);
    const source = element("pmd-source");
    const gutter = element("pmd-line-numbers");
    const numbers = element("pmd-number-rows");
    const viewport = element("pmd-source-viewport");
    const highlight = element("pmd-highlight");
    gutter.setAttribute("aria-hidden", "true");
    highlight.setAttribute("aria-hidden", "true");
    gutter.append(numbers);
    source.append(gutter, viewport);
    input.before(source);
    viewport.append(highlight, input);
    const wrap = input.getAttribute("wrap");
    input.wrap = "off";
    let previous = [];
    let error = null;

    function scroll() {
      highlight.style.transform = 'translate(' + -input.scrollLeft + 'px,' + -input.scrollTop + 'px)';
      numbers.style.transform = 'translateY(' + -input.scrollTop + 'px)';
    }
    function sync() {
      const lines = input.value.split("\n");
      while (highlight.childElementCount > lines.length) {
        highlight.lastChild.remove();
        numbers.lastChild.remove();
      }
      lines.forEach((line, index) => {
        if (previous[index] === line) return;
        let row = highlight.children[index];
        if (!row) {
          row = element("pmd-source-row");
          const number = element("pmd-source-row");
          number.textContent = index + 1;
          highlight.append(row);
          numbers.append(number);
          if (index + 1 === error) mark(error, true);
        }
        paint(row, line);
      });
      previous = lines;
      scroll();
    }
    function mark(line, enabled) {
      if (line === null) return;
      for (const layer of [highlight, numbers]) {
        layer.children[line - 1]?.classList.toggle("pmd-error-line", enabled);
      }
    }
    function setError(line) {
      mark(error, false);
      error = Number.isInteger(line) && line > 0 ? line : null;
      mark(error, true);
    }
    function startComposition() { source.classList.add("pmd-composing"); }
    function endComposition() {
      sync();
      source.classList.remove("pmd-composing");
    }
    input.addEventListener("input", sync);
    input.addEventListener("scroll", scroll);
    input.addEventListener("compositionstart", startComposition);
    input.addEventListener("compositionend", endComposition);
    function destroy() {
      if (!instances.has(input) || instances.get(input) !== api) return;
      input.removeEventListener("input", sync);
      input.removeEventListener("scroll", scroll);
      input.removeEventListener("compositionstart", startComposition);
      input.removeEventListener("compositionend", endComposition);
      if (wrap === null) input.removeAttribute("wrap");
      else input.setAttribute("wrap", wrap);
      source.replaceWith(input);
      instances.delete(input);
    }
    const api = { sync, setError, destroy };
    instances.set(input, api);
    sync();
    return api;
  }
  window.PonkotsuMermaidSource = { attach };
})();
