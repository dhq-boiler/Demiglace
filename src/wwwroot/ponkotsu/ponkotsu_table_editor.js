(() => {
  "use strict";

  const labels = {
    en: {
      copyExcel: "Copy for Excel", copied: "Table copied.", copyFailed: "Could not copy the table. Check clipboard permissions.",
      title: "Edit table", header: "Header", row: n => "Row " + n, column: n => "Column " + n,
      grip: (name, row) => "Move " + name + (row ? " (Up/Down arrows)" : " (Left/Right arrows)"),
      moved: (from, to) => from + " moved to " + to,
      alignment: "Alignment", choices: ["Default", "Left", "Center", "Right"],
      above: "Insert row above", below: "Insert row below", deleteRow: "Delete this row",
      left: "Insert column to the left", right: "Insert column to the right", deleteColumn: "Delete this column",
      addRow: "Append row", removeRow: "Remove last row", addColumn: "Append column",
      removeColumn: "Remove last column", reset: "Restore original", cancel: "Cancel", update: "Update table",
      confirm: name => "Delete " + name + " and its contents?", rejected: "The table could not be updated. Your edits are still here."
    },
    ja: {
      copyExcel: "Excel用にコピー", copied: "表をコピーしました。", copyFailed: "表をコピーできませんでした。クリップボードの権限を確認してください。",
      title: "表を編集", header: "見出し", row: n => n + "行目", column: n => n + "列目",
      grip: (name, row) => name + "を移動（" + (row ? "上下" : "左右") + "矢印キー）",
      moved: (from, to) => from + "を" + to + "に移動しました",
      alignment: "列の配置", choices: ["指定なし", "左揃え", "中央揃え", "右揃え"],
      above: "上に挿入", below: "下に挿入", deleteRow: "この行を削除",
      left: "左に挿入", right: "右に挿入", deleteColumn: "この列を削除",
      addRow: "末尾に行を追加", removeRow: "末尾の行を削除", addColumn: "末尾に列を追加",
      removeColumn: "末尾の列を削除", reset: "編集前に戻す", cancel: "取消", update: "表を更新",
      confirm: name => name + "とその内容を削除しますか？",
      rejected: "表を更新できませんでした。編集中の内容は保持されています。"
    }
  };

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  const maxClipboardLength = 1024 * 1024;
  const maxPasteCells = 10000;

  function rectangularRows(rows) {
    const width = rows.reduce((max, row) => Math.max(max, row.length), 0);
    const size = rows.length * width;
    if (size < 2 || size > maxPasteCells) return null;
    for (const row of rows) {
      while (row.length < width) row.push("");
    }
    return rows;
  }

  function textRows(text) {
    const source = text.replace(/\r\n?/g, "\n");
    const rows = [];
    let row = [];
    let value = "";
    let quoted = false;
    let fieldStart = true;
    let count = 0;
    for (let i = 0; i < source.length; i++) {
      const ch = source[i];
      if (quoted && ch === '"') {
        if (source[i + 1] === '"') {
          value += '"';
          i++;
        } else {
          quoted = false;
        }
      } else if (fieldStart && ch === '"') {
        quoted = true;
        fieldStart = false;
      } else if (!quoted && (ch === "\t" || ch === "\n")) {
        if (++count > maxPasteCells) return null;
        row.push(value);
        value = "";
        fieldStart = true;
        if (ch === "\n") {
          rows.push(row);
          row = [];
        }
      } else {
        value += ch === "\t" || ch === "\n" ? " " : ch;
        fieldStart = false;
      }
    }
    if (quoted) return null;
    if (row.length || !source.endsWith("\n")) {
      row.push(value);
      rows.push(row);
    }
    return rectangularRows(rows);
  }

  function htmlRows(html) {
    if (html.length > maxClipboardLength || !/<table[\s>]/i.test(html)) return null;
    const template = element("template");
    template.innerHTML = html;
    const table = template.content.querySelector("table");
    if (!table || table.rows.length > maxPasteCells) return null;
    const rows = [];
    let count = 0;
    for (const tr of table.rows) {
      // Excel adds a hidden sizing row for clients that ignore column widths.
      if (tr.hidden || tr.style.display === "none") continue;
      count += tr.cells.length;
      if (count > maxPasteCells) return null;
      const row = [];
      for (const cell of tr.cells) {
        for (const node of cell.querySelectorAll("script, style")) node.remove();
        for (const br of cell.querySelectorAll("br")) br.replaceWith("\n");
        row.push(cell.textContent.replace(/[ \t]*[\r\n]+[ \t]*/g, " ").replace(/\t/g, " "));
      }
      rows.push(row);
    }
    return rectangularRows(rows);
  }

  function clipboardRows(clipboardData, inGrid = false) {
    if (!clipboardData?.getData) return null;
    const tsv = clipboardData.getData("text/tab-separated-values");
    const text = tsv || clipboardData.getData("text/plain") || "";
    if (text.length > maxClipboardLength) return null;
    if (tsv || text.includes("\t") || (inGrid && /[\r\n]/.test(text))) {
      const rows = textRows(text);
      if (rows && (tsv || inGrid || rows[0].length > 1)) return rows;
    }
    const html = htmlRows(clipboardData.getData("text/html") || "");
    if (html && html[0].length === 1 && /[\r\n]/.test(text)) {
      const rows = textRows(text);
      if (rows?.length === html.length && rows[0].length === 1) return rows;
    }
    return html;
  }

  function excelCellValue(markdown) {
    // Code spans and escaped punctuation must survive the formatting replacements.
    const literals = [];
    let prefix = "\u0001";
    while (markdown.includes(prefix)) prefix += "\u0001";
    function protect(value) {
      return prefix + literals.push(value) + "\u0002";
    }
    const text = markdown
      .replace(/\\([\\|*_[\]~!=$<\x60])|(\x60+)(?!\x60)(.+?)\2(?!\x60)/g,
        (_, escaped, ticks, code) => protect(escaped ?? code.replace(/\\([\\|])/g, "$1")))
      .replace(/!?\[([^\]]*)\]\((?:[^()\n]|\([^()\n]*\))*\)/g, "$1")
      .replace(/\*{3}([^*\n]+)\*{3}/g, "$1")
      .replace(/\*\*([^*\n]+)\*\*/g, "$1")
      .replace(/\*([^*\n]+)\*/g, "$1")
      .replace(/(?<![\w_])(_{1,2})([^_\n]+)\1(?![\w_])/g, "$2")
      .replace(/~~([^~\n]+)~~/g, "$1")
      .replace(/==([^=\n]+)==/g, "$1")
      .replace(new RegExp(prefix + "(\\d+)\u0002", "g"), (_, index) => literals[index - 1]);
    if (/^[\s\u0000-\u001f]*[=+@-]/.test(text) &&
        !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text.trim())) return "'" + text;
    return text;
  }

  async function copyForExcel(rows, button, lang, range) {
    const t = labels[lang] || labels.en;
    let feedback = button.nextElementSibling;
    if (!feedback?.classList.contains("pte-copy-status")) {
      feedback = element("span");
      feedback.className = "pte-copy-status";
      feedback.setAttribute("role", "status");
      button.after(feedback);
    }
    feedback.textContent = "";
    try {
      const selected = range ? rows.slice(range.top, range.bottom + 1)
        .map(row => row.slice(range.left, range.right + 1)) : rows;
      const values = selected.map(row => row.map(excelCellValue));
      const plain = values.map(row => row.map(value =>
        /["\t\r\n]/.test(value) ? '"' + value.replace(/"/g, '""') + '"' : value
      ).join("\t")).join("\r\n");
      const clipboard = navigator.clipboard;
      const Item = window.ClipboardItem;
      if (clipboard?.write && Item && (!Item.supports || Item.supports("text/html"))) {
        const table = element("table");
        values.forEach((row, index) => {
          const tr = table.insertRow();
          row.forEach(value => {
            const cell = element(index === 0 && (!range || range.top === 0) ? "th" : "td", value);
            cell.setAttribute("style", "mso-number-format:'\\@'");
            tr.append(cell);
          });
        });
        try {
          await clipboard.write([new Item({
            "text/plain": new Blob([plain], { type: "text/plain" }),
            "text/html": new Blob([table.outerHTML], { type: "text/html" })
          })]);
        } catch (error) {
          if (error.name !== "NotSupportedError" && error.name !== "DataError") throw error;
          await clipboard.writeText(plain);
        }
      } else {
        await clipboard.writeText(plain);
      }
      feedback.textContent = t.copied;
      return true;
    } catch {
      feedback.textContent = t.copyFailed;
      return false;
    }
  }

  function open({ lang, rows, alignments = [], onUpdate, onCancel }) {
    if (document.querySelector("dialog.ponkotsu-table-editor[open]")) return false;
    const t = labels[lang] || labels.en;
    const width = rows.reduce((max, row) => Math.max(max, row.length), Math.max(1, alignments.length));
    const original = (rows.length ? rows : [[]]).map(row =>
      Array.from({ length: width }, (_, column) => row[column] ?? ""));
    const originalAlign = Array.from({ length: width }, (_, column) => alignments[column] || "");
    let cells = original.map(row => row.slice());
    let align = originalAlign.slice();
    let rowOrigins = original.map((_, index) => index);
    let columnOrigins = originalAlign.map((_, index) => index);
    const opener = document.activeElement;
    const dialog = element("dialog");
    dialog.className = "ponkotsu-table-editor";
    dialog.lang = lang === "ja" ? "ja" : "en";
    const title = element("h2", t.title);
    title.id = "ponkotsu-table-editor-title";
    dialog.setAttribute("aria-labelledby", title.id);
    const actions = element("div");
    actions.className = "pte-actions";
    const viewport = element("div");
    viewport.className = "pte-grid";
    const table = element("table");
    table.setAttribute("aria-label", t.title);
    viewport.append(table);
    const notice = element("p");
    notice.setAttribute("role", "alert");
    const status = element("div");
    status.className = "pte-status";
    status.setAttribute("aria-live", "polite");
    const footer = element("footer");
    dialog.append(title, actions, viewport, notice, status, footer);

    function button(parent, action, label, run) {
      const control = element("button", label);
      control.type = "button";
      control.dataset.action = action;
      control.addEventListener("click", run);
      parent.append(control);
      return control;
    }

    function insertRow(index) {
      cells.splice(index, 0, Array(align.length).fill(""));
      rowOrigins.splice(index, 0, null);
      render(index, 0);
    }

    function deleteRow(index) {
      if (index === 0 || (cells[index].some(Boolean) && !window.confirm(t.confirm(t.row(index))))) return;
      cells.splice(index, 1);
      rowOrigins.splice(index, 1);
      render(Math.min(index, cells.length - 1), 0);
    }

    function insertColumn(index) {
      cells.forEach(row => row.splice(index, 0, ""));
      align.splice(index, 0, "");
      columnOrigins.splice(index, 0, null);
      render(0, index);
    }

    function deleteColumn(index) {
      if (align.length === 1) return;
      if ((align[index] || cells.some(row => row[index])) && !window.confirm(t.confirm(t.column(index + 1)))) return;
      cells.forEach(row => row.splice(index, 1));
      align.splice(index, 1);
      columnOrigins.splice(index, 1);
      render(0, Math.min(index, align.length - 1));
    }

    button(actions, "add-row", t.addRow, () => insertRow(cells.length));
    const removeRow = button(actions, "remove-row", t.removeRow, () => deleteRow(cells.length - 1));
    button(actions, "add-column", t.addColumn, () => insertColumn(align.length));
    const removeColumn = button(actions, "remove-column", t.removeColumn, () => deleteColumn(align.length - 1));
    const copyGroup = element("div");
    copyGroup.className = "pte-copy-group";
    actions.after(copyGroup);
    const copyButton = button(copyGroup, "copy-excel", t.copyExcel, () => copyForExcel(cells, copyButton, lang));
    let rangeController;

    const menu = element("div");
    menu.className = "pte-menu";
    menu.id = "ponkotsu-table-actions";
    menu.setAttribute("role", "menu");
    menu.hidden = true;
    dialog.append(menu);
    let trigger;

    function hideMenu(restoreFocus = false) {
      if (!trigger) return;
      const previous = trigger;
      trigger = null;
      previous.setAttribute("aria-expanded", "false");
      menu.hidden = true;
      if (restoreFocus) previous.focus({ preventScroll: true });
    }

    function positionMenu() {
      if (!trigger) return;
      const anchor = trigger.getBoundingClientRect();
      const grid = viewport.getBoundingClientRect();
      if (anchor.right < grid.left || anchor.left > grid.right || anchor.bottom < grid.top || anchor.top > grid.bottom) {
        hideMenu(true);
        return;
      }
      const margin = 8;
      const left = Math.min(anchor.left, window.innerWidth - menu.offsetWidth - margin);
      const top = anchor.bottom + menu.offsetHeight + margin <= window.innerHeight
        ? anchor.bottom : Math.min(anchor.top - menu.offsetHeight, window.innerHeight - menu.offsetHeight - margin);
      menu.style.left = Math.max(margin, left) + "px";
      menu.style.top = Math.max(margin, top) + "px";
    }

    function menuItem(action, label, run, disabled = false) {
      const item = button(menu, action, label, () => {
        hideMenu(true);
        run();
      });
      item.setAttribute("role", "menuitem");
      item.tabIndex = -1;
      item.disabled = disabled;
    }

    function actionTrigger(heading, action, name, populate) {
      const control = button(heading, action, name, () => {
        const wasOpen = trigger === control;
        hideMenu();
        if (wasOpen) return;
        trigger = control;
        menu.replaceChildren();
        populate();
        menu.setAttribute("aria-label", name);
        control.setAttribute("aria-expanded", "true");
        menu.hidden = false;
        positionMenu();
        if (trigger) menu.querySelector("button:enabled").focus({ preventScroll: true });
      });
      control.setAttribute("aria-haspopup", "menu");
      control.setAttribute("aria-controls", menu.id);
      control.setAttribute("aria-expanded", "false");
      control.addEventListener("keydown", event => {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          control.click();
        }
      });
    }

    dialog.addEventListener("pointerdown", event => {
      if (trigger && !menu.contains(event.target) && !trigger.contains(event.target)) hideMenu();
    });
    dialog.addEventListener("scroll", positionMenu, true);
    window.addEventListener("resize", positionMenu);
    dialog.addEventListener("keydown", event => {
      if (!trigger) return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        hideMenu(true);
      } else if (event.key === "Tab") {
        hideMenu(true);
      } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
        event.preventDefault();
        const items = [...menu.querySelectorAll("button:enabled")];
        const index = items.indexOf(document.activeElement);
        const offset = event.key === "ArrowDown" ? 1 : -1;
        let next = (index + offset + items.length) % items.length;
        if (event.key === "Home") next = 0;
        if (event.key === "End") next = items.length - 1;
        items[next].focus();
      }
    });

    let drag = null;

    function reorder(row, from, to) {
      const lists = row ? [cells, rowOrigins] : [...cells, align, columnOrigins];
      for (const list of lists) {
        const [value] = list.splice(from, 1);
        list.splice(to, 0, value);
      }
      render();
      const heading = row ? table.tBodies[0].rows[to].cells[0] : table.tHead.rows[0].cells[to + 1];
      heading.querySelector(".pte-grip").focus();
      const name = i => row ? t.row(i) : t.column(i + 1);
      status.textContent = t.moved(name(from), name(to));
    }

    function markTarget(to) {
      if (drag.to === to) return;
      for (const cell of drag.marked) cell.removeAttribute("data-drop-edge");
      drag.to = to;
      drag.marked = [];
      const { row, from } = drag;
      if (to === null || to === from) return;
      drag.marked = row ? [...table.tBodies[0].rows[to].cells] : [...table.rows].map(tr => tr.cells[to + 1]);
      const edge = row ? (to < from ? "top" : "bottom") : (to < from ? "left" : "right");
      for (const cell of drag.marked) cell.dataset.dropEdge = edge;
    }

    function finishDrag(commit = false) {
      if (!drag) return;
      const { control, id, row, from, to } = drag;
      markTarget(null);
      cancelAnimationFrame(drag.frame);
      drag = null;
      if (control.hasPointerCapture(id)) control.releasePointerCapture(id);
      if (commit && to !== null && to !== from) reorder(row, from, to);
    }

    function updateTarget(scroll) {
      const { row, from, x, y } = drag;
      const rect = viewport.getBoundingClientRect();
      const left = rect.left + viewport.clientLeft;
      const top = rect.top + viewport.clientTop;
      const right = left + viewport.clientWidth;
      const bottom = top + viewport.clientHeight;
      const corner = table.tHead.rows[0].cells[0].getBoundingClientRect();
      const start = row ? corner.bottom : corner.right;
      const end = row ? bottom : right;
      const point = row ? y : x;
      if (x < left || x >= right || y < top || y >= bottom || point < start) {
        markTarget(null);
        return;
      }
      if (scroll) {
        const near = point - start;
        const far = end - point;
        const distance = Math.min(near, far);
        if (distance < 32) {
          const step = Math.ceil((32 - distance) / 3) * (near < far ? -1 : 1);
          if (row) viewport.scrollTop += step;
          else viewport.scrollLeft += step;
        }
      }
      // A column grip sits to the right of the midpoint, so a leftward drop on it would miss.
      const grip = document.elementFromPoint(x, y)?.closest(".pte-grip");
      if (grip && table.contains(grip) && grip.dataset.action === drag.control.dataset.action) {
        const heading = grip.closest("th");
        markTarget(row ? heading.parentElement.sectionRowIndex : heading.cellIndex - 1);
        return;
      }
      const entries = row ? table.tBodies[0].rows : table.tHead.rows[0].cells;
      const first = entries[1].getBoundingClientRect();
      const last = entries[entries.length - 1].getBoundingClientRect();
      if (point < (row ? first.top : first.left) || point > (row ? last.bottom : last.right)) {
        markTarget(null);
        return;
      }
      let to = from;
      for (let i = 1; i < entries.length; i++) {
        const index = row ? i : i - 1;
        const box = entries[i].getBoundingClientRect();
        const center = row ? (box.top + box.bottom) / 2 : (box.left + box.right) / 2;
        if (index < from && point < center) {
          to = index;
          break;
        }
        if (index > from && point > center) to = index;
      }
      markTarget(to);
    }

    function dragFrame() {
      updateTarget(true);
      drag.frame = requestAnimationFrame(dragFrame);
    }

    function addGrip(heading, row, from, name) {
      const control = element("button");
      control.type = "button";
      control.className = "pte-grip";
      control.dataset.action = row ? "drag-row" : "drag-column";
      control.title = t.grip(name, row);
      control.setAttribute("aria-label", control.title);
      control.disabled = row ? cells.length <= 2 : align.length <= 1;
      heading.append(control);
      control.addEventListener("keydown", event => {
        if (drag || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        const keys = row ? ["ArrowUp", "ArrowDown"] : ["ArrowLeft", "ArrowRight"];
        if (!keys.includes(event.key)) return;
        event.preventDefault();
        const to = from + (event.key === keys[0] ? -1 : 1);
        if (to >= (row ? 1 : 0) && to < (row ? cells.length : align.length)) reorder(row, from, to);
      });
      control.addEventListener("pointerdown", event => {
        if (drag || !event.isPrimary || event.button !== 0) return;
        hideMenu();
        control.setPointerCapture(event.pointerId);
        drag = { control, row, from, id: event.pointerId, startX: event.clientX, startY: event.clientY,
          x: event.clientX, y: event.clientY, frame: 0, marked: [], to: null, active: false };
      });
    }

    dialog.addEventListener("pointermove", event => {
      if (drag?.id !== event.pointerId) return;
      drag.x = event.clientX;
      drag.y = event.clientY;
      if (!drag.active && Math.hypot(drag.x - drag.startX, drag.y - drag.startY) >= 5) {
        drag.active = true;
        drag.frame = requestAnimationFrame(dragFrame);
      }
      if (drag.active) updateTarget(false);
    });
    dialog.addEventListener("pointerup", event => {
      if (drag?.id !== event.pointerId) return;
      if (drag.active) {
        drag.x = event.clientX;
        drag.y = event.clientY;
        updateTarget(false);
      }
      finishDrag(true);
    });
    for (const type of ["pointercancel", "lostpointercapture"]) {
      dialog.addEventListener(type, event => {
        if (drag?.id === event.pointerId) finishDrag();
      });
    }
    dialog.addEventListener("keydown", event => {
      if (drag && event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        finishDrag();
      }
    }, true);

    function pasteCells(event, index, column) {
      const rows = clipboardRows(event.clipboardData, true);
      if (!rows) return;
      const width = Math.max(align.length, column + rows[0].length);
      const height = Math.max(cells.length, index + rows.length);
      if (width * height > maxPasteCells) return;
      event.preventDefault();
      event.stopPropagation();
      while (align.length < width) {
        align.push("");
        columnOrigins.push(null);
      }
      for (const row of cells) {
        while (row.length < width) row.push("");
      }
      while (cells.length < height) {
        cells.push(Array(width).fill(""));
        rowOrigins.push(null);
      }
      rows.forEach((row, offset) => {
        row.forEach((value, col) => { cells[index + offset][column + col] = value; });
      });
      render(index, column);
    }

    function render(focusRow, focusColumn) {
      rangeController?.reset();
      hideMenu();
      finishDrag();
      table.replaceChildren();
      const top = table.createTHead().insertRow();
      top.append(element("td", t.alignment));
      align.forEach((value, column) => {
        const heading = element("th");
        heading.scope = "col";
        actionTrigger(heading, "column-actions", t.column(column + 1), () => {
          menuItem("insert-column-left", t.left, () => insertColumn(column));
          menuItem("insert-column-right", t.right, () => insertColumn(column + 1));
          menuItem("delete-column", t.deleteColumn, () => deleteColumn(column), align.length === 1);
        });
        addGrip(heading, false, column, t.column(column + 1));
        const select = element("select");
        select.setAttribute("aria-label", t.column(column + 1) + " · " + t.alignment);
        ["", "left", "center", "right"].forEach((choice, index) => {
          const option = element("option", t.choices[index]);
          option.value = choice;
          select.append(option);
        });
        select.value = value;
        select.addEventListener("change", () => { align[column] = select.value; });
        heading.append(select);
        top.append(heading);
      });
      const body = table.createTBody();
      cells.forEach((row, index) => {
        const tr = body.insertRow();
        const name = index === 0 ? t.header : t.row(index);
        const heading = element("th");
        heading.scope = "row";
        actionTrigger(heading, "row-actions", name, () => {
          if (index > 0) menuItem("insert-row-above", t.above, () => insertRow(index));
          menuItem("insert-row-below", t.below, () => insertRow(index + 1));
          if (index > 0) menuItem("delete-row", t.deleteRow, () => deleteRow(index));
        });
        if (index > 0) addGrip(heading, true, index, name);
        tr.append(heading);
        row.forEach((value, column) => {
          const input = element("input");
          input.type = "text";
          input.value = value;
          input.setAttribute("aria-label", name + " · " + t.column(column + 1));
          input.addEventListener("input", () => { row[column] = input.value; });
          input.addEventListener("paste", event => pasteCells(event, index, column));
          tr.insertCell().append(input);
        });
      });
      removeColumn.disabled = align.length <= 1;
      removeRow.disabled = cells.length <= 1;
      if (focusRow !== undefined) body.rows[focusRow].cells[focusColumn + 1].firstChild.focus();
    }

    function close() {
      rangeController?.destroy();
      finishDrag();
      window.removeEventListener("resize", positionMenu);
      if (typeof dialog.close === "function") dialog.close();
      dialog.remove();
      if (opener?.isConnected && (document.activeElement === document.body || dialog.contains(document.activeElement))) opener.focus();
    }

    function cancel() {
      close();
      onCancel?.();
    }

    button(footer, "reset", t.reset, () => {
      cells = original.map(row => row.slice());
      align = originalAlign.slice();
      rowOrigins = original.map((_, index) => index);
      columnOrigins = originalAlign.map((_, index) => index);
      notice.textContent = "";
      render(0, 0);
    });
    button(footer, "cancel", t.cancel, cancel);
    button(footer, "update", t.update, () => {
      if (onUpdate(cells.map(row => row.slice()), align.slice(), {
        rowOrigins: rowOrigins.slice(), columnOrigins: columnOrigins.slice()
      }) === false) {
        notice.textContent = t.rejected;
        return;
      }
      close();
    });
    dialog.addEventListener("cancel", event => {
      event.preventDefault();
      if (drag) finishDrag();
      else if (trigger) hideMenu(true);
      else cancel();
    });
    document.body.append(dialog);
    render();
    rangeController = window.PonkotsuTableRange?.attach({
      table, copyButton, lang: dialog.lang, onCopy: range => copyForExcel(cells, copyButton, lang, range),
      onClear({ top, bottom, left, right }) {
        for (let row = top; row <= bottom; row++) {
          const rowCells = table.tBodies[0].rows[row].cells;
          for (let col = left; col <= right; col++) {
            cells[row][col] = "";
            rowCells[col + 1].firstElementChild.value = "";
          }
        }
      }
    });
    if (typeof dialog.showModal === "function") dialog.showModal();
    else {
      dialog.open = true;
      dialog.addEventListener("keydown", event => {
        if (event.key === "Escape" && !event.defaultPrevented) cancel();
      });
    }
    table.querySelector("input").focus();
    return true;
  }

  window.PonkotsuTableEditor = { open, clipboardRows, copyForExcel };
})();
