(function() {
    'use strict';

    const historyCheckpoints = new WeakMap();

    // Undo/Redo stack management
    class UndoRedoManager {
        constructor(maxStackSize = 100) {
            this.undoStack = [];
            this.redoStack = [];
            this.maxStackSize = maxStackSize;
            this.isUndoRedoAction = false;
        }

        pushState(state) {
            if (this.isUndoRedoAction) return;
            if (this.undoStack.at(-1)?.html === state.html) return;

            this.undoStack.push(state);
            if (this.undoStack.length > this.maxStackSize) {
                this.undoStack.shift();
            }
            // Clear redo stack when new state is pushed
            this.redoStack = [];
        }

        undo() {
            if (this.undoStack.length === 0) return null;

            const currentState = this.undoStack.pop();
            this.redoStack.push(currentState);

            return this.undoStack.length > 0 ? this.undoStack[this.undoStack.length - 1] : null;
        }

        redo() {
            if (this.redoStack.length === 0) return null;

            const state = this.redoStack.pop();
            this.undoStack.push(state);

            return state;
        }

        canUndo() {
            return this.undoStack.length > 1;
        }

        canRedo() {
            return this.redoStack.length > 0;
        }

        clear() {
            this.undoStack = [];
            this.redoStack = [];
        }
    }

    // Debounce function for delayed execution
    function debounce(func, wait) {
        let timeout;
        return function executedFunction(...args) {
            const later = () => {
                clearTimeout(timeout);
                func(...args);
            };
            clearTimeout(timeout);
            timeout = setTimeout(later, wait);
        };
    }

    // Safe DOM element retrieval
    function getElement(selector) {
        try {
            return document.querySelector(selector);
        } catch (e) {
            console.warn('Element not found:', selector);
            return null;
        }
    }

    // Wait for DOM content loaded
    function onReady(callback) {
        const run = () => {
            const textarea = document.getElementById('editor_content');
            const hiddenField = document.getElementById('content_hidden_field');
            const placeholder = document.getElementById('editor_content_placeholder');

            if (textarea && hiddenField) {
                const initialText = textarea.firstChild;
                if (initialText?.nodeType === Node.TEXT_NODE && !initialText.nextSibling &&
                    initialText.data.includes('\n')) {
                    writeEditor(textarea, initialText.data);
                }
                // プレースホルダーのマウスホイールイベント処理
                if (placeholder) {
                    // クリック時にエディタにフォーカス
                    placeholder.addEventListener('click', function(e) {
                        e.preventDefault();
                        textarea.focus();

                        // クリック位置にカーソルを設定（オプション）
                        const rect = textarea.getBoundingClientRect();
                        const x = e.clientX - rect.left;
                        const y = e.clientY - rect.top;

                        // contenteditable要素内の適切な位置にカーソルを設定
                        if (document.caretRangeFromPoint) {
                            const range = document.caretRangeFromPoint(e.clientX, e.clientY);
                            if (range && textarea.contains(range.startContainer)) {
                                const selection = window.getSelection();
                                selection.removeAllRanges();
                                selection.addRange(range);
                            } else {
                                // フォールバック: エディタの開始位置にカーソルを設定
                                const range = document.createRange();
                                range.selectNodeContents(textarea);
                                range.collapse(true);
                                const selection = window.getSelection();
                                selection.removeAllRanges();
                                selection.addRange(range);
                            }
                        } else {
                            // caretRangeFromPointが利用できない場合のフォールバック
                            const range = document.createRange();
                            range.selectNodeContents(textarea);
                            range.collapse(true);
                            const selection = window.getSelection();
                            selection.removeAllRanges();
                            selection.addRange(range);
                        }
                    });

                    // マウスホイールイベント処理（プレースホルダー内スクロール用）
                    placeholder.addEventListener('wheel', function(e) {
                        // プレースホルダーがスクロール可能かチェック
                        const canScrollVertically = placeholder.scrollHeight > placeholder.clientHeight;
                        const canScrollHorizontally = placeholder.scrollWidth > placeholder.clientWidth;

                        if (canScrollVertically || canScrollHorizontally) {
                            // スクロール方向を判定
                            const deltaY = e.deltaY;
                            const deltaX = e.deltaX;

                            // 垂直スクロールの処理
                            if (Math.abs(deltaY) > Math.abs(deltaX) && canScrollVertically) {
                                const currentScrollTop = placeholder.scrollTop;
                                const maxScrollTop = placeholder.scrollHeight - placeholder.clientHeight;

                                // スクロール範囲内の場合のみイベントを停止
                                if ((deltaY > 0 && currentScrollTop < maxScrollTop) ||
                                    (deltaY < 0 && currentScrollTop > 0)) {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    placeholder.scrollTop += deltaY;
                                }
                            }
                            // 水平スクロールの処理
                            else if (canScrollHorizontally) {
                                const currentScrollLeft = placeholder.scrollLeft;
                                const maxScrollLeft = placeholder.scrollWidth - placeholder.clientWidth;

                                // スクロール範囲内の場合のみイベントを停止
                                if ((deltaX > 0 && currentScrollLeft < maxScrollLeft) ||
                                    (deltaX < 0 && currentScrollLeft > 0)) {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    placeholder.scrollLeft += deltaX;
                                }
                            }
                        }
                    }, { passive: false });
                }

                const syncToHidden = () => {
                    hiddenField.value = readEditor(textarea).text;
                };

                // 初期化時に同期
                syncToHidden();

                // inputイベントで同期
                textarea.addEventListener('input', syncToHidden);

                // Undo/Redo manager initialization
                const undoRedoManager = new UndoRedoManager();

                // Save editor state
                function saveEditorState() {
                    const state = {
                        html: textarea.innerHTML,
                        timestamp: Date.now()
                    };
                    undoRedoManager.pushState(state);
                }

                // Restore editor state
                function restoreEditorState(state) {
                    if (!state) return;

                    undoRedoManager.isUndoRedoAction = true;
                    textarea.innerHTML = state.html;
                    textarea.dispatchEvent(new Event('input', { bubbles: true }));
                    undoRedoManager.isUndoRedoAction = false;
                }

                // Perform undo
                function performUndo() {
                    saveEditorState();
                    if (!undoRedoManager.canUndo()) return false;
                    const previousState = undoRedoManager.undo();
                    restoreEditorState(previousState);
                    return undoRedoManager.canUndo();
                }

                // Perform redo
                function performRedo() {
                    const nextState = undoRedoManager.redo();
                    restoreEditorState(nextState);
                    return undoRedoManager.canRedo();
                }

                // Save initial state
                saveEditorState();
                historyCheckpoints.set(textarea, saveEditorState);

                // Save state on input with debounce
                const debouncedSaveState = debounce(saveEditorState, 500);
                textarea.addEventListener('input', function(e) {
                    if (!undoRedoManager.isUndoRedoAction) {
                        debouncedSaveState();
                    }
                });

                // Keyboard shortcuts for Undo/Redo
                textarea.addEventListener('keydown', function(e) {
                    // Ctrl+Z or Cmd+Z for Undo
                    if ((e.ctrlKey || e.metaKey) && e.key === 'z' && !e.shiftKey) {
                        e.preventDefault();
                        performUndo();
                        return false;
                    }

                    // Ctrl+Y or Cmd+Shift+Z for Redo
                    if ((e.ctrlKey || e.metaKey) && (e.key === 'y' || (e.key === 'z' && e.shiftKey))) {
                        e.preventDefault();
                        performRedo();
                        return false;
                    }
                });

                // Make undo/redo functions globally accessible
                window.editorUndo = performUndo;
                window.editorRedo = performRedo;
                window.postwpEditor = {
                    getText: () => readEditor(textarea).text,
                    setText(text) {
                        textarea.textContent = String(text);
                        writeEditor(textarea, textarea.textContent);
                        undoRedoManager.clear();
                        saveEditorState();
                        updatePlaceholderVisibility();
                        syncToHidden();
                        textarea.dispatchEvent(new Event('input', { bubbles: true }));
                    }
                };
                window.canUndo = () => undoRedoManager.canUndo();
                window.canRedo = () => undoRedoManager.canRedo();

                // フォーム送信時の処理を非同期化
                const form = textarea.closest('form');
                if (form) {
                    form.addEventListener('submit', function(e) {
                        e.preventDefault();

                        // 同期的に値を設定（確実性のため）
                        syncToHidden();

                        // 送信ボタンのパラメーターを取得して追加
                        const submitter = e.submitter;
                        if (submitter && submitter.name && submitter.value) {
                            const input = document.createElement('input');
                            input.type = 'hidden';
                            input.name = submitter.name;
                            input.value = submitter.value;
                            form.appendChild(input);
                        }

                        // 次のティックで送信
                        setTimeout(() => {
                            // console.log('Form submitting with content length:', hiddenField.value.length);
                            form.submit();
                        }, 0);
                    });
                }

                // 初期状態でプレースホルダを表示するための空要素チェック
                function updatePlaceholderVisibility() {
                    // innerHTML を一度だけ取得してキャッシュ
                    const html = textarea.innerHTML.trim();

                    // 空判定を簡潔に
                    const isEmpty = html === '' ||
                        html === '&nbsp;' ||
                        html === '<br>' ||
                        html === '<div><br></div>' ||
                        html === '<div></div>' ||
                        html === '<div>  </div>';

                    if (isEmpty) {
                        textarea.classList.add('empty');
                    } else {
                        textarea.classList.remove('empty');
                    }
                }

                // 初期状態をチェック
                updatePlaceholderVisibility();

                // Waiting for the debounce after the first insertion leaves the placeholder intercepting clicks.
                const deferredPlaceholderCheck = debounce(updatePlaceholderVisibility, 150);
                textarea.addEventListener('input', () => {
                    if (textarea.classList.contains('empty')) updatePlaceholderVisibility();
                    else deferredPlaceholderCheck();
                });
                textarea.addEventListener('blur', updatePlaceholderVisibility);
            }
            callback();
        };

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', run);
            document.addEventListener('turbo:load', run);
        } else {
            run();
        }
    }



    function writeEditor(root, text) {
        const fragment = document.createDocumentFragment();
        const lines = text.split('\n');
        for (let i = 0; i < lines.length; i++) {
            if (i > 0) fragment.appendChild(document.createElement('br'));
            if (lines[i]) fragment.appendChild(document.createTextNode(lines[i]));
        }
        // The editable's final BR is a caret placeholder and does not encode a newline.
        if (text.endsWith('\n')) fragment.appendChild(document.createElement('br'));
        root.replaceChildren(fragment);
    }

    // Range offsets count UTF-16 units in text nodes and children in elements.
    // A BR at the end of an editable line keeps its caret visible.
    function readEditor(root, indexPositions = false) {
        const chunks = [];
        const positions = new Map();
        let length = 0;
        function append(text) {
            chunks.push(text);
            length += text.length;
        }
        function visit(node) {
            if (node.nodeType === Node.TEXT_NODE) {
                if (indexPositions) positions.set(node, length);
                append(node.data.replaceAll('\u00a0', ' '));
                return;
            }
            if (node.nodeType !== Node.ELEMENT_NODE) return;

            const offsets = indexPositions ? [] : null;
            if (offsets) positions.set(node, offsets);
            let previousBlock = false;
            let hasLine = false;
            for (let child = node.firstChild; child; child = child.nextSibling) {
                const block = child.nodeName === 'DIV' || child.nodeName === 'P';
                if ((block || previousBlock) && hasLine) append('\n');
                if (offsets) offsets.push(length);
                if (child.nodeName === 'BR') {
                    if (indexPositions) positions.set(child, [length]);
                    if (child.nextSibling) append('\n');
                    hasLine = false;
                } else {
                    const start = length;
                    visit(child);
                    hasLine ||= block || length > start;
                }
                previousBlock = block;
            }
            if (offsets) offsets.push(length);
        }
        visit(root);
        return { text: chunks.join(''), positions };
    }

    function offsetAt(model, node, offset) {
        const position = model.positions.get(node);
        return typeof position === 'number' ? position + offset : position?.[offset];
    }

    function pointAt(root, model, offset) {
        offset = Math.max(0, Math.min(offset, model.text.length));
        let point = [root, 0];
        for (const [node, position] of model.positions) {
            if (typeof position === 'number') {
                if (position <= offset && offset <= position + node.length) {
                    return [node, offset - position];
                }
            } else if (node.nodeName !== 'BR') {
                const index = position.indexOf(offset);
                if (index >= 0) point = [node, index];
            }
        }
        return point;
    }

    function getContentEditableSelection(element, model = readEditor(element, true)) {
        const selection = window.getSelection();
        if (selection.rangeCount) {
            const range = selection.getRangeAt(0);
            const start = offsetAt(model, range.startContainer, range.startOffset);
            const end = offsetAt(model, range.endContainer, range.endOffset);
            if (start !== undefined && end !== undefined) {
                return { start, end, selectedText: model.text.slice(start, end) };
            }
        }
        return { start: 0, end: 0, selectedText: '' };
    }

    function setContentEditableSelection(element, start, end) {
        const model = readEditor(element, true);
        const range = document.createRange();
        range.setStart(...pointAt(element, model, start));
        range.setEnd(...pointAt(element, model, end));
        element.focus();
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
    }

    const initializedEditors = new WeakSet();
    const labelledToolbars = new WeakSet();

    function setupToolLabels(toolbar) {
        if (labelledToolbars.has(toolbar)) return;
        labelledToolbars.add(toolbar);
        for (const button of toolbar.querySelectorAll('.ponkotsu-md-editor-btn-group button[title]:not(#toolbar-preview-btn)')) {
            const [caption, hint] = button.title.split(' — ');
            const name = caption.replace(/\s*\(Ctrl\+[^)]+\)$/, '');
            button.dataset.toolLabel = name;
            if (!button.hasAttribute('aria-label')) button.setAttribute('aria-label', caption);
            if (hint) button.setAttribute('aria-description', hint);
            button.removeAttribute('title');
        }

        const events = new AbortController();
        const listener = { signal: events.signal };
        const label = document.createElement('span');
        label.className = 'ponkotsu-tool-label';
        label.setAttribute('aria-hidden', 'true');
        const text = document.createElement('span');
        label.append(text);
        let owner;
        let shelf;
        let classicGroup;
        let closing;
        let cleanup;

        function clear() {
            observer.disconnect();
            clearTimeout(closing);
            clearTimeout(cleanup);
            closing = undefined;
            owner?.classList.remove('ponkotsu-tool-expanded');
            owner?.style.removeProperty('--tool-label-width');
            shelf?.classList.remove('ponkotsu-label-shelf');
            shelf?.style.removeProperty('--shelf-height');
            shelf = null;
            classicGroup?.style.removeProperty('--tool-group-limit');
            classicGroup = null;
            label.remove();
            label.classList.remove('is-open', 'is-detached');
            owner = null;
        }
        const observer = new MutationObserver(() => {
            if (owner && (!owner.isConnected || owner.disabled || !owner.getClientRects().length)) clear();
        });
        function sizeToolbarLabel(button) {
            let width = Math.ceil(text.getBoundingClientRect().width) + 1;
            const strip = button.closest('.ponkotsu-favorites');
            const right = Math.min((strip || toolbar).getBoundingClientRect().right, document.documentElement.clientWidth);
            const bounds = button.getBoundingClientRect();
            const last = strip && Array.from(strip.children).filter(item => !item.hidden).pop();
            classicGroup = button.closest('[data-toolbar-mode="classic"] .ponkotsu-md-editor-btn-group');
            const trailing = classicGroup ? parseFloat(getComputedStyle(classicGroup).marginRight) || 0 : 0;
            if (Math.max(bounds.right + trailing, last?.getBoundingClientRect().right || 0) + width > right) {
                shelf = toolbar;
                shelf.classList.add('ponkotsu-label-shelf');
                const left = shelf.getBoundingClientRect().left;
                width = Math.min(width, Math.max(1, right - left));
                button.style.setProperty('--tool-label-width', width + 'px');
                label.classList.add('is-detached');
                const fixed = getComputedStyle(button).position === 'fixed';
                label.style.setProperty('--shelf-left', (fixed ? Math.min(0, right - bounds.left - width) :
                    Math.max(0, Math.min(bounds.left - left, right - left - width))) + 'px');
                label.style.setProperty('--shelf-bottom', fixed ? (-label.offsetHeight - 1) + 'px' : '0px');
            } else if (classicGroup) {
                classicGroup.style.setProperty('--tool-group-limit',
                    (right - classicGroup.getBoundingClientRect().left - trailing) + 'px');
            }
            button.style.setProperty('--tool-label-width', width + 'px');
            if (shelf) shelf.style.setProperty('--shelf-height', label.offsetHeight + 'px');
        }
        function show(button) {
            clearTimeout(closing);
            clearTimeout(cleanup);
            closing = undefined;
            if (owner === button && label.classList.contains('is-open')) return;
            clear();
            owner = button;
            text.textContent = button.dataset.toolLabel;
            button.append(label);
            if (!button.closest('.ponkotsu-tool-row')) sizeToolbarLabel(button);
            label.getBoundingClientRect();
            if (!shelf) button.classList.add('ponkotsu-tool-expanded');
            label.classList.add('is-open');
            observer.observe(toolbar, { subtree: true, childList: true, attributes: true,
                attributeFilter: ['hidden', 'disabled'] });
        }
        function leave(button) {
            if (button !== owner || !owner || closing) return;
            closing = setTimeout(() => {
                label.classList.remove('is-open');
                button.classList.remove('ponkotsu-tool-expanded');
                cleanup = setTimeout(clear, 180);
            }, 100);
        }
        const tool = target => target.closest?.('button[data-tool-label]:enabled');
        toolbar.addEventListener('pointerover', event => {
            const button = tool(event.target);
            // Native popovers can pass under the pointer before the toggle handler lays out the rows.
            if (button?.closest('#toolbar-toolbox') &&
                toolbar.querySelector('#toolbar-toolbox-btn')?.getAttribute('aria-expanded') === 'false') return;
            if (button && event.pointerType !== 'touch' && !event.buttons) show(button);
        }, listener);
        toolbar.addEventListener('pointerout', event => {
            const button = tool(event.target);
            if (button && !button.contains(event.relatedTarget)) leave(button);
        }, listener);
        toolbar.addEventListener('focusin', event => {
            const button = tool(event.target);
            if (button?.matches(':focus-visible')) show(button);
        }, listener);
        toolbar.addEventListener('focusout', event => leave(tool(event.target)), listener);
        toolbar.addEventListener('dragstart', clear, listener);
        toolbar.addEventListener('click', clear, listener);
        toolbar.querySelector('#toolbar-toolbox')?.addEventListener('beforetoggle', event => {
            if (event.newState === 'closed') clear();
        }, listener);
        window.addEventListener('scroll', clear, { ...listener, capture: true });
        window.addEventListener('resize', clear, listener);
        document.addEventListener('turbo:before-cache', () => {
            clear();
            events.abort();
            labelledToolbars.delete(toolbar);
        }, { once: true });
    }

    function mermaidFence(source) {
        let length = 3;
        for (const match of source.matchAll(/^ {0,3}(`+)/gm)) length = Math.max(length, match[1].length + 1);
        return '`'.repeat(length);
    }

    function* markdownTokens(source) {
        const token = /^ {0,3}(`{3,}(?=[^`\n]*$)|~{3,})([^\n]*)\n|(?<!`)(`+)(?!`)([\s\S]*?)(?<!`)\3(?!`)|\\([!-/:-@\[-`{-~])|<!--[\s\S]*?(?:-->|(?![\s\S]))|^\$\$[ \t]*\r?\n([\s\S]*?)^\$\$[ \t]*\r?$|(?<!\$)\$(?![\s$])((?:\\.|[^$\n\\])+?)(?<!\s)\$(?!\$)/gm;
        let match;
        while ((match = token.exec(source))) {
            let block;
            if (match[1]) {
                const fence = match[1];
                const bodyStart = token.lastIndex;
                const close = new RegExp(`^ {0,3}${fence[0]}{${fence.length},}[ \\t]*\\r?$`, 'gm');
                close.lastIndex = token.lastIndex;
                const closing = close.exec(source);
                const bodyEnd = closing?.index ?? source.length;
                token.lastIndex = closing ? close.lastIndex : source.length;
                block = { from: match.index, to: token.lastIndex, bodyStart, bodyEnd, fence,
                    closed: !!closing, mermaid: match[2].trim() === 'mermaid' };
            }
            let math;
            if (match[6] !== undefined || match[7] !== undefined) {
                const display = match[6] !== undefined;
                const tex = display ? match[6].replace(/\r?\n$/, '') : match[7];
                const bodyStart = match.index + (display ? match[0].indexOf('\n') + 1 : 1);
                math = { from: match.index, to: token.lastIndex, mode: display ? 'block' : 'inline', bodyStart, tex };
            }
            yield { match, block, math, end: token.lastIndex };
        }
    }

    function maskedMarkdown(source) {
        const parts = [];
        let start = 0;
        for (const { match, end } of markdownTokens(source)) {
            parts.push(source.slice(start, match.index), source.slice(match.index, end).replace(/[^\r\n]/g, 'x'));
            start = end;
        }
        return parts.join('') + source.slice(start);
    }

    function pipeTables(source) {
        if (!source.includes('|')) return [];
        const masked = maskedMarkdown(source);
        const lines = [];
        let offset = 0;
        for (const line of source.split('\n')) {
            const raw = line.replace(/\r$/, '');
            const shape = masked.slice(offset, offset + raw.length);
            let row;
            if (shape.includes('|') && !/^(?: {4}| *\t)/.test(shape)) {
                const leading = /^ *\|/.exec(shape)?.[0] || '';
                const trailing = /\|[ \t]*$/.exec(shape)?.[0] || '';
                const limit = raw.length - trailing.length;
                if (leading.length <= limit) {
                    const cells = [];
                    let from = leading.length;
                    for (let i = from; i <= limit; i++) {
                        if (i === limit || shape[i] === '|') {
                            cells.push(raw.slice(from, i));
                            from = i + 1;
                        }
                    }
                    row = { cells, leading, trailing, from: offset, to: offset + raw.length };
                }
            }
            lines.push(row);
            offset += line.length + 1;
        }
        function divider(header, row) {
            return row && header && row.cells.length === header.cells.length &&
                row.cells.every(cell => /^:?-{3,}:?$/.test(cell.trim()));
        }
        const tables = [];
        for (let i = 0; i + 1 < lines.length; i++) {
            const header = lines[i], separator = lines[i + 1];
            if (!divider(header, separator)) continue;
            const rows = [header];
            i++;
            while (lines[i + 1]?.cells.length === header.cells.length && !divider(lines[i + 1], lines[i + 2])) {
                rows.push(lines[++i]);
            }
            const alignments = separator.cells.map(cell => {
                const value = cell.trim();
                if (value.startsWith(':')) return value.endsWith(':') ? 'center' : 'left';
                return value.endsWith(':') ? 'right' : '';
            });
            tables.push({ rows, separator, alignments, from: header.from, to: lines[i].to });
        }
        return tables;
    }

    function serializeTable(table, rows, alignments, source, origins) {
        function rowText(values, original, separator) {
            const cells = values.map((value, i) => {
                const column = origins ? origins.columnOrigins[i] : i;
                const raw = original?.cells[column];
                const previous = raw?.trim();
                if (separator ? raw !== undefined && table.alignments[column] === value : previous === value) return raw;
                let content;
                if (separator) {
                    const rule = previous?.match(/-+/)?.[0] || '---';
                    content = (['center', 'left'].includes(value) ? ':' : '') + rule +
                        (['center', 'right'].includes(value) ? ':' : '');
                } else {
                    const mask = maskedMarkdown(value);
                    content = value.replace(/\|/g, (pipe, offset) => mask[offset] === '|' ? '\\|' : pipe);
                }
                const left = raw?.match(/^\s*/)[0] ?? ' ';
                const right = raw?.match(/\s*$/)[0] ?? ' ';
                return left + content + (right || (/(?:^|[^\\])(?:\\\\)*\\$/.test(content) ? ' ' : ''));
            });
            const style = original || table.rows[0];
            const outer = values.length === 1 && !style.leading && !style.trailing;
            const leading = style.leading || (outer || !cells[0].trim() || /^(?: {4}| *\t)/.test(cells[0]) ? '|' : '');
            const trailing = style.trailing || (outer || !cells[cells.length - 1].trim() ? '|' : '');
            return leading + cells.map((cell, i) =>
                (i < cells.length - 1 || trailing) && /(?:^|[^\\])(?:\\\\)*\\$/.test(cell) ? cell + ' ' : cell
            ).join('|') + trailing;
        }
        const newline = source.slice(table.rows[0].to, table.separator.from);
        const lines = rows.map((row, i) => {
            const index = origins ? origins.rowOrigins[i] : i;
            const original = table.rows[index];
            const previous = index === 1 ? table.separator : table.rows[index - 1];
            const prefix = original && previous ? source.slice(previous.to, original.from) : newline;
            return (i ? prefix : '') + rowText(row, original, false);
        });
        lines.splice(1, 0, newline + rowText(alignments, table.separator, true));
        return lines.join('');
    }

    function setupAdaptiveToolbar(toolbar, label, restoreSelection) {
        const trigger = toolbar.querySelector('#toolbar-toolbox-btn');
        const popup = toolbar.querySelector('#toolbar-toolbox');
        const grid = popup.querySelector('.ponkotsu-tool-grid');
        const strip = toolbar.querySelector('.ponkotsu-favorites');
        const manage = popup.querySelector('.ponkotsu-manage');
        const list = manage.querySelector('.ponkotsu-favorite-list');
        const manageButton = popup.querySelector('#toolbar-manage-btn');
        const manageLabel = manageButton.textContent;
        const help = popup.querySelector('.ponkotsu-tool-help');
        const toolsHelp = help?.textContent;
        const reset = manage.querySelector('#toolbar-reset-btn');
        const resetLabel = reset.textContent;
        const status = toolbar.querySelector('.ponkotsu-tool-status');
        const categories = [
            [label('文字装飾', 'Text formatting'), ['bold', 'italic', 'bold_italic', 'sup', 'sub', 'kbd', 'strikethrough', 'highlight', 'clear_formatting', 'ruby']],
            [label('見出し', 'Headings'), ['heading1', 'heading2', 'heading3', 'heading4', 'heading5', 'heading6']],
            [label('リスト・構造', 'Lists and structure'), ['unordered_list', 'ordered_list', 'check_list', 'blockquote', 'horizontal_rule', 'details', 'indent', 'outdent']],
            [label('挿入', 'Insert'), ['link', 'image', 'table', 'footnote', 'comment']],
            [label('数式', 'Math'), ['inline_math', 'block_math', 'math_guide']],
            [label('コード', 'Code'), ['code', 'code_block', 'escape', 'mermaid', 'mermaid_guide']]
        ];
        const buttons = new Map();
        const sections = [];
        for (const [name, keys] of categories) {
            const items = document.createElement('div');
            items.className = 'ponkotsu-tool-items';
            for (const key of keys) {
                const button = grid.querySelector('#toolbar-' + key.replaceAll('_', '-') + '-btn');
                if (!button) continue;
                button.dataset.tool = key;
                if (!button.hasAttribute('aria-label')) button.setAttribute('aria-label', button.title || button.textContent.trim());
                buttons.set(key, button);
                items.append(button);
            }
            if (!items.childElementCount) continue;
            const section = document.createElement('section');
            section.className = 'ponkotsu-tool-category';
            const heading = document.createElement('h3');
            heading.textContent = name;
            section.append(heading, items);
            sections.push(section);
        }
        grid.replaceChildren(...sections);

        const cookieName = 'ponkotsu_md_favorites=';
        const knownKeys = new Set(categories.flatMap(([, keys]) => keys));
        const counts = new Map();
        let favorites = [];
        try {
            const cookie = document.cookie.split(/;\s*/).find(entry => entry.startsWith(cookieName));
            if (cookie) {
                const saved = JSON.parse(decodeURIComponent(cookie.slice(cookieName.length)));
                if (saved.version === 1 && Array.isArray(saved.favorites)) {
                    favorites = [...new Set(saved.favorites.filter(key => knownKeys.has(key)))];
                }
            }
        } catch { /* Cookie access can be disabled by the host. */ }
        function save() {
            const value = encodeURIComponent(JSON.stringify({ version: 1, favorites }));
            try {
                document.cookie = cookieName + value + '; Path=/; SameSite=Lax; Max-Age=31536000';
            } catch { /* Keep the current page usable with cookies disabled. */ }
        }

        const native = typeof popup.showPopover === 'function';
        const isOpen = () => native ? popup.matches(':popover-open') : !popup.hidden;
        let confirmingReset = false;
        function resetManagement() {
            confirmingReset = false;
            reset.textContent = resetLabel;
            manageButton.textContent = manageLabel;
            if (help) help.textContent = toolsHelp;
            manage.hidden = true;
            grid.hidden = false;
            manageButton.setAttribute('aria-expanded', 'false');
        }
        function layoutRows(items) {
            const available = items.clientWidth;
            if (!available) return;
            const tools = Array.from(items.querySelectorAll('button'));
            const gap = parseFloat(getComputedStyle(items).columnGap) || 0;
            const probes = tools.map(button => {
                if (!button.dataset.toolLabel) return null;
                const probe = document.createElement('span');
                probe.className = 'ponkotsu-label-measure';
                probe.textContent = button.dataset.toolLabel;
                button.append(probe);
                return probe;
            });
            const sizes = tools.map((button, i) => ({
                icon: button.getBoundingClientRect().width,
                label: probes[i] ? Math.ceil(probes[i].getBoundingClientRect().width) + 1 : 0
            }));
            probes.forEach(probe => probe?.remove());
            const focused = items.contains(document.activeElement) && document.activeElement;
            const rows = items.querySelectorAll('.ponkotsu-tool-row');
            let rowIndex = 0;
            let start = 0;
            while (start < tools.length) {
                let end = start;
                let icons = 0;
                let caption = 0;
                while (end < tools.length) {
                    const nextIcons = icons + (end > start ? gap : 0) + sizes[end].icon;
                    const nextCaption = Math.max(caption, sizes[end].label);
                    if (end > start && nextIcons + nextCaption > available) break;
                    icons = nextIcons;
                    caption = nextCaption;
                    end++;
                }
                let row = rows[rowIndex++];
                if (!row) {
                    row = document.createElement('div');
                    row.className = 'ponkotsu-tool-row';
                    items.append(row);
                }
                row.style.setProperty('--tool-label-width', Math.max(0, Math.min(caption, available - icons)) + 'px');
                for (let i = start; i < end; i++) {
                    if (row.children[i - start] !== tools[i]) row.insertBefore(tools[i], row.children[i - start] || null);
                }
                start = end;
            }
            items.querySelectorAll('.ponkotsu-tool-row:empty').forEach(row => row.remove());
            if (focused && document.activeElement !== focused) focused.focus({ preventScroll: true });
        }
        function layoutToolbox() {
            for (const section of sections) layoutRows(section.lastElementChild);
        }
        function position() {
            const bounds = trigger.getBoundingClientRect();
            const below = window.innerHeight - bounds.bottom - 8;
            const above = bounds.top - 8;
            const openAbove = below < 360 && above > below;
            const viewport = document.documentElement.clientWidth || window.innerWidth;
            popup.style.maxWidth = Math.max(1, viewport - 16) + 'px';
            const left = Math.max(8, Math.min(bounds.left, viewport - popup.offsetWidth - 8));
            Object.assign(popup.style, { position: 'fixed', margin: '0', inset: 'auto',
                left: left + 'px',
                maxHeight: Math.max(1, openAbove ? above : below) + 'px', overflowY: 'auto' });
            popup.style[openAbove ? 'bottom' : 'top'] = Math.max(4, (openAbove ?
                window.innerHeight - bounds.top : bounds.bottom) + 4) + 'px';
        }
        function syncPopup() {
            trigger.setAttribute('aria-expanded', String(isOpen()));
            if (isOpen()) {
                position();
                layoutToolbox();
            } else resetManagement();
        }
        function close() {
            if (!isOpen()) return;
            if (native) popup.hidePopover();
            else popup.hidden = true;
            syncPopup();
        }
        const events = new AbortController();
        const listener = { signal: events.signal };
        if (native) {
            popup.addEventListener('toggle', syncPopup);
        } else {
            popup.hidden = true;
            trigger.addEventListener('click', () => {
                popup.hidden = !popup.hidden;
                syncPopup();
            });
            document.addEventListener('click', e => {
                if (!e.composedPath().includes(trigger) && !e.composedPath().includes(popup)) close();
            }, listener);
            document.addEventListener('keydown', e => {
                if (!e.defaultPrevented && e.key === 'Escape' && isOpen()) {
                    close();
                    trigger.focus();
                }
            }, listener);
        }
        syncPopup();

        function fit() {
            if (!strip.firstElementChild) return;
            const gap = parseFloat(getComputedStyle(strip).columnGap) || 0;
            strip.firstElementChild.hidden = false;
            const width = strip.firstElementChild.getBoundingClientRect().width;
            const capacity = width ? Math.floor((strip.clientWidth + gap) / (width + gap)) : strip.children.length;
            Array.from(strip.children).forEach((button, index) => { button.hidden = index >= capacity; });
        }
        const resize = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null;
        document.fonts?.addEventListener('loadingdone', () => { if (isOpen()) layoutToolbox(); }, listener);
        resize?.observe(strip);
        window.addEventListener('resize', () => {
            fit();
            if (isOpen()) {
                position();
                layoutToolbox();
            }
        }, listener);
        window.addEventListener('scroll', () => { if (isOpen()) position(); }, { ...listener, capture: true });
        document.addEventListener('turbo:before-cache', () => {
            close();
            resize?.disconnect();
            events.abort();
        }, { once: true });

        function render() {
            strip.replaceChildren();
            list.replaceChildren();
            const visible = favorites.filter(key => buttons.has(key));
            for (const [key, button] of buttons) button.setAttribute('aria-pressed', String(visible.includes(key)));
            for (const [index, key] of visible.entries()) {
                const original = buttons.get(key);
                const copy = original.cloneNode(true);
                if (key.endsWith('_guide')) {
                    copy.replaceChildren(copy.querySelector('svg'));
                    copy.dataset.toolLabel = original.getAttribute('aria-label');
                }
                copy.querySelector('.ponkotsu-tool-label')?.remove();
                copy.classList.remove('ponkotsu-tool-expanded');
                copy.style.removeProperty('--tool-label-width');
                copy.removeAttribute('id');
                copy.removeAttribute('aria-pressed');
                copy.draggable = true;
                strip.append(copy);
                const row = document.createElement('div');
                row.className = 'ponkotsu-favorite-row';
                row.dataset.tool = key;
                const name = original.getAttribute('aria-label').replace(/\s*\(Ctrl\+[^)]+\)$/, '');
                const count = counts.get(key) || 0;
                const caption = document.createElement('span');
                caption.textContent = name + label('（' + count + '回）', ' (' + count + (count === 1 ? ' use)' : ' uses)'));
                row.append(caption);
                for (const [action, title] of [['up', label('上へ', 'Move up')], ['down', label('下へ', 'Move down')], ['remove', label('削除', 'Remove')]]) {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.dataset.action = action;
                    button.textContent = title;
                    button.setAttribute('aria-label', name + ' ' + title);
                    button.disabled = (action === 'up' && index === 0) || (action === 'down' && index === visible.length - 1);
                    row.append(button);
                }
                list.append(row);
            }
            reset.disabled = !visible.length;
            if (!manage.hidden) showManagementHelp();
            fit();
        }
        function move(key, target) {
            const index = favorites.indexOf(target);
            if (index < 0 || !buttons.has(key) || !favorites.includes(key)) return;
            favorites.splice(favorites.indexOf(key), 1);
            favorites.splice(index, 0, key);
            save();
            render();
        }
        let dragged;
        strip.addEventListener('dragstart', event => {
            dragged = event.target.closest('button')?.dataset.tool;
            if (dragged) event.dataTransfer?.setData('application/x-ponkotsu-tool', dragged);
        });
        strip.addEventListener('dragend', () => { dragged = null; });
        strip.addEventListener('dragover', event => { if (dragged) event.preventDefault(); });
        strip.addEventListener('drop', event => {
            event.preventDefault();
            move(dragged, event.target.closest('button')?.dataset.tool);
            dragged = null;
        });
        list.addEventListener('click', event => {
            const button = event.target.closest('[data-action]');
            if (!button || button.disabled) return;
            const row = button.closest('[data-tool]');
            const key = row.dataset.tool;
            const action = button.dataset.action;
            confirmingReset = false;
            reset.textContent = resetLabel;
            const neighbor = action === 'up' ? row.previousElementSibling : row.nextElementSibling;
            if (action === 'remove') {
                favorites = favorites.filter(value => value !== key);
                counts.delete(key);
                save();
                render();
            } else move(key, neighbor?.dataset.tool);
            const current = list.querySelector('[data-tool="' + key + '"]');
            (current?.querySelector('[data-action="' + action + '"]:enabled') ||
                current?.querySelector('button:enabled') || list.querySelector('button:enabled') || manageButton).focus();
        });
        function showManagementHelp() {
            if (help) help.textContent = list.childElementCount ?
                label('上下のボタンで並べ替えられます。回数はこのページでの使用回数です。',
                    'Move tools up or down. Counts are for this page only.') :
                label('お気に入りはまだありません。ツールを使うと追加されます。',
                    'No favorites yet. Use a tool to add it here.');
        }
        manageButton.addEventListener('click', () => {
            if (!manage.hidden) {
                resetManagement();
                layoutToolbox();
            }
            else {
                manage.hidden = false;
                grid.hidden = true;
                manageButton.textContent = label('ツール一覧に戻る', 'Back to tools');
                showManagementHelp();
                manageButton.setAttribute('aria-expanded', 'true');
            }
            popup.scrollTop = 0;
        });
        reset.addEventListener('click', () => {
            if (!confirmingReset) {
                confirmingReset = true;
                reset.textContent = label('リセットを確定', 'Confirm reset');
                reset.focus();
                return;
            }
            favorites = favorites.filter(key => !buttons.has(key));
            counts.clear();
            confirmingReset = false;
            reset.textContent = resetLabel;
            save();
            render();
            manageButton.focus();
            status.textContent = label('お気に入りをリセットしました。', 'Favorites reset.');
        });

        function applied(key) {
            if (!buttons.has(key)) return;
            counts.set(key, (counts.get(key) || 0) + 1);
            if (!favorites.includes(key)) {
                favorites.push(key);
                save();
            }
            render();
            close();
            const name = buttons.get(key).getAttribute('aria-label');
            status.textContent = name + (key.endsWith('_guide') ? label('を開きました', ' opened') : label('を適用', ' applied'));
        }
        let clickedTool;
        toolbar.addEventListener('click', event => {
            const button = event.target.closest('button[data-tool]');
            if (!button || button.disabled) return;
            restoreSelection();
            clickedTool = button.dataset.tool;
        }, true);
        toolbar.addEventListener('click', () => { clickedTool = null; });
        render();
        return { buttons, close, render, applied, clickedTool: () => clickedTool };
    }

    onReady(function() {
        // console.log('Enhanced Markdown editor initializing...');

        // Get DOM elements
        const textarea = document.getElementById('editor_content');
        const previewContainer = getElement('#markdownPreview');
        const previewToggle = getElement('#toolbar-preview-btn');
        const toolbar = textarea?.closest('.markdown-editor')?.querySelector('.ponkotsu-md-editor-toolbar');
        const japanese = textarea?.closest('[lang]')?.lang.split('-')[0] === 'ja';
        const label = (ja, en) => japanese ? ja : en;
        if (textarea) {
            if (initializedEditors.has(textarea)) return;
            initializedEditors.add(textarea);
        }
        let lastSelection;
        textarea?.addEventListener('blur', () => {
            const selection = window.getSelection();
            if (selection.rangeCount && textarea.contains(selection.getRangeAt(0).commonAncestorContainer)) {
                lastSelection = getContentEditableSelection(textarea);
            }
        });
        toolbar?.addEventListener('mousedown', event => {
            const button = event.target.closest('button');
            if (button && button !== previewToggle && !button.draggable) event.preventDefault();
        });

        if (toolbar?.dataset.toolbarMode === 'classic') {
            toolbar.addEventListener('click', event => {
                if (isPreviewMode || !event.target.closest('button[data-postwp-action]')) return;
                const selection = window.getSelection();
                if (selection.rangeCount && textarea.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
                const end = readEditor(textarea).text.length;
                setContentEditableSelection(textarea, lastSelection?.start ?? end, lastSelection?.end ?? end);
            }, true);
        }
        if (toolbar) setupToolLabels(toolbar);
        const adaptive = toolbar?.dataset.toolbarMode === 'adaptive' ?
            setupAdaptiveToolbar(toolbar, label, () => {
                const selection = window.getSelection();
                if (selection.rangeCount && textarea.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
                const end = readEditor(textarea).text.length;
                setContentEditableSelection(textarea, lastSelection?.start ?? end, lastSelection?.end ?? end);
            }) : null;
        const mermaidEnabled = !!toolbar?.querySelector('#toolbar-mermaid-btn');
        const inline = !!toolbar?.querySelector('#toolbar-inline-math-btn');
        const block = !!toolbar?.querySelector('#toolbar-block-math-btn');
        const allowedMath = mode => mode === 'inline' ? inline : mode === 'block' && block;
        const tableEnabled = !!toolbar?.querySelector('#toolbar-table-btn');
        let cachedSource, diagrams, formulas, tables;
        function indexSource(text) {
            if (cachedSource === text) return;
            cachedSource = text;
            tables = pipeTables(text);
            diagrams = [];
            formulas = [];
            for (const { block, math } of markdownTokens(text)) {
                if (block?.mermaid && block.closed) diagrams.push(block);
                if (math) formulas.push(math);
            }
        }
        function mermaidBlocks(text) {
            indexSource(text);
            return diagrams;
        }
        function mathAtSelection(text, start, end) {
            if (start === end && emptyMath?.text === text && emptyMath.caret === start) return;
            indexSource(text);
            return formulas.find(item => allowedMath(item.mode) && (start === end
                ? item.from < start && start < item.to
                : item.from <= start && end <= item.to));
        }
        let previewText;
        const previewTableRanges = [];
        let isPreviewMode = false;
        window.postwpEditor.isPreview = () => isPreviewMode;
        window.postwpEditor.mediaSelection = () => guideSelection(true);
        const loadText = window.postwpEditor.setText;
        window.postwpEditor.setText = text => {
            loadText(text);
            if (isPreviewMode) drawPreview(readEditor(textarea).text);
        };
        window.postwpEditor.setPreview = enabled => {
            if (Boolean(enabled) !== isPreviewMode) window.togglePreview();
        };
        textarea.addEventListener('input', () => {
            window.dispatchEvent(new Event('postwp-change'));
        });
        let refreshEditButtons;
        let emptyMath;
        let documentRevision = 0;
        textarea?.addEventListener('input', () => {
            emptyMath = null;
            documentRevision++;
        });

        function guideSelection(preserveScroll = false) {
            const model = readEditor(textarea, true);
            const text = model.text;
            const scrollTop = textarea.scrollTop;
            const scrollLeft = textarea.scrollLeft;
            const selection = window.getSelection();
            const inEditor = selection.rangeCount && textarea.contains(selection.getRangeAt(0).commonAncestorContainer);
            const { start, end } = inEditor ? getContentEditableSelection(textarea, model) :
                (lastSelection || { start: text.length, end: text.length });
            adaptive?.close();
            const preview = isPreviewMode;
            const revision = documentRevision;
            const current = () => textarea.isConnected && preview === isPreviewMode &&
                documentRevision === revision && readEditor(textarea).text === text;
            function restore(start, end) {
                setContentEditableSelection(textarea, start, end);
                if (preserveScroll) {
                    textarea.scrollTop = scrollTop;
                    textarea.scrollLeft = scrollLeft;
                }
            }
            function cancel() {
                if (current() && !preview) restore(start, end);
            }
            function insert(from, to, replacement, selectionLength, caret = from + replacement.length) {
                const checkpoint = historyCheckpoints.get(textarea);
                checkpoint?.();
                const updated = text.slice(0, from) + replacement + text.slice(to);
                writeEditor(textarea, updated);
                textarea.dispatchEvent(new Event('input', { bubbles: true }));
                checkpoint?.();
                // A modal dialog keeps the editor inert until the insertion callback returns.
                queueMicrotask(() => {
                    if (textarea.isConnected && !isPreviewMode && readEditor(textarea).text === updated) {
                        restore(caret, caret + selectionLength);
                    }
                });
                return updated;
            }
            return { text, start, end, current, cancel, insert };
        }

        function canPasteTable(text, start, end) {
            if (!tableEnabled || (emptyMath?.text === text && emptyMath.caret === start)) return false;
            const lineStart = text.slice(0, start).lastIndexOf('\n') + 1;
            if (/^(?: {4}| *\t)/.test(text.slice(lineStart))) return false;
            if (/^ {0,3}(?:`{3,}|~{3,})[^\n]*$/.test(text.slice(lineStart, start))) return false;
            for (const { match, block, end: tokenEnd } of markdownTokens(text)) {
                if (match.index > end) break;
                if (match.index < end && start < tokenEnd) return false;
                if (start === tokenEnd && (block && !block.closed ||
                    match[0].startsWith('<!--') && !match[0].endsWith('-->'))) return false;
            }
            return true;
        }

        function pastedTable(rows, text, start, end) {
            const rowText = cells => '| ' + cells.join(' | ') + ' |';
            const lines = rows.map(row => rowText(row.map(value => value.replace(/[\\|`$<]/g, '\\$&'))));
            lines.splice(1, 0, rowText(rows[0].map(() => '---')));
            const newline = text.includes('\r\n') ? '\r\n' : '\n';
            const prefix = start && text[start - 1] !== '\n' ? newline : '';
            const after = text.slice(end);
            let suffix = after && !/^\r?\n/.test(after) ? newline : '';
            // A following pipe row would otherwise become part of the pasted table.
            if (/^(?:\r?\n)?[^\n]*\|/.test(after)) suffix += newline;
            return prefix + lines.join(newline) + suffix;
        }

        textarea?.addEventListener('paste', event => {
            if (event.defaultPrevented || isPreviewMode) return;
            const rows = window.PonkotsuTableEditor?.clipboardRows?.(event.clipboardData);
            if (!rows) return;
            event.preventDefault();
            const selection = guideSelection();
            const { text, start, end } = selection;
            const replacement = canPasteTable(text, start, end) ? pastedTable(rows, text, start, end) :
                (event.clipboardData.getData('text/plain') || event.clipboardData.getData('text/tab-separated-values') ||
                    rows.map(row => row.join('\t')).join('\n')).replace(/\r\n?/g, '\n');
            selection.insert(start, end, replacement, 0);
        });

        function editMath(math, selection, slot) {
            const { text, start, end, current, cancel, insert } = selection;
            return window.PonkotsuMathGuide?.open({
                lang: japanese ? 'ja' : 'en', inline, block, editSource: math.tex, initialMode: math.mode,
                onCancel: cancel,
                onInsert(tex, mode) {
                    if (!current() || (slot && !slot.isConnected) || !allowedMath(mode) ||
                        typeof tex !== 'string' || !tex.trim()) return false;
                    const sameMode = mode === math.mode;
                    if (sameMode && tex.replace(/\r\n/g, '\n') === math.tex.replace(/\r\n/g, '\n')) {
                        queueMicrotask(cancel);
                        return true;
                    }
                    const newline = (math.mode === 'block' ? text[math.bodyStart - 2] === '\r' : text.includes('\r\n')) ? '\r\n' : '\n';
                    tex = mode === 'inline' ? tex.trim() : tex.replace(/\r?\n/g, newline);
                    let replacement;
                    if (sameMode) {
                        const closing = text.slice(math.bodyStart + math.tex.length, math.to);
                        const separator = mode === 'block' && closing.startsWith('$$') ? newline : '';
                        replacement = text.slice(math.from, math.bodyStart) + tex + separator + closing;
                    } else if (mode === 'inline') {
                        replacement = '$' + tex + '$';
                    } else {
                        const before = math.from && text[math.from - 1] !== '\n' ? newline : '';
                        const after = math.to < text.length && !/^[\r\n]/.test(text.slice(math.to)) ? newline : '';
                        replacement = before + '$$' + newline + tex + newline + '$$' + after;
                    }
                    const limit = math.from + replacement.length;
                    const caret = Math.min(start, limit);
                    const updated = insert(math.from, math.to, replacement, Math.min(end, limit) - caret, caret);
                    if (slot && sameMode) {
                        previewText = updated;
                        const element = document.createElement(mode === 'inline' ? 'span' : 'div');
                        element.className = 'ponkotsu-math';
                        element.dataset.mathIndex = slot.dataset.mathSlot;
                        element.dataset.display = mode;
                        element.textContent = tex;
                        slot.replaceChildren(element);
                        window.PonkotsuRender?.render(slot);
                        queueMicrotask(() => slot.querySelector('button')?.focus({ preventScroll: true }));
                    } else if (slot) {
                        drawPreview(updated);
                    }
                    return true;
                }
            });
        }

        window.editMathAt = function(index) {
            if (!isPreviewMode || !Number.isSafeInteger(index) || index < 0) return false;
            const selection = guideSelection(true);
            if (selection.text !== previewText) return false;
            indexSource(selection.text);
            const math = formulas[index];
            const slot = previewContainer.querySelector('[data-math-slot="' + index + '"]');
            return !!(math && allowedMath(math.mode) && slot && editMath(math, selection, slot));
        };

        window.openMathGuide = function() {
            if (!textarea || isPreviewMode || !window.PonkotsuMathGuide) return;
            if (!inline && !block) return;
            const selection = guideSelection(true);
            const { text, start, end, current, cancel, insert } = selection;
            const placeholder = start === end && emptyMath?.caret === start && emptyMath.text === text ? emptyMath : null;
            const math = !placeholder && mathAtSelection(text, start, end);
            if (math) return editMath(math, selection);
            const opened = window.PonkotsuMathGuide.open({
                lang: japanese ? 'ja' : 'en', inline, block, initialMode: placeholder?.mode,
                onCancel: cancel,
                onInsert(tex, mode) {
                    if (!current() || typeof tex !== 'string' || !tex.trim()) return false;
                    if (!(mode === 'inline' && inline || mode === 'block' && block)) return false;
                    const from = placeholder?.from ?? start;
                    const to = placeholder?.to ?? start;
                    let formula = '$' + tex + '$';
                    if (mode === 'block') {
                        const prefix = from > 0 && text[from - 1] !== '\n' ? '\n' : '';
                        const suffix = to < text.length && text[to] !== '\n' ? '\n' : '';
                        formula = prefix + '$$\n' + tex + '\n$$' + suffix;
                    }
                    insert(from, to, formula, end - start);
                    adaptive?.applied(mode + '_math');
                    return true;
                }
            });
            if (opened) adaptive?.applied('math_guide');
        };

        function replaceDiagramBody(text, block, source) {
            const newline = text[block.bodyStart - 2] === '\r' ? '\r\n' : '\n';
            const body = source.replace(/\r?\n/g, newline);
            let opening = text.slice(block.from, block.bodyStart);
            let closing = text.slice(block.bodyEnd, block.to);
            const collision = new RegExp('^ {0,3}(' + block.fence[0] + '{' + block.fence.length + ',})[ \\t]*\\r?$', 'gm');
            let length = block.fence.length;
            for (const match of body.matchAll(collision)) length = Math.max(length, match[1].length + 1);
            if (length > block.fence.length) {
                const marker = block.fence[0].repeat(length);
                opening = opening.replace(block.fence, marker);
                closing = closing.replace(new RegExp(block.fence[0] + '+'), old => old.length < length ? marker : old);
            }
            return opening + body + newline + closing;
        }

        function editMermaid(block, selection, previewSlot) {
            const { text, start, end, current, cancel, insert } = selection;
            const original = text.slice(block.bodyStart, block.bodyEnd).replace(/\r?\n$/, '');
            return window.PonkotsuMermaidGuide?.open({
                lang: japanese ? 'ja' : 'en', host: previewContainer || textarea,
                editSource: original, onCancel: cancel,
                onInsert(source) {
                    if (!current() || (previewSlot && !previewSlot.isConnected) ||
                        typeof source !== 'string' || !source.trim()) return false;
                    const replacement = replaceDiagramBody(text, block, source);
                    const limit = block.from + replacement.length;
                    const caret = Math.min(start, limit);
                    const updated = insert(block.from, block.to, replacement, Math.min(end, limit) - caret, caret);
                    if (previewSlot) {
                        previewText = updated;
                        updatePreviewDiagram(previewSlot, source);
                    }
                    return true;
                }
            });
        }

        window.editMermaidAt = function(index) {
            if (!mermaidEnabled || !isPreviewMode || !Number.isInteger(index) || index < 0) return false;
            const selection = guideSelection(true);
            if (selection.text !== previewText) return false;
            const block = mermaidBlocks(selection.text)[index];
            const slot = previewContainer.querySelector('[data-mermaid-slot="' + index + '"]');
            return !!(block && slot) && editMermaid(block, selection, slot);
        };

        function tableAtSelection(text, start, end) {
            indexSource(text);
            return tables.find(table => table.from <= start && end <= table.to);
        }

        function tableSourceRows(table) {
            return table.rows.map(row => row.cells.map(cell => cell.trim()));
        }

        function editTable(table, selection, previewButton) {
            const originalRows = tableSourceRows(table);
            return window.PonkotsuTableEditor?.open({
                lang: japanese ? 'ja' : 'en',
                rows: originalRows.map(row => row.slice()), alignments: table.alignments.slice(),
                onCancel: selection.cancel,
                onUpdate(rows, alignments, origins) {
                    if (!selection.current() || (previewButton && !previewContainer.contains(previewButton)) ||
                        !Array.isArray(alignments) || !alignments.length ||
                        !alignments.every(value => ['', 'left', 'center', 'right'].includes(value)) ||
                        !Array.isArray(rows) || !rows.length || !rows.every(row => Array.isArray(row) &&
                            row.length === alignments.length && row.every(value => typeof value === 'string' && !/[\r\n]/.test(value)))) return false;
                    if (origins !== undefined) {
                        const valid = (indices, length, limit) => Array.isArray(indices) && indices.length === length &&
                            Array.from(indices).every(i => i === null || (Number.isInteger(i) && i >= 0 && i < limit));
                        if (!valid(origins?.rowOrigins, rows.length, table.rows.length) ||
                            !valid(origins?.columnOrigins, alignments.length, table.alignments.length)) return false;
                    }
                    const replacement = serializeTable(table, rows, alignments, selection.text, origins);
                    if (replacement === selection.text.slice(table.from, table.to)) {
                        selection.cancel();
                        return true;
                    }
                    const limit = table.from + replacement.length;
                    const caret = Math.min(selection.start, limit);
                    const updated = selection.insert(table.from, table.to, replacement, Math.min(selection.end, limit) - caret, caret);
                    if (previewButton) {
                        const top = previewContainer.scrollTop, left = previewContainer.scrollLeft;
                        drawPreview(updated);
                        const index = previewButton.dataset.tableIndex;
                        queueMicrotask(() => previewContainer.querySelector('button[data-table-index="' + index + '"]')?.focus({ preventScroll: true }));
                        previewContainer.scrollTop = top;
                        previewContainer.scrollLeft = left;
                    }
                    return true;
                }
            });
        }

        if (mermaidEnabled || inline || block || tableEnabled) {
            function editButton(className, caption) {
                const button = document.createElement('button');
                button.type = 'button';
                button.className = className;
                button.textContent = caption;
                button.setAttribute('aria-haspopup', 'dialog');
                button.hidden = true;
                textarea.after(button);
                button.addEventListener('mousedown', event => event.preventDefault());
                return button;
            }
            const button = mermaidEnabled && editButton('ponkotsu-edit-mermaid', label('✎ 図を編集', '✎ Edit diagram'));
            const mathButton = (inline || block) && editButton('ponkotsu-edit-math', label('数式を編集', 'Edit formula'));
            const tableButton = tableEnabled && editButton('ponkotsu-edit-table', label('表を編集', 'Edit table'));
            let frame;
            let model;
            function positionButtons(targets) {
                for (const [control, target] of targets) {
                    if (control) control.hidden = !target;
                }
                if (!targets.some(([, target]) => target) || !textarea.clientHeight) return;
                const editor = textarea.getBoundingClientRect();
                const innerTop = editor.top + textarea.clientTop;
                let top = Math.max(innerTop, 0);
                let bottom = Math.min(innerTop + textarea.clientHeight, window.innerHeight);
                for (let parent = textarea.parentElement; parent; parent = parent.parentElement) {
                    if (/auto|scroll|hidden|clip/.test(getComputedStyle(parent).overflowY)) {
                        const edge = parent.getBoundingClientRect().top + parent.clientTop;
                        top = Math.max(top, edge);
                        bottom = Math.min(bottom, edge + parent.clientHeight);
                    }
                }
                let occupied;
                for (const [control, target] of targets) {
                    if (!target) continue;
                    const range = document.createRange();
                    if (!range.getBoundingClientRect) continue;
                    range.setStart(...pointAt(textarea, model, target.from));
                    range.setEnd(...pointAt(textarea, model, target.from + 1));
                    const first = range.getBoundingClientRect();
                    range.setEnd(...pointAt(textarea, model, target.to));
                    range.setStart(...pointAt(textarea, model, target.to - 1));
                    const last = range.getBoundingClientRect();
                    const height = control.offsetHeight;
                    if (last.bottom <= top || first.top >= bottom || bottom - top < height) {
                        control.hidden = true;
                        continue;
                    }
                    let y = Math.max(top, Math.min(first.top, bottom - height));
                    if (occupied && y < occupied.bottom + 2 && y + height > occupied.top - 2) {
                        y = occupied.bottom + 2 + height <= bottom ? occupied.bottom + 2 : occupied.top - height - 2;
                    }
                    if (y < top) {
                        control.hidden = true;
                        continue;
                    }
                    control.style.top = (textarea.offsetTop + y - editor.top) + 'px';
                    control.style.left = (textarea.offsetLeft + textarea.clientLeft + textarea.clientWidth - control.offsetWidth - 4) + 'px';
                    occupied = { top: y, bottom: y + height };
                }
            }
            function refresh() {
                frame = null;
                const selection = window.getSelection();
                const onButton = (document.activeElement === button || document.activeElement === mathButton || document.activeElement === tableButton) && lastSelection;
                if (isPreviewMode || (!onButton && (!selection.rangeCount ||
                    !textarea.contains(selection.getRangeAt(0).commonAncestorContainer)))) {
                    if (button) button.hidden = true;
                    if (tableButton) tableButton.hidden = true;
                    if (mathButton) mathButton.hidden = true;
                    return;
                }
                if (!model) {
                    const draft = textarea.textContent;
                    if (!(button && draft.includes('mermaid') || mathButton && draft.includes('$') || tableButton && draft.includes('|'))) {
                        if (button) button.hidden = true;
                        if (tableButton) tableButton.hidden = true;
                        if (mathButton) mathButton.hidden = true;
                        return;
                    }
                    model = readEditor(textarea, true);
                }
                const { start, end } = onButton || getContentEditableSelection(textarea, model);
                indexSource(model.text);
                const block = button && diagrams.find(item => item.from <= start && end <= item.to);
                positionButtons([
                    [button, block],
                    [mathButton, mathButton && mathAtSelection(model.text, start, end)],
                    [tableButton, tableButton && tableAtSelection(model.text, start, end)]
                ]);
            }
            function schedule() {
                if (frame == null) frame = requestAnimationFrame(refresh);
            }
            refreshEditButtons = schedule;
            const observer = new MutationObserver(() => { model = null; schedule(); });
            observer.observe(textarea, { subtree: true, childList: true, characterData: true });
            const events = new AbortController();
            for (const event of ['focusin', 'focusout', 'selectionchange']) {
                document.addEventListener(event, schedule, { signal: events.signal });
            }
            window.addEventListener('scroll', schedule, { capture: true, signal: events.signal });
            window.addEventListener('resize', schedule, { signal: events.signal });
            const resizeObserver = window.ResizeObserver && new ResizeObserver(schedule);
            resizeObserver?.observe(textarea);
            if (tableButton) tableButton.addEventListener('click', () => {
                if (isPreviewMode) return;
                const selection = guideSelection(true);
                const table = tableAtSelection(selection.text, selection.start, selection.end);
                if (table) editTable(table, selection);
            });
            if (mathButton) mathButton.addEventListener('click', window.openMathGuide);
            if (button) button.addEventListener('click', () => {
                if (isPreviewMode) return;
                const selection = guideSelection(true);
                const block = mermaidBlocks(selection.text).find(item =>
                    item.from <= selection.start && selection.end <= item.to);
                if (block) editMermaid(block, selection);
            });
            document.addEventListener('turbo:before-cache', () => {
                observer.disconnect();
                resizeObserver?.disconnect();
                events.abort();
                cancelAnimationFrame(frame);
                if (button) button.remove();
                if (mathButton) mathButton.remove();
                if (tableButton) tableButton.remove();
            }, { once: true });
        }

        window.openMermaidGuide = function() {
            if (!textarea || isPreviewMode || !toolbar?.querySelector('#toolbar-mermaid-btn') || !window.PonkotsuMermaidGuide) return;
            const { text, start, end, current, cancel, insert } = guideSelection();
            const opened = window.PonkotsuMermaidGuide.open({
                lang: japanese ? 'ja' : 'en', host: previewContainer || textarea,
                onCancel: cancel,
                onInsert(source) {
                    if (!current() || typeof source !== 'string' || !source.trim()) return false;
                    const blank = mermaidBlocks(text).find(block => block.bodyStart <= start &&
                        end <= block.bodyEnd && !text.slice(block.bodyStart, block.bodyEnd).trim());
                    if (blank) {
                        insert(blank.from, blank.to, replaceDiagramBody(text, blank, source), 0);
                        adaptive?.applied('mermaid');
                        return true;
                    }
                    const prefix = start && text[start - 1] !== '\n' ? '\n' : '';
                    const suffix = start < text.length && text[start] !== '\n' ? '\n' : '';
                    const fence = mermaidFence(source);
                    insert(start, start, prefix + fence + 'mermaid\n' + source + '\n' + fence + suffix, end - start);
                    adaptive?.applied('mermaid');
                    return true;
                }
            });
            if (opened) adaptive?.applied('mermaid_guide');
        };

        window.getCaretPosition = function() {
            if (!textarea) return { start: 0, end: 0 };
            const { start, end } = getContentEditableSelection(textarea);
            return { start, end };
        };
        window.getContentEditableSelection = getContentEditableSelection;
        window.setContentEditableSelection = setContentEditableSelection;
        window._debugGetOffsetInContainer = (element, node, offset) =>
            offsetAt(readEditor(element, true), node, offset);

        window.insertMarkdown = function(before, after = '') {
            if (!textarea || isPreviewMode) return;
            const selection = window.getSelection();
            if (!selection.rangeCount ||
                !textarea.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
            const result = applyMarkdownToContentEditable(textarea, before, after);
            if (result.success && (before || after)) adaptive?.applied(adaptive.clickedTool());
            return result;
        };

        function requestWritingText(title, example) {
            const dialog = document.createElement('dialog');
            dialog.id = 'ponkotsu-writing-dialog';
            dialog.setAttribute('aria-labelledby', 'ponkotsu-writing-label');
            const form = document.createElement('form');
            const caption = document.createElement('label');
            caption.id = 'ponkotsu-writing-label';
            caption.htmlFor = 'ponkotsu-writing-input';
            caption.textContent = title;
            const input = document.createElement('input');
            input.id = caption.htmlFor;
            input.type = 'text';
            input.placeholder = example;
            input.required = true;
            const actions = document.createElement('div');
            const cancel = document.createElement('button');
            cancel.type = 'button';
            cancel.textContent = label('キャンセル', 'Cancel');
            const submit = document.createElement('button');
            submit.type = 'submit';
            submit.textContent = label('挿入', 'Insert');
            submit.disabled = true;
            actions.append(cancel, submit);
            form.append(caption, input, actions);
            dialog.append(form);
            adaptive?.close();
            document.body.append(dialog);

            return new Promise(resolve => {
                function finish(value) {
                    dialog.remove();
                    resolve(value);
                }
                let composing = false;
                let imeKey = false;
                input.addEventListener('compositionstart', () => { composing = true; });
                input.addEventListener('compositionend', () => { composing = false; });
                input.addEventListener('input', () => { submit.disabled = !input.value.trim(); });
                dialog.addEventListener('keydown', event => {
                    imeKey = composing || event.isComposing || event.keyCode === 229;
                    if (event.key === 'Escape' && !imeKey) {
                        event.preventDefault();
                        finish(null);
                    }
                });
                dialog.addEventListener('keyup', () => { imeKey = false; });
                cancel.addEventListener('click', () => finish(null));
                dialog.addEventListener('cancel', event => {
                    event.preventDefault();
                    if (!composing && !imeKey) finish(null);
                });
                form.addEventListener('submit', event => {
                    event.preventDefault();
                    const value = input.value.trim();
                    if (value && !composing && !imeKey) finish(value);
                });
                if (typeof dialog.showModal === 'function') dialog.showModal();
                else dialog.setAttribute('open', '');
                input.focus();
            });
        }

        window.applyWritingTool = async function(tool) {
            if (!textarea || isPreviewMode) return;
            if (document.getElementById('ponkotsu-writing-dialog')) return;
            const model = readEditor(textarea, true);
            const text = model.text;
            const selection = window.getSelection();
            const inEditor = selection.rangeCount && textarea.contains(selection.getRangeAt(0).commonAncestorContainer);
            if (!inEditor && selection.rangeCount && !selection.isCollapsed) return;
            let { start, end } = inEditor ? getContentEditableSelection(textarea, model) :
                (lastSelection || { start: text.length, end: text.length });
            if (tool === 'inline_math' || tool === 'block_math') {
                if (toolbar && !allowedMath(tool === 'inline_math' ? 'inline' : 'block')) return;
                const math = mathAtSelection(text, start, end);
                if (math) return editMath(math, guideSelection(true));
            }
            if (tool === 'mermaid' && mermaidEnabled) {
                const block = mermaidBlocks(text).find(block => block.from <= start && end <= block.to);
                if (block) return editMermaid(block, guideSelection(true));
            }
            const selected = text.slice(start, end);
            async function readInput(title, example) {
                const value = await requestWritingText(title, example);
                if (!textarea.isConnected || isPreviewMode || readEditor(textarea).text !== text) return null;
                if (value === null) setContentEditableSelection(textarea, start, end);
                return value;
            }
            let replacement;
            let suffix = '';
            let selectFrom = 0;
            let selectLength = 0;

            const wrappers = {
                bold_italic: ['***', '***'],
                sup: ['<sup>', '</sup>'],
                sub: ['<sub>', '</sub>'],
                kbd: ['<kbd>', '</kbd>'],
                inline_math: ['$', '$'],
                comment: ['<!-- ', ' -->']
            };
            if (Object.hasOwn(wrappers, tool)) {
                const [open, close] = wrappers[tool];
                replacement = open + selected + close;
                selectFrom = selected ? replacement.length : open.length;
            } else if (tool === 'block_math' || tool === 'mermaid') {
                const diagram = tool === 'mermaid';
                const body = selected || (diagram ? label('flowchart TD\n    A[開始] --> B[終了]', 'flowchart TD\n    A[Start] --> B[End]') : '');
                const fence = diagram ? mermaidFence(body) : '$$';
                const prefix = (start && text[start - 1] !== '\n' ? '\n' : '') + fence + (diagram ? 'mermaid\n' : '\n');
                replacement = prefix + body + '\n' + fence + (end < text.length && text[end] !== '\n' ? '\n' : '');
                selectFrom = selected ? replacement.length : prefix.length;
                selectLength = selected ? 0 : body.length;
            } else if (tool === 'indent' || tool === 'outdent') {
                const from = start;
                const to = end;
                start = text.slice(0, from).lastIndexOf('\n') + 1;
                const boundary = text.indexOf('\n', to > from ? to - 1 : to);
                end = boundary < 0 ? text.length : boundary;
                const changeLines = value => tool === 'indent' ? value.replace(/^/gm, '  ') : value.replace(/^ {1,2}/gm, '');
                replacement = changeLines(text.slice(start, end));
                if (replacement === text.slice(start, end)) return;
                selectFrom = changeLines(text.slice(start, from)).length;
                selectLength = changeLines(text.slice(start, Math.min(to, end))).length - selectFrom + Math.max(0, to - end);
            } else if (tool === 'escape') {
                replacement = selected ? selected.replace(/[!-/:-@\[-`{-~]/g, '\\$&') : '\\';
                selectFrom = replacement.length;
            } else if (tool === 'clear_formatting') {
                if (!selected) return;
                const lineStart = text.slice(0, start).lastIndexOf('\n') + 1;
                const nextBreak = text.indexOf('\n', end);
                const lineEnd = nextBreak < 0 ? text.length : nextBreak;
                const removed = [];
                function collectMarkers(value, offset) {
                    const inline = /\\.|(?<!`)(`+)(?!`)([^\n]+?)(?<!`)\1(?!`)|((?<!\*)\*{1,3}(?!\*)|~~|==|(?<![\p{L}\p{N}_])_{1,3}(?!_))(?!\s)((?:\\[^\n]|[^\\\n])+?)(?<!\s)\3(?!(?<=_)[\p{L}\p{N}_]|(?<=\*)\*)|<(sup|sub|kbd)>([^\n]*?)<\/\5>/gu;
                    for (const match of value.matchAll(inline)) {
                        const [, code, , marker, content, tag, tagContent] = match;
                        if (!code && !marker && !tag) continue;
                        const openSize = tag ? tag.length + 2 : (code || marker).length;
                        const closeSize = tag ? tag.length + 3 : openSize;
                        const left = offset + match.index;
                        const right = left + match[0].length;
                        if (right <= start || end <= left) continue;
                        if (!code) collectMarkers(tag ? tagContent : content, left + openSize);
                        if (left + openSize === start && right - closeSize === end) {
                            start = left;
                            end = right;
                        }
                        if (start <= left && right <= end) {
                            removed.push([left, openSize], [right - closeSize, closeSize]);
                        }
                    }
                }
                collectMarkers(text.slice(lineStart, lineEnd), lineStart);
                if (!removed.length) return;
                let position = start;
                replacement = '';
                for (const [index, size] of removed.sort((a, b) => a[0] - b[0])) {
                    replacement += text.slice(position, index);
                    position = index + size;
                }
                replacement += text.slice(position, end);
                selectLength = replacement.length;
            } else if (tool === 'highlight') {
                replacement = selected ? selected.replace(/\S(?:[^\r\n]*\S)?/g, '==$&==') : '====';
                selectFrom = selected ? replacement.length : 2;
            } else if (tool === 'footnote') {
                const note = await readInput(label('脚注の本文', 'Footnote text'), label('例：出典や補足説明', 'e.g. Source or additional context'));
                if (note === null) return;
                const used = new Set(Array.from(text.matchAll(/\[\^(\d+)\]/g), match => Number(match[1])));
                let number = 1;
                while (used.has(number)) number++;
                const reference = '[^' + number + ']';
                replacement = selected + reference;
                selectFrom = replacement.length;
                const tail = text.slice(end);
                suffix = (tail.endsWith('\n\n') ? '' : tail.endsWith('\n') ? '\n' : '\n\n') + reference + ': ' + note;
            } else if (tool === 'ruby') {
                const reading = await readInput(label('ルビの読み', 'Ruby reading'), label('例：かんじ', 'e.g. kanji'));
                if (reading === null) return;
                const base = escapeWritingText(selected || label('親文字', 'Base text'));
                replacement = '<ruby>' + base + '<rt>' + escapeWritingText(reading) + '</rt></ruby>';
                selectFrom = selected ? replacement.length : '<ruby>'.length;
                selectLength = selected ? 0 : base.length;
            } else if (tool === 'details') {
                const summary = await readInput(label('折りたたみの見出し', 'Details summary'), label('例：詳しい手順', 'e.g. Detailed steps'));
                if (summary === null) return;
                const prefix = (start && text[start - 1] !== '\n' ? '\n' : '') +
                    '<details>\n<summary>' + escapeWritingText(summary) + '</summary>\n\n';
                replacement = prefix + selected + '\n\n</details>' +
                    (end < text.length && text[end] !== '\n' ? '\n' : '');
                selectFrom = selected ? replacement.length : prefix.length;
            } else {
                return;
            }
            const updated = text.slice(0, start) + replacement + text.slice(end) + suffix;
            writeEditor(textarea, updated);
            setContentEditableSelection(textarea, start + selectFrom, start + selectFrom + selectLength);
            textarea.dispatchEvent(new Event('input', { bubbles: true }));
            if (!selected && (tool === 'inline_math' || tool === 'block_math')) {
                emptyMath = {
                    text: updated, from: start, to: start + replacement.length, caret: start + selectFrom,
                    mode: tool === 'block_math' ? 'block' : 'inline'
                };
            }
            if (updated !== text) adaptive?.applied(tool);
        };

        function escapeWritingText(value) {
            return value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
                .replaceAll('"', '&quot;').replaceAll("'", '&#39;');
        }

        window.insertCode = function() {
            if (!textarea || isPreviewMode) return;

            // Check if element is contenteditable
            const isContentEditable = textarea.isContentEditable;

            let selectedText;
            if (isContentEditable) {
                const selection = getContentEditableSelection(textarea);
                selectedText = selection.selectedText;
            } else {
                selectedText = textarea.value.substring(textarea.selectionStart, textarea.selectionEnd);
            }

            if (selectedText.includes('\n')) {
                // Use code block if line breaks are included
                insertMarkdown('```\n', '\n```');
            } else {
                // Use code span for single line
                insertMarkdown('`', '`');
            }
        }

        function updatePreviewDiagram(slot, source) {
            const top = previewContainer.scrollTop;
            const left = previewContainer.scrollLeft;
            const pre = document.createElement('pre');
            pre.className = 'ponkotsu-mermaid';
            pre.dataset.mermaidIndex = slot.dataset.mermaidSlot;
            pre.textContent = source;
            slot.style.minHeight = slot.getBoundingClientRect().height + 'px';
            slot.replaceChildren(pre);
            const rendered = window.PonkotsuRender?.render(previewContainer);
            const edit = slot.querySelector('.ponkotsu-edit-diagram-button');
            queueMicrotask(() => edit?.focus({ preventScroll: true }));
            Promise.resolve(rendered).finally(() => {
                if (slot.querySelector('.ponkotsu-edit-diagram-button') === edit) slot.style.minHeight = '';
            });
            previewContainer.scrollTop = top;
            previewContainer.scrollLeft = left;
        }

        function destroyPreviewTableRanges() {
            for (const controller of previewTableRanges) controller.destroy();
            previewTableRanges.length = 0;
        }

        function drawPreview(text) {
            destroyPreviewTableRanges();
            previewText = text;
            previewContainer.replaceChildren(window.postwpPreviewFragment(convertMarkdownToHtml(text)));
            for (const button of previewContainer.querySelectorAll('button.ponkotsu-copy-table-button')) {
                const lang = label('ja', 'en');
                const copy = range => {
                    if (!isPreviewMode || !tableEnabled || !previewContainer.contains(button) ||
                        readEditor(textarea).text !== previewText) return;
                    indexSource(previewText);
                    const table = tables[Number(button.dataset.copyTableIndex)];
                    if (table) return window.PonkotsuTableEditor?.copyForExcel(tableSourceRows(table), button, lang, range);
                };
                button.addEventListener('click', () => copy());
                const table = button.parentElement.nextElementSibling?.querySelector('table.ponkotsu-md-editor-table');
                if (table && window.PonkotsuTableRange) {
                    previewTableRanges.push(window.PonkotsuTableRange.attach({ table, copyButton: button, lang, onCopy: copy }));
                }
            }
            for (const button of previewContainer.querySelectorAll('button.ponkotsu-edit-table-button')) {
                button.addEventListener('click', () => {
                    const selection = guideSelection(true);
                    if (isPreviewMode && tableEnabled && selection.text === previewText && previewContainer.contains(button)) {
                        indexSource(selection.text);
                        const table = tables[Number(button.dataset.tableIndex)];
                        if (table) editTable(table, selection, button);
                    }
                });
            }
            for (const formula of previewContainer.querySelectorAll('.ponkotsu-math[data-math-index]')) {
                const slot = document.createElement(formula.dataset.display === 'block' ? 'div' : 'span');
                slot.dataset.mathSlot = formula.dataset.mathIndex;
                formula.replaceWith(slot);
                slot.append(formula);
            }
            for (const pre of previewContainer.querySelectorAll('pre.ponkotsu-mermaid[data-mermaid-index]')) {
                const slot = document.createElement('div');
                slot.dataset.mermaidSlot = pre.dataset.mermaidIndex;
                pre.replaceWith(slot);
                slot.append(pre);
            }
            previewContainer.style.display = 'block';
            window.PonkotsuRender?.render(previewContainer);
        }

        // Preview toggle functionality
        window.togglePreview = function() {
            if (!textarea || !previewContainer) {
                console.warn('Preview elements not found');
                return;
            }

            try {
                documentRevision++;
                isPreviewMode = !isPreviewMode;
                refreshEditButtons?.();

                if (isPreviewMode) {
                    // Switch to preview mode
                    // Check if element is contenteditable and get text
                    const isContentEditable = textarea.isContentEditable;

                    const markdownText = isContentEditable ?
                        readEditor(textarea).text :
                        (textarea.value || '');

                    drawPreview(markdownText);
                    textarea.style.display = 'none';

                } else {
                    // Return to edit mode
                    destroyPreviewTableRanges();
                    previewContainer.style.display = 'none';
                    textarea.style.display = 'block';

                }
                textarea.classList.toggle('preview-active', isPreviewMode);
                toolbar?.querySelectorAll('button').forEach(button => {
                    if (button !== previewToggle) button.disabled = isPreviewMode;
                });
                if (isPreviewMode) adaptive?.close();
                else adaptive?.render();
                const previewLabel = previewToggle?.querySelector('span');
                if (previewLabel) previewLabel.textContent = isPreviewMode ?
                    label('編集に戻る', 'Back to Edit') : label('プレビュー', 'Preview');
                window.dispatchEvent(new Event('postwp-change'));
            } catch (e) {
                console.error('Error toggling preview:', e);
            }
        };

        // Apply Markdown formatting (generic and tested implementation)
        function applyMarkdownFormatting(before, after, options = {}) {
            if (isPreviewMode) return;
            // Default options
            const defaultOptions = {
                cursorBetweenMarkers: true,
                selectAfterApply: false,
                preserveSelection: false
            };
            const opts = { ...defaultOptions, ...options };

            // Check if we're working with contenteditable element
            const isContentEditable = textarea && textarea.isContentEditable;

            if (isContentEditable) {
                return applyMarkdownToContentEditable(textarea, before, after);
            } else if (textarea) {
                return applyMarkdownToTextarea(textarea, before, after, opts);
            }
        }

        function applyMarkdownToContentEditable(element, before, after) {
            const model = readEditor(element, true);
            const { start, end, selectedText } = getContentEditableSelection(element, model);
            const text = model.text.slice(0, start) + before + selectedText + after + model.text.slice(end);
            writeEditor(element, text);
            const cursor = start + before.length + selectedText.length + (start === end ? 0 : after.length);
            setContentEditableSelection(element, cursor, cursor);
            element.dispatchEvent(new Event('input', { bubbles: true }));
            return { success: true, selectedText, appliedFormatting: { before, after } };
        }

        function applyMarkdownToTextarea(textarea, before, after, options) {
            const start = textarea.selectionStart;
            const end = textarea.selectionEnd;
            const selectedText = textarea.value.substring(start, end);

            const beforeText = textarea.value.substring(0, start);
            const afterText = textarea.value.substring(end);

            let newText;
            let newCursorPos;

            if (selectedText.length > 0) {
                newText = beforeText + before + selectedText + after + afterText;

                if (options.preserveSelection) {
                    const newStart = start + before.length;
                    const newEnd = newStart + selectedText.length;
                    textarea.setSelectionRange(newStart, newEnd);
                } else if (options.selectAfterApply) {
                    const newStart = start;
                    const newEnd = start + before.length + selectedText.length + after.length;
                    textarea.setSelectionRange(newStart, newEnd);
                } else {
                    newCursorPos = start + before.length + selectedText.length + after.length;
                }
            } else {
                newText = beforeText + before + after + afterText;

                if (options.cursorBetweenMarkers) {
                    newCursorPos = start + before.length;
                } else {
                    newCursorPos = start + before.length + after.length;
                }
            }

            textarea.value = newText;
            textarea.focus();

            if (newCursorPos !== undefined) {
                textarea.setSelectionRange(newCursorPos, newCursorPos);
            }

            return {
                success: true,
                originalText: beforeText + selectedText + afterText,
                newText: newText,
                selectedText: selectedText,
                appliedFormatting: { before, after }
            };
        }

        // Specific formatting functions using the generic implementation
        function applyBold() {
            return applyMarkdownFormatting('**', '**', { cursorBetweenMarkers: true });
        }

        function applyItalic() {
            return applyMarkdownFormatting('*', '*', { cursorBetweenMarkers: true });
        }

        function applyStrikethrough() {
            return applyMarkdownFormatting('~~', '~~', { cursorBetweenMarkers: true });
        }

        function applyCode() {
            return applyMarkdownFormatting('`', '`', { cursorBetweenMarkers: true });
        }

        function applyLink() {
            return applyMarkdownFormatting('[', '](https://)', {
                cursorBetweenMarkers: false,
                selectAfterApply: false
            });
        }

        function applyHeading(level = 2) {
            const marker = '#'.repeat(Math.max(1, Math.min(6, level))) + ' ';
            return applyMarkdownFormatting(marker, '', {
                cursorBetweenMarkers: false
            });
        }

        function applyList() {
            return applyMarkdownFormatting('- ', '', {
                cursorBetweenMarkers: false
            });
        }

        function applyOrderedList() {
            if (isPreviewMode) return;
            const { text, start, end, insert } = guideSelection(true);
            const from = text.slice(0, start).lastIndexOf('\n') + 1;
            if (start === end) {
                const indent = text.slice(from).match(/^[ \t]*/)[0].length;
                insert(from + indent, from + indent, '1. ', 0, Math.max(start, from + indent) + 3);
                return;
            }
            const last = text[end - 1] === '\n' ? end - 1 : end;
            const newline = text.indexOf('\n', last);
            const to = newline < 0 ? text.length : newline;
            const numbered = text.slice(from, to).split('\n').map((line, i) =>
                line.replace(/^([ \t]*)(?:\d{1,9}[.)][ \t]+)?/, (_, indent) => indent + (i + 1) + '. ')).join('\n');
            insert(from, to, numbered, numbered.length, from);
        }

        function continueOrderedList(event) {
            if (event.key !== 'Enter' || event.defaultPrevented || event.isComposing || event.keyCode === 229 ||
                event.shiftKey || event.ctrlKey || event.metaKey || event.altKey || isPreviewMode) return;
            const { text, start, end, insert } = guideSelection(true);
            if (start !== end) return;
            const from = text.slice(0, start).lastIndexOf('\n') + 1;
            const newline = text.indexOf('\n', start);
            const to = newline < 0 ? text.length : newline;
            const line = text.slice(from, to);
            const marker = /^([ \t]*)(\d{1,9})([.)])[ \t]+/.exec(line);
            if (!marker || start < from + marker[0].length) return;
            for (const { block, match } of markdownTokens(text)) {
                if (match.index > start) break;
                if (block && start <= block.to) return;
            }
            event.preventDefault();
            if (!line.slice(marker[0].length).trim()) {
                insert(from, to, '', 0);
            } else {
                insert(start, start, '\n' + marker[1] + (Number(marker[2]) + 1) + marker[3] + ' ', 0);
            }
        }

        function applyBlockquote() {
            return applyMarkdownFormatting('> ', '', {
                cursorBetweenMarkers: false
            });
        }

        function tableTemplate(rows, columns) {
            const line = makeCell => '| ' + Array.from({ length: columns }, (_, i) => makeCell(i)).join(' | ') + ' |';
            const lines = [line(i => '列' + (i + 1)), '|' + '-----|'.repeat(columns)];
            for (let r = 1; r < rows; r++) {
                lines.push(line(i => 'セル' + ((r - 1) * columns + i + 1)));
            }
            return lines.join('\n') + '\n\n';
        }

        function applyTable(trigger = toolbar?.querySelector('#toolbar-table-btn')) {
            if (!textarea || isPreviewMode || (toolbar && !tableEnabled) || document.getElementById('ponkotsu-table-picker')) return;
            const model = readEditor(textarea, true);
            const selection = window.getSelection();
            const inEditor = selection.rangeCount && textarea.contains(selection.getRangeAt(0).commonAncestorContainer);
            const { start, end } = inEditor ? getContentEditableSelection(textarea, model) :
                (lastSelection || { start: model.text.length, end: model.text.length });
            const table = tableEnabled && tableAtSelection(model.text, start, end);
            if (table) return editTable(table, guideSelection(true));
            const anchor = trigger?.closest('#toolbar-toolbox') ? toolbar.querySelector('#toolbar-toolbox-btn') : trigger;
            adaptive?.close();

            const picker = document.createElement('dialog');
            picker.id = 'ponkotsu-table-picker';
            picker.setAttribute('aria-label', label('表のサイズ', 'Table size'));
            const dimensions = document.createElement('strong');
            const hint = document.createElement('small');
            hint.id = 'ponkotsu-table-picker-hint';
            hint.textContent = label('行数には見出し行を含みます', 'Row count includes the header row');
            picker.setAttribute('aria-describedby', hint.id);
            const grid = document.createElement('div');
            grid.className = 'ponkotsu-table-grid';
            const sizeLabel = (r, c) => label(r + '行 × ' + c + '列',
                r + (r === 1 ? ' row' : ' rows') + ' × ' + c + (c === 1 ? ' column' : ' columns'));
            for (let row = 1; row <= 10; row++) {
                for (let col = 1; col <= 10; col++) {
                    const cell = document.createElement('button');
                    cell.type = 'button';
                    cell.dataset.row = row;
                    cell.dataset.col = col;
                    cell.setAttribute('aria-label', sizeLabel(row, col));
                    grid.append(cell);
                }
            }
            picker.append(dimensions, hint, grid);
            (textarea.closest('.markdown-editor') || document.body).append(picker);
            let row = 1;
            let col = 1;
            function highlight(r, c) {
                row = r;
                col = c;
                dimensions.textContent = sizeLabel(row, col);
                for (const cell of grid.children) {
                    cell.tabIndex = Number(cell.dataset.row) === row && Number(cell.dataset.col) === col ? 0 : -1;
                    cell.classList.toggle('selected', Number(cell.dataset.row) <= row && Number(cell.dataset.col) <= col);
                }
            }
            function position() {
                const bounds = anchor?.getBoundingClientRect() || textarea.getBoundingClientRect();
                const left = Math.min(bounds.left, document.documentElement.clientWidth - picker.offsetWidth - 8);
                const top = bounds.bottom + 4 + picker.offsetHeight <= window.innerHeight ?
                    bounds.bottom + 4 : bounds.top - picker.offsetHeight - 4;
                picker.style.left = Math.max(8, left) + 'px';
                picker.style.top = Math.max(8, top) + 'px';
            }
            const events = new AbortController();
            const listener = { signal: events.signal };
            function close() {
                events.abort();
                if (picker.open && typeof picker.close === 'function') picker.close();
                picker.remove();
            }
            function finish(cell) {
                close();
                if (!textarea.isConnected || isPreviewMode || readEditor(textarea).text !== model.text) return;
                if (!cell) {
                    setContentEditableSelection(textarea, start, end);
                    return;
                }
                const before = model.text.slice(0, start);
                const prefix = !before || before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n';
                const insertion = prefix + tableTemplate(Number(cell.dataset.row), Number(cell.dataset.col));
                writeEditor(textarea, before + insertion + model.text.slice(start));
                setContentEditableSelection(textarea, start + insertion.length, start + insertion.length);
                textarea.dispatchEvent(new Event('input', { bubbles: true }));
                adaptive?.applied('table');
            }
            function highlightCell(event) {
                const cell = event.target.closest('button');
                if (cell) highlight(Number(cell.dataset.row), Number(cell.dataset.col));
            }
            grid.addEventListener('pointerover', highlightCell);
            grid.addEventListener('focusin', highlightCell);
            grid.addEventListener('click', event => {
                const cell = event.target.closest('button');
                if (cell) finish(cell);
            });
            picker.addEventListener('keydown', event => {
                const arrows = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] };
                if (event.key === 'Escape') {
                    event.preventDefault();
                    finish();
                } else if (event.key === 'Enter') {
                    event.preventDefault();
                    finish(grid.children[(row - 1) * 10 + col - 1]);
                } else if (Object.hasOwn(arrows, event.key)) {
                    event.preventDefault();
                    const [dy, dx] = arrows[event.key];
                    const next = (Math.min(10, Math.max(1, row + dy)) - 1) * 10 + Math.min(10, Math.max(1, col + dx)) - 1;
                    grid.children[next].focus();
                }
            });
            picker.addEventListener('cancel', event => { event.preventDefault(); finish(); });
            document.addEventListener('click', event => {
                if (!picker.contains(event.target) && !trigger?.contains(event.target)) finish();
                else if (event.target === picker) {
                    const rect = picker.getBoundingClientRect();
                    if (event.clientX < rect.left || event.clientX > rect.right ||
                        event.clientY < rect.top || event.clientY > rect.bottom) finish();
                }
            }, listener);
            document.addEventListener('turbo:before-cache', close, listener);
            window.addEventListener('resize', position, listener);
            highlight(1, 1);
            if (typeof picker.showModal === 'function') picker.showModal();
            else picker.setAttribute('open', '');
            position();
            grid.firstElementChild.focus();
        }

        // Enhanced code function with block detection
        function applyCodeSmart() {
            const isContentEditable = textarea && textarea.isContentEditable;

            let selectedText;
            if (isContentEditable) {
                const selection = getContentEditableSelection(textarea);
                selectedText = selection.selectedText;
            } else {
                selectedText = textarea.value.substring(textarea.selectionStart, textarea.selectionEnd);
            }

            if (selectedText && selectedText.includes('\n')) {
                // Use code block if line breaks are included
                return applyMarkdownFormatting('```\n', '\n```', {
                    cursorBetweenMarkers: false
                });
            } else {
                // Use inline code for single line
                return applyCode();
            }
        }

        // Expose functions globally
        window.applyMarkdownFormatting = applyMarkdownFormatting;
        window.applyBold = applyBold;
        window.applyItalic = applyItalic;
        window.applyStrikethrough = applyStrikethrough;
        window.applyCode = applyCode;
        window.applyCodeSmart = applyCodeSmart;
        window.applyLink = applyLink;
        window.applyHeading = applyHeading;
        window.applyList = applyList;
        window.applyOrderedList = applyOrderedList;
        window.applyBlockquote = applyBlockquote;
        window.applyTable = applyTable;

        // Allowed script tag sources (whitelist)
        const ALLOWED_SCRIPT_SOURCES = [
            'https://platform.twitter.com/widgets.js',
            'https://www.youtube.com/iframe_api',
            'https://connect.facebook.net/en_US/sdk.js',
            'https://www.instagram.com/embed.js'
        ];

        // HTML entities map
        const HTML_ENTITIES = {
            '&amp;': '&',
            '&lt;': '<',
            '&gt;': '>',
            '&quot;': '"',
            '&#x27;': "'",
            '&#39;': "'",
            '&mdash;': '—',
            '&ndash;': '–',
            '&hellip;': '…',
            '&nbsp;': ' ',
            '&copy;': '©',
            '&reg;': '®',
            '&trade;': '™',
            '&laquo;': '«',
            '&raquo;': '»',
            '&ldquo;': '"',
            '&rdquo;': '"',
            '&lsquo;': '\'',
            '&rsquo;': '\'',
            '&bull;': '•',
            '&middot;': '·',
            '&sect;': '§',
            '&para;': '¶',
            '&dagger;': '†',
            '&Dagger;': '‡',
            '&permil;': '‰',
            '&prime;': '′',
            '&Prime;': '″',
            '&lsaquo;': '‹',
            '&rsaquo;': '›',
            '&oline;': '‾',
            '&frasl;': '⁄',
            '&euro;': '€',
            '&image;': 'ℑ',
            '&weierp;': '℘',
            '&real;': 'ℜ',
            '&alefsym;': 'ℵ',
            '&larr;': '←',
            '&uarr;': '↑',
            '&rarr;': '→',
            '&darr;': '↓',
            '&harr;': '↔',
            '&crarr;': '↵'
        };

        // Complex HTML structure protection (script execution support)
        class HTMLSanitizer {
            constructor(source) {
                this.protectedElements = [];
                this.placeholderMap = new Map();
                this.placeholderCounter = 0;
                this.foundScripts = [];
                this.prefix = '\uE000' + Math.random().toString(36).slice(2);
                while (source.includes(this.prefix)) this.prefix += '\uE000';
            }

            // Generate placeholder
            generatePlaceholder(type = 'ELEMENT') {
                const placeholder = `${this.prefix}${type}${this.placeholderCounter}\uE001`;
                this.placeholderCounter++;
                return placeholder;
            }

            protect(value) {
                const placeholder = this.generatePlaceholder();
                this.placeholderMap.set(placeholder, value);
                return placeholder;
            }

            protectCode(source) {
                let result = '';
                let start = 0;
                let mermaidIndex = 0;
                let mathIndex = 0;
                for (const { match, block, math, end } of markdownTokens(source)) {
                    result += source.slice(start, match.index);
                    const [, , , ticks, code, escaped] = match;
                    if (block) {
                        const body = source.slice(block.bodyStart, block.bodyEnd);
                        const index = block.mermaid && block.closed && mermaidEnabled ?
                            ' data-mermaid-index="' + mermaidIndex++ + '"' : '';
                        result += this.protect(block.mermaid ?
                            `<pre class="ponkotsu-mermaid"${index}>${escapeWritingText(body.replace(/\r?\n$/, ''))}</pre>` :
                            `<pre class="bg-light p-3 rounded"><code>${escapeWritingText(body)}</code></pre>`);
                    } else if (ticks) {
                        result += this.protect(ticks.length >= 3 ?
                            `<pre class="bg-light p-3 rounded"><code>${escapeWritingText(code)}</code></pre>` :
                            `<code class="bg-light px-1 rounded">${escapeWritingText(code)}</code>`);
                    } else if (escaped) {
                        result += this.protect(escapeWritingText(escaped));
                    } else if (math) {
                        const tag = math.mode === 'block' ? 'div' : 'span';
                        const index = allowedMath(math.mode) ? ' data-math-index="' + mathIndex + '"' : '';
                        mathIndex++;
                        result += this.protect(`<${tag} class="ponkotsu-math" data-display="${math.mode}"${index}>${escapeWritingText(math.tex)}</${tag}>`);
                    }
                    start = end;
                }
                return result + source.slice(start);
            }

            // Protect Twitter embeds (script separation)
            protectTwitterEmbeds(html) {
                // Detect and save Twitter script tag
                const scriptRegex = /<script[^>]*src="https:\/\/platform\.twitter\.com\/widgets\.js"[^>]*><\/script>/gi;
                html = html.replace(scriptRegex, (match) => {
                    this.foundScripts.push(match);
                    return ''; // Remove script tag (execute manually later)
                });

                // Protect only blockquote
                const blockquoteRegex = /<blockquote[^>]*class="twitter-tweet"[^>]*>[\s\S]*?<\/blockquote>/gi;
                html = html.replace(blockquoteRegex, (match) => {
                    if (match.includes(this.prefix)) return match;
                    const placeholder = this.generatePlaceholder('TWITTER_BLOCKQUOTE');
                    this.protectedElements.push(match);
                    this.placeholderMap.set(placeholder, match);
                    return placeholder;
                });

                return html;
            }

            // Protect individual HTML tags
            protectAllowedTags(html) {
                html = html.replace(/<\/?(?:ruby|rt|details|summary|sup|sub|kbd)>/gi, tag => this.protect(tag.toLowerCase()));
                const allowedTags = [
                    'blockquote', 'p', 'a', 'strong', 'em', 'code', 'del', 'b', 'i', 'u',
                    'br', 'hr', 'img', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
                    'table', 'thead', 'tbody', 'tr', 'th', 'td', 'div', 'span'
                ];

                allowedTags.forEach(tag => {
                    // Self-closing tags
                    if (['br', 'hr', 'img'].includes(tag)) {
                        const regex = new RegExp(`<${tag}[^>]*\/?>`, 'gi');
                        html = html.replace(regex, (match) => {
                            if (this.isValidTag(tag, match)) {
                                const placeholder = this.generatePlaceholder(tag.toUpperCase());
                                this.protectedElements.push(match);
                                this.placeholderMap.set(placeholder, match);
                                return placeholder;
                            }
                            return match;
                        });
                    } else {
                        // Opening tag
                        const openRegex = new RegExp(`<${tag}(\\s[^>]*)?\\s*>`, 'gi');
                        html = html.replace(openRegex, (match, attributes) => {
                            if (this.isValidTag(tag, match)) {
                                const placeholder = this.generatePlaceholder(`${tag.toUpperCase()}_OPEN`);
                                this.protectedElements.push(match);
                                this.placeholderMap.set(placeholder, match);
                                return placeholder;
                            }
                            return match;
                        });

                        // Closing tag
                        const closeRegex = new RegExp(`</${tag}>`, 'gi');
                        html = html.replace(closeRegex, (match) => {
                            const placeholder = this.generatePlaceholder(`${tag.toUpperCase()}_CLOSE`);
                            this.protectedElements.push(match);
                            this.placeholderMap.set(placeholder, match);
                            return placeholder;
                        });
                    }
                });

                return html;
            }

            // Tag validity check
            isValidTag(tagName, tagContent) {
                if (tagContent.includes(this.prefix)) return false;
                const tag = tagName.toLowerCase();

                // img、aタグのURL検証
                if (tag === 'img' || tag === 'a') {
                    const srcMatch = tagContent.match(/(?:src|href)\s*=\s*["']([^"']+)["']/i);
                    if (srcMatch) {
                        return this.isValidUrl(srcMatch[1]);
                    }
                }

                return true;
            }

            // URL検証
            isValidUrl(url) {
                if (!url) return false;

                // 相対パスは許可
                if (url.startsWith('/')) return true;

                try {
                    const urlObj = new URL(url);
                    return urlObj.protocol === 'http:' || urlObj.protocol === 'https:';
                } catch {
                    return false;
                }
            }

            // Restore protected tags
            restoreProtectedElements(html) {
                // Restore in reverse order
                Array.from(this.placeholderMap.entries()).reverse().forEach(([placeholder, original]) => {
                    html = html.replaceAll(placeholder, () => original);
                });

                return html;
            }

            // Get detected scripts
            getFoundScripts() {
                return this.foundScripts;
            }

            // Reset
            reset() {
                this.protectedElements = [];
                this.placeholderMap.clear();
                this.placeholderCounter = 0;
                this.foundScripts = [];
            }
        }

        // Markdown to HTML conversion (script execution support)
        function convertMarkdownToHtml(markdown) {
            if (!markdown || typeof markdown !== 'string') {
                return '<p class="text-muted">No content available</p>';
            }

            try {
                const sanitizer = new HTMLSanitizer(markdown);
                indexSource(markdown);
                let from = 0;
                const parts = [];
                tables.forEach((table, index) => {
                    parts.push(markdown.slice(from, table.from), sanitizer.prefix + 'TABLE' + index + '\n');
                    const cellSeparator = sanitizer.prefix + 'CELL';
                    parts.push(table.rows.map(row => cellSeparator + row.cells.join(cellSeparator) + cellSeparator).join('\n'),
                        '\n' + sanitizer.prefix + 'ENDTABLE');
                    from = table.to;
                });
                let html = sanitizer.protectCode(parts.join('') + markdown.slice(from));
                html = html.replace(/(<details>)[ \t]*\r?\n[ \t]*(<summary>)/gi, '$1$2');

                // 2. Protect Twitter embeds (script separation)
                html = sanitizer.protectTwitterEmbeds(html);

                // 3. Protect individual HTML tags
                html = sanitizer.protectAllowedTags(html);

                // 4. Escape remaining HTML
                html = html.replace(/&(?![a-zA-Z][a-zA-Z0-9]*;|#(?:39|x27);)/g, '&amp;')
                    .replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;')
                    .replace(/"/g, '&quot;')
                    .replace(/'/g, '&#x27;');

                // 5. Markdown conversion
                html = processWritingMarkdown(html, sanitizer);

                // 6. Restore protected HTML tags and entities
                html = html.replace(/\n/g, '<br>');
                html = sanitizer.restoreProtectedElements(html);

                return html || '<p class="text-muted">No preview content available</p>';

            } catch (e) {
                console.error('Markdown conversion error:', e);
                return '<p class="text-danger">Preview error: ' + e.message + '</p>';
            }
        }

        function processWritingMarkdown(html, sanitizer) {
            const notes = new Map();
            html = html.replace(/^\[\^(\d+)\]:[ \t]*(.*)\r?$(?:\n)?/gm, (match, number, content) => {
                if (notes.has(number)) return match;
                notes.set(number, { content, references: [] });
                return '';
            });

            function renderReferences(text) {
                text = text.replace(/(!?)\[([^\]]*)\]\(([^)]+)\)/g, (match, image, label, url) => {
                    if (url.includes(sanitizer.prefix) || !isValidUrl(url)) return image ? match : label;
                    if (image) {
                        if (label.includes(sanitizer.prefix)) return match;
                        return sanitizer.protect(`<img src="${url}" alt="${label}" class="img-fluid rounded my-2" style="max-width: 100%; height: auto;" loading="lazy">`);
                    }
                    return sanitizer.protect(`<a href="${url}" target="_blank" rel="noopener noreferrer" style="color: #e91e63; text-decoration: none;">`) +
                        label + sanitizer.protect('</a>');
                });
                text = text.replace(/\[\^(\d+)\]/g, (match, number) => {
                    const note = notes.get(number);
                    if (!note) return match;
                    const id = `ponkotsu-fnref-${number}-${note.references.length + 1}`;
                    note.references.push(id);
                    return sanitizer.protect(`<sup id="${id}"><a href="#ponkotsu-fn-${number}">${number}</a></sup>`);
                });
                return text;
            }

            function render(text) {
                return processMarkdown(renderReferences(text));
            }

            const body = renderPipeTables(html, sanitizer.prefix, render, cell => formatInlineMarkdown(renderReferences(cell)));
            if (!notes.size) return body;
            for (const note of notes.values()) note.content = render(note.content);
            const items = Array.from(notes, ([number, note]) => {
                const links = note.references.map((id, index) => {
                    const back = label(`脚注${number}の参照${index + 1}に戻る`,
                        `Back to footnote ${number}, reference ${index + 1}`);
                    return `<a href="#${id}" aria-label="${back}">↩</a>`;
                });
                return `<li id="ponkotsu-fn-${number}" value="${number}">${note.content} ${links.join(' ')}</li>`;
            });
            return body + `<section class="ponkotsu-footnotes"><ol>${items.join('')}</ol></section>`;
        }

        function renderPipeTables(text, prefix, renderBlock, renderInline) {
            const pattern = new RegExp(prefix + 'TABLE(\\d+)\\n([\\s\\S]*?)\\n' + prefix + 'ENDTABLE', 'g');
            let from = 0;
            const blocks = [];
            for (const match of text.matchAll(pattern)) {
                blocks.push(renderBlock(text.slice(from, match.index)));
                const index = Number(match[1]);
                const table = tables[index];
                const rows = match[2].split('\n').map((line, i) => {
                    const tag = i ? 'td' : 'th';
                    const cells = line.split(prefix + 'CELL').slice(1, -1).map((cell, col) => {
                        const align = table.alignments[col];
                        const attrs = (i ? '' : ' scope="col"') + (align ? ' style="text-align:' + align + '"' : '');
                        return '<' + tag + attrs + '>' + renderInline(cell.trim()) + '</' + tag + '>';
                    });
                    return '<tr>' + cells.join('') + '</tr>';
                });
                const actions = tableEnabled ? '<div class="ponkotsu-preview-table-actions">' +
                    '<button type="button" class="ponkotsu-edit-table-button" aria-haspopup="dialog" data-table-index="' +
                    index + '">' + label('表を編集', 'Edit table') + '</button>' +
                    '<button type="button" class="ponkotsu-copy-table-button" data-action="copy-excel" data-copy-table-index="' +
                    index + '">' + label('Excel用にコピー', 'Copy for Excel') + '</button></div>' : '';
                blocks.push(actions + '<div class="ponkotsu-md-editor-table-responsive"><table class="ponkotsu-md-editor-table">' +
                    '<thead>' + rows.shift() + '</thead><tbody>' + rows.join('') + '</tbody></table></div>');
                from = match.index + match[0].length;
            }
            return blocks.join('') + renderBlock(text.slice(from));
        }

        function formatInlineMarkdown(html) {
            return html.replace(/\*\*\*([^*\n]+)\*\*\*/g, '<strong><em>$1</em></strong>')
                .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
                .replace(/\*([^*\n]+)\*/g, '<em>$1</em>')
                .replace(/~~([^~]+)~~/g, '<del>$1</del>')
                .replace(/==((?:[^=\n]|=(?!=))+)==/g, '<mark>$1</mark>');
        }

        function processMarkdown(html) {

            // Headers
            html = html.replace(/^###### (.+)$/gm, '<h6>$1</h6>');
            html = html.replace(/^##### (.+)$/gm, '<h5>$1</h5>');
            html = html.replace(/^#### (.+)$/gm, '<h4>$1</h4>');
            html = html.replace(/^### (.+)$/gm, '<h3>$1</h3>');
            html = html.replace(/^## (.+)$/gm, '<h2>$1</h2>');
            html = html.replace(/^# (.+)$/gm, '<h1>$1</h1>');

            // Horizontal rules
            html = html.replace(/^---$/gm, '<hr>');

            html = formatInlineMarkdown(html);

            // Blockquotes
            html = html.replace(/^&gt; (.+)$/gm, '<blockquote class="blockquote border-start border-3 border-secondary ps-3 my-3"><p class="mb-0">$1</p></blockquote>');

            // Checkboxes
            html = html.replace(/^- \[x\] (.+)$/gm, '<div class="form-check my-2"><input class="form-check-input" type="checkbox" checked disabled><label class="form-check-label text-decoration-line-through">$1</label></div>');
            html = html.replace(/^- \[ \] (.+)$/gm, '<div class="form-check my-2"><input class="form-check-input" type="checkbox" disabled><label class="form-check-label">$1</label></div>');

            return renderLists(html);
        }

        // URL validation function
        function isValidUrl(url) {
            if (!url) return false;
            if (url.startsWith('/')) return true;
            try {
                const urlObj = new URL(url);
                return urlObj.protocol === 'http:' || urlObj.protocol === 'https:';
            } catch {
                return false;
            }
        }

        function renderLists(html) {
            const blocks = [];
            const stack = [];
            let list = '';
            function closeLevel() {
                list += '</li></' + stack.pop().tag + '>';
            }
            function finishList() {
                if (!stack.length) return;
                while (stack.length) closeLevel();
                blocks.push(list);
                list = '';
            }
            for (const line of html.split('\n')) {
                const item = /^([ \t]*)(?:(\d{1,9})[.)]|-)[ \t]+(.*)\r?$/.exec(line);
                if (!item) {
                    finishList();
                    blocks.push(line);
                    continue;
                }
                const indent = item[1].replace(/\t/g, '    ').length;
                const tag = item[2] === undefined ? 'ul' : 'ol';
                while (stack.length && stack.at(-1).indent > indent) closeLevel();
                if (stack.at(-1)?.indent === indent && stack.at(-1).tag !== tag) closeLevel();
                if (stack.at(-1)?.indent === indent) {
                    list += '</li>';
                } else {
                    const number = Number(item[2]);
                    const start = tag === 'ol' && number !== 1 ? ' start="' + number + '"' : '';
                    list += '<' + tag + start + ' class="my-3">';
                    stack.push({ tag, indent });
                }
                list += '<li class="mb-1">' + item[3];
            }
            finishList();
            return blocks.join('\n');
        }

        // Twitter embed helper function
        window.insertTwitterEmbed = function() {
            const tweetUrl = prompt('Enter Twitter tweet URL:');
            if (!tweetUrl) return;

            // Twitter URL validation
            if (!tweetUrl.match(/^https?:\/\/(twitter\.com|x\.com)\/.+\/status\/\d+/)) {
                alert('Please enter a valid Twitter tweet URL.\nExample: https://twitter.com/username/status/1234567890');
                return;
            }

            const textarea = document.getElementById('editor_content');
            if (!textarea) return;

            // Basic Twitter embed code template
            const embedCode = `
<blockquote class="twitter-tweet">
<p>Loading tweet...</p>
<a href="${tweetUrl}">View Tweet</a>
</blockquote>
<script async src="https://platform.twitter.com/widgets.js" charset="utf-8"></script>
`;

            insertTextAtCursor(textarea, embedCode);

            alert('Basic Twitter embed has been inserted.\n\nFor complete embeds, please use the official code generated from Twitter.');
        };

        // Insert text at cursor position in textarea
        window.insertTextAtCursor = function(textarea, text) {
            if (!textarea || !text) return;

            // Check if element is contenteditable
            const isContentEditable = textarea.isContentEditable;

            if (isContentEditable) {
                // For contenteditable elements
                const model = readEditor(textarea, true);
                const selection = getContentEditableSelection(textarea, model);
                const start = selection.start;
                const end = selection.end;
                const currentValue = model.text;

                // Add line breaks before/after insertion as needed
                let insertText = text;
                if (start > 0 && currentValue[start - 1] !== '\n') {
                    insertText = '\n' + insertText;
                }
                if (end < currentValue.length && currentValue[end] !== '\n') {
                    insertText = insertText + '\n';
                }

                const newValue = currentValue.substring(0, start) + insertText + currentValue.substring(end);
                writeEditor(textarea, newValue);
                textarea.focus();

                const newCursorPos = start + insertText.length;
                setContentEditableSelection(textarea, newCursorPos, newCursorPos);

                // Fire input event
                textarea.dispatchEvent(new Event('input', { bubbles: true }));

            } else {
                // For regular textarea elements
                const start = textarea.selectionStart;
                const end = textarea.selectionEnd;
                const currentValue = textarea.value;

                // Add line breaks before/after insertion as needed
                let insertText = text;
                if (start > 0 && currentValue[start - 1] !== '\n') {
                    insertText = '\n' + insertText;
                }
                if (end < currentValue.length && currentValue[end] !== '\n') {
                    insertText = insertText + '\n';
                }

                textarea.value = currentValue.substring(0, start) + insertText + currentValue.substring(end);
                textarea.focus();
                textarea.selectionStart = textarea.selectionEnd = start + insertText.length;

                // Fire change event for Rails form validation
                textarea.dispatchEvent(new Event('change', { bubbles: true }));
            }
        }

        textarea?.addEventListener('keydown', continueOrderedList);

        // Keyboard shortcuts
        if (textarea) {
            textarea.addEventListener('keydown', function(e) {
                try {
                    if (adaptive && e.ctrlKey && ['b', 'i', 'k'].includes(e.key)) {
                        e.preventDefault();
                        adaptive.buttons.get({ b: 'bold', i: 'italic', k: 'link' }[e.key])?.click();
                        return;
                    }
                    // Ctrl+B: Bold
                    if (e.ctrlKey && e.key === 'b') {
                        e.preventDefault();
                        window.insertMarkdown('**', '**');
                    }

                    // Ctrl+I: Italic
                    if (e.ctrlKey && e.key === 'i') {
                        e.preventDefault();
                        window.insertMarkdown('*', '*');
                    }

                    // Ctrl+K: Link
                    if (e.ctrlKey && e.key === 'k') {
                        e.preventDefault();
                        window.insertMarkdown('[', '](https://)');
                    }

                    // Tab: Indent
                    if (e.key === 'Tab' && !e.shiftKey) {
                        e.preventDefault();
                        window.insertMarkdown('  '); // 2-space indent
                    }

                    // Ctrl+Shift+P: Toggle preview
                    if (e.ctrlKey && e.shiftKey && e.key === 'P') {
                        e.preventDefault();
                        window.togglePreview();
                    }
                } catch (error) {
                    console.error('Keyboard shortcut error:', error);
                }
            });
        }

        // console.log('ponkotsu Markdown editor initialized successfully');
    });

    // Enhanced error handling
    window.addEventListener('error', function(e) {
        if (e.message.includes('markdown') || e.message.includes('slug')) {
            console.error('Markdown Editor Error:', e);
            // User-friendly error display
            const errorDiv = document.createElement('div');
            errorDiv.className = 'alert alert-warning alert-dismissible fade show';
            errorDiv.innerHTML = `
                <strong>An error occurred in the editor</strong><br>
                Please reload the page. If the problem persists, contact the administrator.
                <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
            `;

            const container = document.querySelector('.container');
            if (container) {
                container.insertBefore(errorDiv, container.firstChild);
            }
        }
    });

    // === テスト用関数群 ===
    // 1. 選択範囲検出
    window.testGetSelection = function(element) {
        return getContentEditableSelection(element);
    };

    // 2. Boldデコレーション（trim処理なし、選択範囲そのまま）
    window.testDecorateBold = function(text) {
        return `**${text}**`;
    };

    // 3. テキスト上書き
    window.testReplaceTextAtRange = function(fullText, start, end, decoratedText, selectedText) {
        // 通常はstart～endで置換
        if (fullText.slice(start, end) === selectedText) {
            return fullText.slice(0, start) + decoratedText + fullText.slice(end);
        }
        // 一致しない場合は、fullText内でselectedTextの最初の出現位置を検索して置換
        const idx = fullText.indexOf(selectedText, start);
        if (idx !== -1) {
            return fullText.slice(0, idx) + decoratedText + fullText.slice(idx + selectedText.length);
        }
        // それでも見つからない場合は、start～endで強制置換
        return fullText.slice(0, start) + decoratedText + fullText.slice(end);
    };

})();
