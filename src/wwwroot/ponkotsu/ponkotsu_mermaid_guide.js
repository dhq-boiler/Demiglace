(() => {
  "use strict";

  function element(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(label, action, cls) {
    const node = element("button", cls, label);
    node.type = "button";
    if (action) node.dataset.action = action;
    return node;
  }

  function open(options) {
    if (!options || typeof options.onInsert !== "function" || document.getElementById("ponkotsu-mermaid-guide")) return false;
    const ja = options.lang !== "en";
    const t = (jp, en) => ja ? jp : en;
    const original = options.editSource;
    const editing = typeof original === "string";
    const catalog = editing ? [] : window.PonkotsuMermaidCatalog || [];
    const ids = new Set(catalog.map(f => f.id));
    function history(key) {
      try {
        const values = JSON.parse(localStorage.getItem("ponkotsu.mermaid." + key));
        return Array.isArray(values) ? [...new Set(values.filter(id => ids.has(id)))] : [];
      } catch { return []; }
    }
    function save(key, values) {
      try { localStorage.setItem("ponkotsu.mermaid." + key, JSON.stringify(values)); } catch {}
    }
    const favorites = history("favorites");
    let recent = history("recent");
    let category = "all";
    let selected;
    const drafts = new Map();
    let inserted = false;
    let closed = false;
    const opener = document.activeElement;
    const dialog = element("dialog");
    dialog.id = "ponkotsu-mermaid-guide";
    dialog.lang = ja ? "ja" : "en";
    dialog.setAttribute("aria-labelledby", "pmd-title");
    const header = element("header", "pmd-header");
    const mark = element("span", "pmd-mark");
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("width", "23");
    icon.setAttribute("height", "23");
    const branches = document.createElementNS(icon.namespaceURI, "path");
    branches.setAttribute("d", "M8 2h8v5H8zM2 16h7v5H2zM15 16h7v5h-7zM12 7v5M5.5 16v-4h13v4");
    branches.setAttribute("stroke", "currentColor");
    branches.setAttribute("stroke-width", "1.7");
    branches.setAttribute("stroke-linejoin", "round");
    branches.setAttribute("fill", "none");
    icon.append(branches);
    mark.append(icon);
    mark.setAttribute("aria-hidden", "true");
    const libraryTitle = t("Mermaid 図鑑", "Mermaid diagram guide");
    const title = element("h2", "", libraryTitle);
    const back = button(t("← 図鑑に戻る", "← Back to guide"), "back", "pmd-secondary");
    back.hidden = true;
    title.id = "pmd-title";
    const cancel = button("×", "cancel", "pmd-close");
    cancel.setAttribute("aria-label", t("閉じる", "Close"));
    header.append(back, mark, title, cancel);

    const layout = element("div", "pmd-layout");
    const library = element("section", "pmd-library");
    const searchHeading = element("h3", "pmd-search-heading");
    const searchLabel = element("label", "", t("1. 挿入する図を検索", "1. Find a diagram to insert"));
    const search = element("input", "pmd-search");
    search.id = "pmd-search";
    searchLabel.htmlFor = search.id;
    searchHeading.append(searchLabel);
    search.type = "search";
    search.placeholder = t("名前・用途・読み・Mermaid 記法で検索", "Search by name, purpose, reading or source");
    const filters = element("div", "pmd-filters");
    const categoryPicker = element("details", "pmd-category-picker");
    const categoryLabel = t("カテゴリ", "Categories");
    const categorySummary = element("summary", "", categoryLabel);
    const categoryList = element("div", "pmd-category-list");
    categoryPicker.append(categorySummary, categoryList);
    const labels = {
      flowchart: t("フローチャート", "Flowchart"), sequence: t("シーケンス図", "Sequence"),
      class: t("クラス図", "Class"), state: t("状態遷移図", "State"),
      er: t("ER 図", "ER"), gantt: t("ガントチャート", "Gantt"), pie: t("円グラフ", "Pie"),
      mindmap: t("マインドマップ", "Mind map"), timeline: t("タイムライン", "Timeline"),
      git: t("Git グラフ", "Git"), quadrant: t("象限図", "Quadrant"), sankey: t("サンキー図", "Sankey"),
      xy: t("XY チャート", "XY"), kanban: t("カンバン", "Kanban"),
      journey: t("ユーザージャーニー", "User journey"), c4: t("C4 図", "C4"),
      requirement: t("要求図", "Requirements"), block: t("ブロック図", "Block"),
      packet: t("パケット図", "Packet"), architecture: t("アーキテクチャ図", "Architecture"),
      radar: t("レーダーチャート", "Radar"), treemap: t("ツリーマップ", "Treemap"),
      treeview: t("ツリー表示", "Tree view"), ishikawa: t("特性要因図", "Fishbone"),
      venn: t("ベン図", "Venn"), wardley: t("ウォードリーマップ", "Wardley map"),
      cynefin: t("クネビン", "Cynefin"), eventmodeling: t("イベントモデリング", "Event modeling"),
      railroad: t("構文図", "Railroad"), swimlane: t("スイムレーン図", "Swimlane"),
      info: t("バージョン情報", "Version info")
    };
    const categories = new Map([
      ["all", t("すべて", "All")], ["favorites", t("お気に入り", "Favorites")], ["recent", t("最近使った図", "Recent")]
    ]);
    for (const item of catalog) categories.set(item.category, labels[item.category] || item.category);
    for (const [key, label] of categories) {
      const chip = button(label, "", "pmd-chip");
      chip.dataset.category = key;
      (["all", "favorites", "recent"].includes(key) ? filters : categoryList).append(chip);
    }
    filters.append(categoryPicker);
    const count = element("div", "pmd-count");
    count.setAttribute("role", "status");
    const cards = element("div", "pmd-cards");
    library.append(searchHeading, search, filters, count, cards);

    const editor = element("section", "pmd-editor");
    editor.hidden = true;
    const label = element("label", "pmd-label", t("Mermaid 記法", "Mermaid source"));
    const input = element("textarea", "pmd-input");
    input.id = "pmd-source";
    input.spellcheck = false;
    label.htmlFor = input.id;
    const previewLabel = element("div", "pmd-label", t("プレビュー", "Preview"));
    const preview = element("div", "pmd-preview");
    const status = element("div", "pmd-status");
    status.id = "pmd-status";
    status.setAttribute("role", "status");
    input.setAttribute("aria-describedby", status.id);
    const actions = element("div", "pmd-actions");
    const copy = button(t("記法をコピー", "Copy source"), "copy", "pmd-secondary");
    const submit = button(editing ? t("図を更新", "Update diagram") : t("3. 図を挿入", "3. Insert diagram"), "submit", "pmd-primary");
    const reset = button(editing ? t("編集前に戻す", "Revert changes") : t("見本に戻す", "Reset to example"), "reset", "pmd-secondary");
    const zoomTools = element("div", "pmd-tools");
    const smaller = button(t("縮小", "Zoom out"), "zoom-out");
    const larger = button(t("拡大", "Zoom in"), "zoom-in");
    const fit = button(t("全体表示", "Fit"), "fit");
    zoomTools.append(smaller, larger, fit);
    const design = button(t("図のデザイン", "Diagram design"), "design", "pmd-secondary");
    zoomTools.append(design);
    const workspace = element("div", "pmd-workspace");
    const sourcePane = element("div", "pmd-source-pane");
    sourcePane.id = "pmd-source-pane";
    const previewPane = element("div", "pmd-preview-pane");
    const separator = element("div", "pmd-separator");
    separator.tabIndex = 0;
    separator.setAttribute("role", "separator");
    separator.setAttribute("aria-label", t("ソース領域のサイズ", "Source pane size"));
    separator.setAttribute("aria-controls", sourcePane.id);
    separator.setAttribute("aria-valuemin", "20");
    const narrow = window.matchMedia?.("(max-width: 46rem)");
    let split = 42;
    const maxSplit = () => narrow?.matches ? 60 : 80;
    function setOrientation() {
      separator.setAttribute("aria-orientation", narrow?.matches ? "horizontal" : "vertical");
      separator.setAttribute("aria-valuemax", String(maxSplit()));
      setSplit(split);
    }
    narrow?.addEventListener("change", setOrientation);
    setOrientation();
    function setSplit(value) {
      split = Math.round(Math.max(20, Math.min(maxSplit(), value)));
      workspace.style.setProperty("--source-share", split + "%");
      separator.setAttribute("aria-valuenow", String(split));
      separator.setAttribute("aria-valuetext", split + "%");
    }
    separator.onpointerdown = event => {
      if (event.button !== 0) return;
      separator.setPointerCapture(event.pointerId);
    };
    separator.onpointermove = event => {
      if (!separator.hasPointerCapture(event.pointerId)) return;
      const rect = workspace.getBoundingClientRect();
      setSplit(100 * (narrow?.matches ? (event.clientY - rect.top) / rect.height : (event.clientX - rect.left) / rect.width));
    };
    separator.onkeydown = event => {
      const decrease = narrow?.matches ? "ArrowUp" : "ArrowLeft";
      const increase = narrow?.matches ? "ArrowDown" : "ArrowRight";
      const values = { [decrease]: split - 5, [increase]: split + 5, Home: 20, End: maxSplit() };
      if (!Object.hasOwn(values, event.key)) return;
      event.preventDefault();
      setSplit(values[event.key]);
    };
    sourcePane.append(label, input);
    previewPane.append(previewLabel, preview, zoomTools);
    workspace.append(sourcePane, separator, previewPane);
    const feedback = element("span", "pmd-feedback");
    feedback.setAttribute("role", "status");
    actions.append(reset, feedback, copy, submit);
    editor.append(workspace, status, actions);
    layout.append(library, editor);
    dialog.append(header, layout);

    const render = (source, signal) => window.PonkotsuRender.diagramImage(source, options.host || dialog, { signal, lang: dialog.lang });
    let sourceEditor;
    let editorRequest;
    let timer;
    let scale = 1;
    function zoom(next) {
      scale = Math.max(0.25, Math.min(8, next));
      const image = preview.firstElementChild;
      if (image) {
        image.style.width = (100 * scale) + "%";
        image.style.height = (100 * scale) + "%";
      }
      smaller.disabled = !preview.firstElementChild || scale <= 0.25;
      larger.disabled = !preview.firstElementChild || scale >= 8;
      fit.disabled = !preview.firstElementChild;
    }
    smaller.onclick = () => zoom(scale / 1.25);
    larger.onclick = () => zoom(scale * 1.25);
    fit.onclick = () => zoom(1);

    function updateEditor(delay = 0) {
      clearTimeout(timer);
      editorRequest?.abort();
      const request = new AbortController();
      editorRequest = request;
      sourceEditor?.setError(null);
      feedback.textContent = "";
      const stale = preview.firstElementChild
        ? t(" 直前に描画できた図を表示しています。", " Showing the last successful preview.") : "";
      const source = input.value;
      submit.disabled = true;
      copy.disabled = !source.trim();
      input.setAttribute("aria-invalid", "false");
      if (!source.trim()) {
        status.textContent = t("図の記法を入力してください。", "Enter Mermaid source.") + stale;
        return;
      }
      status.textContent = t("描画中…", "Rendering…") + stale;
      timer = setTimeout(async () => {
        try {
          const image = await render(source, request.signal);
          if (request.signal.aborted) return;
          image.alt = title.textContent || t("プレビュー", "Preview");
          preview.replaceChildren(image);
          zoom(scale);
          status.textContent = "";
          submit.disabled = false;
        } catch (error) {
          if (request.signal.aborted) return;
          input.setAttribute("aria-invalid", "true");
          const line = Number.isInteger(error?.line) && error.line > 0 ? error.line : null;
          sourceEditor?.setError(line);
          const location = line ? t(line + " 行目", "Line " + line) + " · " : "";
          status.textContent = location + (error?.message || t("図を描画できません。", "Cannot render the diagram.")) + stale;
        }
      }, delay);
    }

    function insert(value, item) {
      const active = document.activeElement;
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      let accepted = false;
      try { accepted = options.onInsert(value) !== false; }
      finally {
        if (!accepted) {
          if (typeof dialog.showModal === "function" && !dialog.open) dialog.showModal();
          const message = editing ? t("図を更新できませんでした。", "Could not update the diagram.") :
            t("図を挿入できませんでした。", "Could not insert the diagram.");
          if (editor.hidden) count.textContent = message;
          else status.textContent = message;
          if (dialog.contains(active)) active.focus({ preventScroll: true });
        }
      }
      if (!accepted) return;
      if (item) {
        recent = [item.id, ...recent.filter(id => id !== item.id)].slice(0, 20);
        save("recent", recent);
      }
      inserted = true;
      close();
    }
    let scrollPosition;
    function select(item) {
      scrollPosition = { dialog: dialog.scrollTop, cards: cards.scrollTop };
      if (editing || selected !== item) {
        preview.replaceChildren();
        zoom(1);
      }
      selected = item;
      library.hidden = mark.hidden = true;
      editor.hidden = false;
      back.hidden = editing;
      title.textContent = editing ? t("図を編集", "Edit diagram") : item[ja ? "ja" : "en"];
      title.classList.add("pmd-name");
      dialog.scrollTop = 0;
      const draft = item && drafts.get(item.id);
      input.value = editing ? original : draft?.value ?? item.source;
      input.setSelectionRange(draft?.start ?? 0, draft?.end ?? 0);
      input.scrollTop = draft?.top ?? 0;
      input.scrollLeft = draft?.left ?? 0;
      sourceEditor ??= window.PonkotsuMermaidSource?.attach(input);
      sourceEditor?.sync();
      updateEditor();
    }
    back.onclick = () => {
      drafts.set(selected.id, { value: input.value, start: input.selectionStart, end: input.selectionEnd,
        top: input.scrollTop, left: input.scrollLeft });
      clearTimeout(timer);
      editorRequest?.abort();
      editor.hidden = back.hidden = true;
      library.hidden = mark.hidden = false;
      title.textContent = libraryTitle;
      title.classList.remove("pmd-name");
      dialog.scrollTop = scrollPosition.dialog;
      cards.scrollTop = scrollPosition.cards;
      const card = [...cards.children].find(node => node.dataset.diagram === selected.id);
      (card?.querySelector('[data-action="edit"]') || search).focus({ preventScroll: true });
      checkVisibility();
    };
    reset.onclick = () => {
      input.value = editing ? original : selected.source;
      input.setSelectionRange(0, 0);
      input.scrollLeft = input.scrollTop = 0;
      sourceEditor?.sync();
      updateEditor();
      input.focus();
    };
    design.onclick = () => window.PonkotsuRender.openDesign(options.host || dialog, () => {
      if (closed) return;
      if (!editing) refresh();
      if (!editor.hidden) updateEditor();
    });
    function normalize(s) {
      return s.normalize("NFKC").toLowerCase().replace(/[ァ-ヶ]/g,
        ch => String.fromCharCode(ch.charCodeAt(0) - 0x60));
    }
    const searchIndex = new Map(catalog.map(item => [item,
      normalize([item.id, item.ja, item.en, item.keywords, item.category, labels[item.category], item.source].join(" "))
    ]));

    let closeViewer;
    function enlarge(sample, title) {
      const thumbnail = sample.querySelector("img");
      if (closeViewer || !thumbnail) return;
      const viewer = element("dialog");
      viewer.id = "ponkotsu-mermaid-viewer";
      viewer.lang = dialog.lang;
      const heading = element("h2", "", title);
      heading.id = "pmd-viewer-title";
      viewer.setAttribute("aria-labelledby", heading.id);
      const bar = element("header", "pmd-viewer-bar");
      const dismiss = button("×", "close", "pmd-close");
      dismiss.setAttribute("aria-label", t("閉じる", "Close"));
      const tools = element("div", "pmd-viewer-tools");
      const smaller = button(t("縮小", "Zoom out"), "zoom-out");
      const larger = button(t("拡大", "Zoom in"), "zoom-in");
      const fit = button(t("全体表示", "Fit"), "fit");
      const level = element("output");
      tools.append(smaller, larger, fit, level);
      bar.append(heading, tools, dismiss);
      const viewport = element("div", "pmd-viewer-viewport");
      viewport.tabIndex = 0;
      viewport.setAttribute("role", "region");
      viewport.setAttribute("aria-label", t("拡大図", "Diagram viewport"));
      // Cloning would fetch an object URL that was revoked after the thumbnail loaded.
      const previousAlt = thumbnail.alt;
      thumbnail.alt = title;
      viewport.style.backgroundColor = thumbnail.style.backgroundColor;
      viewport.style.setProperty("--ratio", thumbnail.naturalWidth / thumbnail.naturalHeight || 1);
      viewport.append(thumbnail);
      viewer.append(bar, viewport);
      let step = 0;
      function resize(next) {
        step = Math.max(-6, Math.min(9, next));
        const scale = 1.25 ** step;
        viewport.style.setProperty("--scale", scale);
        level.textContent = Math.round(scale * 100) + "%";
        smaller.disabled = step === -6;
        larger.disabled = step === 9;
      }
      smaller.onclick = () => resize(step - 1);
      larger.onclick = () => resize(step + 1);
      fit.onclick = () => { resize(0); viewport.scrollTop = viewport.scrollLeft = 0; };
      resize(0);
      function dismissViewer() {
        if (closeViewer !== dismissViewer) return;
        closeViewer = null;
        if (viewer.open && typeof viewer.close === "function") viewer.close();
        thumbnail.alt = previousAlt;
        sample.append(thumbnail);
        viewer.remove();
        dialog.inert = false;
        if (!closed && sample.isConnected) sample.focus({ preventScroll: true });
      }
      closeViewer = dismissViewer;
      dismiss.onclick = dismissViewer;
      viewer.addEventListener("click", e => { if (e.target === viewer) dismissViewer(); });
      viewer.addEventListener("cancel", e => { e.preventDefault(); dismissViewer(); });
      viewer.addEventListener("close", dismissViewer);
      viewer.addEventListener("keydown", e => {
        if (e.key !== "Escape" || e.isComposing) return;
        e.preventDefault();
        e.stopPropagation();
        dismissViewer();
      });
      document.body.append(viewer);
      dialog.inert = true;
      if (typeof viewer.showModal === "function") viewer.showModal();
      else viewer.setAttribute("open", "");
      dismiss.focus();
    }

    let observer;
    let active = 0;
    const pending = new Map();
    const jobs = new Map();
    function pump() {
      while (!closed && active < 2 && pending.size) {
        const [card, item] = pending.entries().next().value;
        pending.delete(card);
        const request = new AbortController();
        jobs.set(card, request);
        active++;
        thumbnail(card, item, request);
      }
    }
    async function thumbnail(card, item, request) {
      const sample = card.querySelector(".pmd-sample");
      try {
        const image = await render(item.source, request.signal);
        if (request.signal.aborted) return;
        image.alt = "";
        sample.replaceChildren(image);
        sample.disabled = false;
        card.querySelector('[data-action="insert"]').disabled = false;
      } catch {
        if (!request.signal.aborted) {
          sample.textContent = t("描画できません", "Preview unavailable");
          sample.setAttribute("aria-label", sample.textContent);
        }
      } finally {
        if (!request.signal.aborted) {
          card.dataset.rendered = "true";
          observer?.unobserve(card);
        }
        if (jobs.get(card) === request) jobs.delete(card);
        active--;
        pump();
      }
    }
    function stopThumbnails() {
      observer?.disconnect();
      pending.clear();
      for (const job of jobs.values()) job.abort();
      jobs.clear();
    }
    function track(entries) {
      for (const { target: card, isIntersecting } of entries) {
        if (!cards.contains(card)) continue;
        if (isIntersecting) {
          if (!jobs.has(card)) pending.set(card, items.get(card.dataset.diagram));
        } else {
          pending.delete(card);
          jobs.get(card)?.abort();
          jobs.delete(card);
        }
      }
      pump();
    }
    function checkVisibility() {
      if (observer || closed || library.hidden) return;
      const bounds = cards.getBoundingClientRect();
      const entries = [...cards.querySelectorAll(".pmd-card:not([data-rendered])")].map((card, index) => {
        const rect = card.getBoundingClientRect();
        const isIntersecting = bounds.height
          ? rect.bottom > Math.max(0, bounds.top) && rect.top < Math.min(window.innerHeight, bounds.bottom)
          : index < 4;
        return { target: card, isIntersecting };
      });
      track(entries);
    }
    if (!window.IntersectionObserver) {
      dialog.addEventListener("scroll", checkVisibility, true);
      window.addEventListener("resize", checkVisibility);
    }
    const items = new Map(catalog.map(item => [item.id, item]));
    function createCard(f) {
      const card = element("article", "pmd-card");
      card.dataset.diagram = f.id;
      const top = element("div", "pmd-card-top");
      const title = f[ja ? "ja" : "en"];
      const star = button("", "favorite", "pmd-star");
      star.setAttribute("aria-label", title + " · " + categories.get("favorites"));
      top.append(element("h4", "", title), star);
      const sample = button("", "enlarge", "pmd-sample");
      sample.disabled = true;
      sample.title = t(title + "を拡大表示", "Enlarge " + title);
      sample.setAttribute("aria-label", sample.title);
      sample.setAttribute("aria-haspopup", "dialog");
      const buttons = element("div", "pmd-card-actions");
      const edit = button(t("2. 編集", "2. Edit"), "edit");
      const add = button(t("3. 挿入", "3. Insert"), "insert");
      add.disabled = true;
      buttons.append(edit, add);
      card.append(top, sample, buttons);
      return card;
    }
    function refresh() {
      stopThumbnails();
      for (const b of filters.querySelectorAll("[data-category]")) b.setAttribute("aria-pressed", String(b.dataset.category === category));
      categorySummary.textContent = categoryList.querySelector('[aria-pressed="true"]') ? categoryLabel + " · " + categories.get(category) : categoryLabel;
      const words = normalize(search.value.trim()).split(/\s+/);
      const pool = category === "recent" ? recent.map(id => items.get(id)) : catalog;
      const visible = pool.filter(item =>
        (category !== "favorites" || favorites.includes(item.id)) &&
        ["all", "favorites", "recent", item.category].includes(category) &&
        words.every(word => searchIndex.get(item).includes(word)));
      count.textContent = ja ? visible.length + " 件" : visible.length + (visible.length === 1 ? " diagram" : " diagrams");
      cards.replaceChildren();
      if (window.IntersectionObserver) observer = new IntersectionObserver(track);
      for (const item of visible) {
        const card = createCard(item);
        card.classList.toggle("pmd-selected", selected === item);
        const star = card.querySelector(".pmd-star");
        const favorite = favorites.includes(item.id);
        star.textContent = favorite ? "★" : "☆";
        star.setAttribute("aria-pressed", String(favorite));
        cards.append(card);
        if (observer) observer.observe(card);

      }
      if (!visible.length) cards.append(element("p", "pmd-empty", t("該当する図はありません。", "No matching diagrams.")));
      checkVisibility();
    }
    function resetResults() {
      cards.scrollTop = 0;
      refresh();
    }
    cards.addEventListener("click", event => {
      const b = event.target.closest("button");
      if (!b || b.disabled) return;
      const f = items.get(b.closest("article").dataset.diagram);
      if (b.dataset.action === "enlarge") return enlarge(b, f[ja ? "ja" : "en"]);
      if (b.dataset.action === "insert") return insert(f.source, f);
      if (b.dataset.action === "edit") {
        select(f);
        for (const card of cards.children) card.classList.toggle("pmd-selected", card.dataset.diagram === f.id);
        input.focus();
        return;
      }
      const index = favorites.indexOf(f.id);
      if (index < 0) favorites.push(f.id);
      else favorites.splice(index, 1);
      save("favorites", favorites);
      if (category !== "favorites") {
        b.textContent = index < 0 ? "★" : "☆";
        b.setAttribute("aria-pressed", String(index < 0));
        return;
      }
      refresh();
      const card = [...cards.children].find(c => c.dataset.diagram === f.id);
      (card?.querySelector(".pmd-star") || filters.querySelector('[aria-pressed="true"]')).focus();
    });
    filters.addEventListener("click", e => {
      if (!e.target.dataset.category) return;
      category = e.target.dataset.category;
      categoryPicker.open = false;
      resetResults();
      if (categoryList.contains(e.target)) categorySummary.focus();
    });
    search.addEventListener("input", resetResults);
    input.addEventListener("input", () => updateEditor(220));
    copy.addEventListener("click", async () => {
      try {
        if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(input.value);
        else {
          input.focus();
          input.select();
          if (!document.execCommand("copy")) throw new Error();
        }
        feedback.textContent = t("コピーしました。", "Copied.");
      } catch { feedback.textContent = t("記法を選択してコピーしてください。", "Select the source and copy it."); }
    });
    submit.addEventListener("click", () => { if (!submit.disabled) insert(input.value, selected); });
    function finish() {
      if (closed) return;
      closed = true;
      closeViewer?.();
      clearTimeout(timer);
      editorRequest?.abort();
      stopThumbnails();
      window.removeEventListener("resize", checkVisibility);
      sourceEditor?.destroy();
      narrow?.removeEventListener("change", setOrientation);
      dialog.remove();
      if (!inserted) {
        if (opener?.isConnected) opener.focus();
        options.onCancel?.();
      }
    }
    function close() {
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      finish();
    }
    let composing = false;
    dialog.addEventListener("compositionstart", () => { composing = true; });
    dialog.addEventListener("compositionend", () => { composing = false; });
    dialog.addEventListener("keydown", e => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      e.preventDefault();
      if (!(composing || e.isComposing || e.keyCode === 229)) close();
    });
    cancel.addEventListener("click", close);
    dialog.addEventListener("cancel", e => { e.preventDefault(); if (!composing) close(); });
    dialog.addEventListener("close", () => { if (!dialog.open) finish(); });
    document.body.append(dialog);
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    if (editing) {
      select();
      input.focus();
    } else {
      refresh();
      search.focus();
    }
    return true;
  }

  window.PonkotsuMermaidGuide = { open };
})();
