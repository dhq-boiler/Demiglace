(() => {
  "use strict";

  function attach({ table, copyButton, lang, onCopy, onClear }) {
    const doc = table.ownerDocument;
    const win = doc.defaultView;
    const editor = table.closest(".pte-grid, .ponkotsu-table-editor");
    const ja = lang === "ja";
    const toggle = doc.createElement("button");
    toggle.type = "button";
    toggle.dataset.action = "select-range";
    toggle.textContent = ja ? "範囲選択" : "Select range";
    toggle.setAttribute("aria-pressed", "false");
    const status = doc.createElement("span");
    status.className = "pte-range-status";
    status.setAttribute("role", "status");
    copyButton.before(toggle);
    copyButton.parentNode.append(status);

    const listeners = new win.AbortController();
    let active = false;
    let rows = [];
    let positions = new Map();
    let inertChildren = [];
    let selected = new Set();
    let anchor, end, bounds, drag, frame, focusCell, previousTabIndex, previousLabel;
    let touchEndPending = false;
    let copyLabel, copyDisabled, scrollAreas;

    function listen(node, type, handler) {
      node.addEventListener(type, handler, { capture: true, signal: listeners.signal });
    }

    function restoreFocusCell() {
      if (!focusCell) return;
      if (previousTabIndex === null) focusCell.removeAttribute("tabindex");
      else focusCell.setAttribute("tabindex", previousTabIndex);
      if (previousLabel === null) focusCell.removeAttribute("aria-label");
      else focusCell.setAttribute("aria-label", previousLabel);
      focusCell = null;
    }

    function updateFocusLabel() {
      const { row, col } = positions.get(focusCell);
      const value = previousLabel || (focusCell.querySelector("input")?.value ?? focusCell.textContent);
      const location = ja ? (row + 1) + "行 " + (col + 1) + "列" :
        "Row " + (row + 1) + ", column " + (col + 1);
      focusCell.setAttribute("aria-label", value ? location + ", " + value : location);
    }

    function focus(cell, scroll = false) {
      if (!cell) return;
      if (focusCell !== cell) {
        restoreFocusCell();
        focusCell = cell;
        previousTabIndex = cell.getAttribute("tabindex");
        previousLabel = cell.getAttribute("aria-label");
        updateFocusLabel();
        cell.tabIndex = 0;
      }
      cell.focus({ preventScroll: true });
      if (scroll) cell.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    }

    function select(point, extend) {
      if (!extend || !anchor) anchor = point;
      if (extend && bounds && point === end) return;
      end = point;
      bounds = {
        top: Math.min(anchor.row, end.row), bottom: Math.max(anchor.row, end.row),
        left: Math.min(anchor.col, end.col), right: Math.max(anchor.col, end.col)
      };
      const next = new Set();
      for (let r = bounds.top; r <= bounds.bottom; r++) {
        for (const cell of rows[r].slice(bounds.left, bounds.right + 1)) {
          next.add(cell);
          if (!selected.has(cell)) cell.setAttribute("data-range-selected", "");
        }
      }
      for (const cell of selected) {
        if (!next.has(cell)) cell.removeAttribute("data-range-selected");
      }
      selected = next;
      describeRange(false);
      copyButton.disabled = copyDisabled;
    }

    function describeRange(cleared) {
      const height = bounds.bottom - bounds.top + 1;
      const width = bounds.right - bounds.left + 1;
      const size = ja ? height + "行 × " + width + "列" :
        height + (height === 1 ? " row" : " rows") + " × " + width + (width === 1 ? " column" : " columns");
      if (!onClear) status.textContent = size;
      else if (cleared) status.textContent = size + (ja ? " の内容を消去しました" : " cleared");
      else status.textContent = size + (ja ? " ｜ Delete で内容を消去" : " · Delete to clear");
    }

    function position(target) {
      return positions.get(target?.closest?.("td, th"));
    }

    function stopDrag() {
      const pointer = drag?.id;
      drag = null;
      if (pointer != null && table.hasPointerCapture?.(pointer)) table.releasePointerCapture(pointer);
      if (frame != null) win.cancelAnimationFrame(frame);
      frame = null;
    }

    function reset() {
      if (!active) return;
      active = false;
      stopDrag();
      table.removeAttribute("data-range-active");
      toggle.setAttribute("aria-pressed", "false");
      copyButton.textContent = copyLabel;
      copyButton.disabled = copyDisabled;
      status.textContent = "";
      status.style.minHeight = "";
      copyButton.parentElement.querySelector(".pte-copy-status")?.replaceChildren();
      for (const cell of selected) cell.removeAttribute("data-range-selected");
      for (const node of inertChildren) node.removeAttribute("inert");
      restoreFocusCell();
      selected.clear();
      positions.clear();
      rows = [];
      inertChildren = [];
      touchEndPending = false;
      anchor = end = bounds = null;
    }

    function activate() {
      active = true;
      copyLabel = copyButton.textContent;
      copyDisabled = copyButton.disabled;
      copyButton.disabled = true;
      copyButton.textContent = ja ? "選択範囲をコピー" : "Copy selected range";
      copyButton.parentElement.querySelector(".pte-copy-status")?.replaceChildren();
      table.setAttribute("data-range-active", "");
      toggle.setAttribute("aria-pressed", "true");
      status.textContent = ja ? "ドラッグ・対角の2点をタップ・Shift＋矢印" :
        "Drag, tap opposite corners or use Shift + arrows.";
      if (onClear) status.textContent += ja ? "。Deleteキーで選択したセルの内容を消去。" :
        " Press Delete to clear the selected cells.";
      // A shorter selection count must not shift the cells under the pointer.
      status.style.minHeight = status.getBoundingClientRect().height + "px";
      const eligible = editor ? [...table.tBodies].flatMap(body => [...body.rows]) : [...table.rows];
      rows = eligible.map(tr => [...tr.cells].filter(cell => !editor || cell.tagName === "TD"));
      rows.forEach((row, r) => row.forEach((cell, col) => {
        positions.set(cell, { row: r, col });
        for (const child of cell.querySelectorAll("input, textarea, select, button, a[href], [contenteditable], [tabindex]")) {
          if (!child.hasAttribute("inert")) {
            child.setAttribute("inert", "");
            inertChildren.push(child);
          }
        }
      }));
      scrollAreas = [];
      for (let el = table.parentElement; el; el = el.parentElement) {
        const style = win.getComputedStyle(el);
        if (/(auto|scroll)/.test(style.overflow + style.overflowX + style.overflowY)) scrollAreas.push(el);
      }
      if (doc.scrollingElement && !scrollAreas.includes(doc.scrollingElement)) scrollAreas.push(doc.scrollingElement);
      focus(rows[0]?.[0]);
    }

    function consume(event) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }

    function track(x, y, target) {
      const point = position(doc.elementFromPoint?.(x, y)) || position(target);
      if (point) select(point, true);
    }

    function edgeStep(value, low, high) {
      if (low >= high) return 0;
      const margin = Math.min(32, (high - low) / 3);
      if (value < low + margin) return -Math.min(20, Math.ceil((low + margin - value) / 2));
      if (value > high - margin) return Math.min(20, Math.ceil((value - high + margin) / 2));
      return 0;
    }

    function autoScroll() {
      frame = null;
      if (!drag || !table.isConnected) return;
      let movedX = false, movedY = false;
      for (const el of scrollAreas) {
        const page = el === doc.scrollingElement;
        const rect = page ? { left: 0, right: win.innerWidth, top: 0, bottom: win.innerHeight } : el.getBoundingClientRect();
        const x = el.scrollLeft, y = el.scrollTop;
        if (!movedX && el.scrollWidth > el.clientWidth) el.scrollLeft += edgeStep(drag.x, Math.max(0, rect.left), Math.min(win.innerWidth, rect.right));
        if (!movedY && el.scrollHeight > el.clientHeight) el.scrollTop += edgeStep(drag.y, Math.max(0, rect.top), Math.min(win.innerHeight, rect.bottom));
        movedX ||= el.scrollLeft !== x;
        movedY ||= el.scrollTop !== y;
      }
      if (movedX || movedY) {
        const rect = table.getBoundingClientRect();
        const clip = table.parentElement.getBoundingClientRect();
        const header = editor && table.tHead?.getBoundingClientRect();
        const gutter = editor && table.tBodies[0]?.rows[0]?.cells[0]?.getBoundingClientRect();
        track(Math.max(1, rect.left + 1, clip.left + 1, (gutter?.right ?? 0) + 1,
          Math.min(drag.x, rect.right - 1, clip.right - 1, win.innerWidth - 1)),
          Math.max(1, rect.top + 1, clip.top + 1, (header?.bottom ?? 0) + 1,
            Math.min(drag.y, rect.bottom - 1, clip.bottom - 1, win.innerHeight - 1)));
        frame = win.requestAnimationFrame(autoScroll);
      }
    }

    listen(toggle, "click", () => active ? reset() : activate());
    listen(copyButton, "click", event => {
      if (!active) return;
      consume(event);
      if (bounds && !copyButton.disabled) onCopy({ ...bounds });
    });
    listen(table, "pointerdown", event => {
      const point = position(event.target);
      if (!point || event.button > 0 || drag) return;
      consume(event);
      const touch = event.pointerType === "touch";
      select(point, event.shiftKey || (touch && touchEndPending));
      touchEndPending = touch && !touchEndPending;
      focus(rows[point.row][point.col]);
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY, start: point };
      if (event.pointerId != null) table.setPointerCapture?.(event.pointerId);
    });
    listen(table, "pointermove", event => {
      if (!drag || drag.id !== event.pointerId) return;
      consume(event);
      drag.x = event.clientX;
      drag.y = event.clientY;
      track(drag.x, drag.y, event.target);
      if (end !== drag.start) touchEndPending = false;
      if (frame == null && win.requestAnimationFrame) frame = win.requestAnimationFrame(autoScroll);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
      listen(table, type, event => {
        if (!drag || drag.id !== event.pointerId) return;
        if (type === "pointerup") {
          track(event.clientX, event.clientY, event.target);
          focus(rows[end.row][end.col]);
        }
        stopDrag();
      });
    }
    listen(table, "click", event => {
      const point = position(event.target);
      if (!point) return;
      consume(event);
      if (event.detail === 0) {
        select(point, event.shiftKey);
        focus(rows[point.row][point.col]);
      }
    });

    function keydown(event) {
      if (!active) return;
      if (event.key === "Escape") {
        consume(event);
        reset();
        toggle.focus();
        return;
      }
      const current = position(event.target);
      if (!current && event.target !== toggle && event.target !== copyButton) return;
      if (event.key === "Delete" && onClear && bounds && event.target === doc.activeElement &&
          (positions.has(event.target) || event.target === toggle || event.target === copyButton) &&
          !event.isComposing && event.keyCode !== 229 &&
          !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        consume(event);
        onClear({ ...bounds });
        if (selected.has(focusCell)) updateFocusLabel();
        describeRange(true);
        copyButton.parentElement.querySelector(".pte-copy-status")?.remove();
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c") {
        consume(event);
        if (bounds && !copyButton.disabled) onCopy({ ...bounds });
        return;
      }
      const directions = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
      const direction = directions[event.key];
      if (!current || !Array.isArray(direction)) return;
      consume(event);
      if (!anchor && event.shiftKey) anchor = current;
      const row = Math.max(0, Math.min(rows.length - 1, current.row + direction[0]));
      const col = Math.max(0, Math.min(rows[row].length - 1, current.col + direction[1]));
      const cell = rows[row][col];
      if (cell) {
        select(positions.get(cell), event.shiftKey);
        focus(cell, true);
      }
    }
    const dialog = table.closest("dialog");
    if (dialog) listen(dialog, "keydown", keydown);
    else {
      listen(table, "keydown", keydown);
      listen(copyButton.parentElement, "keydown", keydown);
    }

    return { reset, destroy() {
      reset();
      listeners.abort();
      toggle.remove();
      status.remove();
    } };
  }

  window.PonkotsuTableRange = { attach };
})();
