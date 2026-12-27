(() => {
    "use strict";

    const template = document.getElementById("classic-toolbar");
    const mode = document.documentElement.dataset.mode || new URLSearchParams(location.search).get("mode");
    const reader = mode === "reader";
    if (reader) {
        document.documentElement.classList.add("reader");
        document.title = "記事本文";
    }
    if (reader || mode === "classic") {
        document.querySelector("[data-toolbar-mode]").replaceWith(template.content);
    }
    template.remove();
    const toolbar = document.querySelector("[data-toolbar-mode]");
    toolbar.addEventListener("click", event => {
        const button = event.target.closest("button[data-postwp-action]");
        if (button?.dataset.postwpAction === "toolbar-image-btn" && !button.disabled && window !== parent && !reader) {
            window.dispatchEvent(new Event("postwp-open-media"));
            return;
        }
        if (button && !button.disabled) window.postwpActions.get(button.dataset.postwpAction)?.(button);
    });

    const help = document.getElementById("markdownHelpPopover");
    help.style.removeProperty("display");
    const helpLink = document.getElementById("markdownHelpGuideLink");
    helpLink.addEventListener("click", event => {
        event.preventDefault();
        help.showPopover();
        help.querySelector("button").focus();
    });
    document.getElementById("markdownHelpPopoverClose").addEventListener("click", () => {
        help.hidePopover();
        helpLink.focus();
    });
    for (const tab of help.querySelectorAll('[role="tab"]')) {
        tab.addEventListener("click", () => {
            for (const other of help.querySelectorAll('[role="tab"]')) {
                const active = tab === other;
                other.classList.toggle("active", active);
                other.setAttribute("aria-selected", String(active));
                const panel = help.querySelector(other.dataset.bsTarget);
                panel.classList.toggle("show", active);
                panel.classList.toggle("active", active);
            }
        });
    }

    // The original renderer preserves raw HTML attributes on some Markdown constructs.
    // Parse into an inert template and filter before anything enters the live document.
    const tags = new Set(("a b blockquote br button code del details div em h1 h2 h3 h4 h5 h6 hr i img input kbd label li mark ol p pre rt ruby s section span strong sub summary sup table tbody td th thead tr u ul").split(" "));
    window.postwpPreviewFragment = html => {
        const template = document.createElement("template");
        template.innerHTML = html;
        for (const node of template.content.querySelectorAll("*")) {
            if (node.namespaceURI !== "http://www.w3.org/1999/xhtml" || !tags.has(node.localName)) {
                node.remove();
                continue;
            }
            for (const {name, value} of Array.from(node.attributes)) {
                if (name === "class" || ["alt", "title", "aria-label", "scope"].includes(name)) continue;
                if (/^data-(?:table-index|copy-table-index|math-index|mermaid-index)$/.test(name) && /^\d+$/.test(value)) continue;
                if (name === "data-display" && /^(inline|block)$/.test(value)) continue;
                if (name === "data-action" && node.localName === "button" && value === "copy-excel") continue;
                if (name === "aria-haspopup" && value === "dialog" && node.localName === "button") continue;
                if (name === "start" && node.localName === "ol" && /^\d{1,9}$/.test(value)) continue;
                if (name === "value" && node.localName === "li" && /^\d+$/.test(value)) continue;
                if (name === "id" && /^ponkotsu-fn(?:ref)?-\d+(?:-\d+)?$/.test(value)) continue;
                if (name === "checked" && node.localName === "input") continue;
                if (name === "style" && /^(th|td)$/.test(node.localName) && /^text-align:(left|right|center)$/.test(value)) continue;
                if ((name === "href" && node.localName === "a") || (name === "src" && node.localName === "img")) {
                    try {
                        if (name === "src" && /^\/issue-images\/[a-f0-9-]{36}$/.test(value)) {
                            node.removeAttribute("src");
                            node.dataset.issueImage = value.slice(14);
                            continue;
                        }
                        const url = new URL(value, document.baseURI);
                        if (name === "src" && /^https?:$/.test(url.protocol) && url.origin !== location.origin) {
                            const link = document.createElement("a");
                            link.textContent = node.alt ? `外部画像を開く（${node.alt}）` : "外部画像を開く";
                            link.href = url.href;
                            link.target = "_blank";
                            link.rel = "noopener noreferrer";
                            node.replaceWith(link);
                            break;
                        }
                        if (["http:", "https:"].includes(url.protocol)) {
                            if (location.pathname.startsWith("/admin/") && url.origin === location.origin &&
                                /^\/media\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(url.pathname)) {
                                node.setAttribute(name, "/admin" + url.pathname + url.search + url.hash);
                            }
                            continue;
                        }
                    } catch { /* Malformed URLs are discarded. */ }
                }
                node.removeAttribute(name);
            }
            if (node.localName === "a" && node.hasAttribute("href") && !node.getAttribute("href").startsWith("#")) {
                node.target = "_blank";
                node.rel = "noopener noreferrer";
            }
            if (node.localName === "button") node.type = "button";
            if (node.localName === "input") {
                node.type = "checkbox";
                node.disabled = true;
            }
        }
        if (reader) {
            template.content.querySelectorAll(".ponkotsu-preview-table-actions").forEach(node => node.remove());
            // The editor preserves every source newline, including blank lines around blocks with their own margins.
            const blocks = "h1,h2,h3,h4,h5,h6,pre,blockquote,ul,ol,.ponkotsu-md-editor-table-responsive,.ponkotsu-math[data-display=block]";
            for (const block of template.content.querySelectorAll(blocks)) {
                while (block.previousSibling?.nodeName === "BR") block.previousSibling.remove();
                while (block.nextSibling?.nodeName === "BR") block.nextSibling.remove();
            }
            for (const node of template.content.querySelectorAll("[data-mermaid-index], [data-math-index]")) {
                node.removeAttribute("data-mermaid-index");
                node.removeAttribute("data-math-index");
            }
            for (const checkbox of template.content.querySelectorAll("input")) {
                const marker = document.createElement("span");
                marker.textContent = checkbox.checked ? "☑ " : "☐ ";
                marker.setAttribute("role", "img");
                marker.setAttribute("aria-label", checkbox.checked ? "完了" : "未完了");
                checkbox.replaceWith(marker);
            }
        }
        return template.content;
    };
})();
