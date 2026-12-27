(() => {
  "use strict";
  mermaid.initialize({ startOnLoad: false, securityLevel: "strict" });

  function diagnostic(error, source) {
    const message = typeof error?.message === "string" ? error.message : "";
    const heading = /^(?:Parse|Lexical) error on line (\d{1,5})\b/.exec(message);
    const firstLine = error?.hash?.loc?.first_line;
    // Some parsers append a newline and report EOF one line beyond the original source.
    const lastLine = source.split(/\r\n?|\n/).length;
    const reported = heading && Number(heading[1]);
    const line = reported && reported <= lastLine ? reported : firstLine;
    const token = reported > lastLine ? "EOF" :
      /, got '([A-Z][A-Z0-9_]{0,39})'$/.exec(message.slice(-50))?.[1] ?? error?.hash?.token;
    return {
      kind: /^No diagram type detected\b/.test(message) ? "unknown-type" :
        /^Lexical error/.test(message) ? "lexical" : "syntax",
      line: Number.isSafeInteger(line) && line > 0 ? line : undefined,
      token: typeof token === "string" && /^[A-Z][A-Z0-9_]{0,39}$/.test(token) ? token : undefined
    };
  }

  window.addEventListener("message", async event => {
    if (event.source !== parent || !event.ports.length) return;
    const port = event.ports[0];
    const { source, design } = event.data;
    try {
      mermaid.initialize({
        startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true,
        htmlLabels: false, flowchart: { htmlLabels: false }, theme: "base",
        themeVariables: {
          background: design.background, primaryColor: design.fill,
          primaryBorderColor: design.border, primaryTextColor: design.text,
          textColor: design.text, lineColor: design.line, edgeLabelBackground: design.background
        }
      });
      let result;
      try {
        result = await mermaid.render("diagram", source);
      } catch (error) {
        port.postMessage({ error: diagnostic(error, source) });
        return;
      }
      const doc = new DOMParser().parseFromString(result.svg, "image/svg+xml");
      if (doc.documentElement.localName !== "svg") throw new Error();
      for (const rect of doc.querySelectorAll(".node rect.label-container")) {
        rect.setAttribute("rx", design.radius);
        rect.setAttribute("ry", design.radius);
      }
      const svg = doc.documentElement;
      const viewBox = svg.getAttribute("viewBox")?.split(/[ ,]+/).map(Number);
      if (viewBox?.length === 4 && viewBox.every(Number.isFinite)) {
        svg.setAttribute("width", Math.ceil(viewBox[2]));
        svg.setAttribute("height", Math.ceil(viewBox[3]));
      }
      port.postMessage({ svg: new XMLSerializer().serializeToString(svg) });
    } catch {
      port.postMessage({ error: true });
    } finally {
      port.close();
    }
  });
})();
