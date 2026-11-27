"use strict";

(function () {
  const POLL_INTERVAL_MS = 2500;
  const MESSAGES_LIMIT = 80;
  const LANG_STORAGE_KEY = "ah01_web_lang";
  const DESKTOP_BREAKPOINT = 840;

  const I18N = {
    de: {
      appTitle: "ah01",
      conductorsLabel: "Dirigenten",
      refresh: "Aktualisieren",
      back: "Zurück",
      switchLang: "Sprache wechseln",
      emptyListTitle: "Keine aktiven Dirigenten gefunden",
      emptyListHint: "Starte einen Dirigenten mit ah01 in Rex, dann erscheint er hier automatisch.",
      placeholderTitle: "Dirigent auswählen",
      placeholderHint: "Wähle links einen laufenden Dirigenten, um den Verlauf zu lesen und Nachrichten zu schicken.",
      emptyChat: "Noch keine Nachrichten in diesem Verlauf.",
      loadingChat: "Verlauf wird geladen...",
      connectionLost: "Verbindung unterbrochen. Erneuter Versuch läuft.",
      retry: "Jetzt prüfen",
      captureNotice: "Terminal-Auszug (kein Transkript gefunden)",
      workingBar: "Dirigent arbeitet...",
      blockedBar: "Dirigent wartet auf Eingabe oder ist blockiert.",
      inactiveNotice: "Dieser Dirigent ist nicht mehr aktiv.",
      handoverNotice: "Handover erfolgt, neuer Dirigent übernommen",
      newMessageJump: "Neue Nachricht \u2193",
      composerPlaceholder: "Nachricht eingeben oder diktieren...",
      composerHint: "\u2318/Ctrl+Enter zum Senden, Enter für Zeilenumbruch",
      send: "Senden",
      sendErrorFallback: "Nachricht konnte nicht gesendet werden.",
      copy: "Kopieren",
      copied: "Kopiert",
      you: "Du",
      conductor: "Dirigent",
      statusWorking: "arbeitet",
      statusIdle: "bereit",
      statusDone: "fertig",
      statusBlocked: "blockiert",
      statusUnknown: "offen",
      workersTitle: "Aktive Worker",
      contextTitle: "Kontextauslastung",
      justNow: "gerade",
      minutesAgo: "{n} Min.",
      hoursAgo: "{n} Std.",
      daysAgo: "{n} T.",
      dismiss: "Schließen"
    },
    en: {
      appTitle: "ah01",
      conductorsLabel: "Conductors",
      refresh: "Refresh",
      back: "Back",
      switchLang: "Switch language",
      emptyListTitle: "No active conductors found",
      emptyListHint: "Start a conductor with ah01 in Rex and it will appear here automatically.",
      placeholderTitle: "Select a conductor",
      placeholderHint: "Choose an active conductor on the left to read the thread and send messages.",
      emptyChat: "No messages in this thread yet.",
      loadingChat: "Loading thread...",
      connectionLost: "Connection lost. Retrying.",
      retry: "Retry",
      captureNotice: "Terminal capture (no transcript found)",
      workingBar: "Conductor working...",
      blockedBar: "Conductor is waiting for input or blocked.",
      inactiveNotice: "This conductor is no longer active.",
      handoverNotice: "Handover complete, new conductor active",
      newMessageJump: "New message \u2193",
      composerPlaceholder: "Type or dictate a message...",
      composerHint: "\u2318/Ctrl+Enter to send, Enter for new line",
      send: "Send",
      sendErrorFallback: "Could not send message.",
      copy: "Copy",
      copied: "Copied",
      you: "You",
      conductor: "Conductor",
      statusWorking: "working",
      statusIdle: "idle",
      statusDone: "done",
      statusBlocked: "blocked",
      statusUnknown: "unknown",
      workersTitle: "Active workers",
      contextTitle: "Context usage",
      justNow: "now",
      minutesAgo: "{n}m",
      hoursAgo: "{n}h",
      daysAgo: "{n}d",
      dismiss: "Dismiss"
    }
  };

  /* ------------------------------------------------------------------
   * Safe URL validation & XSS-safe Markdown parser + DOM builder
   * ------------------------------------------------------------------ */

  function sanitizeHttpUrl(rawUrl) {
    if (typeof rawUrl !== "string") {
      return null;
    }
    const trimmed = rawUrl.trim();
    if (!/^https?:\/\//i.test(trimmed)) {
      return null;
    }
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        return null;
      }
      return parsed.href;
    } catch (_) {
      return null;
    }
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function parseInlineTokens(text) {
    const tokens = [];
    const src = String(text == null ? "" : text);
    let i = 0;

    function pushText(chunk) {
      if (!chunk) {
        return;
      }
      const prev = tokens[tokens.length - 1];
      if (prev && prev.type === "text") {
        prev.value += chunk;
      } else {
        tokens.push({ type: "text", value: chunk });
      }
    }

    while (i < src.length) {
      const rest = src.slice(i);

      // Inline code: `...`
      if (rest[0] === "`") {
        const end = rest.indexOf("`", 1);
        if (end > 1) {
          tokens.push({ type: "code", value: rest.slice(1, end) });
          i += end + 1;
          continue;
        }
      }

      // Markdown link: [label](url) (supports one level of balanced parentheses)
      if (rest[0] === "[") {
        const linkMatch = rest.match(/^\[([^\]\n]+)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)/);
        if (linkMatch) {
          const safeHref = sanitizeHttpUrl(linkMatch[2]);
          if (safeHref) {
            tokens.push({
              type: "link",
              href: safeHref,
              children: parseInlineTokens(linkMatch[1])
            });
          } else {
            // Unsafe protocol (javascript:, data:, etc.) stays plain text.
            pushText(linkMatch[1]);
          }
          i += linkMatch[0].length;
          continue;
        }
      }

      // Bare http(s) URL
      const urlMatch = rest.match(/^(https?:\/\/[^\s<>"'`()]+)/);
      if (urlMatch) {
        let candidate = urlMatch[1];
        let trailing = "";
        while (candidate.length > 0 && /[.,;:!?]$/.test(candidate)) {
          trailing = candidate.slice(-1) + trailing;
          candidate = candidate.slice(0, -1);
        }
        const safeHref = sanitizeHttpUrl(candidate);
        if (safeHref) {
          tokens.push({
            type: "link",
            href: safeHref,
            children: [{ type: "text", value: candidate }]
          });
          if (trailing) {
            pushText(trailing);
          }
          i += urlMatch[0].length;
          continue;
        }
      }

      // Strong: **...** or __...__
      const boldMatch = rest.match(/^\*\*([^\n]+?)\*\*/) || rest.match(/^__([^\n]+?)__/);
      if (boldMatch) {
        tokens.push({
          type: "strong",
          children: parseInlineTokens(boldMatch[1])
        });
        i += boldMatch[0].length;
        continue;
      }

      // Emphasis: *...*
      if (rest[0] === "*" && rest[1] !== "*" && rest[1] !== " ") {
        const emMatch = rest.match(/^\*([^\s*\n](?:[^\n]*?[^\s*\n])?)\*/);
        if (emMatch) {
          tokens.push({
            type: "em",
            children: parseInlineTokens(emMatch[1])
          });
          i += emMatch[0].length;
          continue;
        }
      }

      pushText(src[i]);
      i += 1;
    }

    return tokens;
  }

  function parseMarkdownBlocks(rawText) {
    const normalized = String(rawText == null ? "" : rawText).replace(/\r\n?/g, "\n");
    const lines = normalized.split("\n");
    const blocks = [];
    let i = 0;

    function isBlockStart(line) {
      return (
        /^```/.test(line) ||
        /^#{1,3}\s+/.test(line) ||
        /^>\s?/.test(line) ||
        /^\s*[-*+]\s+/.test(line) ||
        /^\s*\d+\.\s+/.test(line) ||
        /^\s*(?:---|\*\*\*|___)\s*$/.test(line)
      );
    }

    while (i < lines.length) {
      const line = lines[i];

      if (!line.trim()) {
        i += 1;
        continue;
      }

      // Fenced code block
      const fenceMatch = line.match(/^```([A-Za-z0-9_+#.-]*)\s*$/);
      if (fenceMatch) {
        const lang = fenceMatch[1] || "";
        const codeLines = [];
        i += 1;
        while (i < lines.length && !/^```\s*$/.test(lines[i])) {
          codeLines.push(lines[i]);
          i += 1;
        }
        if (i < lines.length && /^```\s*$/.test(lines[i])) {
          i += 1;
        }
        blocks.push({ type: "codeblock", lang: lang, code: codeLines.join("\n") });
        continue;
      }

      // Horizontal rule
      if (/^\s*(?:---|\*\*\*|___)\s*$/.test(line)) {
        blocks.push({ type: "hr" });
        i += 1;
        continue;
      }

      // Heading (# .. ###)
      const headingMatch = line.match(/^(#{1,3})\s+(.+)$/);
      if (headingMatch) {
        blocks.push({
          type: "heading",
          level: headingMatch[1].length,
          text: headingMatch[2].trim()
        });
        i += 1;
        continue;
      }

      // Blockquote
      if (/^>\s?/.test(line)) {
        const quoteLines = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) {
          quoteLines.push(lines[i].replace(/^>\s?/, ""));
          i += 1;
        }
        blocks.push({ type: "blockquote", lines: quoteLines });
        continue;
      }

      // Unordered list
      if (/^\s*[-*+]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*[-*+]\s+/, ""));
          i += 1;
        }
        blocks.push({ type: "ul", items: items });
        continue;
      }

      // Ordered list
      if (/^\s*\d+\.\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*\d+\.\s+/, ""));
          i += 1;
        }
        blocks.push({ type: "ol", items: items });
        continue;
      }

      // Paragraph (collect consecutive non-empty non-block lines)
      const paraLines = [];
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) {
        paraLines.push(lines[i]);
        i += 1;
      }
      if (paraLines.length > 0) {
        blocks.push({ type: "paragraph", lines: paraLines });
      }
    }

    return blocks;
  }

  function renderInlineToHtml(tokens) {
    return tokens.map((tok) => {
      if (tok.type === "text") {
        return escapeHtml(tok.value);
      }
      if (tok.type === "code") {
        return "<code>" + escapeHtml(tok.value) + "</code>";
      }
      if (tok.type === "strong") {
        return "<strong>" + renderInlineToHtml(tok.children) + "</strong>";
      }
      if (tok.type === "em") {
        return "<em>" + renderInlineToHtml(tok.children) + "</em>";
      }
      if (tok.type === "link") {
        const safeHref = sanitizeHttpUrl(tok.href);
        if (!safeHref) {
          return renderInlineToHtml(tok.children);
        }
        return (
          '<a href="' + escapeHtml(safeHref) + '" target="_blank" rel="noopener noreferrer">' +
          renderInlineToHtml(tok.children) +
          "</a>"
        );
      }
      return "";
    }).join("");
  }

  function renderMarkdownToHtml(rawText) {
    const blocks = parseMarkdownBlocks(rawText);
    return blocks.map((block) => {
      if (block.type === "codeblock") {
        const lang = block.lang ? escapeHtml(block.lang) : "code";
        return (
          '<div class="code-block"><div class="code-block-header"><span class="code-lang">' +
          lang +
          '</span></div><pre><code>' +
          escapeHtml(block.code) +
          "</code></pre></div>"
        );
      }
      if (block.type === "hr") {
        return "<hr>";
      }
      if (block.type === "heading") {
        const tag = "h" + String(Math.min(5, block.level + 2));
        return "<" + tag + ">" + renderInlineToHtml(parseInlineTokens(block.text)) + "</" + tag + ">";
      }
      if (block.type === "blockquote") {
        const inner = block.lines
          .map((line) => renderInlineToHtml(parseInlineTokens(line)))
          .join("<br>");
        return "<blockquote>" + inner + "</blockquote>";
      }
      if (block.type === "ul" || block.type === "ol") {
        const itemsHtml = block.items
          .map((item) => "<li>" + renderInlineToHtml(parseInlineTokens(item)) + "</li>")
          .join("");
        return "<" + block.type + ">" + itemsHtml + "</" + block.type + ">";
      }
      if (block.type === "paragraph") {
        const inner = block.lines
          .map((line) => renderInlineToHtml(parseInlineTokens(line)))
          .join("<br>");
        return "<p>" + inner + "</p>";
      }
      return "";
    }).join("");
  }

  function appendInlineNodes(parent, tokens, doc) {
    for (const tok of tokens) {
      if (tok.type === "text") {
        parent.appendChild(doc.createTextNode(tok.value));
      } else if (tok.type === "code") {
        const codeEl = doc.createElement("code");
        codeEl.textContent = tok.value;
        parent.appendChild(codeEl);
      } else if (tok.type === "strong") {
        const strongEl = doc.createElement("strong");
        appendInlineNodes(strongEl, tok.children, doc);
        parent.appendChild(strongEl);
      } else if (tok.type === "em") {
        const emEl = doc.createElement("em");
        appendInlineNodes(emEl, tok.children, doc);
        parent.appendChild(emEl);
      } else if (tok.type === "link") {
        const safeHref = sanitizeHttpUrl(tok.href);
        if (safeHref) {
          const linkEl = doc.createElement("a");
          linkEl.href = safeHref;
          linkEl.target = "_blank";
          linkEl.rel = "noopener noreferrer";
          appendInlineNodes(linkEl, tok.children, doc);
          parent.appendChild(linkEl);
        } else {
          appendInlineNodes(parent, tok.children, doc);
        }
      }
    }
  }

  function appendLinesWithBreaks(parent, lines, doc) {
    lines.forEach((line, idx) => {
      if (idx > 0) {
        parent.appendChild(doc.createElement("br"));
      }
      appendInlineNodes(parent, parseInlineTokens(line), doc);
    });
  }

  function copyTextToClipboard(text) {
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise((resolve, reject) => {
      try {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.className = "sr-only";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(area);
        if (ok) {
          resolve();
        } else {
          reject(new Error("copy failed"));
        }
      } catch (err) {
        reject(err);
      }
    });
  }

  function renderMarkdownToFragment(rawText, doc, copyLabel, copiedLabel) {
    const frag = doc.createDocumentFragment();
    const blocks = parseMarkdownBlocks(rawText);

    if (blocks.length === 0) {
      const p = doc.createElement("p");
      p.textContent = String(rawText == null ? "" : rawText);
      frag.appendChild(p);
      return frag;
    }

    for (const block of blocks) {
      if (block.type === "codeblock") {
        const wrap = doc.createElement("div");
        wrap.className = "code-block";

        const header = doc.createElement("div");
        header.className = "code-block-header";

        const langSpan = doc.createElement("span");
        langSpan.className = "code-lang";
        langSpan.textContent = block.lang || "code";

        const copyBtn = doc.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "code-copy-btn";
        copyBtn.textContent = copyLabel;
        copyBtn.addEventListener("click", () => {
          copyTextToClipboard(block.code)
            .then(() => {
              copyBtn.textContent = copiedLabel;
              copyBtn.classList.add("is-copied");
              window.setTimeout(() => {
                copyBtn.textContent = copyLabel;
                copyBtn.classList.remove("is-copied");
              }, 1600);
            })
            .catch(() => {});
        });

        header.appendChild(langSpan);
        header.appendChild(copyBtn);

        const pre = doc.createElement("pre");
        const code = doc.createElement("code");
        code.textContent = block.code;
        pre.appendChild(code);

        wrap.appendChild(header);
        wrap.appendChild(pre);
        frag.appendChild(wrap);
      } else if (block.type === "hr") {
        frag.appendChild(doc.createElement("hr"));
      } else if (block.type === "heading") {
        const tag = "h" + String(Math.min(5, block.level + 2));
        const heading = doc.createElement(tag);
        appendInlineNodes(heading, parseInlineTokens(block.text), doc);
        frag.appendChild(heading);
      } else if (block.type === "blockquote") {
        const bq = doc.createElement("blockquote");
        appendLinesWithBreaks(bq, block.lines, doc);
        frag.appendChild(bq);
      } else if (block.type === "ul" || block.type === "ol") {
        const list = doc.createElement(block.type);
        for (const item of block.items) {
          const li = doc.createElement("li");
          appendInlineNodes(li, parseInlineTokens(item), doc);
          list.appendChild(li);
        }
        frag.appendChild(list);
      } else if (block.type === "paragraph") {
        const p = doc.createElement("p");
        appendLinesWithBreaks(p, block.lines, doc);
        frag.appendChild(p);
      }
    }

    return frag;
  }

  // Export pure helpers for Node verification when loaded outside a browser.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      I18N: I18N,
      sanitizeHttpUrl: sanitizeHttpUrl,
      escapeHtml: escapeHtml,
      parseInlineTokens: parseInlineTokens,
      parseMarkdownBlocks: parseMarkdownBlocks,
      renderMarkdownToHtml: renderMarkdownToHtml
    };
  }

  if (typeof document === "undefined" || typeof window === "undefined") {
    return;
  }

  /* ------------------------------------------------------------------
   * Browser Application State & Controller
   * ------------------------------------------------------------------ */

  function detectLanguage() {
    try {
      const saved = window.localStorage.getItem(LANG_STORAGE_KEY);
      if (saved === "de" || saved === "en") {
        return saved;
      }
    } catch (_) {
      // Ignore storage restrictions.
    }
    const navLang = (navigator.language || "").toLowerCase();
    return navLang.startsWith("de") ? "de" : "en";
  }

  const state = {
    lang: detectLanguage(),
    conductors: [],
    conductorsLoaded: false,
    selectedId: null,
    activeConductor: null,
    messages: [],
    messagesSource: "transcript",
    messagesLoading: false,
    conductorInactive: false,
    connectionError: false,
    sending: false,
    pollTimer: null,
    listRequestSeq: 0,
    msgRequestSeq: 0,
    lastListSignature: "",
    lastMessagesSignature: "",
    lastTimeTick: 0,
    knownBlockByWindow: new Map(),
    handoversByConductor: new Map(),
    optimisticByConductor: new Map(),
    draftByConductor: new Map(),
    pushedFromList: false,
    hasUnreadBelow: false
  };

  const els = {
    app: document.getElementById("app"),
    connectionBanner: document.getElementById("connection-banner"),
    connectionText: document.getElementById("connection-text"),
    connectionRetry: document.getElementById("connection-retry"),
    sidebar: document.getElementById("sidebar"),
    conductorCount: document.getElementById("conductor-count"),
    langToggle: document.getElementById("lang-toggle"),
    refreshBtn: document.getElementById("refresh-btn"),
    chatRefreshBtn: document.getElementById("chat-refresh-btn"),
    conductorList: document.getElementById("conductor-list"),
    listEmpty: document.getElementById("list-empty"),
    listEmptyTitle: document.getElementById("list-empty-title"),
    listEmptyHint: document.getElementById("list-empty-hint"),
    chatPlaceholder: document.getElementById("chat-placeholder"),
    placeholderTitle: document.getElementById("placeholder-title"),
    placeholderHint: document.getElementById("placeholder-hint"),
    chatView: document.getElementById("chat-view"),
    backBtn: document.getElementById("back-btn"),
    chatStatusDot: document.getElementById("chat-status-dot"),
    chatTitle: document.getElementById("chat-title"),
    chatSession: document.getElementById("chat-session"),
    chatMeta: document.getElementById("chat-meta"),
    chatContext: document.getElementById("chat-context"),
    chatWorkers: document.getElementById("chat-workers"),
    captureBanner: document.getElementById("capture-banner"),
    blockedBanner: document.getElementById("blocked-banner"),
    inactiveBanner: document.getElementById("inactive-banner"),
    messages: document.getElementById("messages"),
    jumpBottomBtn: document.getElementById("jump-bottom-btn"),
    workingBar: document.getElementById("working-bar"),
    workingText: document.getElementById("working-text"),
    composerError: document.getElementById("composer-error"),
    composerErrorText: document.getElementById("composer-error-text"),
    composerErrorClose: document.getElementById("composer-error-close"),
    composerForm: document.getElementById("composer-form"),
    composerInput: document.getElementById("composer-input"),
    sendBtn: document.getElementById("send-btn"),
    composerHint: document.getElementById("composer-hint")
  };

  function tr(key, vars) {
    const dict = I18N[state.lang] || I18N.en;
    let out = dict[key] || I18N.en[key] || key;
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        out = out.replace("{" + k + "}", String(v));
      }
    }
    return out;
  }

  function applyStaticTranslations() {
    document.documentElement.lang = state.lang;
    const langCode = state.lang.toUpperCase();
    els.langToggle.textContent = langCode;
    els.langToggle.setAttribute("aria-label", tr("switchLang"));
    els.sidebar.setAttribute("aria-label", tr("conductorsLabel"));
    els.refreshBtn.setAttribute("aria-label", tr("refresh"));
    els.refreshBtn.title = tr("refresh");
    els.chatRefreshBtn.setAttribute("aria-label", tr("refresh"));
    els.chatRefreshBtn.title = tr("refresh");
    els.backBtn.setAttribute("aria-label", tr("back"));
    els.backBtn.title = tr("back");

    els.connectionText.textContent = tr("connectionLost");
    els.connectionRetry.textContent = tr("retry");
    els.listEmptyTitle.textContent = tr("emptyListTitle");
    els.listEmptyHint.textContent = tr("emptyListHint");
    els.placeholderTitle.textContent = tr("placeholderTitle");
    els.placeholderHint.textContent = tr("placeholderHint");
    els.captureBanner.textContent = tr("captureNotice");
    els.blockedBanner.textContent = tr("blockedBar");
    els.inactiveBanner.textContent = tr("inactiveNotice");
    els.workingText.textContent = tr("workingBar");
    els.jumpBottomBtn.textContent = tr("newMessageJump");
    els.composerInput.placeholder = tr("composerPlaceholder");
    els.composerHint.textContent = tr("composerHint");
    els.sendBtn.setAttribute("aria-label", tr("send"));
    els.sendBtn.title = tr("send");
    els.composerErrorClose.setAttribute("aria-label", tr("dismiss"));
  }

  function formatRelativeTime(isoString) {
    if (!isoString) {
      return "";
    }
    const ts = Date.parse(isoString);
    if (!Number.isFinite(ts)) {
      return "";
    }
    const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (diffSec < 60) {
      return tr("justNow");
    }
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) {
      return tr("minutesAgo", { n: diffMin });
    }
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) {
      return tr("hoursAgo", { n: diffHr });
    }
    const diffDay = Math.floor(diffHr / 24);
    return tr("daysAgo", { n: diffDay });
  }

  function formatBubbleTime(isoString) {
    if (!isoString) {
      return "";
    }
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) {
      return "";
    }
    const now = new Date();
    const sameDay =
      date.getFullYear() === now.getFullYear() &&
      date.getMonth() === now.getMonth() &&
      date.getDate() === now.getDate();
    const locale = state.lang === "de" ? "de-DE" : "en-GB";
    try {
      if (sameDay) {
        return new Intl.DateTimeFormat(locale, {
          hour: "2-digit",
          minute: "2-digit"
        }).format(date);
      }
      return new Intl.DateTimeFormat(locale, {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit"
      }).format(date);
    } catch (_) {
      return isoString.slice(11, 16);
    }
  }

  function normalizeStatus(status) {
    const allowed = new Set(["working", "idle", "done", "blocked", "unknown"]);
    return allowed.has(status) ? status : "unknown";
  }

  function formatAgentModel(conductor) {
    const agent = conductor.agent && conductor.agent !== "unknown" ? conductor.agent : "";
    const model = conductor.model ? String(conductor.model).trim() : "";
    if (agent && model) {
      return agent + " / " + model;
    }
    return agent || model || "";
  }

  function formatContextPill(el, percent) {
    if (typeof percent !== "number" || !Number.isFinite(percent)) {
      el.hidden = true;
      return;
    }
    const rounded = Math.round(percent);
    el.textContent = rounded + "%";
    el.title = tr("contextTitle") + ": " + percent.toFixed(1) + "%";
    el.classList.remove("is-warn", "is-high");
    if (percent >= 90) {
      el.classList.add("is-high");
    } else if (percent >= 75) {
      el.classList.add("is-warn");
    }
    el.hidden = false;
  }

  function formatWorkersPill(el, count) {
    const num = Number(count);
    if (!Number.isFinite(num) || num <= 0) {
      el.hidden = true;
      return;
    }
    el.textContent = num + " \u27f3";
    el.title = tr("workersTitle") + ": " + num;
    el.hidden = false;
  }

  function setConnectionError(hasError) {
    if (state.connectionError === hasError) {
      return;
    }
    state.connectionError = hasError;
    els.connectionBanner.hidden = !hasError;
  }

  function showComposerError(message) {
    els.composerErrorText.textContent = message || tr("sendErrorFallback");
    els.composerError.hidden = false;
  }

  function clearComposerError() {
    els.composerError.hidden = true;
    els.composerErrorText.textContent = "";
  }

  function setRefreshingUi(spinning) {
    els.refreshBtn.classList.toggle("is-spinning", spinning);
    els.chatRefreshBtn.classList.toggle("is-spinning", spinning);
  }

  function updateSendButtonState() {
    const hasText = els.composerInput.value.trim().length > 0;
    const disabled = !state.selectedId || state.sending || !hasText;
    els.sendBtn.disabled = disabled;
    els.sendBtn.classList.toggle("is-sending", state.sending);
  }

  function resizeComposer() {
    const input = els.composerInput;
    input.style.height = "auto";
    const maxPx = Math.max(96, Math.floor(window.innerHeight * 0.4));
    const next = Math.min(input.scrollHeight, maxPx);
    input.style.height = next + "px";
  }

  function isNearBottom(el) {
    return el.scrollHeight - el.scrollTop - el.clientHeight < 96;
  }

  function scrollMessagesToBottom(smooth) {
    els.messages.scrollTo({
      top: els.messages.scrollHeight,
      behavior: smooth ? "smooth" : "auto"
    });
    state.hasUnreadBelow = false;
    els.jumpBottomBtn.hidden = true;
  }

  function buildConductorListSignature() {
    const bucket = Math.floor(Date.now() / 30000);
    return (
      state.lang +
      "|" +
      String(state.selectedId || "") +
      "|" +
      bucket +
      "|" +
      state.conductors.map((c) => [
        c.id,
        c.block_id || "",
        c.session_label || "",
        c.title || "",
        c.agent || "",
        c.model || "",
        c.status || "",
        c.context_percent == null ? "" : c.context_percent,
        c.worker_count || 0,
        c.updated_at || "",
        c.last_message ? c.last_message.role + ":" + c.last_message.timestamp + ":" + c.last_message.text : ""
      ].join("~")).join("||")
    );
  }

  function renderConductorList(force) {
    els.conductorCount.textContent = String(state.conductors.length);

    if (state.conductors.length === 0) {
      els.conductorList.textContent = "";
      els.listEmpty.hidden = !state.conductorsLoaded;
      state.lastListSignature = "";
      return;
    }

    els.listEmpty.hidden = true;
    const sig = buildConductorListSignature();
    if (!force && sig === state.lastListSignature) {
      return;
    }
    state.lastListSignature = sig;

    const frag = document.createDocumentFragment();

    for (const c of state.conductors) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "conductor-card" + (c.id === state.selectedId ? " is-selected" : "");
      card.setAttribute("role", "listitem");
      card.dataset.conductorId = c.id;

      const top = document.createElement("div");
      top.className = "card-top";

      const dot = document.createElement("span");
      dot.className = "status-dot";
      dot.dataset.status = normalizeStatus(c.status);
      dot.setAttribute("aria-hidden", "true");

      const title = document.createElement("span");
      title.className = "card-title";
      title.textContent = c.title || c.session_label || c.id;

      const time = document.createElement("span");
      time.className = "card-time";
      const timeSource = (c.last_message && c.last_message.timestamp) || c.updated_at || "";
      time.textContent = formatRelativeTime(timeSource);

      top.appendChild(dot);
      top.appendChild(title);
      top.appendChild(time);

      const badges = document.createElement("div");
      badges.className = "card-badges";

      if (c.session_label) {
        const sessionEl = document.createElement("span");
        sessionEl.className = "session-badge";
        sessionEl.textContent = c.session_label;
        badges.appendChild(sessionEl);
      }

      const agentModel = formatAgentModel(c);
      if (agentModel) {
        const agentEl = document.createElement("span");
        agentEl.className = "agent-badge";
        agentEl.textContent = agentModel;
        badges.appendChild(agentEl);
      }

      const ctxPill = document.createElement("span");
      ctxPill.className = "metric-pill";
      formatContextPill(ctxPill, c.context_percent);
      if (!ctxPill.hidden) {
        badges.appendChild(ctxPill);
      }

      const workerPill = document.createElement("span");
      workerPill.className = "metric-pill worker-pill";
      formatWorkersPill(workerPill, c.worker_count);
      if (!workerPill.hidden) {
        badges.appendChild(workerPill);
      }

      card.appendChild(top);
      if (badges.childNodes.length > 0) {
        card.appendChild(badges);
      }

      if (c.last_message && typeof c.last_message.text === "string" && c.last_message.text.trim()) {
        const preview = document.createElement("p");
        preview.className = "card-preview";
        const rolePrefix = document.createElement("span");
        rolePrefix.className = "card-preview-role";
        rolePrefix.textContent = (c.last_message.role === "user" ? tr("you") : tr("conductor")) + ":";
        preview.appendChild(rolePrefix);
        const flatText = c.last_message.text.replace(/\s+/g, " ").trim();
        preview.appendChild(document.createTextNode(flatText));
        card.appendChild(preview);
      }

      card.addEventListener("click", () => {
        openConductor(c.id, { pushHistory: true });
      });

      frag.appendChild(card);
    }

    els.conductorList.textContent = "";
    els.conductorList.appendChild(frag);
  }

  function renderChatHeader() {
    const conductor =
      state.activeConductor ||
      state.conductors.find((item) => item.id === state.selectedId) ||
      null;

    if (!conductor) {
      return;
    }

    const status = normalizeStatus(conductor.status);
    els.chatStatusDot.dataset.status = status;
    els.chatTitle.textContent = conductor.title || conductor.session_label || conductor.id;

    if (conductor.session_label) {
      els.chatSession.textContent = conductor.session_label;
      els.chatSession.hidden = false;
    } else {
      els.chatSession.hidden = true;
    }

    els.chatMeta.textContent = formatAgentModel(conductor);
    formatContextPill(els.chatContext, conductor.context_percent);
    formatWorkersPill(els.chatWorkers, conductor.worker_count);

    els.captureBanner.hidden = state.messagesSource !== "capture";
    els.blockedBanner.hidden = status !== "blocked" || state.conductorInactive;
    els.inactiveBanner.hidden = !state.conductorInactive;
    els.workingBar.hidden = status !== "working" || state.conductorInactive;
  }

  function reconcileOptimisticMessages(conductorId, serverMessages) {
    const pending = state.optimisticByConductor.get(conductorId);
    if (!pending || pending.length === 0) {
      return;
    }
    const now = Date.now();
    const remaining = pending.filter((opt) => {
      if (now - opt.createdAt > 30000) {
        return false;
      }
      const normOpt = opt.text.trim();
      const matched = serverMessages.some((m) => {
        if (m.role !== "user") {
          return false;
        }
        if (String(m.text || "").trim() !== normOpt) {
          return false;
        }
        if (!m.timestamp) {
          return true;
        }
        const msgTs = Date.parse(m.timestamp);
        return !Number.isFinite(msgTs) || msgTs >= opt.createdAt - 10000;
      });
      return !matched;
    });

    if (remaining.length === 0) {
      state.optimisticByConductor.delete(conductorId);
    } else {
      state.optimisticByConductor.set(conductorId, remaining);
    }
  }

  function trackHandover(conductor, previousMessages) {
    if (!conductor) {
      return;
    }
    const windowKey = conductor.window_id || conductor.id;
    const nextBlockId = conductor.block_id ? String(conductor.block_id) : "";
    if (!windowKey || !nextBlockId) {
      return;
    }

    const prevBlockId = state.knownBlockByWindow.get(windowKey);
    if (prevBlockId && prevBlockId !== nextBlockId) {
      const list = state.handoversByConductor.get(conductor.id) || [];
      const alreadyLogged = list.some((entry) => entry.newBlockId === nextBlockId);
      if (!alreadyLogged) {
        const anchorMsg = previousMessages.length > 0
          ? previousMessages[previousMessages.length - 1].id
          : null;
        list.push({
          afterMessageId: anchorMsg,
          newBlockId: nextBlockId,
          timestamp: new Date().toISOString()
        });
        state.handoversByConductor.set(conductor.id, list);
      }
    }
    state.knownBlockByWindow.set(windowKey, nextBlockId);
  }

  function buildMessagesSignature(messages, handovers, optimistic) {
    return (
      state.lang +
      "|" +
      String(state.selectedId || "") +
      "|" +
      String(state.messagesLoading) +
      "|" +
      messages.map((m) => [m.id, m.role, m.timestamp || "", m.model || "", m.text || ""].join("~")).join("||") +
      "##" +
      handovers.map((h) => (h.afterMessageId || "") + ":" + h.newBlockId).join(",") +
      "##" +
      optimistic.map((o) => o.id + ":" + o.text).join(",")
    );
  }

  function createHandoverElement() {
    const divider = document.createElement("div");
    divider.className = "handover-divider";
    divider.setAttribute("role", "separator");
    const pill = document.createElement("span");
    pill.className = "handover-pill";
    pill.textContent = tr("handoverNotice");
    divider.appendChild(pill);
    return divider;
  }

  function createMessageRow(msg, isOptimistic) {
    const role = msg.role === "user" ? "user" : "assistant";
    const row = document.createElement("article");
    row.className = "msg-row is-" + role + (isOptimistic ? " is-optimistic" : "");
    row.dataset.msgId = String(msg.id || "");

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";

    const content = document.createElement("div");
    content.className = "msg-content";
    content.appendChild(
      renderMarkdownToFragment(msg.text || "", document, tr("copy"), tr("copied"))
    );
    bubble.appendChild(content);
    row.appendChild(bubble);

    const metaParts = [];
    if (role === "assistant" && msg.model) {
      metaParts.push({ cls: "msg-model", text: String(msg.model) });
    }
    const formattedTime = formatBubbleTime(msg.timestamp);
    if (formattedTime) {
      metaParts.push({ cls: "msg-time", text: formattedTime });
    }

    if (metaParts.length > 0) {
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      for (const part of metaParts) {
        const span = document.createElement("span");
        span.className = part.cls;
        span.textContent = part.text;
        meta.appendChild(span);
      }
      row.appendChild(meta);
    }

    return row;
  }

  function renderMessages(options) {
    const opts = options || {};
    const conductorId = state.selectedId;
    if (!conductorId) {
      return;
    }

    const handovers = state.handoversByConductor.get(conductorId) || [];
    const optimistic = state.optimisticByConductor.get(conductorId) || [];
    const sig = buildMessagesSignature(state.messages, handovers, optimistic);
    if (!opts.force && sig === state.lastMessagesSignature) {
      return;
    }

    const wasNearBottom = isNearBottom(els.messages);
    const prevScrollTop = els.messages.scrollTop;
    const prevCount = els.messages.querySelectorAll(".msg-row").length;
    state.lastMessagesSignature = sig;

    const frag = document.createDocumentFragment();

    if (state.messagesLoading && state.messages.length === 0 && optimistic.length === 0) {
      const loading = document.createElement("div");
      loading.className = "messages-loading";
      loading.textContent = tr("loadingChat");
      frag.appendChild(loading);
    } else if (state.messages.length === 0 && optimistic.length === 0) {
      const empty = document.createElement("div");
      empty.className = "messages-empty";
      empty.textContent = tr("emptyChat");
      frag.appendChild(empty);
    } else {
      // Handover markers placed before any messages
      const unanchored = handovers.filter((h) => !h.afterMessageId);
      const placedIds = new Set();

      for (const h of unanchored) {
        frag.appendChild(createHandoverElement());
        placedIds.add(h.newBlockId);
      }

      for (const msg of state.messages) {
        frag.appendChild(createMessageRow(msg, false));
        for (const h of handovers) {
          if (h.afterMessageId && h.afterMessageId === msg.id && !placedIds.has(h.newBlockId)) {
            frag.appendChild(createHandoverElement());
            placedIds.add(h.newBlockId);
          }
        }
      }

      // Any handover whose anchor message aged out of the 80-message window
      for (const h of handovers) {
        if (!placedIds.has(h.newBlockId)) {
          frag.appendChild(createHandoverElement());
          placedIds.add(h.newBlockId);
        }
      }

      for (const opt of optimistic) {
        frag.appendChild(createMessageRow(opt, true));
      }
    }

    els.messages.textContent = "";
    els.messages.appendChild(frag);

    const newCount = state.messages.length + optimistic.length;
    if (opts.initialScroll || opts.forceScroll) {
      scrollMessagesToBottom(false);
    } else if (wasNearBottom) {
      scrollMessagesToBottom(true);
    } else {
      els.messages.scrollTop = prevScrollTop;
      if (newCount > prevCount) {
        state.hasUnreadBelow = true;
        els.jumpBottomBtn.hidden = false;
      }
    }
  }

  /* ------------------------------------------------------------------
   * Navigation & Hash History (Android back-gesture safe)
   * ------------------------------------------------------------------ */

  function parseHashConductorId() {
    const hash = window.location.hash || "";
    if (!hash.startsWith("#chat/")) {
      return null;
    }
    const raw = hash.slice("#chat/".length);
    if (!raw) {
      return null;
    }
    try {
      return decodeURIComponent(raw);
    } catch (_) {
      return raw;
    }
  }

  function applyViewState() {
    const hasSelection = Boolean(state.selectedId);
    els.app.dataset.view = hasSelection ? "chat" : "list";
    els.chatPlaceholder.hidden = hasSelection;
    els.chatView.hidden = !hasSelection;
    updateSendButtonState();
  }

  function saveCurrentDraft() {
    if (state.selectedId) {
      state.draftByConductor.set(state.selectedId, els.composerInput.value);
    }
  }

  function restoreDraft(conductorId) {
    const draft = conductorId ? state.draftByConductor.get(conductorId) || "" : "";
    els.composerInput.value = draft;
    resizeComposer();
    updateSendButtonState();
  }

  function openConductor(conductorId, options) {
    const opts = options || {};
    if (!conductorId) {
      return;
    }

    const switching = state.selectedId !== conductorId;
    if (switching) {
      saveCurrentDraft();
      state.selectedId = conductorId;
      state.activeConductor = state.conductors.find((c) => c.id === conductorId) || null;
      state.messages = [];
      state.messagesSource = "transcript";
      state.messagesLoading = true;
      state.conductorInactive = false;
      state.lastMessagesSignature = "";
      state.hasUnreadBelow = false;
      els.jumpBottomBtn.hidden = true;
      clearComposerError();

      if (state.activeConductor) {
        const winKey = state.activeConductor.window_id || state.activeConductor.id;
        if (winKey && state.activeConductor.block_id && !state.knownBlockByWindow.has(winKey)) {
          state.knownBlockByWindow.set(winKey, String(state.activeConductor.block_id));
        }
      }

      restoreDraft(conductorId);
    }

    if (opts.pushHistory) {
      const targetHash = "#chat/" + encodeURIComponent(conductorId);
      if (window.location.hash !== targetHash) {
        state.pushedFromList = true;
        window.history.pushState({ conductorId: conductorId }, "", targetHash);
      }
    }

    applyViewState();
    renderConductorList(true);
    renderChatHeader();
    renderMessages({ force: true, initialScroll: true });
    fetchMessages({ initialScroll: true });
  }

  function closeConductorToList(options) {
    const opts = options || {};
    saveCurrentDraft();
    state.selectedId = null;
    state.activeConductor = null;
    state.messages = [];
    state.messagesLoading = false;
    state.conductorInactive = false;
    state.lastMessagesSignature = "";
    state.hasUnreadBelow = false;
    els.jumpBottomBtn.hidden = true;
    clearComposerError();

    applyViewState();
    renderConductorList(true);

    if (opts.updateHistory && window.location.hash) {
      if (state.pushedFromList) {
        state.pushedFromList = false;
        window.history.back();
      } else {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      }
    }
  }

  /* ------------------------------------------------------------------
   * API Requests
   * ------------------------------------------------------------------ */

  async function fetchConductors() {
    const reqId = ++state.listRequestSeq;
    try {
      const res = await fetch("/api/conductors", {
        method: "GET",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      if (!res.ok) {
        throw new Error("HTTP " + res.status);
      }
      const data = await res.json();
      if (reqId !== state.listRequestSeq) {
        return;
      }

      const list = Array.isArray(data && data.conductors) ? data.conductors : [];
      state.conductors = list;
      state.conductorsLoaded = true;
      setConnectionError(false);

      if (state.selectedId) {
        const match = list.find((item) => item.id === state.selectedId);
        if (match) {
          trackHandover(match, state.messages);
          state.activeConductor = match;
          state.conductorInactive = false;
          renderChatHeader();
        }
      }

      renderConductorList(false);
    } catch (_) {
      if (reqId !== state.listRequestSeq) {
        return;
      }
      setConnectionError(true);
    }
  }

  async function fetchMessages(options) {
    const opts = options || {};
    const conductorId = state.selectedId;
    if (!conductorId) {
      return;
    }

    const reqId = ++state.msgRequestSeq;
    const url =
      "/api/conductors/" +
      encodeURIComponent(conductorId) +
      "/messages?limit=" +
      MESSAGES_LIMIT;

    try {
      const res = await fetch(url, {
        method: "GET",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });

      if (reqId !== state.msgRequestSeq || state.selectedId !== conductorId) {
        return;
      }

      if (res.status === 404) {
        state.messagesLoading = false;
        state.conductorInactive = true;
        setConnectionError(false);
        renderChatHeader();
        renderMessages({ force: false });
        return;
      }

      if (!res.ok) {
        throw new Error("HTTP " + res.status);
      }

      const data = await res.json();
      if (reqId !== state.msgRequestSeq || state.selectedId !== conductorId) {
        return;
      }

      const previousMessages = state.messages;
      if (data && data.conductor) {
        trackHandover(data.conductor, previousMessages);
        state.activeConductor = data.conductor;
      }

      const nextMessages = Array.isArray(data && data.messages) ? data.messages : [];
      state.messages = nextMessages;
      state.messagesSource = data && data.source === "capture" ? "capture" : "transcript";
      state.messagesLoading = false;
      state.conductorInactive = false;
      reconcileOptimisticMessages(conductorId, nextMessages);
      setConnectionError(false);

      renderChatHeader();
      renderMessages({ initialScroll: Boolean(opts.initialScroll) });
    } catch (_) {
      if (reqId !== state.msgRequestSeq || state.selectedId !== conductorId) {
        return;
      }
      state.messagesLoading = false;
      setConnectionError(true);
    }
  }

  async function refreshAll(manual) {
    if (manual) {
      setRefreshingUi(true);
    }
    try {
      const tasks = [fetchConductors()];
      if (state.selectedId) {
        tasks.push(fetchMessages());
      }
      await Promise.all(tasks);
    } finally {
      if (manual) {
        window.setTimeout(() => setRefreshingUi(false), 260);
      }
    }
  }

  async function sendMessage() {
    if (state.sending || !state.selectedId) {
      return;
    }

    const text = els.composerInput.value.trim();
    if (!text) {
      return;
    }

    const conductorId = state.selectedId;
    state.sending = true;
    clearComposerError();
    updateSendButtonState();

    try {
      const res = await fetch("/api/conductors/" + encodeURIComponent(conductorId) + "/send", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Requested-With": "ah01-web"
        },
        body: JSON.stringify({ text: text })
      });

      let payload = null;
      try {
        payload = await res.json();
      } catch (_) {
        payload = null;
      }

      if (!res.ok) {
        const errMsg = (payload && payload.error) ? String(payload.error) : tr("sendErrorFallback");
        showComposerError(errMsg);
        return;
      }

      // Only clear text after confirmed 200 OK.
      if (state.selectedId === conductorId) {
        els.composerInput.value = "";
        state.draftByConductor.delete(conductorId);
        resizeComposer();
      }

      if (payload && payload.block_id && state.activeConductor && state.activeConductor.id === conductorId) {
        trackHandover(
          {
            id: conductorId,
            window_id: payload.window_id || state.activeConductor.window_id,
            block_id: payload.block_id
          },
          state.messages
        );
      }

      // Optimistic local user message for instant tactile feedback.
      const pending = state.optimisticByConductor.get(conductorId) || [];
      pending.push({
        id: "opt-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        role: "user",
        text: text,
        timestamp: new Date().toISOString(),
        createdAt: Date.now()
      });
      state.optimisticByConductor.set(conductorId, pending);

      if (state.selectedId === conductorId) {
        renderMessages({ force: true, forceScroll: true });
      }

      // Immediately refresh thread and list from server.
      refreshAll(false);
    } catch (_) {
      showComposerError(tr("sendErrorFallback"));
    } finally {
      state.sending = false;
      updateSendButtonState();
    }
  }

  /* ------------------------------------------------------------------
   * Polling & Visibility Lifecycle
   * ------------------------------------------------------------------ */

  function stopPolling() {
    if (state.pollTimer !== null) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function startPolling() {
    stopPolling();
    if (document.hidden) {
      return;
    }
    state.pollTimer = window.setInterval(() => {
      if (!document.hidden) {
        refreshAll(false);
      }
    }, POLL_INTERVAL_MS);
  }

  function handleVisibilityChange() {
    if (document.hidden) {
      stopPolling();
    } else {
      refreshAll(false);
      startPolling();
    }
  }

  function syncViewportHeight() {
    if (!window.visualViewport) {
      return;
    }
    const height = Math.round(window.visualViewport.height);
    if (height > 200) {
      document.documentElement.style.setProperty("--app-height", height + "px");
    }
  }

  function toggleLanguage() {
    state.lang = state.lang === "de" ? "en" : "de";
    try {
      window.localStorage.setItem(LANG_STORAGE_KEY, state.lang);
    } catch (_) {
      // Ignore storage errors.
    }
    applyStaticTranslations();
    renderConductorList(true);
    renderChatHeader();
    renderMessages({ force: true });
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) {
      return;
    }
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  /* ------------------------------------------------------------------
   * Event Listeners & Boot
   * ------------------------------------------------------------------ */

  els.langToggle.addEventListener("click", toggleLanguage);

  els.refreshBtn.addEventListener("click", () => refreshAll(true));
  els.chatRefreshBtn.addEventListener("click", () => refreshAll(true));
  els.connectionRetry.addEventListener("click", () => refreshAll(true));

  els.backBtn.addEventListener("click", () => {
    closeConductorToList({ updateHistory: true });
  });

  els.jumpBottomBtn.addEventListener("click", () => {
    scrollMessagesToBottom(true);
  });

  els.messages.addEventListener("scroll", () => {
    if (state.hasUnreadBelow && isNearBottom(els.messages)) {
      state.hasUnreadBelow = false;
      els.jumpBottomBtn.hidden = true;
    }
  }, { passive: true });

  els.composerInput.addEventListener("input", () => {
    resizeComposer();
    updateSendButtonState();
    saveCurrentDraft();
  });

  els.composerInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      sendMessage();
    }
  });

  els.composerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage();
  });

  els.composerErrorClose.addEventListener("click", clearComposerError);

  window.addEventListener("popstate", () => {
    const hashId = parseHashConductorId();
    if (hashId) {
      openConductor(hashId, { pushHistory: false });
    } else if (state.selectedId) {
      closeConductorToList({ updateHistory: false });
    }
  });

  window.addEventListener("hashchange", () => {
    const hashId = parseHashConductorId();
    if (hashId && hashId !== state.selectedId) {
      openConductor(hashId, { pushHistory: false });
    } else if (!hashId && state.selectedId) {
      closeConductorToList({ updateHistory: false });
    }
  });

  document.addEventListener("visibilitychange", handleVisibilityChange);
  window.addEventListener("online", () => refreshAll(false));

  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", syncViewportHeight);
    syncViewportHeight();
  }

  applyStaticTranslations();
  registerServiceWorker();

  const initialId = parseHashConductorId();
  if (initialId) {
    openConductor(initialId, { pushHistory: false });
  } else {
    applyViewState();
  }

  refreshAll(false);
  startPolling();
})();
