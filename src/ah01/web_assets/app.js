"use strict";

(function () {
  const POLL_INTERVAL_MS = 2500;
  const MESSAGES_LIMIT = 80;
  const LANG_STORAGE_KEY = "ah01_web_lang";
  const THEME_STORAGE_KEY = "ah01-web-theme-v1";
  const THEME_POLL_MS = 15000;
  const HEX_COLOR_RE = /^#[0-9a-f]{6}$/i;
  const FONT_SCALE_STORAGE_KEY = "ah01-web-font-scale-v1";
  const FONT_STEPS = [0.9, 1, 1.15, 1.3];
  const FONT_STEP_LABELS = ["fontCompact", "fontStandard", "fontLarge", "fontXLarge"];
  const FONT_DEFAULT_STEP = 1;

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
      dismiss: "Schließen",
      themeTitle: "Farben aus dem Rex-Thema",
      fontSize: "Schriftgröße",
      fontSmaller: "Kleiner",
      fontLarger: "Größer",
      fontReset: "Zurücksetzen",
      fontCompact: "Kompakt",
      fontStandard: "Standard",
      fontLarge: "Groß",
      fontXLarge: "Sehr groß"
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
      dismiss: "Dismiss",
      themeTitle: "Colors from the Rex theme",
      fontSize: "Text size",
      fontSmaller: "Smaller",
      fontLarger: "Larger",
      fontReset: "Reset",
      fontCompact: "Compact",
      fontStandard: "Default",
      fontLarge: "Large",
      fontXLarge: "Extra large"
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

  /* ------------------------------------------------------------------
   * Plain-text list preview (raw Markdown markers removed)
   * ------------------------------------------------------------------ */

  function plainPreview(rawText) {
    let s = String(rawText == null ? "" : rawText).slice(0, 600).replace(/\r\n?/g, "\n");
    s = s.replace(/```[A-Za-z0-9_+#.-]*/g, " ");
    s = s.replace(/^[ \t]*(?:---|\*\*\*|___)[ \t]*$/gm, " ");
    s = s.replace(/^[ \t]*(?:#{1,6}|>+|[-*+]|\d+\.)[ \t]+/gm, "");
    s = s.replace(/!?\[([^\]\n]*)\]\([^)\s]*\)/g, "$1");
    s = s.replace(/\*\*|__|~~|`/g, "");
    s = s.replace(/(^|[\s(])\*+(?=\S)/g, "$1").replace(/(\S)\*+(?=[\s.,;:!?)]|$)/g, "$1");
    return s.replace(/\s+/g, " ").trim();
  }

  /* ------------------------------------------------------------------
   * Rex client theme: strict validation, WCAG contrast math, token derivation
   * ------------------------------------------------------------------ */

  const INK_LIGHT = "#ffffff";
  const INK_DARK = "#0b0b0f";

  const DEFAULT_THEME = {
    source: "default",
    id: "default-dark",
    name: "",
    appearance: "dark",
    background: "#000000",
    foreground: "#f5f5f7",
    cursor: "#0a84ff",
    cursor_text: "#ffffff",
    selection_bg: "#2c2c2e",
    selection_fg: "#ffffff",
    accent: "#0a84ff",
    ansi: [
      "#1c1c1e", "#ff453a", "#30d158", "#ff9f0a",
      "#0a84ff", "#bf5af2", "#64d2ff", "#d1d1d6",
      "#636366", "#ff6961", "#4cd964", "#ffd60a",
      "#409cff", "#da8fff", "#70d7ff", "#ffffff"
    ]
  };

  const LIGHT_FALLBACK_ANSI = [
    "#1c1c1e", "#ff3b30", "#34c759", "#ff9500",
    "#007aff", "#af52de", "#32ade6", "#8e8e93",
    "#636366", "#ff453a", "#30d158", "#ffcc00",
    "#0a84ff", "#bf5af2", "#64d2ff", "#f2f2f7"
  ];

  function validHex(value) {
    return typeof value === "string" && HEX_COLOR_RE.test(value) ? value.toLowerCase() : null;
  }

  function hexToRgb(hex) {
    return [
      parseInt(hex.slice(1, 3), 16),
      parseInt(hex.slice(3, 5), 16),
      parseInt(hex.slice(5, 7), 16)
    ];
  }

  function rgbToHex(rgb) {
    return "#" + rgb.map((channel) => {
      const byte = Math.max(0, Math.min(255, Math.round(channel)));
      return (byte < 16 ? "0" : "") + byte.toString(16);
    }).join("");
  }

  function mixHex(from, to, amount) {
    const a = hexToRgb(from);
    const b = hexToRgb(to);
    return rgbToHex(a.map((channel, idx) => channel + (b[idx] - channel) * amount));
  }

  function rgbaOf(hex, alpha) {
    const rgb = hexToRgb(hex);
    return "rgba(" + rgb[0] + ", " + rgb[1] + ", " + rgb[2] + ", " + alpha + ")";
  }

  function relativeLuminance(hex) {
    const lin = hexToRgb(hex).map((channel) => {
      const s = channel / 255;
      return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  }

  function contrastRatio(a, b) {
    const la = relativeLuminance(a);
    const lb = relativeLuminance(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  }

  // Moves a color toward white or black until it reaches the WCAG ratio on the given backdrop.
  function ensureContrast(color, against, minimum) {
    if (contrastRatio(color, against) >= minimum) {
      return color;
    }
    const pole = contrastRatio("#ffffff", against) >= contrastRatio("#000000", against) ? "#ffffff" : "#000000";
    for (let step = 1; step <= 25; step += 1) {
      const candidate = mixHex(color, pole, step * 0.04);
      if (contrastRatio(candidate, against) >= minimum) {
        return candidate;
      }
    }
    return pole;
  }

  function normalizeTheme(raw) {
    if (!raw || typeof raw !== "object") {
      return null;
    }
    const background = validHex(raw.background);
    const foreground = validHex(raw.foreground);
    if (!background || !foreground) {
      return null;
    }
    const luminance = relativeLuminance(background);
    let appearance = raw.appearance === "light" || raw.appearance === "dark"
      ? raw.appearance
      : (luminance > 0.4 ? "light" : "dark");
    // A contradicting flag would invert every surface step, so the real background wins.
    if (appearance === "dark" && luminance > 0.55) {
      appearance = "light";
    } else if (appearance === "light" && luminance < 0.12) {
      appearance = "dark";
    }
    const fallbackAnsi = appearance === "light" ? LIGHT_FALLBACK_ANSI : DEFAULT_THEME.ansi;
    const rawAnsi = Array.isArray(raw.ansi) ? raw.ansi : [];
    const ansi = fallbackAnsi.map((fallback, idx) => validHex(rawAnsi[idx]) || fallback);
    const accent = validHex(raw.accent) || ansi[4];
    const cleanLabel = (value, max) => (
      typeof value === "string" ? value.replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, max) : ""
    );
    return {
      source: raw.source === "rex" ? "rex" : "other",
      id: cleanLabel(raw.id, 64),
      name: cleanLabel(raw.name, 48),
      appearance: appearance,
      background: background,
      foreground: foreground,
      cursor: validHex(raw.cursor) || accent,
      cursor_text: validHex(raw.cursor_text) || background,
      selection_bg: validHex(raw.selection_bg) || mixHex(background, foreground, 0.2),
      selection_fg: validHex(raw.selection_fg) || foreground,
      accent: accent,
      ansi: ansi
    };
  }

  // iMessage-style bubble: white ink on a slightly deepened accent, dark ink on luminous accents.
  function deriveBubble(accent) {
    for (let step = 0; step <= 7; step += 1) {
      const top = mixHex(accent, "#000000", step * 0.04);
      if (contrastRatio(INK_LIGHT, top) >= 4.5) {
        return { top: top, bottom: mixHex(top, "#000000", 0.1), ink: INK_LIGHT };
      }
    }
    let bottom = accent;
    for (let step = 0; step < 25 && contrastRatio(INK_DARK, bottom) < 4.5; step += 1) {
      bottom = mixHex(bottom, "#ffffff", 0.04);
    }
    return { top: mixHex(bottom, "#ffffff", 0.12), bottom: bottom, ink: INK_DARK };
  }

  function deriveThemeTokens(theme) {
    const dark = theme.appearance !== "light";
    const bg = theme.background;
    const rawFg = theme.foreground;

    let surface;
    let elevated;
    let chip;
    let hover;
    let sidebar;
    let code;
    let codeHead;
    if (dark) {
      // Near-black canvases need a larger first step to keep layers readable (OLED black).
      const lift = relativeLuminance(bg) < 0.008 ? 0.035 : 0;
      const tint = (color) => mixHex(color, theme.selection_bg, 0.12);
      surface = tint(mixHex(bg, rawFg, 0.06 + lift));
      elevated = tint(mixHex(bg, rawFg, 0.1 + lift));
      hover = tint(mixHex(bg, rawFg, 0.125 + lift));
      chip = tint(mixHex(bg, rawFg, 0.15 + lift));
      sidebar = mixHex(bg, rawFg, 0.022);
      code = mixHex(bg, "#000000", 0.3);
      codeHead = mixHex(code, rawFg, 0.075);
    } else {
      surface = mixHex(bg, "#ffffff", 0.6);
      elevated = mixHex(bg, "#ffffff", 0.82);
      hover = mixHex(surface, rawFg, 0.05);
      chip = mixHex(bg, rawFg, 0.075);
      sidebar = mixHex(bg, rawFg, 0.035);
      code = mixHex(bg, rawFg, 0.055);
      codeHead = mixHex(bg, rawFg, 0.1);
    }

    // The layer closest to the text color is the worst case for legibility.
    const worst = [surface, elevated, chip, sidebar, code, codeHead, bg]
      .reduce((a, b) => (contrastRatio(rawFg, a) <= contrastRatio(rawFg, b) ? a : b));
    const ink = ensureContrast(rawFg, worst, 7);
    const inkSecondary = ensureContrast(mixHex(ink, bg, 0.34), worst, 4.5);
    const inkMuted = ensureContrast(mixHex(ink, bg, 0.5), worst, 3.2);

    const softOn = (color) => {
      const first = ensureContrast(color, mixHex(surface, color, 0.16), 4.5);
      return ensureContrast(first, mixHex(bg, color, 0.16), 4.5);
    };

    const accent = ensureContrast(theme.accent, surface, 3);
    const ok = ensureContrast(theme.ansi[2], surface, 3);
    const warn = ensureContrast(theme.ansi[3], surface, 3);
    const danger = ensureContrast(theme.ansi[1], surface, 3);
    const bubble = deriveBubble(theme.accent);
    const selectionFg = contrastRatio(theme.selection_fg, theme.selection_bg) >= 4.5
      ? theme.selection_fg
      : ensureContrast(ink, theme.selection_bg, 4.5);
    const shadowBase = dark ? "#000000" : mixHex(rawFg, "#000000", 0.45);

    const vars = {
      "--bg-canvas": bg,
      "--bg-canvas-0": rgbaOf(bg, 0),
      "--bg-canvas-veil": rgbaOf(bg, 0.92),
      "--bg-sidebar": sidebar,
      "--bg-surface": surface,
      "--bg-elevated": elevated,
      "--bg-hover": hover,
      "--bg-chip": chip,
      "--bg-control": rgbaOf(ink, dark ? 0.08 : 0.06),
      "--bg-control-hover": rgbaOf(ink, dark ? 0.14 : 0.1),
      "--bg-selected": mixHex(surface, accent, dark ? 0.2 : 0.13),
      "--bg-code": code,
      "--bg-code-head": codeHead,
      "--bg-glass": rgbaOf(bg, 0.78),
      "--bg-glass-strong": rgbaOf(elevated, 0.86),
      "--border-subtle": rgbaOf(rawFg, dark ? 0.08 : 0.1),
      "--border-medium": rgbaOf(rawFg, dark ? 0.15 : 0.17),
      "--border-strong": rgbaOf(rawFg, dark ? 0.24 : 0.28),
      "--border-selected": rgbaOf(accent, 0.46),
      "--edge-light": dark ? "rgba(255, 255, 255, 0.12)" : "rgba(255, 255, 255, 0.8)",
      "--ink-primary": ink,
      "--ink-secondary": inkSecondary,
      "--ink-muted": inkMuted,
      "--accent": accent,
      "--accent-ink": softOn(accent),
      "--accent-soft": rgbaOf(accent, 0.16),
      "--accent-ring": rgbaOf(accent, 0.55),
      "--accent-pulse": rgbaOf(accent, 0.5),
      "--accent-pulse-0": rgbaOf(accent, 0),
      "--user-top": bubble.top,
      "--user-bottom": bubble.bottom,
      "--user-ink": bubble.ink,
      "--user-ink-soft": rgbaOf(bubble.ink, 0.16),
      "--user-ink-line": rgbaOf(bubble.ink, 0.45),
      "--user-shadow": rgbaOf(bubble.bottom, dark ? 0.42 : 0.3),
      "--ok": ok,
      "--ok-ink": softOn(ok),
      "--ok-soft": rgbaOf(ok, 0.16),
      "--ok-border": rgbaOf(ok, 0.34),
      "--warn": warn,
      "--warn-ink": softOn(warn),
      "--warn-soft": rgbaOf(warn, 0.16),
      "--warn-border": rgbaOf(warn, 0.36),
      "--warn-ring": rgbaOf(warn, 0.22),
      "--danger": danger,
      "--danger-ink": softOn(danger),
      "--danger-soft": rgbaOf(danger, 0.16),
      "--danger-border": rgbaOf(danger, 0.38),
      "--code-ink": ensureContrast(mixHex(ink, theme.cursor, 0.38), mixHex(surface, ink, 0.1), 4.5),
      "--caret": ensureContrast(theme.cursor, elevated, 3),
      "--selection-bg": theme.selection_bg,
      "--selection-fg": selectionFg,
      "--glow-a": rgbaOf(theme.accent, dark ? 0.06 : 0.05),
      "--glow-b": rgbaOf(theme.cursor, dark ? 0.045 : 0.035),
      "--shadow-soft": rgbaOf(shadowBase, dark ? 0.28 : 0.07),
      "--shadow-strong": rgbaOf(shadowBase, dark ? 0.55 : 0.16)
    };

    return { appearance: dark ? "dark" : "light", themeColor: bg, vars: vars };
  }

  // Export pure helpers for Node verification when loaded outside a browser.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      I18N: I18N,
      sanitizeHttpUrl: sanitizeHttpUrl,
      escapeHtml: escapeHtml,
      parseInlineTokens: parseInlineTokens,
      parseMarkdownBlocks: parseMarkdownBlocks,
      renderMarkdownToHtml: renderMarkdownToHtml,
      plainPreview: plainPreview,
      DEFAULT_THEME: DEFAULT_THEME,
      contrastRatio: contrastRatio,
      normalizeTheme: normalizeTheme,
      deriveThemeTokens: deriveThemeTokens
    };
  }

  if (typeof document === "undefined" || typeof window === "undefined") {
    return;
  }

  /* ------------------------------------------------------------------
   * Rex client theme: applied before first paint, refreshed live
   * ------------------------------------------------------------------ */

  const themeState = {
    current: null,
    signature: "",
    loading: false,
    unsupported: false,
    lastFetch: 0
  };

  function setMetaContent(name, content) {
    const meta = document.querySelector('meta[name="' + name + '"]');
    if (meta) {
      meta.setAttribute("content", content);
    }
  }

  function updateThemeLabel() {
    const label = document.getElementById("theme-label");
    const nameEl = document.getElementById("theme-name");
    if (!label || !nameEl) {
      return;
    }
    const theme = themeState.current;
    const name = theme && theme.source === "rex" ? theme.name : "";
    nameEl.textContent = name;
    label.hidden = !name;
  }

  function applyTheme(theme) {
    const derived = deriveThemeTokens(theme);
    const root = document.documentElement;
    Object.keys(derived.vars).forEach((name) => {
      root.style.setProperty(name, derived.vars[name]);
    });
    root.setAttribute("data-appearance", derived.appearance);
    setMetaContent("color-scheme", derived.appearance);
    setMetaContent("theme-color", derived.themeColor);
    themeState.current = theme;
    themeState.signature = JSON.stringify(theme);
    updateThemeLabel();
  }

  function readStoredTheme() {
    try {
      const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
      return stored ? normalizeTheme(JSON.parse(stored)) : null;
    } catch (_) {
      return null;
    }
  }

  function storeTheme(theme) {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, JSON.stringify(theme));
    } catch (_) {
      // Ignore storage restrictions.
    }
  }

  // Any failure keeps the colors that are already on screen (cached Rex theme or the default).
  async function fetchTheme() {
    if (themeState.loading) {
      return;
    }
    themeState.loading = true;
    try {
      const res = await fetch("/api/theme", {
        method: "GET",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      if (res.status === 404) {
        // Older server without the endpoint: stop the background refresh.
        themeState.unsupported = true;
        return;
      }
      if (!res.ok) {
        return;
      }
      const theme = normalizeTheme(await res.json());
      if (!theme) {
        return;
      }
      themeState.unsupported = false;
      if (JSON.stringify(theme) !== themeState.signature) {
        applyTheme(theme);
      }
      storeTheme(theme);
    } catch (_) {
      // Network or JSON failure: keep the current theme.
    } finally {
      themeState.loading = false;
      themeState.lastFetch = Date.now();
    }
  }

  /* ------------------------------------------------------------------
   * Reader text size: four fixed steps, restored before first paint
   * ------------------------------------------------------------------ */

  function readStoredFontStep() {
    try {
      const idx = FONT_STEPS.indexOf(Number(window.localStorage.getItem(FONT_SCALE_STORAGE_KEY)));
      return idx >= 0 ? idx : FONT_DEFAULT_STEP;
    } catch (_) {
      return FONT_DEFAULT_STEP;
    }
  }

  function applyFontStep(step) {
    document.documentElement.style.setProperty("--font-scale", String(FONT_STEPS[step]));
  }

  let fontStep = readStoredFontStep();

  // Runs while the document head is still parsing, so the first paint already has the Rex colors
  // and the chosen text size (no jump).
  applyFontStep(fontStep);
  applyTheme(readStoredTheme() || normalizeTheme(DEFAULT_THEME));
  fetchTheme();

  /* ------------------------------------------------------------------
   * Browser Application State & Controller
   * ------------------------------------------------------------------ */

  function startApp() {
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
      knownBlockByWindow: new Map(),
      handoversByConductor: new Map(),
      optimisticByConductor: new Map(),
      draftByConductor: new Map(),
      pushedFromList: false,
      hasUnreadBelow: false,
      seenKeys: new Set(),
      threadPrimed: false,
      stickBottom: true,
      autoScrollUntil: 0,
      settleTimer: 0,
      chromeFrame: "",
      visibleHeight: 0,
      keyboardOpen: false,
      viewportWidth: 0,
      viewportMaxHeight: 0,
      fontTrigger: null
    };

    const els = {
      app: document.getElementById("app"),
      connectionBanner: document.getElementById("connection-banner"),
      connectionText: document.getElementById("connection-text"),
      connectionRetry: document.getElementById("connection-retry"),
      sidebar: document.getElementById("sidebar"),
      sidebarScroll: document.getElementById("sidebar-scroll"),
      toolbarTitle: document.getElementById("toolbar-title"),
      listTitle: document.getElementById("list-title"),
      themeLabel: document.getElementById("theme-label"),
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
      chatTop: document.getElementById("chat-top"),
      chatBottom: document.getElementById("chat-bottom"),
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
      composerHint: document.getElementById("composer-hint"),
      fontBtn: document.getElementById("font-btn"),
      chatFontBtn: document.getElementById("chat-font-btn"),
      fontPopover: document.getElementById("font-popover"),
      fontPopoverTitle: document.getElementById("font-popover-title"),
      fontReset: document.getElementById("font-reset"),
      fontSmaller: document.getElementById("font-smaller"),
      fontLarger: document.getElementById("font-larger"),
      fontValue: document.getElementById("font-value"),
      fontLevel: document.getElementById("font-level")
    };

    const coarsePointer = window.matchMedia ? window.matchMedia("(pointer: coarse)") : null;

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
      els.langToggle.title = tr("switchLang");
      els.sidebar.setAttribute("aria-label", tr("conductorsLabel"));
      els.listTitle.textContent = tr("conductorsLabel");
      els.toolbarTitle.textContent = tr("conductorsLabel");
      els.themeLabel.title = tr("themeTitle");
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

      [els.fontBtn, els.chatFontBtn].forEach((btn) => {
        btn.setAttribute("aria-label", tr("fontSize"));
        btn.title = tr("fontSize");
      });
      els.fontPopover.setAttribute("aria-label", tr("fontSize"));
      els.fontPopoverTitle.textContent = tr("fontSize");
      els.fontReset.textContent = tr("fontReset");
      els.fontSmaller.setAttribute("aria-label", tr("fontSmaller"));
      els.fontSmaller.title = tr("fontSmaller");
      els.fontLarger.setAttribute("aria-label", tr("fontLarger"));
      els.fontLarger.title = tr("fontLarger");
      renderFontControls();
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
        return agent + " · " + model;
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
      el.textContent = num + " ⟳";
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

    /* ----------------------------------------------------------------
     * Scrolling, on-screen keyboard and dictation layout
     * ---------------------------------------------------------------- */

    function isNearBottom(el) {
      return el.scrollHeight - el.scrollTop - el.clientHeight < 96;
    }

    function pinMessagesToBottom() {
      els.messages.scrollTop = els.messages.scrollHeight;
    }

    function scrollMessagesToBottom(smooth) {
      const settle = smooth ? 700 : 80;
      state.stickBottom = true;
      state.autoScrollUntil = Date.now() + settle;
      els.messages.scrollTo({
        top: els.messages.scrollHeight,
        behavior: smooth ? "smooth" : "auto"
      });
      state.hasUnreadBelow = false;
      els.jumpBottomBtn.hidden = true;
      // Once the animated scroll has settled, the real position decides again.
      window.clearTimeout(state.settleTimer);
      state.settleTimer = window.setTimeout(() => {
        state.stickBottom = isNearBottom(els.messages);
      }, settle + 60);
    }

    // A touch, wheel or key on the thread hands scroll control back to the reader at once.
    function releaseAutoScroll() {
      state.autoScrollUntil = 0;
      window.clearTimeout(state.settleTimer);
    }

    // With the keyboard or dictation bar open the composer keeps to about a third of the visible height.
    function composerMaxHeight() {
      const visible = state.visibleHeight || window.innerHeight;
      const cap = state.keyboardOpen ? Math.min(visible * 0.32, 180) : Math.min(visible * 0.4, 280);
      return Math.max(66, Math.floor(cap));
    }

    function resizeComposer() {
      const input = els.composerInput;
      const maxPx = composerMaxHeight();
      input.style.maxHeight = maxPx + "px";
      input.style.height = "auto";
      const needed = input.scrollHeight;
      input.style.height = Math.min(needed, maxPx) + "px";
      input.classList.toggle("is-scrollable", needed > maxPx + 1);
      // Dictation appends at the end: keep the caret line in view inside the capped field.
      if (document.activeElement === input && input.selectionEnd >= input.value.length) {
        input.scrollTop = input.scrollHeight;
      }
    }

    // The header and composer float over the thread, so the thread padding follows their real size.
    function measureChrome() {
      if (els.chatView.hidden) {
        return;
      }
      const top = Math.ceil(els.chatTop.getBoundingClientRect().height);
      const bottom = Math.ceil(els.chatBottom.getBoundingClientRect().height);
      const frame = top + "/" + bottom + "/" + els.messages.clientHeight;
      if (frame === state.chromeFrame) {
        return;
      }
      state.chromeFrame = frame;
      if (top > 0) {
        els.chatView.style.setProperty("--chat-top-h", top + "px");
      }
      if (bottom > 0) {
        els.chatView.style.setProperty("--chat-bottom-h", bottom + "px");
      }
      // Only a real size change (keyboard, growing dictation, typing pill) re-pins the thread.
      if (state.stickBottom) {
        pinMessagesToBottom();
      }
    }

    function syncViewport() {
      const vv = window.visualViewport;
      const root = document.documentElement;
      let height = window.innerHeight;
      let top = 0;
      let keyboard = false;

      if (vv) {
        if (vv.scale && Math.abs(vv.scale - 1) > 0.01) {
          return; // Pinch zoom: keep the last stable layout.
        }
        height = Math.round(vv.height);
        top = Math.max(0, Math.round(vv.offsetTop));
        // iOS keeps the layout viewport and only shrinks the visual one.
        keyboard = window.innerHeight - vv.height > 120;
      }

      if (height > 120) {
        root.style.setProperty("--app-height", height + "px");
      }
      root.style.setProperty("--app-top", top + "px");

      // Android with interactive-widget=resizes-content shrinks both viewports together,
      // so the tallest height seen at this width is the keyboard-free reference.
      const width = Math.round(window.innerWidth);
      if (state.viewportWidth !== width) {
        state.viewportWidth = width;
        state.viewportMaxHeight = height;
      } else if (height > state.viewportMaxHeight) {
        state.viewportMaxHeight = height;
      }

      const focused = document.activeElement === els.composerInput;
      if (focused && state.viewportMaxHeight - height > 120) {
        keyboard = true;
      }
      if (focused && coarsePointer && coarsePointer.matches) {
        keyboard = true;
      }

      state.visibleHeight = height;
      if (state.keyboardOpen !== keyboard) {
        state.keyboardOpen = keyboard;
        els.app.classList.toggle("is-keyboard-open", keyboard);
      }
      resizeComposer();
      measureChrome();
    }

    // Keyboards and dictation bars animate in: follow up until the viewport has settled.
    function scheduleViewportSync() {
      syncViewport();
      [90, 260, 520].forEach((delay) => window.setTimeout(syncViewport, delay));
    }

    /* ----------------------------------------------------------------
     * Text size popover
     * ---------------------------------------------------------------- */

    function renderFontControls() {
      const percent = Math.round(FONT_STEPS[fontStep] * 100);
      els.fontValue.textContent = percent + (state.lang === "de" ? "\u00a0%" : "%");
      els.fontLevel.textContent = tr(FONT_STEP_LABELS[fontStep]);
      els.fontPopover.dataset.step = String(fontStep);
      els.fontSmaller.disabled = fontStep === 0;
      els.fontLarger.disabled = fontStep === FONT_STEPS.length - 1;
      els.fontReset.disabled = fontStep === FONT_DEFAULT_STEP;
    }

    function setFontStep(step) {
      const next = Math.max(0, Math.min(FONT_STEPS.length - 1, step));
      if (next === fontStep) {
        return;
      }
      fontStep = next;
      applyFontStep(fontStep);
      try {
        window.localStorage.setItem(FONT_SCALE_STORAGE_KEY, String(FONT_STEPS[fontStep]));
      } catch (_) {
        // Ignore storage restrictions.
      }
      renderFontControls();
      // Text reflows everywhere: refit the composer and keep the thread where it was pinned.
      resizeComposer();
      state.chromeFrame = "";
      measureChrome();
      if (state.fontTrigger) {
        positionFontPopover(state.fontTrigger);
      }
    }

    // Anchored under the button that opened it and kept inside the shell.
    function positionFontPopover(trigger) {
      const shell = els.app.getBoundingClientRect();
      const anchor = trigger.getBoundingClientRect();
      const width = els.fontPopover.offsetWidth;
      const left = Math.max(8, Math.min(anchor.right - shell.left - width, shell.width - width - 8));
      const origin = anchor.left + anchor.width / 2 - shell.left - left;
      els.fontPopover.style.setProperty("--pop-top", Math.round(anchor.bottom - shell.top + 8) + "px");
      els.fontPopover.style.setProperty("--pop-left", Math.round(left) + "px");
      els.fontPopover.style.setProperty("--pop-origin", Math.round(origin) + "px");
    }

    function closeFontPopover(restoreFocus) {
      const trigger = state.fontTrigger;
      if (!trigger) {
        return;
      }
      state.fontTrigger = null;
      els.fontPopover.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      if (restoreFocus) {
        trigger.focus();
      }
    }

    function toggleFontPopover(trigger) {
      const wasOpenHere = state.fontTrigger === trigger;
      closeFontPopover(false);
      if (wasOpenHere) {
        return;
      }
      state.fontTrigger = trigger;
      trigger.setAttribute("aria-expanded", "true");
      renderFontControls();
      els.fontPopover.hidden = false;
      positionFontPopover(trigger);
    }

    /* ----------------------------------------------------------------
     * Conductor list
     * ---------------------------------------------------------------- */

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

        const dot = document.createElement("span");
        dot.className = "status-dot card-dot";
        dot.dataset.status = normalizeStatus(c.status);
        dot.setAttribute("aria-hidden", "true");

        const body = document.createElement("div");
        body.className = "card-body";

        const top = document.createElement("div");
        top.className = "card-top";

        const title = document.createElement("span");
        title.className = "card-title";
        title.textContent = c.title || c.session_label || c.id;

        const time = document.createElement("span");
        time.className = "card-time";
        const timeSource = (c.last_message && c.last_message.timestamp) || c.updated_at || "";
        time.textContent = formatRelativeTime(timeSource);

        const chevron = document.createElement("span");
        chevron.className = "card-chevron";
        chevron.setAttribute("aria-hidden", "true");
        chevron.textContent = "›";

        top.appendChild(title);
        top.appendChild(time);
        top.appendChild(chevron);
        body.appendChild(top);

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

        if (badges.childNodes.length > 0) {
          body.appendChild(badges);
        }

        if (c.last_message) {
          const isSystem = c.last_message.role === "system";
          const flatText = isSystem
            ? tr("handoverNotice")
            : plainPreview(typeof c.last_message.text === "string" ? c.last_message.text : "");
          if (flatText) {
            const preview = document.createElement("p");
            preview.className = "card-preview";
            if (!isSystem) {
              const rolePrefix = document.createElement("span");
              rolePrefix.className = "card-preview-role";
              rolePrefix.textContent = (c.last_message.role === "user" ? tr("you") : tr("conductor")) + ":";
              preview.appendChild(rolePrefix);
            }
            preview.appendChild(document.createTextNode(flatText));
            body.appendChild(preview);
          }
        }

        card.appendChild(dot);
        card.appendChild(body);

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
      measureChrome();
    }

    /* ----------------------------------------------------------------
     * Thread: optimistic sends, handover separators, keyed rendering
     * ---------------------------------------------------------------- */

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
        const match = serverMessages.find((m) => {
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
        if (match) {
          // The confirmed copy replaces the local bubble without a second entrance animation.
          state.seenKeys.add("m:" + match.id);
        }
        return !match;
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

    function isHandoverMessage(msg) {
      return Boolean(msg) && msg.role === "system" && msg.kind === "handover";
    }

    // Live block_id switches stay visible until the server history carries the same separator.
    function pruneLocalHandovers(conductorId) {
      const local = state.handoversByConductor.get(conductorId);
      if (!local || local.length === 0) {
        return [];
      }
      const messages = state.messages;
      const serverIdx = [];
      messages.forEach((m, idx) => {
        if (isHandoverMessage(m)) {
          serverIdx.push(idx);
        }
      });
      if (serverIdx.length === 0) {
        return local;
      }
      const kept = local.filter((h) => {
        const anchorIdx = h.afterMessageId
          ? messages.findIndex((m) => m.id === h.afterMessageId)
          : -1;
        if (anchorIdx >= 0) {
          return !serverIdx.some((idx) => idx > anchorIdx);
        }
        const localTs = Date.parse(h.timestamp);
        return !serverIdx.some((idx) => {
          const ts = Date.parse(messages[idx].timestamp || "");
          return !Number.isFinite(ts) || !Number.isFinite(localTs) || ts >= localTs - 120000;
        });
      });
      if (kept.length !== local.length) {
        if (kept.length === 0) {
          state.handoversByConductor.delete(conductorId);
        } else {
          state.handoversByConductor.set(conductorId, kept);
        }
      }
      return kept;
    }

    function buildTimeline(conductorId) {
      const lang = state.lang;
      const handovers = pruneLocalHandovers(conductorId);
      const optimistic = state.optimisticByConductor.get(conductorId) || [];
      const items = [];
      const placed = new Set();

      // Two separators never sit directly next to each other.
      function pushHandover(key, timestamp) {
        const last = items[items.length - 1];
        if (last && last.type === "handover") {
          return;
        }
        items.push({
          type: "handover",
          key: key,
          sig: lang + "~h~" + key + "~" + (timestamp || ""),
          timestamp: timestamp || ""
        });
      }

      function pushLocal(h) {
        placed.add(h.newBlockId);
        pushHandover("h:" + h.newBlockId, h.timestamp);
      }

      for (const h of handovers) {
        if (!h.afterMessageId) {
          pushLocal(h);
        }
      }

      for (const msg of state.messages) {
        if (isHandoverMessage(msg)) {
          pushHandover("s:" + msg.id, msg.timestamp);
        } else if (msg.role === "system") {
          const text = String(msg.text || "").trim();
          if (text) {
            items.push({ type: "note", key: "n:" + msg.id, sig: lang + "~n~" + msg.id + "~" + text, text: text });
          }
        } else {
          items.push({
            type: "msg",
            key: "m:" + msg.id,
            sig: [lang, "m", msg.id, msg.role, msg.timestamp || "", msg.model || "", msg.text || ""].join("~"),
            msg: msg,
            optimistic: false
          });
        }
        for (const h of handovers) {
          if (h.afterMessageId && h.afterMessageId === msg.id && !placed.has(h.newBlockId)) {
            pushLocal(h);
          }
        }
      }

      // Any live handover whose anchor message aged out of the loaded window.
      for (const h of handovers) {
        if (!placed.has(h.newBlockId)) {
          pushLocal(h);
        }
      }

      for (const opt of optimistic) {
        items.push({
          type: "msg",
          key: "o:" + opt.id,
          sig: [lang, "o", opt.id, opt.text].join("~"),
          msg: opt,
          optimistic: true
        });
      }

      return items;
    }

    function createHandoverElement(timestamp) {
      const divider = document.createElement("div");
      divider.className = "handover-divider";
      divider.setAttribute("role", "separator");
      const pill = document.createElement("span");
      pill.className = "handover-pill";
      const label = document.createElement("span");
      label.className = "handover-label";
      label.textContent = tr("handoverNotice");
      pill.appendChild(label);
      const formattedTime = formatBubbleTime(timestamp);
      if (formattedTime) {
        const time = document.createElement("span");
        time.className = "handover-time";
        time.textContent = formattedTime;
        pill.appendChild(time);
      }
      divider.appendChild(pill);
      return divider;
    }

    function createNoteElement(text) {
      const note = document.createElement("div");
      note.className = "system-note";
      note.textContent = text;
      return note;
    }

    function createStateElement(className, text) {
      const el = document.createElement("div");
      el.className = className;
      el.textContent = text;
      return el;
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

    function createTimelineNode(item) {
      if (item.type === "handover") {
        return createHandoverElement(item.timestamp);
      }
      if (item.type === "note") {
        return createNoteElement(item.text);
      }
      if (item.type === "state") {
        return createStateElement(item.className, item.text);
      }
      return createMessageRow(item.msg, item.optimistic);
    }

    function markNew(node) {
      node.classList.add("is-new");
      const clear = () => node.classList.remove("is-new");
      node.addEventListener("animationend", clear, { once: true });
      window.setTimeout(clear, 700);
    }

    // Moves only what changed, so polling never rebuilds or re-animates rows that are already there.
    function syncChildren(parent, nodes) {
      let cursor = parent.firstChild;
      for (const node of nodes) {
        if (node === cursor) {
          cursor = cursor.nextSibling;
        } else {
          parent.insertBefore(node, cursor);
        }
      }
      while (cursor) {
        const next = cursor.nextSibling;
        parent.removeChild(cursor);
        cursor = next;
      }
    }

    function renderMessages(options) {
      const opts = options || {};
      const conductorId = state.selectedId;
      if (!conductorId) {
        return;
      }

      let items = buildTimeline(conductorId);
      if (items.length === 0) {
        const loading = state.messagesLoading;
        items = [{
          type: "state",
          key: loading ? "state:loading" : "state:empty",
          sig: state.lang + (loading ? "~loading" : "~empty"),
          className: loading ? "messages-loading" : "messages-empty",
          text: tr(loading ? "loadingChat" : "emptyChat")
        }];
      }

      const sig = conductorId + "\u0001" + items.map((item) => item.sig).join("\u0001");
      if (!opts.force && sig === state.lastMessagesSignature) {
        return;
      }
      state.lastMessagesSignature = sig;

      const stick = state.stickBottom;
      const existing = new Map();
      for (const child of Array.from(els.messages.children)) {
        if (child._key) {
          existing.set(child._key, child);
        }
      }

      let hasNewMessage = false;
      const nodes = items.map((item) => {
        let node = existing.get(item.key);
        if (!node || node._sig !== item.sig) {
          node = createTimelineNode(item);
          node._key = item.key;
          node._sig = item.sig;
          if (state.threadPrimed && item.type !== "state" && !state.seenKeys.has(item.key)) {
            markNew(node);
            hasNewMessage = hasNewMessage || item.type === "msg";
          }
        }
        if (item.type !== "state") {
          state.seenKeys.add(item.key);
        }
        return node;
      });

      syncChildren(els.messages, nodes);
      if (!state.messagesLoading) {
        state.threadPrimed = true;
      }

      if (opts.initialScroll || opts.forceScroll) {
        scrollMessagesToBottom(false);
      } else if (stick) {
        scrollMessagesToBottom(true);
      } else if (hasNewMessage) {
        state.hasUnreadBelow = true;
        els.jumpBottomBtn.hidden = false;
      }
    }

    /* ----------------------------------------------------------------
     * Navigation & Hash History (Android back-gesture safe)
     * ---------------------------------------------------------------- */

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
      if (els.app.dataset.view !== (hasSelection ? "chat" : "list")) {
        closeFontPopover(false);
      }
      els.app.dataset.view = hasSelection ? "chat" : "list";
      els.chatPlaceholder.hidden = hasSelection;
      els.chatView.hidden = !hasSelection;
      updateSendButtonState();
      if (hasSelection) {
        resizeComposer();
        measureChrome();
      }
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

    function resetThreadState() {
      state.messages = [];
      state.conductorInactive = false;
      state.lastMessagesSignature = "";
      state.hasUnreadBelow = false;
      state.seenKeys = new Set();
      state.threadPrimed = false;
      state.stickBottom = true;
      els.jumpBottomBtn.hidden = true;
      clearComposerError();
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
        state.messagesSource = "transcript";
        state.messagesLoading = true;
        resetThreadState();

        if (state.activeConductor) {
          const winKey = state.activeConductor.window_id || state.activeConductor.id;
          if (winKey && state.activeConductor.block_id && !state.knownBlockByWindow.has(winKey)) {
            state.knownBlockByWindow.set(winKey, String(state.activeConductor.block_id));
          }
        }
      }

      if (opts.pushHistory) {
        const targetHash = "#chat/" + encodeURIComponent(conductorId);
        if (window.location.hash !== targetHash) {
          state.pushedFromList = true;
          window.history.pushState({ conductorId: conductorId }, "", targetHash);
        }
      }

      applyViewState();
      if (switching) {
        restoreDraft(conductorId);
      }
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
      state.messagesLoading = false;
      resetThreadState();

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

    /* ----------------------------------------------------------------
     * API Requests
     * ---------------------------------------------------------------- */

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
        fetchTheme();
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

    /* ----------------------------------------------------------------
     * Polling & Visibility Lifecycle
     * ---------------------------------------------------------------- */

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
        if (document.hidden) {
          return;
        }
        refreshAll(false);
        // A theme switch in Rex shows up here within a few seconds.
        if (!themeState.unsupported && Date.now() - themeState.lastFetch >= THEME_POLL_MS) {
          fetchTheme();
        }
      }, POLL_INTERVAL_MS);
    }

    function handleVisibilityChange() {
      if (document.hidden) {
        stopPolling();
      } else {
        fetchTheme();
        refreshAll(false);
        startPolling();
        scheduleViewportSync();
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
      const register = () => {
        navigator.serviceWorker.register("/sw.js").catch(() => {});
      };
      if (document.readyState === "complete") {
        register();
      } else {
        window.addEventListener("load", register);
      }
    }

    /* ----------------------------------------------------------------
     * Event Listeners & Boot
     * ---------------------------------------------------------------- */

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
      if (isNearBottom(els.messages)) {
        state.stickBottom = true;
        if (state.hasUnreadBelow) {
          state.hasUnreadBelow = false;
          els.jumpBottomBtn.hidden = true;
        }
      } else if (Date.now() > state.autoScrollUntil) {
        state.stickBottom = false;
      }
    }, { passive: true });

    ["touchstart", "wheel", "keydown"].forEach((type) => {
      els.messages.addEventListener(type, releaseAutoScroll, { passive: true });
    });

    // The compact toolbar title and glass fade in once the large title scrolls away.
    els.sidebarScroll.addEventListener("scroll", () => {
      els.sidebar.classList.toggle("is-scrolled", els.sidebarScroll.scrollTop > 30);
    }, { passive: true });

    els.composerInput.addEventListener("input", () => {
      resizeComposer();
      updateSendButtonState();
      saveCurrentDraft();
    });

    els.composerInput.addEventListener("focus", () => {
      scheduleViewportSync();
      if (state.stickBottom) {
        scrollMessagesToBottom(true);
      }
    });

    els.composerInput.addEventListener("blur", scheduleViewportSync);

    els.composerInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        sendMessage();
      }
    });

    // Tapping send must not pull focus from the field, otherwise the keyboard collapses mid-chat.
    els.sendBtn.addEventListener("mousedown", (event) => {
      event.preventDefault();
    });

    els.composerForm.addEventListener("submit", (event) => {
      event.preventDefault();
      sendMessage();
    });

    els.composerErrorClose.addEventListener("click", clearComposerError);

    [els.fontBtn, els.chatFontBtn].forEach((btn) => {
      btn.addEventListener("click", () => toggleFontPopover(btn));
    });
    els.fontSmaller.addEventListener("click", () => setFontStep(fontStep - 1));
    els.fontLarger.addEventListener("click", () => setFontStep(fontStep + 1));
    els.fontReset.addEventListener("click", () => setFontStep(FONT_DEFAULT_STEP));

    // A tap anywhere else or Escape dismisses the popover.
    document.addEventListener("pointerdown", (event) => {
      if (!state.fontTrigger) {
        return;
      }
      const target = event.target;
      if (els.fontPopover.contains(target) || els.fontBtn.contains(target) || els.chatFontBtn.contains(target)) {
        return;
      }
      closeFontPopover(false);
    }, true);

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && state.fontTrigger) {
        closeFontPopover(true);
      }
    });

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

    window.addEventListener("resize", syncViewport);
    window.addEventListener("resize", () => {
      if (!state.fontTrigger) {
        return;
      }
      // The anchoring button can disappear when the layout switches between phone and split view.
      if (state.fontTrigger.offsetParent === null) {
        closeFontPopover(false);
      } else {
        positionFontPopover(state.fontTrigger);
      }
    });
    window.addEventListener("orientationchange", scheduleViewportSync);
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", syncViewport);
      window.visualViewport.addEventListener("scroll", syncViewport);
    }

    if (typeof ResizeObserver === "function") {
      const chromeObserver = new ResizeObserver(measureChrome);
      chromeObserver.observe(els.chatTop);
      chromeObserver.observe(els.chatBottom);
      chromeObserver.observe(els.messages);
    }

    applyStaticTranslations();
    updateThemeLabel();
    registerServiceWorker();

    const initialId = parseHashConductorId();
    if (initialId) {
      openConductor(initialId, { pushHistory: false });
    } else {
      applyViewState();
    }

    syncViewport();
    refreshAll(false);
    startPolling();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startApp);
  } else {
    startApp();
  }
})();
