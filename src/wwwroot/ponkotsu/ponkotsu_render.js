(() => {
  "use strict";
  if (window.PonkotsuRender) return;
  const storageKey = "ponkotsu.diagram-design.v1";
  const fields = ["background", "text", "fill", "border", "line", "radius"];
  const presets = [
    ["#ffffff", "#18382f", "#dcf4e8", "#528070", "#416a5d", 8],
    ["#fffaf0", "#442d1e", "#ffe4b6", "#ab7841", "#855931", 4],
    ["#182337", "#f5f6fc", "#344865", "#9eb6d9", "#c0cfea", 12]
  ].map(values => Object.fromEntries(fields.map((key, i) => [key, values[i]])));
  const ja = el => (el.closest("[lang]")?.lang || "en").startsWith("ja");
  const color = /^#[\da-f]{6}$/i;
  const diagrams = new WeakMap();
  let saved;
  try { saved = JSON.parse(localStorage.getItem(storageKey)); } catch { /* Storage is optional. */ }
  function design(el, preferences) {
    const style = getComputedStyle(el);
    const result = {};
    for (const field of fields) {
      const host = style.getPropertyValue("--ponkotsu-diagram-" + field).trim();
      const values = [preferences?.[field], host, presets[0][field]];
      result[field] = field === "radius"
        ? Number(values.find(value => /^\d{1,2}$/.test(value) && Number(value) <= 32))
        : values.find(value => color.test(value));
    }
    return result;
  }

  function element(tag, label, className) {
    const el = document.createElement(tag);
    if (label) el.textContent = label;
    if (className) el.className = className;
    if (tag === "button") el.type = "button";
    return el;
  }

  function error(el, message) {
    const note = element("span", message, "ponkotsu-render-error");
    note.setAttribute("role", "status");
    el.after(note);
  }

  function supported(source) {
    return typeof source === "string" && source.length <= 50000 && !/%%\s*\{|^\s*---/m.test(source);
  }

  class DiagramError extends Error {}

  function diagramError(detail, source, japanese) {
    if (!["syntax", "unknown-type", "lexical"].includes(detail?.kind)) return;
    let message = japanese ? "Mermaid の構文に誤りがあります。" : "Invalid Mermaid syntax.";
    if (detail.kind === "unknown-type") {
      message = japanese ? "図の種類を読み取れません。" : "Unrecognized diagram type.";
    } else if (detail.kind === "lexical") {
      message = japanese ? "記号や文字列を読み取れません。括弧や引用符を確認してください。" : "Unrecognized text. Check brackets and quotes.";
    } else if (detail.token === "EOF" || detail.token === "NEWLINE") {
      message = japanese ? "記法の途中で行が終わっています。括弧の閉じ忘れや矢印の接続先を確認してください。" :
        "Incomplete line. Check for unclosed brackets or a missing arrow target.";
    } else if (typeof detail.token === "string" && detail.token.length <= 40 &&
               /^[A-Z][A-Z0-9_]*$/.test(detail.token)) {
      message = japanese ? `予期しないトークン（${detail.token}）です。` : `Unexpected token (${detail.token}).`;
    }
    const failure = new DiagramError(message);
    if (Number.isSafeInteger(detail.line) && detail.line >= 1 && detail.line <= source.split(/\r\n?|\n/).length) {
      failure.line = detail.line;
    }
    return failure;
  }

  function draw(source, theme, signal, japanese) {
    return new Promise((resolve, reject) => {
      signal?.throwIfAborted();
      const frame = element("iframe", "", "ponkotsu-render-frame");
      frame.setAttribute("sandbox", "allow-scripts");
      frame.setAttribute("aria-hidden", "true");
      frame.tabIndex = -1;
      const channel = new MessageChannel();
      const abort = () => finish(null, signal.reason);
      const finish = (svg, reason) => {
        signal?.removeEventListener("abort", abort);
        frame.onload = null;
        clearTimeout(timer);
        frame.remove();
        channel.port1.close();
        channel.port2.close();
        if (typeof svg === "string") resolve(svg);
        else reject(reason || new Error(japanese ? "図を描画できませんでした。" : "Diagram unavailable"));
      };
      const timer = setTimeout(() => finish(null), 15000);
      signal?.addEventListener("abort", abort, { once: true });
      channel.port1.onmessage = event => finish(event.data?.svg, diagramError(event.data?.error, source, japanese));
      frame.onload = () => frame.contentWindow.postMessage({ source, design: theme }, "*", [channel.port2]);
      frame.srcdoc = '<!doctype html><meta charset="utf-8"><script defer src="/ponkotsu/ponkotsu_mermaid.min.js"></script><script defer src="/ponkotsu/ponkotsu_diagram_frame.js"></script><body></body>';
      document.body.append(frame);
    });
  }

  async function loadDiagramImage(source, theme, signal, japanese) {
    const svg = await draw(source, theme, signal, japanese);
    signal?.throwIfAborted();
    const image = element("img", "", "ponkotsu-diagram-image");
    image.alt = source;
    image.style.backgroundColor = theme.background;
    // The Markdown frame only accepts blob images. Do not enable data: for user content.
    const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    let abort;
    try {
      await new Promise((resolve, reject) => {
        abort = () => {
          image.removeAttribute("src");
          reject(signal.reason);
        };
        image.onload = resolve;
        image.onerror = () => reject(new DiagramError(japanese ? "図の画像を読み込めませんでした。" : "Diagram image unavailable"));
        signal?.addEventListener("abort", abort, { once: true });
        image.src = url;
      });
      return image;
    } finally {
      image.onload = image.onerror = null;
      signal?.removeEventListener("abort", abort);
      URL.revokeObjectURL(url);
    }
  }

  async function diagramImage(source, host, { signal, lang } = {}) {
    signal?.throwIfAborted();
    const japanese = lang ? lang.startsWith("ja") : ja(host);
    if (!supported(source)) {
      if (source?.length > 50000) throw new Error(japanese ? "図のコードは50,000文字以内にしてください。" : "Limit the diagram to 50,000 characters.");
      throw new Error(japanese ? "初期化ディレクティブや YAML フロントマターを取り除いてください。" : "Remove initialization directives and YAML front matter.");
    }
    return loadDiagramImage(source, design(host, saved), signal, japanese);
  }

  let queue = Promise.resolve();
  function updateDiagram(fig) {
    const state = diagrams.get(fig);
    const revision = ++state.revision;
    const theme = design(fig, saved);
    const japanese = ja(fig);
    // Mermaid measures text inside a nested frame. A hidden tab has no layout and can
    // yield a tiny SVG or a spurious syntax error. Other diagrams must not wait for it.
    function deferIfHidden() {
      if (revision !== state.revision || !fig.isConnected) return true;
      if (fig.getClientRects().length) return false;
      const observer = new ResizeObserver(() => {
        if (revision === state.revision && fig.isConnected && !fig.getClientRects().length) return;
        observer.disconnect();
        if (revision === state.revision && fig.isConnected) updateDiagram(fig);
      });
      observer.observe(fig);
      return true;
    }
    queue = queue.then(async () => {
      if (deferIfHidden()) return;
      const image = await loadDiagramImage(state.source, theme, undefined, japanese);
      if (deferIfHidden()) return;
      fig.style.backgroundColor = theme.background;
      state.content.replaceChildren(image);
      state.zoom.hidden = false;
    }).catch(failure => {
      if (deferIfHidden()) return;
      state.content.replaceChildren(state.pre);
      state.zoom.hidden = true;
      const line = failure?.line;
      const location = Number.isInteger(line) ? (japanese ? line + " 行目" : "Line " + line) + " · " : "";
      const message = failure instanceof DiagramError ? failure.message :
        (japanese ? "図を描画できませんでした。" : "Diagram unavailable.");
      error(state.pre, location + message);
    });
    return queue;
  }

  function openDesign(fig, onSaved) {
    const tr = (jp, en) => ja(fig) ? jp : en;
    const dialog = element("dialog", "", "ponkotsu-design-dialog");
    const title = tr("図のデザイン", "Diagram design");
    dialog.setAttribute("aria-label", title);
    dialog.lang = ja(fig) ? "ja" : "en";
    dialog.append(element("h2", title));
    let draft = design(fig, saved);
    let reset = false;
    const sample = element("div", "", "ponkotsu-design-sample");
    sample.setAttribute("aria-label", tr("ライブ見本", "Live preview"));
    sample.append(element("span", tr("下書き", "Draft")), element("i"), element("span", tr("公開", "Publish")));
    const controls = new Map();
    const presetRow = element("div", "", "ponkotsu-design-presets");
    const presetButtons = [];
    function refresh() {
      fields.forEach(field => {
        controls.get(field).value = draft[field];
        sample.style.setProperty("--" + field, draft[field] + (field === "radius" ? "px" : ""));
      });
      presetButtons.forEach((btn, i) => btn.setAttribute("aria-pressed", fields.every(key => presets[i][key] === draft[key])));
      radiusValue.textContent = draft.radius + " px";
    }
    [tr("翡翠", "Jade"), tr("琥珀", "Amber"), tr("夜空", "Midnight")].forEach((name, i) => {
      const btn = element("button", name);
      btn.onclick = () => { draft = { ...presets[i] }; reset = false; refresh(); };
      presetButtons.push(btn);
      presetRow.append(btn);
    });
    const grid = element("div", "", "ponkotsu-design-fields");
    const labels = ja(fig) ? ["背景", "文字", "ノードの塗り", "枠線", "接続線", "角丸"] :
      ["Background", "Text", "Node fill", "Border", "Connector", "Corner radius"];
    const radiusValue = element("output");
    fields.forEach((field, i) => {
      const label = element("label", labels[i]);
      const input = element("input");
      input.type = field === "radius" ? "range" : "color";
      if (field === "radius") { input.min = "0"; input.max = "32"; label.append(radiusValue); }
      input.oninput = () => {
        draft[field] = field === "radius" ? Number(input.value) : input.value;
        reset = false;
        refresh();
      };
      controls.set(field, input);
      label.append(input);
      grid.append(label);
    });

    const footer = element("div", "", "ponkotsu-design-actions");
    const defaults = element("button", tr("初期化", "Reset"));
    defaults.onclick = () => { draft = design(fig, null); reset = true; refresh(); };
    const cancel = element("button", tr("取消", "Cancel"));
    cancel.onclick = () => dialog.close();
    const save = element("button", tr("保存", "Save"));
    save.onclick = () => {
      saved = reset ? null : draft;
      try {
        if (reset) localStorage.removeItem(storageKey);
        else localStorage.setItem(storageKey, JSON.stringify(saved));
      } catch {
        error(fig, tr("設定を保存できないため、このページにのみ適用しました。", "Storage unavailable. Design applied to this page only."));
      }
      dialog.close();
      document.querySelectorAll(".ponkotsu-diagram").forEach(item => {
        if (diagrams.has(item)) updateDiagram(item);
      });
      onSaved?.();
    };
    footer.append(defaults, cancel, save);
    dialog.append(sample, presetRow, grid, footer);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    refresh();
    document.body.append(dialog);
    dialog.showModal();
  }

  function render(preview) {
    for (const el of preview.querySelectorAll('.ponkotsu-math:is([data-display="inline"],[data-display="block"]):not([data-rendered])')) {
      el.dataset.rendered = "true";
      const tex = el.textContent;
      try {
        if (tex.length > 20000) throw new Error();
        window.katex.render(tex, el, { displayMode: el.dataset.display === "block", trust: false,
          strict: "error", throwOnError: true, maxExpand: 500, maxSize: 20 });
      } catch {
        el.textContent = tex;
        error(el, ja(el) ? "数式を描画できません。TeX の記法を確認してください。" : "Math unavailable. Check the TeX syntax.");
      }
      const index = el.dataset.mathIndex;
      if (/^(0|[1-9]\d*)$/.test(index) && Number.isSafeInteger(Number(index))) {
        const label = ja(el) ? "数式を編集" : "Edit formula";
        const edit = element("button", "", "ponkotsu-edit-math-button");
        edit.setAttribute("aria-label", label);
        edit.title = label;
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.setAttribute("d", "M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zm17.71-10.04a1 1 0 0 0 0-1.42l-2.5-2.5a1 1 0 0 0-1.42 0l-1.83 1.83 3.75 3.75z");
        svg.append(path);
        edit.append(svg);
        edit.onclick = () => window.editMathAt(Number(index));
        el.append(edit);
      }
    }
    const jobs = [];
    for (const pre of preview.querySelectorAll("pre.ponkotsu-mermaid:not([data-rendered])")) {
      pre.dataset.rendered = "true";
      const source = pre.textContent;
      const index = pre.dataset.mermaidIndex;
      let edit;
      if (/^(0|[1-9]\d*)$/.test(index) && Number.isSafeInteger(Number(index)) &&
          document.getElementById("toolbar-mermaid-btn") && typeof window.editMermaidAt === "function") {
        edit = element("button", ja(pre) ? "図を編集" : "Edit diagram", "ponkotsu-edit-diagram-button");
        edit.onclick = () => window.editMermaidAt(Number(index));
      }
      if (!supported(source)) {
        if (edit) {
          const actions = element("div", "", "ponkotsu-diagram-actions");
          actions.append(edit);
          pre.before(actions);
        }
        error(pre, ja(pre) ? "図の設定指示または文字数制限のため、原文を表示しています。" : "Showing source. Configuration directives and oversized diagrams are unsupported.");
        continue;
      }
      const fig = element("figure", "", "ponkotsu-diagram");
      const content = element("div", "", "ponkotsu-diagram-viewport");
      const actions = element("div", "", "ponkotsu-diagram-actions");
      const zoom = element("button", ja(pre) ? "拡大" : "Zoom in", "ponkotsu-zoom-button");
      zoom.hidden = true;
      zoom.onclick = () => {
        const expanded = content.classList.toggle("is-expanded");
        zoom.textContent = expanded ? (ja(fig) ? "元に戻す" : "Fit") : (ja(fig) ? "拡大" : "Zoom in");
        content.tabIndex = expanded ? 0 : -1;
        content.scrollLeft = 0;
      };
      const btn = element("button", ja(pre) ? "図のデザイン" : "Diagram design", "ponkotsu-design-button");
      btn.onclick = () => openDesign(fig);
      pre.replaceWith(fig);
      content.append(pre);
      actions.append(zoom, btn);
      if (edit) actions.append(edit);
      fig.append(actions, content);
      diagrams.set(fig, { pre, source, content, zoom, revision: 0 });
      jobs.push(updateDiagram(fig));
    }
    return Promise.all(jobs);
  }
  window.PonkotsuRender = { render, diagramImage, openDesign };
})();
