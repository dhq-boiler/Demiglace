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
    if (!options || !(options.inline || options.block) || document.getElementById("ponkotsu-math-guide")) return;
    const ja = options.lang !== "en";
    const t = (jp, en) => ja ? jp : en;
    const editExisting = typeof options.editSource === "string";
    const catalog = editExisting ? [] : window.PonkotsuMathCatalog || [];
    const ids = new Set(catalog.map(f => f.id));
    function history(key) {
      try {
        const values = JSON.parse(localStorage.getItem("ponkotsu.math." + key));
        return Array.isArray(values) ? [...new Set(values.filter(id => ids.has(id)))] : [];
      } catch { return []; }
    }
    function save(key, values) {
      try { localStorage.setItem("ponkotsu.math." + key, JSON.stringify(values)); } catch {}
    }
    const favorites = history("favorites");
    let recent = history("recent");
    let mode = options.block && (!options.inline || options.initialMode === "block") ? "block" : "inline";
    const originalMode = mode;
    let category = "all";
    let selected = catalog[0];
    let inserted = false;
    let closed = false;
    const opener = document.activeElement;
    const dialog = element("dialog");
    dialog.id = "ponkotsu-math-guide";
    dialog.lang = ja ? "ja" : "en";
    dialog.setAttribute("aria-labelledby", "pmg-title");
    const header = element("header", "pmg-header");
    const mark = element("span", "pmg-mark", "ƒ");
    mark.setAttribute("aria-hidden", "true");
    const title = element("h2", "", editExisting ? t("数式を編集", "Edit formula") : t("数式図鑑", "Formula guide"));
    title.id = "pmg-title";
    const cancel = button("×", "cancel", "pmg-close");
    cancel.setAttribute("aria-label", t("閉じる", "Close"));
    header.append(mark, title, cancel);

    const layout = element("div", "pmg-layout");
    const library = element("section", "pmg-library");
    const searchHeading = element("h3", "pmg-search-heading");
    const searchLabel = element("label", "", t("1. 挿入する数式を検索", "1. Find a formula to insert"));
    const search = element("input", "pmg-search");
    search.id = "pmg-search";
    searchLabel.htmlFor = search.id;
    searchHeading.append(searchLabel);
    search.type = "search";
    search.placeholder = t("名前・読み・記号・TeX で検索", "Search by name, reading, symbol or TeX");
    const filters = element("div", "pmg-filters");
    const categoryPicker = element("details", "pmg-category-picker");
    const categoryLabel = t("カテゴリ", "Categories");
    const categorySummary = element("summary", "", categoryLabel);
    const categoryList = element("div", "pmg-category-list");
    categoryPicker.append(categorySummary, categoryList);
    const categories = {
      all: t("すべて", "All"), favorites: t("お気に入り", "Favorites"), recent: t("最近使った数式", "Recent"),
      basic: t("基本", "Basics"), operators: t("演算子", "Operators"), functions: t("関数", "Functions"),
      calculus: t("微積分", "Calculus"), linear: t("線形代数", "Linear algebra"), logic: t("論理", "Logic"),
      greek: t("ギリシャ文字", "Greek letters"), symbols: t("記号", "Symbols"),
      algebra: t("代数・数論", "Algebra & number theory"), geometry: t("幾何", "Geometry"),
      statistics: t("確率・統計", "Probability & statistics"), applied: t("応用", "Applications"),
      accents: t("装飾", "Accents"), layout: t("組版", "Typesetting"),
      arrows: t("矢印", "Arrows"), relations: t("関係記号", "Relations")
    };
    for (const [key, label] of Object.entries(categories)) {
      const chip = button(label, "", "pmg-chip");
      chip.dataset.category = key;
      (["all", "favorites", "recent"].includes(key) ? filters : categoryList).append(chip);
    }
    filters.append(categoryPicker);
    const count = element("div", "pmg-count");
    count.setAttribute("role", "status");
    const cards = element("div", "pmg-cards");
    library.append(searchHeading, search, filters, count, cards);

    const editor = element("section", "pmg-editor");
    const editing = element("h3", "", t("2. 数式を編集", "2. Edit formula"));
    const name = element("div", "pmg-name");
    const modes = element("div", "pmg-modes");
    modes.setAttribute("role", "group");
    modes.setAttribute("aria-label", editExisting ? t("表示形式", "Display mode") : t("挿入形式", "Insertion mode"));
    for (const key of ["inline", "block"]) {
      if (!options[key]) continue;
      const toggle = button(key === "inline" ? t("インライン", "Inline") : t("ブロック", "Block"));
      toggle.dataset.mode = key;
      modes.append(toggle);
    }
    const hint = element("p", "pmg-hint");
    const label = element("label", "pmg-label", t("TeX 記法", "TeX source"));
    const input = element("textarea", "pmg-input");
    input.id = "pmg-source";
    input.spellcheck = false;
    label.htmlFor = input.id;
    const previewLabel = element("div", "pmg-label", t("プレビュー", "Preview"));
    const preview = element("div", "pmg-preview");
    const status = element("div", "pmg-status");
    status.id = "pmg-status";
    status.setAttribute("role", "status");
    input.setAttribute("aria-describedby", status.id);
    const actions = element("div", "pmg-actions");
    const copy = button(t("記法をコピー", "Copy TeX"), "copy", "pmg-secondary");
    const submit = button(editExisting ? t("数式を更新", "Update formula") : t("3. 数式を挿入", "3. Insert formula"), "insert-edited", "pmg-primary");
    if (editExisting) {
      dialog.className = "pmg-edit-existing";
      const reset = button(t("編集前に戻す", "Restore original"), "reset", "pmg-secondary");
      reset.addEventListener("click", () => {
        mode = originalMode;
        input.value = options.editSource;
        updateEditor();
        input.focus();
      });
      actions.append(reset);
      editor.append(modes);
    } else {
      editor.append(editing, name, modes, hint);
      layout.append(library);
    }
    actions.append(copy, submit);
    editor.append(label, input, previewLabel, preview, status, actions);
    layout.append(editor);
    dialog.append(header, layout);

    function renderTex(tex, node, display) {
      node.replaceChildren();
      const value = tex.trim();
      if (!value) return t("数式を入力してください。", "Enter a formula.");
      if (tex.length > 20000) return t("数式は20,000文字以内で入力してください。", "Use at most 20,000 characters.");
      if (/(?:^|[^\\])(?:\\\\)*\$|^\\[([]|\\[)\]]$/.test(value))
        return t("区切り記号を外してください。", "Remove the math delimiters.");
      if (display === "inline" && /[\r\n]/.test(editExisting ? tex : value))
        return t("インライン数式は1行で入力してください。", "Use one line for inline math.");
      try {
        let blocked = false;
        // KaTeX otherwise substitutes red command text for a denied command without throwing.
        const denyTrust = () => { blocked = true; return false; };
        window.katex.render(value, node, { displayMode: display === "block", trust: denyTrust,
          strict: "error", throwOnError: true, maxExpand: 500, maxSize: 20 });
        const html = node.querySelector(".katex-html");
        if (blocked || !html || (!html.textContent.trim() && !html.querySelector("svg, .frac-line, .rule"))) throw new Error();
      } catch {
        node.replaceChildren();
        return t("数式を表示できません。TeX 記法を確認してください。", "Cannot display this formula. Check the TeX syntax.");
      }
      return "";
    }

    function updateEditor() {
      hint.textContent = mode === "inline"
        ? t("文中に挿入します。前後の $ は自動で付きます。", "Insert within a sentence. The editor adds $ on each side.")
        : t("独立した行に挿入します。上下の $$ は自動で付きます。", "Insert on a separate line. The editor adds $$ above and below.");
      for (const b of modes.children) b.setAttribute("aria-pressed", String(mode === b.dataset.mode));
      const error = renderTex(input.value, preview, mode);
      status.textContent = error;
      input.setAttribute("aria-invalid", String(Boolean(error)));
      submit.disabled = Boolean(error);
      copy.disabled = !input.value.trim();
    }

    function insert(tex, formula) {
      if (renderTex(tex, element("div"), mode)) return;
      // Whitespace next to an inline delimiter would make the updated formula plain Markdown.
      const unchanged = editExisting && mode === originalMode && tex === originalInput;
      const value = unchanged ? options.editSource : editExisting && mode === "block" ? tex : tex.trim();
      // The editor cannot regain focus while a modal dialog makes the document inert.
      if (typeof dialog.close === "function" && dialog.open) dialog.close();
      let accepted;
      try {
        accepted = options.onInsert(value, mode) !== false;
      } catch {
        accepted = false;
      }
      if (!accepted) {
        if (typeof dialog.showModal === "function") dialog.showModal();
        status.textContent = editExisting ? t("数式を更新できませんでした。", "Could not update the formula.")
          : t("数式を挿入できませんでした。", "Could not insert the formula.");
        input.focus();
        return;
      }
      if (formula) {
        recent = [formula.id, ...recent.filter(id => id !== formula.id)].slice(0, 20);
        save("recent", recent);
      }
      inserted = true;
      close();
    }

    function select(formula) {
      selected = formula;
      name.textContent = formula ? formula[ja ? "ja" : "en"] : "";
      input.value = formula ? formula.tex : "";
      updateEditor();
    }
    function normalize(s) {
      return s.normalize("NFKC").toLowerCase().replace(/[ァ-ヶ]/g,
        ch => String.fromCharCode(ch.charCodeAt(0) - 0x60));
    }
    const commandSymbols = {
      sqrt: "√", sum: "∑", prod: "∏", int: "∫", iint: "∬", oint: "∮", partial: "∂", nabla: "∇",
      pm: "±", times: "×", div: "÷", ne: "≠", le: "≤", ge: "≥", approx: "≈", propto: "∝",
      in: "∈", subseteq: "⊆", cup: "∪", cap: "∩", land: "∧", lor: "∨", implies: "⇒", forall: "∀",
      infty: "∞", varnothing: "∅", ldots: "…", to: "→", alpha: "α", beta: "β", gamma: "γ", Gamma: "Γ",
      Delta: "Δ", theta: "θ", lambda: "λ", pi: "π", sigma: "σ"
    };
    const searchIndex = new Map(catalog.map(f => {
      const names = [f.ja, f.en, f.reading, f.id, f.tex].map(normalize);
      const commands = f.tex.match(/\\[a-zA-Z]+/g) || [];
      const symbols = commands.map(command => commandSymbols[command.slice(1)]).filter(Boolean);
      const aliases = [f.keywords, f.unicode, f.symbol, ...symbols].filter(Boolean).join(" ").split(/\s+/);
      return [f, {
        names, aliases, commands,
        text: [...names, normalize(aliases.join(" "))].join(" ")
      }];
    }));
    function relevance(f, query, normalizedQuery, words) {
      const entry = searchIndex.get(f);
      if (!words.every(word => entry.text.includes(word))) return -1;
      if (query === f.tex || "\\" + query === f.tex) return 7;
      if (f.tex.startsWith("\\") && query === commandSymbols[f.tex.slice(1)]) return 7;
      if (entry.commands.includes(query)) return 6;
      if (entry.names.includes(normalizedQuery) || entry.aliases.includes(query)) return 5;
      if (entry.commands.includes("\\" + query)) return 4;
      return entry.names.some(name => name.startsWith(normalizedQuery)) ? 2 : 1;
    }
    const cardCache = new Map();
    function createCard(f) {
      const card = element("article", "pmg-card");
      card.dataset.formula = f.id;
      const top = element("div", "pmg-card-top");
      const title = f[ja ? "ja" : "en"];
      const star = button("", "favorite", "pmg-star");
      star.setAttribute("aria-label", title + " · " + categories.favorites);
      top.append(element("h4", "", title), star);
      const sample = element("div", "pmg-sample");
      const error = renderTex(f.tex, sample, mode);
      if (error) sample.textContent = error;
      const buttons = element("div", "pmg-card-actions");
      const edit = button(t("2. 編集", "2. Edit"), "edit");
      const add = button(t("3. 挿入", "3. Insert"), "insert");
      add.disabled = Boolean(error);
      buttons.append(edit, add);
      card.append(top, sample, element("code", "pmg-code", f.tex), buttons);
      return card;
    }
    const pageSize = 24;
    let limit = pageSize;
    let visible = [];
    const more = button(t("さらに表示", "Show more"), "show-more", "pmg-more");
    function refresh() {
      for (const b of filters.querySelectorAll("[data-category]")) b.setAttribute("aria-pressed", String(b.dataset.category === category));
      const chosenCategory = categoryList.querySelector('[aria-pressed="true"]');
      categorySummary.textContent = chosenCategory ? categoryLabel + " · " + categories[category] : categoryLabel;
      const query = search.value.trim();
      const normalizedQuery = normalize(query);
      const words = normalizedQuery.split(/\s+/);
      const pool = category === "recent" ? recent.map(id => catalog.find(f => f.id === id)) : catalog;
      visible = pool.filter(f => {
        if (category === "favorites" && !favorites.includes(f.id)) return false;
        return ["all", "favorites", "recent", f.category].includes(category);
      });
      if (query) {
        visible = visible.map(f => ({ f, score: relevance(f, query, normalizedQuery, words) }))
          .filter(match => match.score >= 0).sort((a, b) => b.score - a.score).map(match => match.f);
      }
      cards.replaceChildren();
      renderPage(0);
    }
    function renderPage(start) {
      const total = visible.length;
      count.textContent = ja ? total + " 件" : total + (total === 1 ? " formula" : " formulas");
      if (limit < total) count.textContent += t("（" + limit + " 件表示）", " (" + limit + " shown)");
      const fragment = document.createDocumentFragment();
      for (const f of visible.slice(start, limit)) {
        const cacheKey = mode + "/" + f.id;
        if (!cardCache.has(cacheKey)) cardCache.set(cacheKey, createCard(f));
        const card = cardCache.get(cacheKey);
        card.classList.toggle("pmg-selected", selected === f);
        const star = card.querySelector(".pmg-star");
        const favorite = favorites.includes(f.id);
        star.textContent = favorite ? "★" : "☆";
        star.setAttribute("aria-pressed", String(favorite));
        fragment.append(card);
      }
      if (!total) fragment.append(element("p", "pmg-empty", t("該当する数式はありません。", "No matching formulas.")));
      if (limit < total) fragment.append(more);
      cards.append(fragment);
    }
    function resetResults() {
      limit = pageSize;
      refresh();
      cards.scrollTop = 0;
    }
    cards.addEventListener("click", event => {
      const b = event.target.closest("button");
      if (!b) return;
      if (b === more) {
        const firstNew = limit;
        limit += pageSize;
        more.remove();
        renderPage(firstNew);
        cards.children[firstNew].querySelector(".pmg-star").focus();
        return;
      }
      const f = catalog.find(item => item.id === b.closest("article").dataset.formula);
      if (b.dataset.action === "insert") return insert(f.tex, f);
      if (b.dataset.action === "edit") {
        select(f);
        for (const card of cards.children) card.classList.toggle("pmg-selected", card.dataset.formula === f.id);
        input.focus();
        return;
      }
      const index = favorites.indexOf(f.id);
      if (index < 0) favorites.push(f.id);
      else favorites.splice(index, 1);
      save("favorites", favorites);
      refresh();
      const card = [...cards.children].find(c => c.dataset.formula === f.id);
      (card?.querySelector(".pmg-star") || filters.querySelector('[aria-pressed="true"]')).focus();
    });
    modes.addEventListener("click", e => {
      if (!e.target.dataset.mode) return;
      mode = e.target.dataset.mode;
      updateEditor();
      if (!editExisting) refresh();
    });
    filters.addEventListener("click", e => {
      if (!e.target.dataset.category) return;
      category = e.target.dataset.category;
      categoryPicker.open = false;
      resetResults();
      if (categoryList.contains(e.target)) categorySummary.focus();
    });
    search.addEventListener("input", resetResults);
    input.addEventListener("input", updateEditor);
    copy.addEventListener("click", async () => {
      try {
        if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(editExisting ? input.value : input.value.trim());
        else {
          input.focus();
          input.select();
          if (!document.execCommand("copy")) throw new Error();
        }
        status.textContent = t("コピーしました。", "Copied.");
      } catch { status.textContent = t("TeX を選択してコピーしてください。", "Select the TeX and copy it."); }
    });
    submit.addEventListener("click", () => insert(input.value, selected));
    function finish() {
      if (closed) return;
      closed = true;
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
    if (editExisting) {
      input.value = options.editSource;
      updateEditor();
    } else {
      select(selected);
      refresh();
    }
    const originalInput = input.value;
    document.body.append(dialog);
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    (editExisting ? input : search).focus();
    return true;
  }

  window.PonkotsuMathGuide = { open };
})();
