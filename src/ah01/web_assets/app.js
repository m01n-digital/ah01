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
  const DRAFTS_STORAGE_KEY = "ah01-web-drafts-v1";
  const STARTING_GRACE_MS = 120000;
  const NOTE_MAX_LENGTH = 300;
  const MEDIA_CACHE_LIMIT = 14;
  const PRELOAD_ALL_LIMIT = 12;
  const VIDEO_CONTROLS_PX = 76;
  const ZOOM_MAX = 6;
  const ZOOM_DOUBLE_TAP = 2.5;
  const ZOOM_KEY_STEP = 1.5;
  // A released zoom below this level falls back to the fitted picture.
  const ZOOM_SNAP = 1.04;
  // From here on the bars step aside and the zoom pill shows.
  const ZOOM_SHOWN = 1.05;
  // Up to here a horizontal drag still changes the picture.
  const ZOOM_SWIPE_MAX = 1.01;
  const ZOOM_ANIM_MS = 240;
  const ZOOM_GLIDE_MS = 520;
  const TAP_SLOP_PX = 10;
  const TAP_MAX_MS = 500;
  // A single tap waits this long for a second one before it hides or shows the bars.
  const DOUBLE_TAP_MS = 250;
  const DOUBLE_TAP_PX = 40;
  const WHEEL_SETTLE_MS = 180;
  const THUMB_PX = 132;
  const OVERLAY_GALLERY = "gallery";
  const OVERLAY_NEW = "new";

  const I18N = {
    de: {
      appTitle: "ah01",
      conductorsLabel: "Dirigenten",
      refresh: "Aktualisieren",
      back: "Zurück",
      switchLang: "Sprache wechseln",
      emptyListTitle: "Keine aktiven Dirigenten gefunden",
      emptyListHint: "Starte hier einen neuen Dirigenten oder mit ah01 direkt in Rex. Laufende Dirigenten erscheinen automatisch.",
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
      fontXLarge: "Sehr groß",
      close: "Schließen",
      cancel: "Abbrechen",
      gallery: "Galerie",
      galleryReviewed: "bewertet",
      galleryLoading: "Galerie wird geladen...",
      galleryEmpty: "Diese Galerie ist leer.",
      galleryLoadError: "Galerie konnte nicht geladen werden.",
      galleryConflict: "Die Galerie hat sich geändert und wurde neu geladen.",
      mediaMissing: "Diese Datei ist nicht mehr vorhanden.",
      mediaError: "Diese Datei konnte nicht geladen werden.",
      itemOf: "Eintrag {i} von {n}",
      previousItem: "Zurück",
      nextItem: "Weiter",
      zoomReset: "Zoom zurücksetzen",
      voteUp: "Daumen hoch",
      voteDown: "Daumen runter",
      note: "Notiz",
      notePlaceholder: "Notiz schreiben oder diktieren...",
      noteSave: "Speichern",
      finishReview: "Bewertung fertig",
      reviewDone: "Bewertung abgeschlossen",
      reviewSent: "Bewertung an den Dirigenten gesendet ({up} ▲, {down} ▼)",
      reviewSaved: "Bewertung gespeichert ({up} ▲, {down} ▼) · Dirigent übernimmt beim nächsten Schritt",
      noteConflict: "Die Galerie hat sich geändert. Deine Notiz ist noch nicht gespeichert. Prüfe sie und speichere erneut.",
      noteServerNow: "Gespeichert ist derzeit: {note}",
      noteServerEmpty: "Gespeichert ist derzeit keine Notiz.",
      noteSaveError: "Die Notiz konnte nicht gespeichert werden. Dein Text bleibt erhalten.",
      noteTargetGone: "Dieses Medium ist nicht mehr in der Galerie. Die Notiz wurde nicht gespeichert. Dein Text bleibt hier stehen, bis du abbrichst.",
      noteDraftRestored: "Dein noch nicht gespeicherter Entwurf ist wieder da.",
      noteParked: "Diese Notiz ist noch nicht gespeichert: {note}",
      reviewErrorFallback: "Bewertung konnte nicht gespeichert werden.",
      newConductor: "Neuer Dirigent",
      startConductor: "Dirigent starten",
      startingConductor: "Dirigent wird gestartet...",
      startErrorFallback: "Dirigent konnte nicht gestartet werden.",
      conductorStarting: "Dirigent startet...",
      conductorStartingHint: "Du kannst deine erste Nachricht schon schreiben oder diktieren.",
      conductorStartingSlow: "Der Start dauert länger als erwartet. Die Verbindung wird weiter geprüft.",
      options: "Optionen",
      optionsLoading: "Optionen werden geladen...",
      optionsError: "Optionen konnten nicht geladen werden.",
      noAgents: "Kein Dirigenten-Agent verfügbar. Installiere agy oder claude und aktiviere ihn in ah01.",
      optDefault: "Standard",
      agentLabel: "Agent",
      folderLabel: "Projektordner",
      folderPlaceholder: "Pfad zum Projektordner",
      sessionLabel: "Rex-Session",
      sessionExisting: "Bestehende Session",
      sessionNew: "Neue Session",
      sessionNamePlaceholder: "Name der Session (optional)",
      windowNamePlaceholder: "Tab-Name (optional)",
      tabsOne: "1 Tab",
      tabsMany: "{n} Tabs",
      modelLabel: "Modell",
      effortLabel: "Denkstufe",
      modelEffortLabel: "Modell und Denkstufe",
      attachImages: "Bilder anhängen",
      removeImage: "Bild entfernen",
      uploadingImages: "Bild {i} von {n} wird hochgeladen...",
      imagePreview: "Bildvorschau",
      imageLabel: "Bild",
      openImage: "Bild {i} von {n} öffnen",
      imageMissing: "Bild nicht mehr vorhanden",
      uploadErrorFallback: "Das Bild konnte nicht hochgeladen werden. Text und Bilder bleiben erhalten.",
      uploadTooLarge: "{name} ist größer als 20 MB.",
      uploadTooMany: "Pro Nachricht gehen höchstens 10 Bilder.",
      uploadUnsupported: "{name} ist kein unterstütztes Bild. Möglich sind PNG, JPEG, GIF, WebP und HEIC.",
      imageOne: "1 Bild",
      imagesMany: "{n} Bilder"
    },
    en: {
      appTitle: "ah01",
      conductorsLabel: "Conductors",
      refresh: "Refresh",
      back: "Back",
      switchLang: "Switch language",
      emptyListTitle: "No active conductors found",
      emptyListHint: "Start a new conductor here or with ah01 in Rex. Running conductors appear automatically.",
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
      fontXLarge: "Extra large",
      close: "Close",
      cancel: "Cancel",
      gallery: "Gallery",
      galleryReviewed: "reviewed",
      galleryLoading: "Loading gallery...",
      galleryEmpty: "This gallery is empty.",
      galleryLoadError: "Could not load the gallery.",
      galleryConflict: "The gallery changed and was reloaded.",
      mediaMissing: "This file is no longer available.",
      mediaError: "Could not load this file.",
      itemOf: "Item {i} of {n}",
      previousItem: "Previous",
      nextItem: "Next",
      zoomReset: "Reset zoom",
      voteUp: "Thumbs up",
      voteDown: "Thumbs down",
      note: "Note",
      notePlaceholder: "Type or dictate a note...",
      noteSave: "Save",
      finishReview: "Finish review",
      reviewDone: "Review finished",
      reviewSent: "Review sent to conductor ({up} ▲, {down} ▼)",
      reviewSaved: "Review saved ({up} ▲, {down} ▼) · conductor can read it next",
      noteConflict: "The gallery changed. Your note is not saved yet. Check it and save again.",
      noteServerNow: "Currently saved: {note}",
      noteServerEmpty: "No note is saved at the moment.",
      noteSaveError: "Could not save the note. Your text is kept.",
      noteTargetGone: "This item is no longer in the gallery. The note was not saved. Your text stays here until you cancel.",
      noteDraftRestored: "Your unsaved draft is back.",
      noteParked: "This note is not saved yet: {note}",
      reviewErrorFallback: "Could not save the review.",
      newConductor: "New conductor",
      startConductor: "Start conductor",
      startingConductor: "Starting conductor...",
      startErrorFallback: "Could not start the conductor.",
      conductorStarting: "Conductor is starting...",
      conductorStartingHint: "You can already type or dictate your first message.",
      conductorStartingSlow: "Starting is taking longer than expected. Still checking.",
      options: "Options",
      optionsLoading: "Loading options...",
      optionsError: "Could not load the options.",
      noAgents: "No conductor agent available. Install agy or claude and enable it in ah01.",
      optDefault: "Default",
      agentLabel: "Agent",
      folderLabel: "Project folder",
      folderPlaceholder: "Path to the project folder",
      sessionLabel: "Rex session",
      sessionExisting: "Existing session",
      sessionNew: "New session",
      sessionNamePlaceholder: "Session name (optional)",
      windowNamePlaceholder: "Tab name (optional)",
      tabsOne: "1 tab",
      tabsMany: "{n} tabs",
      modelLabel: "Model",
      effortLabel: "Effort",
      modelEffortLabel: "Model and effort",
      attachImages: "Add images",
      removeImage: "Remove image",
      uploadingImages: "Uploading image {i} of {n}...",
      imagePreview: "Image preview",
      imageLabel: "Image",
      openImage: "Open image {i} of {n}",
      imageMissing: "Image no longer available",
      uploadErrorFallback: "Could not upload the image. Your text and images are kept.",
      uploadTooLarge: "{name} is larger than 20 MB.",
      uploadTooMany: "At most 10 images per message.",
      uploadUnsupported: "{name} is not a supported image. Use PNG, JPEG, GIF, WebP or HEIC.",
      imageOne: "1 image",
      imagesMany: "{n} images"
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
   * "Details:" split: short summary on top, the rest folds away
   * ------------------------------------------------------------------ */

  // Accepted: Details, Details:, **Details**, **Details:**, **Details**:, ## Details[:], ### Details[:]
  const DETAILS_HEAD_RE = /^ {0,3}(?:(?:#{2,3}[ \t]+)?Details[ \t]*:?|\*\*Details(?:[ \t]*:\*\*|\*\*[ \t]*:?))[ \t]*$/i;
  const DETAILS_RULE_RE = /^[ \t]*(?:---|\*\*\*|___)[ \t]*$/;

  // Returns { summary, label, body } or null. Needs a summary line above and content below,
  // and ignores header lines inside fenced code blocks (CommonMark: ``` or ~~~, up to 3 spaces indent,
  // closed by the same character, at least as long, nothing else on the line).
  function splitDetails(rawText) {
    const lines = String(rawText == null ? "" : rawText).replace(/\r\n?/g, "\n").split("\n");
    let fence = null;
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      if (fence) {
        const close = line.match(/^ {0,3}(`+|~+)[ \t]*$/);
        if (close && close[1][0] === fence.char && close[1].length >= fence.length) {
          fence = null;
        }
        continue;
      }
      const open = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
      if (open && !(open[1][0] === "`" && open[2].indexOf("`") >= 0)) {
        fence = { char: open[1][0], length: open[1].length };
        continue;
      }
      if (!DETAILS_HEAD_RE.test(line)) {
        continue;
      }
      const above = lines.slice(0, i);
      while (above.length && !above[above.length - 1].trim()) {
        above.pop();
      }
      // One closing rule above the header would double the divider the block draws itself.
      if (above.length && DETAILS_RULE_RE.test(above[above.length - 1])) {
        above.pop();
      }
      const summary = above.join("\n").trim();
      const body = lines.slice(i + 1).join("\n").trim();
      if (!summary || !body) {
        return null;
      }
      return { summary: summary, label: "Details", body: body };
    }
    return null;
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

  // An assistant answer with a "Details:" part shows only its summary in the list.
  function listPreviewSource(message) {
    const text = typeof message.text === "string" ? message.text : "";
    if (message.role !== "assistant") {
      return text;
    }
    const parts = splitDetails(text);
    return parts ? parts.summary : text;
  }

  /* ------------------------------------------------------------------
   * Strict normalization of API payloads (gallery, start options, drafts)
   * ------------------------------------------------------------------ */

  function cleanText(value, max, keepBreaks) {
    if (typeof value !== "string") {
      return "";
    }
    const controls = keepBreaks ? /[\u0000-\u0009\u000b-\u001f\u007f]/g : /[\u0000-\u001f\u007f]/g;
    return value.replace(controls, " ").trim().slice(0, max);
  }

  function cleanList(value, maxItems, maxLength) {
    const out = [];
    for (const entry of Array.isArray(value) ? value : []) {
      const text = cleanText(entry, maxLength);
      if (text && out.indexOf(text) < 0 && out.length < maxItems) {
        out.push(text);
      }
    }
    return out;
  }

  const MEDIA_URL_RE = /^\/api\/conductors\/([A-Za-z0-9._~%:@-]+)\/gallery\/[0-9]{1,6}\/media(?:\?[A-Za-z0-9._~%&=+-]*)?$/;

  // Gallery media only ever loads from this server's own gallery route: relative, no host, no traversal.
  function sanitizeMediaUrl(rawUrl) {
    if (typeof rawUrl !== "string" || rawUrl.length > 1024) {
      return null;
    }
    const match = MEDIA_URL_RE.exec(rawUrl);
    if (!match || /^(?:\.|%2e){1,2}$/i.test(match[1])) {
      return null;
    }
    return rawUrl;
  }

  const UPLOAD_URL_RE = /^\/api\/conductors\/([A-Za-z0-9._~%:@-]+)\/uploads\/([0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.(?:png|jpg|webp|gif))$/;
  const UPLOAD_MAX_BYTES = 20 * 1024 * 1024;
  const UPLOAD_MAX_PER_MESSAGE = 10;
  const UPLOAD_MAX_SIDE = 2048;
  const UPLOAD_RECODE_BYTES = 3 * 1024 * 1024;
  const UPLOAD_TYPES = {
    "image/png": "png", "image/jpeg": "jpeg", "image/jpg": "jpeg", "image/pjpeg": "jpeg", "image/gif": "gif",
    "image/webp": "webp", "image/heic": "heic", "image/heif": "heic", "image/heic-sequence": "heic",
    "image/heif-sequence": "heic"
  };
  const UPLOAD_EXTENSIONS = {
    png: "png", jpg: "jpeg", jpeg: "jpeg", gif: "gif", webp: "webp", heic: "heic", heif: "heic"
  };

  // Pictures sent from the composer load only from this server's own upload route of one run.
  function sanitizeUploadUrl(rawUrl) {
    if (typeof rawUrl !== "string" || rawUrl.length > 1024) {
      return null;
    }
    const match = UPLOAD_URL_RE.exec(rawUrl);
    if (!match || /^(?:\.|%2e){1,2}$/i.test(match[1])) {
      return null;
    }
    return rawUrl;
  }

  function normalizeAttachments(raw) {
    const out = [];
    for (const entry of Array.isArray(raw) ? raw : []) {
      const url = entry && typeof entry === "object" ? sanitizeUploadUrl(entry.url) : null;
      if (!url || out.some((item) => item.url === url) || out.length >= UPLOAD_MAX_PER_MESSAGE) {
        continue;
      }
      out.push({ name: UPLOAD_URL_RE.exec(url)[2], url: url, missing: entry.missing === true });
    }
    return out;
  }

  // An optimistic bubble and the server's copy belong together when they carry the same pictures.
  function sameAttachments(left, right) {
    const a = normalizeAttachments(left).map((item) => item.name);
    const b = normalizeAttachments(right).map((item) => item.name);
    return a.length === b.length && a.every((name, i) => name === b[i]);
  }

  function attachmentCountLabel(count, lang) {
    const dict = I18N[lang] || I18N.en;
    return count === 1 ? dict.imageOne : dict.imagesMany.replace("{n}", String(count));
  }

  // The list line of a message: its text, a picture count for a picture-only message, or both.
  function listPreviewText(message, lang) {
    const text = plainPreview(listPreviewSource(message));
    const count = Number(message && message.attachments_count);
    if (!Number.isInteger(count) || count <= 0) {
      return text;
    }
    const label = attachmentCountLabel(count, lang);
    return text ? label + " · " + text : label;
  }

  // Only the leading bytes decide on the server. Here type and name just keep obvious non-pictures out.
  function uploadKindOf(file) {
    const type = file && typeof file.type === "string" ? file.type.toLowerCase() : "";
    if (UPLOAD_TYPES[type]) {
      return UPLOAD_TYPES[type];
    }
    if (type && type !== "application/octet-stream") {
      return null;
    }
    const name = file && typeof file.name === "string" ? file.name.toLowerCase() : "";
    const dot = name.lastIndexOf(".");
    return dot >= 0 ? UPLOAD_EXTENSIONS[name.slice(dot + 1)] || null : null;
  }

  // Large photos shrink on the phone before they travel: never enlarged, aspect ratio kept.
  function fitWithin(width, height, max) {
    const scale = Math.min(1, max / Math.max(width, height, 1));
    return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
  }

  // The box of a picture alone in a bubble: its own proportions, 96 to 288 px wide, at most 260 px high.
  function singleImageBox(width, height) {
    const ratio = width > 0 && height > 0 ? width / height : 4 / 3;
    const boxWidth = Math.round(Math.min(288, Math.max(96, 260 * ratio)));
    return { width: boxWidth, height: Math.round(Math.min(260, boxWidth / ratio)) };
  }

  function needsClientScaling(kind, width, height, size) {
    if (kind !== "png" && kind !== "jpeg" && kind !== "webp") {
      return false;
    }
    return Math.max(width, height) > UPLOAD_MAX_SIDE || size > UPLOAD_RECODE_BYTES;
  }

  function normalizeGallery(raw) {
    const data = raw && typeof raw === "object" ? raw : {};
    const items = (Array.isArray(data.items) ? data.items : []).map((entry, position) => {
      const item = entry && typeof entry === "object" ? entry : {};
      const mediaUrl = sanitizeMediaUrl(item.media_url);
      return {
        index: Number.isInteger(item.index) && item.index >= 0 ? item.index : position,
        id: cleanText(item.id, 64) || "item-" + position,
        kind: item.kind === "video" ? "video" : "image",
        name: cleanText(item.name, 160),
        caption: cleanText(item.caption, 600, true),
        vote: item.vote === "up" || item.vote === "down" ? item.vote : null,
        note: cleanText(item.note, NOTE_MAX_LENGTH),
        missing: item.missing === true || !mediaUrl,
        mediaUrl: mediaUrl
      };
    });
    const current = Number.isInteger(data.current) ? data.current : 0;
    return {
      revision: Number.isInteger(data.revision) ? data.revision : 0,
      current: Math.min(Math.max(0, current), Math.max(0, items.length - 1)),
      reviewDone: Boolean(data.review),
      items: items
    };
  }

  function gallerySummary(items) {
    const summary = { total: items.length, up: 0, down: 0, notes: 0 };
    for (const item of items) {
      if (item.vote === "up") {
        summary.up += 1;
      } else if (item.vote === "down") {
        summary.down += 1;
      }
      if (item.note) {
        summary.notes += 1;
      }
    }
    return summary;
  }

  function pathBaseName(path) {
    const trimmed = String(path == null ? "" : path).replace(/\/+$/, "");
    if (!trimmed) {
      return path ? "/" : "";
    }
    return trimmed.slice(trimmed.lastIndexOf("/") + 1);
  }

  function tildePath(path, home) {
    const full = String(path == null ? "" : path);
    const base = String(home == null ? "" : home).replace(/\/+$/, "");
    if (base && (full === base || full === base + "/")) {
      return "~";
    }
    if (base && full.startsWith(base + "/")) {
      return "~" + full.slice(base.length);
    }
    return full;
  }

  function normalizeConductorOptions(raw) {
    const data = raw && typeof raw === "object" ? raw : {};
    const agents = [];
    for (const entry of Array.isArray(data.agents) ? data.agents.slice(0, 8) : []) {
      const agent = entry && typeof entry === "object" ? entry : {};
      const id = cleanText(agent.id, 32);
      // Codex is never offered as a conductor here, whatever a server sends.
      if (!id || id === "codex" || agents.some((known) => known.id === id)) {
        continue;
      }
      const models = [];
      for (const rawModel of Array.isArray(agent.models) ? agent.models.slice(0, 80) : []) {
        const model = rawModel && typeof rawModel === "object" ? rawModel : {};
        const slug = cleanText(model.slug, 120);
        if (slug && !models.some((known) => known.slug === slug)) {
          models.push({ slug: slug, label: cleanText(model.label, 120) || slug, efforts: cleanList(model.efforts, 12, 24) });
        }
      }
      agents.push({
        id: id,
        label: cleanText(agent.label, 64) || id,
        defaultModel: cleanText(agent.default_model, 120),
        defaultEffort: cleanText(agent.default_effort, 24),
        efforts: cleanList(agent.efforts, 12, 24),
        models: models
      });
    }
    const sessions = [];
    for (const entry of Array.isArray(data.sessions) ? data.sessions.slice(0, 60) : []) {
      const session = entry && typeof entry === "object" ? entry : {};
      const id = cleanText(session.id, 160);
      if (id && !sessions.some((known) => known.id === id)) {
        const count = Number(session.window_count);
        sessions.push({
          id: id,
          label: cleanText(session.label, 80) || id,
          windowCount: Number.isFinite(count) && count >= 0 ? Math.floor(count) : null
        });
      }
    }
    const recent = [];
    for (const entry of Array.isArray(data.recent_cwds) ? data.recent_cwds.slice(0, 12) : []) {
      const folder = entry && typeof entry === "object" ? entry : {};
      const path = cleanText(folder.path, 1024);
      if (path && !recent.some((known) => known.path === path)) {
        recent.push({ path: path, name: cleanText(folder.name, 80) || pathBaseName(path) });
      }
    }
    const defaultAgent = cleanText(data.default_agent, 32);
    const defaultSession = cleanText(data.default_session_id, 160);
    return {
      agents: agents,
      sessions: sessions,
      recent: recent,
      homeDir: cleanText(data.home_dir, 1024),
      defaultAgent: agents.some((agent) => agent.id === defaultAgent) ? defaultAgent : (agents[0] ? agents[0].id : ""),
      defaultCwd: cleanText(data.default_cwd, 1024) || (recent[0] ? recent[0].path : ""),
      defaultSessionId: sessions.some((session) => session.id === defaultSession)
        ? defaultSession
        : (sessions[0] ? sessions[0].id : "")
    };
  }

  // What stays in the composer after a confirmed send: text typed or dictated in the meantime survives.
  function remainingDraft(current, sentRaw) {
    if (current === sentRaw) {
      return "";
    }
    if (sentRaw && current.startsWith(sentRaw)) {
      return current.slice(sentRaw.length).replace(/^\s+/, "");
    }
    return current;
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
    // Accent text on the sheet: its controls sit one step above the elevated surface.
    const raisedControl = mixHex(elevated, ink, dark ? 0.1 : 0.07);
    const accentInkRaised = ensureContrast(
      ensureContrast(softOn(accent), mixHex(raisedControl, accent, 0.16), 4.5),
      elevated,
      4.5
    );
    const ok = ensureContrast(theme.ansi[2], surface, 3);
    const warn = ensureContrast(theme.ansi[3], surface, 3);
    const danger = ensureContrast(theme.ansi[1], surface, 3);
    const bubble = deriveBubble(theme.accent);
    const selectionFg = contrastRatio(theme.selection_fg, theme.selection_bg) >= 4.5
      ? theme.selection_fg
      : ensureContrast(ink, theme.selection_bg, 4.5);
    const shadowBase = dark ? "#000000" : mixHex(rawFg, "#000000", 0.45);

    // The media stage stays dark in every theme so pictures keep their colors; it only takes the theme's tint.
    let stage = dark ? mixHex(bg, "#000000", 0.55) : mixHex(rawFg, "#000000", 0.72);
    for (let step = 0; step < 6 && relativeLuminance(stage) > 0.02; step += 1) {
      stage = mixHex(stage, "#000000", 0.35);
    }
    const stageRaised = mixHex(stage, "#ffffff", 0.09);
    const stageInk = ensureContrast(dark ? rawFg : mixHex(bg, "#ffffff", 0.5), stageRaised, 7);
    const stageInkSecondary = ensureContrast(mixHex(stageInk, stage, 0.3), stageRaised, 4.5);
    const stageInkMuted = ensureContrast(mixHex(stageInk, stage, 0.48), stageRaised, 3.2);
    // Text in its own tint: the tint brightens together with the text, so the pair is settled in a few passes.
    const stageSoftOn = (color) => {
      let tinted = color;
      for (let pass = 0; pass < 4; pass += 1) {
        tinted = ensureContrast(tinted, mixHex(stageRaised, tinted, 0.18), 4.5);
      }
      return tinted;
    };
    const fillInk = (color) => (contrastRatio(INK_DARK, color) >= contrastRatio(INK_LIGHT, color) ? INK_DARK : INK_LIGHT);
    const voteUp = stageSoftOn(theme.ansi[2]);
    const voteDown = stageSoftOn(theme.ansi[1]);
    const stageWarn = stageSoftOn(theme.ansi[3]);
    const stageAccent = stageSoftOn(theme.accent);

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
      // Sheets and the stage stay readable even where the backdrop blur is not available.
      "--bg-sheet": rgbaOf(elevated, 0.95),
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
      "--accent-ink-raised": accentInkRaised,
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
      "--shadow-strong": rgbaOf(shadowBase, dark ? 0.55 : 0.16),
      "--scrim": rgbaOf(shadowBase, dark ? 0.58 : 0.34),
      "--stage-bg": rgbaOf(stage, 0.96),
      "--stage-solid": stage,
      "--stage-glass": rgbaOf(stageRaised, 0.8),
      "--stage-control": rgbaOf(stageInk, 0.1),
      "--stage-control-hover": rgbaOf(stageInk, 0.18),
      "--stage-border": rgbaOf(stageInk, 0.14),
      "--stage-ink": stageInk,
      "--stage-ink-secondary": stageInkSecondary,
      "--stage-ink-muted": stageInkMuted,
      "--stage-accent": stageAccent,
      "--stage-accent-soft": rgbaOf(stageAccent, 0.2),
      "--stage-warn": stageWarn,
      "--stage-warn-soft": rgbaOf(stageWarn, 0.18),
      "--vote-up": voteUp,
      "--vote-up-ink": fillInk(voteUp),
      "--vote-up-soft": rgbaOf(voteUp, 0.18),
      "--vote-down": voteDown,
      "--vote-down-ink": fillInk(voteDown),
      "--vote-down-soft": rgbaOf(voteDown, 0.18)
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
      splitDetails: splitDetails,
      listPreviewSource: listPreviewSource,
      sanitizeMediaUrl: sanitizeMediaUrl,
      sanitizeUploadUrl: sanitizeUploadUrl,
      normalizeAttachments: normalizeAttachments,
      sameAttachments: sameAttachments,
      attachmentCountLabel: attachmentCountLabel,
      listPreviewText: listPreviewText,
      uploadKindOf: uploadKindOf,
      fitWithin: fitWithin,
      singleImageBox: singleImageBox,
      needsClientScaling: needsClientScaling,
      normalizeGallery: normalizeGallery,
      gallerySummary: gallerySummary,
      normalizeConductorOptions: normalizeConductorOptions,
      pathBaseName: pathBaseName,
      tildePath: tildePath,
      remainingDraft: remainingDraft,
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
      openDetails: new Set(),
      listRequestSeq: 0,
      msgRequestSeq: 0,
      lastListSignature: "",
      lastMessagesSignature: "",
      knownBlockByWindow: new Map(),
      handoversByConductor: new Map(),
      optimisticByConductor: new Map(),
      draftByConductor: new Map(),
      // Pictures chosen in the composer but not sent yet, per conductor. Files cannot be stashed for a reload.
      attachmentsByConductor: new Map(),
      attachmentSeq: 0,
      uploading: false,
      noteDrafts: new Map(),
      noteResume: null,
      swPendingReload: false,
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
      fontTrigger: null,
      overlay: null,
      skipPop: 0,
      starting: new Map(),
      gallery: {
        // "gallery" reviews the conductor's gallery, "preview" only shows pictures from the thread.
        mode: "gallery",
        session: null,
        data: null,
        index: 0,
        loading: false,
        error: "",
        reqSeq: 0,
        pendingOps: [],
        noteOpen: false,
        noteTarget: null,
        notice: null,
        completing: false,
        nodes: new Map(),
        tiles: new Map(),
        tilesSig: "",
        shownKey: "",
        stripIndex: -1,
        enter: 0,
        preloadQueue: [],
        preloading: false,
        // Zoom and position of the shown picture, in the coordinates of the current stage layout.
        zoom: {
          scale: 1,
          x: 0,
          y: 0,
          full: false,
          immersive: false,
          byTap: false,
          pointers: new Map(),
          gesture: null,
          wheel: null,
          lastTap: null,
          tapTimer: 0,
          animTimer: 0,
          // Level a running animation is heading for.
          goal: 1,
          wheelTimer: 0,
          insetTop: 0,
          insetBottom: 0
        },
        seenCount: -1,
        resumeNoteId: "",
        returnFocus: null
      },
      newSheet: {
        options: null,
        loading: false,
        loadError: false,
        error: "",
        submitting: false,
        optionsOpen: false,
        touched: false,
        picker: "",
        reqSeq: 0,
        returnFocus: null,
        form: {
          agent: "",
          cwd: "",
          sessionMode: "existing",
          sessionId: "",
          sessionName: "",
          windowName: "",
          model: "",
          effort: ""
        }
      }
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
      composerAttachments: document.getElementById("composer-attachments"),
      composerStatus: document.getElementById("composer-status"),
      attachBtn: document.getElementById("attach-btn"),
      fileInput: document.getElementById("composer-file-input"),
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
      fontLevel: document.getElementById("font-level"),
      workspace: document.querySelector(".workspace"),
      newConductorBtn: document.getElementById("new-conductor-btn"),
      emptyNewBtn: document.getElementById("empty-new-btn"),
      emptyNewLabel: document.getElementById("empty-new-label"),
      galleryBtn: document.getElementById("gallery-btn"),
      galleryCount: document.getElementById("gallery-count"),
      lightbox: document.getElementById("lightbox"),
      lightboxCounter: document.getElementById("lightbox-counter"),
      lightboxSummary: document.getElementById("lightbox-summary"),
      lightboxUp: document.getElementById("lightbox-up"),
      lightboxDown: document.getElementById("lightbox-down"),
      lightboxName: document.getElementById("lightbox-name"),
      lightboxTop: document.getElementById("lightbox-top"),
      lightboxClose: document.getElementById("lightbox-close"),
      zoomPill: document.getElementById("zoom-pill"),
      zoomPillText: document.getElementById("zoom-pill-text"),
      lightboxStage: document.getElementById("lightbox-stage"),
      lightboxMedia: document.getElementById("lightbox-media"),
      lightboxStatus: document.getElementById("lightbox-status"),
      lightboxSpinner: document.getElementById("lightbox-spinner"),
      lightboxStatusText: document.getElementById("lightbox-status-text"),
      lightboxPrev: document.getElementById("lightbox-prev"),
      lightboxNext: document.getElementById("lightbox-next"),
      lightboxStrip: document.getElementById("lightbox-strip"),
      lightboxStripTrack: document.getElementById("lightbox-strip-track"),
      lightboxBottom: document.getElementById("lightbox-bottom"),
      lightboxDock: document.getElementById("lightbox-dock"),
      lightboxNotice: document.getElementById("lightbox-notice"),
      lightboxNoticeText: document.getElementById("lightbox-notice-text"),
      lightboxCaption: document.getElementById("lightbox-caption"),
      notePreview: document.getElementById("note-preview"),
      notePreviewText: document.getElementById("note-preview-text"),
      noteForm: document.getElementById("note-form"),
      noteInput: document.getElementById("note-input"),
      noteCounter: document.getElementById("note-counter"),
      noteCancel: document.getElementById("note-cancel"),
      noteSave: document.getElementById("note-save"),
      voteUp: document.getElementById("vote-up"),
      voteDown: document.getElementById("vote-down"),
      noteBtn: document.getElementById("note-btn"),
      finishBtn: document.getElementById("finish-btn"),
      finishLabel: document.getElementById("finish-label"),
      sheetScrim: document.getElementById("sheet-scrim"),
      newTitle: document.getElementById("new-title"),
      newClose: document.getElementById("new-close"),
      newBody: document.getElementById("new-body"),
      newStatus: document.getElementById("new-status"),
      newStatusSpinner: document.getElementById("new-status-spinner"),
      newStatusText: document.getElementById("new-status-text"),
      newRetry: document.getElementById("new-retry"),
      newSummary: document.getElementById("new-summary"),
      newSumAgentKey: document.getElementById("new-sum-agent-key"),
      newSumAgent: document.getElementById("new-sum-agent"),
      newSumFolderKey: document.getElementById("new-sum-folder-key"),
      newSumFolder: document.getElementById("new-sum-folder"),
      newSumPath: document.getElementById("new-sum-path"),
      newSumSessionKey: document.getElementById("new-sum-session-key"),
      newSumSession: document.getElementById("new-sum-session"),
      newSumModelKey: document.getElementById("new-sum-model-key"),
      newSumModel: document.getElementById("new-sum-model"),
      newOptionsToggle: document.getElementById("new-options-toggle"),
      newOptionsLabel: document.getElementById("new-options-label"),
      newFields: document.getElementById("new-fields"),
      newFolderLabel: document.getElementById("new-folder-label"),
      newFolderChips: document.getElementById("new-folder-chips"),
      newCwd: document.getElementById("new-cwd"),
      newSessionLabel: document.getElementById("new-session-label"),
      newSessionMode: document.getElementById("new-session-mode"),
      newSessionExisting: document.getElementById("new-session-existing"),
      newSessionToggle: document.getElementById("new-session-toggle"),
      newSessionValue: document.getElementById("new-session-value"),
      newSessionList: document.getElementById("new-session-list"),
      newSessionName: document.getElementById("new-session-name"),
      newWindowName: document.getElementById("new-window-name"),
      newAgentLabel: document.getElementById("new-agent-label"),
      newAgentChoices: document.getElementById("new-agent-choices"),
      newModelLabel: document.getElementById("new-model-label"),
      newModelToggle: document.getElementById("new-model-toggle"),
      newModelValue: document.getElementById("new-model-value"),
      newModelList: document.getElementById("new-model-list"),
      newEffortLabel: document.getElementById("new-effort-label"),
      newEffortChoices: document.getElementById("new-effort-choices"),
      newError: document.getElementById("new-error"),
      newStart: document.getElementById("new-start"),
      newStartLabel: document.getElementById("new-start-label")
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
      els.attachBtn.setAttribute("aria-label", tr("attachImages"));
      els.attachBtn.title = tr("attachImages");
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

      const labelled = [
        [els.newConductorBtn, "newConductor"],
        [els.lightbox, "gallery"],
        [els.lightboxClose, "close"],
        [els.zoomPill, "zoomReset"],
        [els.lightboxPrev, "previousItem"],
        [els.lightboxNext, "nextItem"],
        [els.voteUp, "voteUp"],
        [els.voteDown, "voteDown"],
        [els.noteBtn, "note"],
        [els.noteInput, "note"],
        [els.newClose, "close"],
        [els.newSessionName, "sessionNamePlaceholder"],
        [els.newWindowName, "windowNamePlaceholder"]
      ];
      for (const [el, key] of labelled) {
        el.setAttribute("aria-label", tr(key));
        if (el.tagName === "BUTTON") {
          el.title = tr(key);
        }
      }
      // The preview button reads its own note text aloud, so it only gets a tooltip.
      els.notePreview.title = tr("note");
      els.emptyNewLabel.textContent = tr("newConductor");
      els.noteInput.placeholder = tr("notePlaceholder");
      els.noteCancel.textContent = tr("cancel");
      els.noteSave.textContent = tr("noteSave");
      els.newTitle.textContent = tr("newConductor");
      els.newRetry.textContent = tr("retry");
      els.newSumAgentKey.textContent = tr("agentLabel");
      els.newSumFolderKey.textContent = tr("folderLabel");
      els.newSumSessionKey.textContent = tr("sessionLabel");
      els.newSumModelKey.textContent = tr("modelEffortLabel");
      els.newOptionsLabel.textContent = tr("options");
      els.newFolderLabel.textContent = tr("folderLabel");
      els.newCwd.placeholder = tr("folderPlaceholder");
      els.newSessionLabel.textContent = tr("sessionLabel");
      els.newSessionName.placeholder = tr("sessionNamePlaceholder");
      els.newWindowName.placeholder = tr("windowNamePlaceholder");
      els.newAgentLabel.textContent = tr("agentLabel");
      els.newModelLabel.textContent = tr("modelLabel");
      els.newEffortLabel.textContent = tr("effortLabel");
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
      const hasImages = currentAttachments(state.selectedId).length > 0;
      // A conductor that is still booting can be written to, sending waits until it is there.
      const disabled = !state.selectedId || state.sending || state.uploading || !(hasText || hasImages)
        || Boolean(startingInfo(state.selectedId));
      els.sendBtn.disabled = disabled;
      els.sendBtn.classList.toggle("is-sending", state.sending);
      els.attachBtn.disabled = !state.selectedId || state.sending;
    }

    /* ----------------------------------------------------------------
     * Composer pictures: choose, preview, shrink, upload
     * ---------------------------------------------------------------- */

    function currentAttachments(conductorId) {
      return (conductorId && state.attachmentsByConductor.get(conductorId)) || [];
    }

    function hasUnsentAttachments() {
      for (const list of state.attachmentsByConductor.values()) {
        if (list.length > 0) {
          return true;
        }
      }
      return false;
    }

    function releaseAttachment(item) {
      if (item.objectUrl) {
        URL.revokeObjectURL(item.objectUrl);
        item.objectUrl = "";
      }
    }

    function setAttachments(conductorId, list) {
      if (list.length > 0) {
        state.attachmentsByConductor.set(conductorId, list);
      } else {
        state.attachmentsByConductor.delete(conductorId);
      }
    }

    function addFiles(fileList) {
      const conductorId = state.selectedId;
      if (!conductorId || state.sending) {
        return;
      }
      const list = currentAttachments(conductorId).slice();
      const problems = [];
      for (const file of Array.from(fileList || [])) {
        const kind = uploadKindOf(file);
        if (!kind) {
          problems.push(tr("uploadUnsupported", { name: file.name || tr("imageLabel") }));
          continue;
        }
        if (list.length >= UPLOAD_MAX_PER_MESSAGE) {
          problems.push(tr("uploadTooMany"));
          break;
        }
        // Formats the browser can shrink get their chance first; everything else must fit as it is.
        if (file.size > UPLOAD_MAX_BYTES && !(kind === "jpeg" || kind === "png" || kind === "webp")) {
          problems.push(tr("uploadTooLarge", { name: file.name || tr("imageLabel") }));
          continue;
        }
        state.attachmentSeq += 1;
        list.push({
          id: "a" + state.attachmentSeq,
          file: file,
          kind: kind,
          objectUrl: URL.createObjectURL(file),
          status: "pending",
          uploaded: null
        });
      }
      setAttachments(conductorId, list);
      if (problems.length > 0) {
        showComposerError(problems.filter((text, i) => problems.indexOf(text) === i).join(" "));
      } else {
        clearComposerError();
      }
      renderComposerAttachments();
      updateSendButtonState();
    }

    function removeAttachment(id) {
      const conductorId = state.selectedId;
      if (!conductorId || state.sending) {
        return;
      }
      const list = currentAttachments(conductorId).slice();
      const at = list.findIndex((item) => item.id === id);
      if (at < 0) {
        return;
      }
      releaseAttachment(list[at]);
      list.splice(at, 1);
      setAttachments(conductorId, list);
      renderComposerAttachments();
      updateSendButtonState();
      if (list.length === 0) {
        els.composerInput.focus({ preventScroll: true });
        tryPendingReload();
      } else {
        const next = els.composerAttachments.querySelectorAll(".attachment-remove")[Math.min(at, list.length - 1)];
        if (next) {
          next.focus({ preventScroll: true });
        }
      }
    }

    function renderComposerAttachments() {
      const list = currentAttachments(state.selectedId);
      els.composerAttachments.hidden = list.length === 0;
      els.composerAttachments.classList.toggle("is-busy", state.sending);
      els.attachBtn.classList.toggle("is-active", list.length > 0);
      const sig = state.lang + "|" + list.map((item) => item.id + ":" + item.status).join(",") + "|" + state.sending;
      if (els.composerAttachments._sig === sig) {
        return;
      }
      els.composerAttachments._sig = sig;
      els.composerAttachments.textContent = "";
      list.forEach((item, position) => {
        const tile = document.createElement("div");
        tile.className = "attachment-tile is-" + item.status;
        const img = document.createElement("img");
        img.className = "attachment-thumb";
        img.alt = tr("imageLabel") + " " + (position + 1);
        img.decoding = "async";
        img.draggable = false;
        // HEIC shows only in Safari. Elsewhere the tile keeps a picture symbol and the file name.
        img.addEventListener("error", () => {
          tile.classList.add("is-unreadable");
          img.remove();
        }, { once: true });
        img.src = item.objectUrl;
        tile.appendChild(img);
        const fallback = document.createElement("span");
        fallback.className = "attachment-fallback";
        fallback.appendChild(svgIcon(ICON_IMAGE, "attachment-fallback-icon"));
        const label = document.createElement("span");
        label.className = "attachment-fallback-name";
        label.textContent = item.file && item.file.name ? item.file.name : tr("imageLabel");
        fallback.appendChild(label);
        tile.appendChild(fallback);
        if (item.status === "uploading") {
          const spinner = document.createElement("span");
          spinner.className = "attachment-spinner";
          spinner.setAttribute("aria-hidden", "true");
          tile.appendChild(spinner);
        } else if (item.status === "done" || item.status === "error") {
          const badge = document.createElement("span");
          badge.className = "attachment-badge";
          badge.setAttribute("aria-hidden", "true");
          badge.appendChild(svgIcon(item.status === "done" ? ["M5 12.5l4.5 4.5L19 7.5"] : ["M12 7v6", "M12 16.6v.1"],
            "attachment-badge-icon"));
          tile.appendChild(badge);
        }
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "attachment-remove";
        remove.disabled = state.sending;
        remove.setAttribute("aria-label", tr("removeImage") + " " + (position + 1));
        remove.title = tr("removeImage");
        remove.appendChild(svgIcon(["M7.5 7.5l9 9", "M16.5 7.5l-9 9"], "attachment-remove-icon"));
        remove.addEventListener("click", () => removeAttachment(item.id));
        tile.appendChild(remove);
        els.composerAttachments.appendChild(tile);
      });
    }

    function setUploadStatus(text) {
      els.composerStatus.textContent = text || "";
    }

    function decodeImage(file) {
      if (typeof createImageBitmap !== "function") {
        return Promise.reject(new Error("no decoder"));
      }
      return createImageBitmap(file, { imageOrientation: "from-image" }).catch(() => createImageBitmap(file));
    }

    function canvasBlob(canvas, type, quality) {
      return new Promise((resolve) => {
        try {
          canvas.toBlob((blob) => resolve(blob || null), type, quality);
        } catch (_) {
          resolve(null);
        }
      });
    }

    // Large JPEG, PNG and WebP photos are shrunk to 2048 px before the upload. GIF, HEIC and anything
    // the browser cannot decode go to the server unchanged.
    async function prepareUpload(item) {
      const file = item.file;
      if (!(item.kind === "jpeg" || item.kind === "png" || item.kind === "webp")) {
        return file;
      }
      let bitmap = null;
      try {
        bitmap = await decodeImage(file);
      } catch (_) {
        return file;
      }
      try {
        if (!needsClientScaling(item.kind, bitmap.width, bitmap.height, file.size)) {
          return file;
        }
        const size = fitWithin(bitmap.width, bitmap.height, UPLOAD_MAX_SIDE);
        const canvas = document.createElement("canvas");
        canvas.width = size.width;
        canvas.height = size.height;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          return file;
        }
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(bitmap, 0, 0, size.width, size.height);
        const png = item.kind === "png";
        const blob = await canvasBlob(canvas, png ? "image/png" : "image/jpeg", png ? undefined : 0.85);
        const shrunk = Math.max(bitmap.width, bitmap.height) > UPLOAD_MAX_SIDE;
        // A picture that was small enough already keeps whichever version is lighter.
        if (!blob || (!shrunk && blob.size >= file.size)) {
          return file;
        }
        return blob;
      } finally {
        if (bitmap && typeof bitmap.close === "function") {
          bitmap.close();
        }
      }
    }

    async function uploadAttachment(conductorId, item) {
      const body = await prepareUpload(item);
      if (body.size > UPLOAD_MAX_BYTES) {
        throw new Error(tr("uploadTooLarge", { name: (item.file && item.file.name) || tr("imageLabel") }));
      }
      let res = null;
      try {
        res = await fetch("/api/conductors/" + encodeURIComponent(conductorId) + "/uploads", {
          method: "POST",
          headers: {
            "Content-Type": body.type || "application/octet-stream",
            "X-Requested-With": "ah01-web"
          },
          body: body
        });
      } catch (_) {
        throw new Error(tr("uploadErrorFallback"));
      }
      let payload = null;
      try {
        payload = await res.json();
      } catch (_) {
        payload = null;
      }
      if (!res.ok || !payload || typeof payload.name !== "string" || !sanitizeUploadUrl(payload.url)) {
        const message = payload && payload.error ? cleanText(String(payload.error), 240) : "";
        throw new Error(message || tr("uploadErrorFallback"));
      }
      return { name: payload.name, url: payload.url };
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
        const pageZoomed = Boolean(vv.scale) && Math.abs(vv.scale - 1) > 0.01;
        els.lightbox.classList.toggle("is-page-zoomed", pageZoomed);
        if (pageZoomed) {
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
     * Overlays (gallery lightbox, new conductor sheet) and small DOM helpers
     * ---------------------------------------------------------------- */

    function setOverlay(name) {
      state.overlay = name;
      // Everything behind an open overlay is out of reach for focus and screen readers.
      els.workspace.inert = Boolean(name);
    }

    // The overlay owns one history entry, so the Android back gesture closes it before leaving the chat.
    function openOverlay(name) {
      closeFontPopover(false);
      setOverlay(name);
      try {
        // After the automatic reload the entry of the reopened overlay is still on the stack.
        const top = window.history.state;
        if (!top || top.overlay !== name) {
          window.history.pushState({ overlay: name }, "", window.location.href);
        }
      } catch (_) {
        // Without the entry the overlay still closes through its own controls.
      }
    }

    function hideOverlay() {
      const name = state.overlay;
      if (!name) {
        return;
      }
      setOverlay(null);
      if (name === OVERLAY_GALLERY) {
        hideGallery();
      } else {
        hideNewSheet();
      }
    }

    function dismissOverlay() {
      const name = state.overlay;
      if (!name) {
        return;
      }
      hideOverlay();
      const top = window.history.state;
      if (top && top.overlay === name) {
        state.skipPop += 1;
        window.history.back();
      }
    }

    // Focus goes back to the control that opened an overlay, but never into a text field (no keyboard pop-up).
    function restoreFocus(el) {
      if (el && el.isConnected && el.tagName === "BUTTON" && el.offsetParent !== null) {
        el.focus({ preventScroll: true });
      }
    }

    function svgIcon(paths, className) {
      const ns = "http://www.w3.org/2000/svg";
      const svg = document.createElementNS(ns, "svg");
      svg.setAttribute("class", className);
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("fill", "none");
      svg.setAttribute("stroke", "currentColor");
      svg.setAttribute("stroke-width", "2");
      svg.setAttribute("stroke-linecap", "round");
      svg.setAttribute("stroke-linejoin", "round");
      svg.setAttribute("aria-hidden", "true");
      for (const d of paths) {
        const path = document.createElementNS(ns, "path");
        path.setAttribute("d", d);
        svg.appendChild(path);
      }
      return svg;
    }

    const ICON_IMAGE = [
      "M6.5 4.5h11A3.5 3.5 0 0 1 21 8v8a3.5 3.5 0 0 1-3.5 3.5h-11A3.5 3.5 0 0 1 3 16V8a3.5 3.5 0 0 1 3.5-3.5z",
      "M8.7 8.2a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z",
      "M3.6 16.6l4.6-4.3a1.6 1.6 0 0 1 2.2 0l3.3 3.2 1.7-1.6a1.6 1.6 0 0 1 2.2 0l2.8 2.7"
    ];
    const ICON_PLAY = ["M9 6.8v10.4l8.6-5.2z"];

    // A conductor started from here counts as "starting" until the server lists it. A slow start only
    // changes the hint: a conductor that was never seen is not reported as gone.
    function startingInfo(conductorId) {
      const info = conductorId ? state.starting.get(conductorId) : null;
      if (!info) {
        return null;
      }
      info.slow = Date.now() - info.since > STARTING_GRACE_MS;
      return info;
    }

    function clearStarting(conductorId) {
      if (state.starting.delete(conductorId)) {
        updateSendButtonState();
      }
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
          c.gallery_count || 0,
          c.gallery_review_done ? 1 : 0,
          c.updated_at || "",
          c.last_message ? c.last_message.role + ":" + c.last_message.timestamp + ":" + c.last_message.text
            + ":" + (c.last_message.attachments_count || 0) : ""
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

        const galleryCount = Number(c.gallery_count);
        if (Number.isFinite(galleryCount) && galleryCount > 0) {
          const done = c.gallery_review_done === true;
          const galleryPill = document.createElement("span");
          galleryPill.className = "metric-pill gallery-pill" + (done ? " is-done" : "");
          galleryPill.title = tr("gallery") + " (" + galleryCount + ")" + (done ? ", " + tr("galleryReviewed") : "");
          galleryPill.appendChild(svgIcon(ICON_IMAGE, "gallery-pill-icon"));
          galleryPill.appendChild(document.createTextNode(galleryCount > 99 ? "99+" : String(galleryCount)));
          badges.appendChild(galleryPill);
        }

        if (badges.childNodes.length > 0) {
          body.appendChild(badges);
        }

        if (c.last_message) {
          const isSystem = c.last_message.role === "system";
          const flatText = isSystem
            ? tr("handoverNotice")
            : listPreviewText(c.last_message, state.lang);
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

      renderGalleryButton(conductor);

      if (!conductor) {
        const pending = startingInfo(state.selectedId);
        if (pending) {
          els.chatStatusDot.dataset.status = "working";
          els.chatTitle.textContent = pending.title || tr("newConductor");
          els.chatSession.hidden = true;
          els.chatMeta.textContent = pending.meta;
          els.chatContext.hidden = true;
          els.chatWorkers.hidden = true;
        }
        els.captureBanner.hidden = true;
        els.blockedBanner.hidden = true;
        els.inactiveBanner.hidden = Boolean(pending) || !state.conductorInactive;
        els.workingBar.hidden = true;
        measureChrome();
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
          if (String(m.text || "").trim() !== normOpt || !sameAttachments(opt.attachments, m.attachments)) {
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

    function attachmentsSig(msg) {
      return normalizeAttachments(msg.attachments).map((item) => item.name + (item.missing ? "!" : "")).join(",");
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
            sig: [lang, "m", msg.id, msg.role, msg.timestamp || "", msg.model || "", msg.text || "",
              attachmentsSig(msg)].join("~"),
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
          sig: [lang, "o", opt.id, opt.text, attachmentsSig(opt)].join("~"),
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

    // Open "Details" blocks are remembered per message, so a poll that rebuilds the row keeps them open.
    function detailsKey(msg) {
      const id = msg && msg.id != null ? String(msg.id) : "";
      return id && state.selectedId ? state.selectedId + "\u0001" + id : null;
    }

    // Keeps the set small: drops entries of messages that left the loaded window and of vanished conductors.
    function pruneOpenDetails(conductors) {
      const prefix = state.selectedId ? state.selectedId + "\u0001" : null;
      const ids = new Set(state.messages.map((m) => String(m.id)));
      const known = conductors ? new Set(conductors.map((c) => c.id)) : null;
      for (const key of Array.from(state.openDetails)) {
        const cut = key.indexOf("\u0001");
        const owner = key.slice(0, cut);
        if (known && !known.has(owner)) {
          state.openDetails.delete(key);
        } else if (prefix && key.startsWith(prefix) && !state.messagesLoading && !ids.has(key.slice(cut + 1))) {
          state.openDetails.delete(key);
        }
      }
    }

    function createDetailsElement(parts, key) {
      const details = document.createElement("details");
      details.className = "msg-details";
      details.open = key !== null && state.openDetails.has(key);
      const summary = document.createElement("summary");
      const svgNs = "http://www.w3.org/2000/svg";
      const chevron = document.createElementNS(svgNs, "svg");
      chevron.setAttribute("class", "msg-details-chevron");
      chevron.setAttribute("viewBox", "0 0 24 24");
      chevron.setAttribute("fill", "none");
      chevron.setAttribute("stroke", "currentColor");
      chevron.setAttribute("stroke-width", "2.3");
      chevron.setAttribute("stroke-linecap", "round");
      chevron.setAttribute("stroke-linejoin", "round");
      chevron.setAttribute("aria-hidden", "true");
      const path = document.createElementNS(svgNs, "path");
      path.setAttribute("d", "M9 5.5l6.5 6.5L9 18.5");
      chevron.appendChild(path);
      const label = document.createElement("span");
      label.textContent = parts.label;
      summary.appendChild(chevron);
      summary.appendChild(label);
      const body = document.createElement("div");
      body.className = "msg-details-body msg-content";
      body.appendChild(renderMarkdownToFragment(parts.body, document, tr("copy"), tr("copied")));
      details.appendChild(summary);
      details.appendChild(body);
      if (key !== null) {
        details.addEventListener("toggle", () => {
          if (details.open) {
            state.openDetails.add(key);
          } else {
            state.openDetails.delete(key);
          }
        });
      }
      return details;
    }

    function createMessageRow(msg, isOptimistic) {
      const role = msg.role === "user" ? "user" : "assistant";
      const row = document.createElement("article");
      row.className = "msg-row is-" + role + (isOptimistic ? " is-optimistic" : "");
      row.dataset.msgId = String(msg.id || "");

      const bubble = document.createElement("div");
      bubble.className = "msg-bubble";

      const attachments = normalizeAttachments(msg.attachments);
      const hasText = String(msg.text || "").trim().length > 0;
      if (attachments.length > 0) {
        bubble.classList.add("has-attachments");
        bubble.classList.toggle("is-media-only", !hasText);
        bubble.appendChild(createAttachmentsElement(attachments));
      }
      if (hasText || attachments.length === 0) {
        const content = document.createElement("div");
        content.className = "msg-content";
        const parts = role === "assistant" ? splitDetails(msg.text || "") : null;
        content.appendChild(
          renderMarkdownToFragment(parts ? parts.summary : msg.text || "", document, tr("copy"), tr("copied"))
        );
        bubble.appendChild(content);
        if (parts) {
          bubble.appendChild(createDetailsElement(parts, detailsKey(msg)));
        }
      }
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

    // One picture alone, two side by side, more in a two-column grid that shows four and counts the rest.
    function createAttachmentsElement(attachments) {
      const grid = document.createElement("div");
      grid.className = "msg-attachments";
      const shown = attachments.slice(0, 4);
      grid.dataset.count = String(shown.length);
      shown.forEach((item, position) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "msg-attachment-btn" + (item.missing ? " is-missing" : "");
        btn.setAttribute("aria-label", tr("openImage", { i: position + 1, n: attachments.length }));
        if (item.missing) {
          btn.appendChild(svgIcon(ICON_IMAGE, "msg-attachment-missing-icon"));
          const note = document.createElement("span");
          note.className = "msg-attachment-missing";
          note.textContent = tr("imageMissing");
          btn.appendChild(note);
        } else {
          const img = document.createElement("img");
          img.className = "msg-attachment-img";
          img.alt = "";
          img.decoding = "async";
          img.draggable = false;
          img.addEventListener("load", () => {
            if (shown.length === 1 && img.naturalWidth && img.naturalHeight) {
              const box = singleImageBox(img.naturalWidth, img.naturalHeight);
              btn.style.width = box.width + "px";
              btn.style.aspectRatio = box.width + " / " + box.height;
            }
            btn.classList.add("is-loaded");
            // A picture that finishes loading must not push the newest message out of view.
            if (state.stickBottom) {
              pinMessagesToBottom();
            }
          }, { once: true });
          img.addEventListener("error", () => btn.classList.add("is-broken"), { once: true });
          img.src = item.url;
          btn.appendChild(img);
        }
        const rest = attachments.length - shown.length;
        if (rest > 0 && position === shown.length - 1) {
          const more = document.createElement("span");
          more.className = "msg-attachment-more";
          more.textContent = "+" + rest;
          btn.appendChild(more);
        }
        btn.addEventListener("click", () => openImagePreview(attachments, position, btn));
        grid.appendChild(btn);
      });
      return grid;
    }

    function createStartingElement(slow) {
      const wrap = document.createElement("div");
      wrap.className = "messages-starting";
      wrap.setAttribute("role", "status");
      const dots = document.createElement("span");
      dots.className = "working-dots";
      dots.setAttribute("aria-hidden", "true");
      for (let i = 0; i < 3; i += 1) {
        dots.appendChild(document.createElement("span"));
      }
      const title = document.createElement("div");
      title.className = "starting-title";
      title.textContent = tr("conductorStarting");
      const hint = document.createElement("div");
      hint.className = "starting-hint";
      hint.textContent = tr(slow ? "conductorStartingSlow" : "conductorStartingHint");
      wrap.appendChild(dots);
      wrap.appendChild(title);
      wrap.appendChild(hint);
      return wrap;
    }

    function createTimelineNode(item) {
      if (item.type === "handover") {
        return createHandoverElement(item.timestamp);
      }
      if (item.type === "note") {
        return createNoteElement(item.text);
      }
      if (item.type === "state") {
        return item.starting ? createStartingElement(item.slow) : createStateElement(item.className, item.text);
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

      pruneOpenDetails(null);
      let items = buildTimeline(conductorId);
      const pending = items.length === 0 ? startingInfo(conductorId) : null;
      if (pending) {
        items = [{
          type: "state",
          key: "state:starting",
          sig: state.lang + (pending.slow ? "~starting-slow" : "~starting"),
          starting: true,
          slow: pending.slow
        }];
      } else if (items.length === 0) {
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
      renderComposerAttachments();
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

      if (opts.replaceHistory) {
        // The sheet's own history entry turns into the new chat, so Back leads to where the sheet was opened.
        if (!parseHashConductorId()) {
          state.pushedFromList = true;
        }
        window.history.replaceState({ conductorId: conductorId }, "", "#chat/" + encodeURIComponent(conductorId));
      } else if (opts.pushHistory) {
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
        pruneOpenDetails(list);
        state.conductorsLoaded = true;
        setConnectionError(false);

        // A started conductor has arrived: its waiting state turns into the real chat.
        for (const item of list) {
          if (state.starting.has(item.id)) {
            clearStarting(item.id);
            if (item.id === state.selectedId) {
              state.messagesLoading = true;
              renderMessages({ force: false });
              fetchMessages({ initialScroll: true });
            }
          }
        }

        if (state.selectedId) {
          const match = list.find((item) => item.id === state.selectedId);
          if (match) {
            trackHandover(match, state.messages);
            state.activeConductor = match;
            state.conductorInactive = false;
            renderChatHeader();
            followGalleryChanges(match);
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
      // A booting conductor is not listed yet. The list poll announces it, so nothing is requested
      // (and nothing can look "no longer active") until then.
      if (startingInfo(conductorId)) {
        state.messagesLoading = false;
        // Every poll passes here, so the hint for a slow start appears without any request.
        renderMessages({ force: false });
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

        clearStarting(conductorId);
        const previousMessages = state.messages;
        if (data && data.conductor) {
          trackHandover(data.conductor, previousMessages);
          state.activeConductor = data.conductor;
          followGalleryChanges(data.conductor);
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

      // Dictation can keep writing into the field while the request is on its way.
      const sentRaw = els.composerInput.value;
      const text = sentRaw.trim();
      const conductorId = state.selectedId;
      const pictures = currentAttachments(conductorId).slice();
      if ((!text && pictures.length === 0) || startingInfo(conductorId)) {
        return;
      }

      state.sending = true;
      clearComposerError();
      updateSendButtonState();
      renderComposerAttachments();

      try {
        // Pictures go up one by one first. One that is already on the server is not sent twice.
        const total = pictures.length;
        for (let i = 0; i < total; i += 1) {
          const item = pictures[i];
          if (item.uploaded) {
            continue;
          }
          state.uploading = true;
          item.status = "uploading";
          setUploadStatus(tr("uploadingImages", { i: i + 1, n: total }));
          renderComposerAttachments();
          try {
            item.uploaded = await uploadAttachment(conductorId, item);
            item.status = "done";
          } catch (err) {
            item.status = "error";
            showComposerError(err && err.message ? err.message : tr("uploadErrorFallback"));
            return;
          } finally {
            state.uploading = false;
            setUploadStatus("");
            renderComposerAttachments();
          }
        }
        const uploads = pictures.map((item) => item.uploaded);
        const body = { text: text };
        if (uploads.length > 0) {
          body.uploads = uploads.map((upload) => upload.name);
        }
        const res = await fetch("/api/conductors/" + encodeURIComponent(conductorId) + "/send", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Requested-With": "ah01-web"
          },
          body: JSON.stringify(body)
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

        // Only after the confirmed 200 OK, and only what was really sent: text added meanwhile stays.
        const sentIds = new Set(pictures.map((item) => item.id));
        const left = currentAttachments(conductorId).filter((item) => {
          if (sentIds.has(item.id)) {
            releaseAttachment(item);
            return false;
          }
          return true;
        });
        setAttachments(conductorId, left);
        const onScreen = state.selectedId === conductorId;
        const current = onScreen ? els.composerInput.value : state.draftByConductor.get(conductorId) || "";
        const rest = remainingDraft(current, sentRaw);
        if (rest) {
          state.draftByConductor.set(conductorId, rest);
        } else {
          state.draftByConductor.delete(conductorId);
        }
        if (onScreen) {
          if (rest !== current) {
            els.composerInput.value = rest;
          }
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
          attachments: uploads.map((upload) => ({ name: upload.name, url: upload.url, missing: false })),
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
        state.uploading = false;
        setUploadStatus("");
        renderComposerAttachments();
        updateSendButtonState();
        tryPendingReload();
      }
    }

    /* ----------------------------------------------------------------
     * Gallery lightbox: viewing, swiping, voting, notes, finishing the review
     * ---------------------------------------------------------------- */

    function galleryUrl(conductorId) {
      return "/api/conductors/" + encodeURIComponent(conductorId) + "/gallery";
    }

    // One key per shown file: a new revision or a new place in the list keeps the element (a running
    // video plays on), a changed file gets a new one.
    function mediaKey(item) {
      const version = item.mediaUrl ? /[?&]v=([^&]*)/.exec(item.mediaUrl) : null;
      return [item.id, item.kind, version ? version[1] : ""].join("|");
    }

    // Votes and notes that are still on their way show at once and fall away again if the server refuses them.
    function galleryItems() {
      const g = state.gallery;
      if (!g.data) {
        return [];
      }
      if (g.pendingOps.length === 0) {
        return g.data.items;
      }
      return g.data.items.map((item) => {
        let view = item;
        for (const op of g.pendingOps) {
          if (op.patch && op.patch.id === item.id) {
            view = Object.assign({}, view, op.patch.values);
          }
        }
        return view;
      });
    }

    function galleryReviewDone() {
      const g = state.gallery;
      return Boolean(g.data && g.data.reviewDone) && !g.pendingOps.some((op) => op.patch);
    }

    // The text may be a function, so a notice follows a language switch.
    function setGalleryNotice(text, kind) {
      state.gallery.notice = text ? { text: text, kind: kind } : null;
    }

    function noticeText(notice) {
      return typeof notice.text === "function" ? notice.text() : notice.text;
    }

    function renderGalleryButton(conductor) {
      const count = conductor ? Number(conductor.gallery_count) : 0;
      const visible = Number.isFinite(count) && count > 0;
      els.galleryBtn.hidden = !visible;
      if (!visible) {
        return;
      }
      const done = conductor.gallery_review_done === true;
      const label = tr("gallery") + " (" + count + ")" + (done ? ", " + tr("galleryReviewed") : "");
      els.galleryCount.textContent = count > 99 ? "99+" : String(count);
      els.galleryBtn.classList.toggle("is-done", done);
      els.galleryBtn.setAttribute("aria-label", label);
      els.galleryBtn.title = label;
    }

    function openGallery(resumeNoteId) {
      const conductorId = state.selectedId;
      if (!conductorId || state.overlay) {
        return;
      }
      const g = state.gallery;
      g.mode = "gallery";
      g.session = { conductorId: conductorId, revision: 0, ids: [], gen: 0, chain: Promise.resolve() };
      g.resumeNoteId = typeof resumeNoteId === "string" ? resumeNoteId : "";
      g.data = null;
      g.index = 0;
      g.error = "";
      g.notice = null;
      g.pendingOps = [];
      g.noteOpen = false;
      g.noteTarget = null;
      g.completing = false;
      g.stripIndex = -1;
      g.seenCount = state.activeConductor ? Number(state.activeConductor.gallery_count) : -1;
      g.returnFocus = document.activeElement;
      els.lightbox.hidden = false;
      openOverlay(OVERLAY_GALLERY);
      renderLightbox();
      els.lightboxClose.focus({ preventScroll: true });
      fetchGallery();
    }

    // Pictures from the thread open in the same stage: zoom, swipe and the strip, but no votes, notes or
    // gallery requests. Without a session every review path stays closed.
    function openImagePreview(attachments, startIndex, trigger) {
      if (!state.selectedId || state.overlay || attachments.length === 0) {
        return;
      }
      const g = state.gallery;
      g.mode = "preview";
      g.session = null;
      g.resumeNoteId = "";
      g.data = {
        revision: 0,
        current: 0,
        reviewDone: false,
        items: attachments.map((item, position) => ({
          index: position,
          id: "upload-" + item.name,
          kind: "image",
          name: item.name,
          caption: "",
          vote: null,
          note: "",
          missing: item.missing,
          mediaUrl: item.url
        }))
      };
      g.index = Math.min(Math.max(0, startIndex), attachments.length - 1);
      g.error = "";
      g.notice = null;
      g.pendingOps = [];
      g.noteOpen = false;
      g.noteTarget = null;
      g.completing = false;
      g.loading = false;
      g.stripIndex = -1;
      g.seenCount = -1;
      g.returnFocus = trigger || document.activeElement;
      els.lightbox.hidden = false;
      openOverlay(OVERLAY_GALLERY);
      renderLightbox();
      els.lightboxClose.focus({ preventScroll: true });
    }

    function hideGallery() {
      const g = state.gallery;
      parkOpenNote();
      releaseStageVideo();
      resetStageZoom(null);
      g.zoom.pointers.clear();
      els.lightbox.hidden = true;
      els.lightbox.classList.remove("is-noting", "is-panning");
      els.lightboxMedia.textContent = "";
      els.lightboxStripTrack.textContent = "";
      g.session = null;
      g.data = null;
      g.pendingOps = [];
      g.notice = null;
      g.completing = false;
      g.loading = false;
      g.error = "";
      g.reqSeq += 1;
      g.nodes.clear();
      g.tiles.clear();
      g.tilesSig = "";
      g.shownKey = "";
      g.preloadQueue = [];
      g.resumeNoteId = "";
      restoreFocus(g.returnFocus);
      g.returnFocus = null;
      const reviewed = g.mode === "gallery";
      g.mode = "gallery";
      // Badge and check mark in the header follow the review right away.
      if (reviewed) {
        refreshAll(false);
      }
      tryPendingReload();
    }

    // Revision and item order always come from the same server answer.
    function syncSession(session, data) {
      session.revision = data.revision;
      session.ids = data.items.map((item) => item.id);
    }

    function applyGalleryData(data) {
      const g = state.gallery;
      const last = Math.max(0, data.items.length - 1);
      const previous = g.data ? g.data.items[g.index] : null;
      const target = g.noteOpen ? g.noteTarget : null;
      // An open note stays with its own picture, wherever that moved to. The text in the field is never touched.
      const followId = target ? target.id : previous ? previous.id : "";
      let index = data.current;
      if (followId) {
        const moved = data.items.findIndex((item) => item.id === followId);
        index = moved >= 0 ? moved : Math.min(g.index, last);
      }
      if (target) {
        const gone = !data.items.some((item) => item.id === target.id);
        if (gone !== target.gone) {
          target.gone = gone;
          setGalleryNotice(gone ? () => tr("noteTargetGone") : "", "warn");
        }
      }
      g.data = data;
      g.index = Math.min(Math.max(0, index), last);
      g.error = "";
      if (g.session) {
        syncSession(g.session, data);
      }
    }

    async function fetchGallery() {
      const g = state.gallery;
      const session = g.session;
      if (!session) {
        return;
      }
      const seq = ++g.reqSeq;
      const current = () => seq === g.reqSeq && g.session === session;
      g.loading = true;
      renderLightbox();
      try {
        const res = await fetch(galleryUrl(session.conductorId), {
          method: "GET",
          cache: "no-store",
          headers: { Accept: "application/json" }
        });
        if (!res.ok) {
          throw new Error("HTTP " + res.status);
        }
        const data = normalizeGallery(await res.json());
        if (current()) {
          applyGalleryData(data);
          resumeNoteAfterReload();
        }
      } catch (_) {
        if (current() && !g.data) {
          g.error = tr("galleryLoadError");
        }
      } finally {
        if (current()) {
          g.loading = false;
          renderLightbox();
        }
      }
    }

    // New pictures from the conductor show up while the lightbox is open.
    function followGalleryChanges(conductor) {
      const g = state.gallery;
      if (!g.session || !g.data || g.session.conductorId !== conductor.id) {
        return;
      }
      const count = Number(conductor.gallery_count);
      if (!Number.isFinite(count) || count === g.seenCount) {
        return;
      }
      g.seenCount = count;
      if (count !== g.data.items.length && g.pendingOps.length === 0 && !g.loading) {
        fetchGallery();
      }
    }

    // Review requests run strictly one after another, each with the revision the server answered last.
    // A patch names its picture by id. Every call resolves to { ok, payload, conflict, gone, error }.
    function queueReview(body, patch) {
      const g = state.gallery;
      const session = g.session;
      if (!session || !g.data) {
        return Promise.resolve({ ok: false });
      }
      const op = { gen: session.gen, patch: patch || null };
      g.pendingOps.push(op);
      const run = session.chain.then(() => runReview(session, body, op));
      session.chain = run;
      renderLightbox();
      return run;
    }

    async function runReview(session, body, op) {
      const g = state.gallery;
      const release = () => {
        const at = g.pendingOps.indexOf(op);
        if (at >= 0) {
          g.pendingOps.splice(at, 1);
        }
      };
      if (op.gen !== session.gen) {
        release();
        return { ok: false };
      }

      // The index is looked up only now, in the same answer the revision comes from: a picture that
      // moved keeps its vote or note, and one that left the gallery gets nothing sent at all.
      const request = Object.assign({}, body, { revision: session.revision });
      let gone = false;
      if (op.patch) {
        request.index = session.ids.indexOf(op.patch.id);
        gone = request.index < 0;
      }

      let res = null;
      let payload = null;
      if (!gone) {
        try {
          res = await fetch(galleryUrl(session.conductorId) + "/review", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Requested-With": "ah01-web"
            },
            body: JSON.stringify(request)
          });
          try {
            payload = await res.json();
          } catch (_) {
            payload = null;
          }
        } catch (_) {
          res = null;
        }
      }

      release();
      const onScreen = g.session === session;
      if (res && res.ok && payload) {
        const data = normalizeGallery(payload);
        syncSession(session, data);
        if (onScreen) {
          applyGalleryData(data);
          renderLightbox();
        }
        return { ok: true, payload: payload };
      }

      // After a conflict or an error the queue is dropped and the gallery is loaded again.
      session.gen += 1;
      const conflict = gone || Boolean(res && res.status === 409);
      const error = !conflict && payload && payload.error ? cleanText(String(payload.error), 240) : "";
      if (onScreen) {
        g.pendingOps = [];
        if (conflict) {
          setGalleryNotice(() => tr("galleryConflict"), "warn");
        } else {
          setGalleryNotice(error || (() => tr("reviewErrorFallback")), "error");
        }
        await fetchGallery();
      }
      return { ok: false, conflict: conflict, gone: gone, error: error };
    }

    function castVote(direction) {
      const g = state.gallery;
      const item = galleryItems()[g.index];
      if (!item || g.completing || g.mode !== "gallery") {
        return;
      }
      // Tapping the active thumb takes the vote back.
      const vote = item.vote === direction ? "clear" : direction;
      setGalleryNotice("", "");
      queueReview({ action: "vote", vote: vote }, { id: item.id, values: { vote: vote === "clear" ? null : vote } });
    }

    function updateNoteCounter() {
      els.noteCounter.textContent = els.noteInput.value.length + " / " + NOTE_MAX_LENGTH;
    }

    function resizeNoteInput() {
      const input = els.noteInput;
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight + 2, 132) + "px";
    }

    function noteDraftKey(conductorId, itemId) {
      return conductorId + "\u0000" + itemId;
    }

    function noteText() {
      return cleanText(els.noteInput.value, NOTE_MAX_LENGTH);
    }

    // True while the field holds text the server has not confirmed.
    function noteDirty() {
      const g = state.gallery;
      const target = g.noteTarget;
      return Boolean(g.noteOpen && target) && (target.sent !== null || noteText() !== target.original);
    }

    // The editor remembers its picture by id, never by position.
    function startNoteEditing(id, savedNote, gone) {
      const g = state.gallery;
      const key = noteDraftKey(g.session.conductorId, id);
      // A draft that never reached the server comes back into the field, which owns it from here on.
      const draft = state.noteDrafts.get(key);
      state.noteDrafts.delete(key);
      const restored = typeof draft === "string" && draft !== savedNote;
      const text = restored ? draft : savedNote;
      g.noteOpen = true;
      g.noteTarget = { id: id, original: savedNote, sent: null, gone: gone };
      if (gone) {
        setGalleryNotice(() => tr("noteTargetGone"), "warn");
      } else {
        setGalleryNotice(restored ? () => tr("noteDraftRestored") : "", "warn");
      }
      els.noteInput.value = text;
      updateNoteCounter();
      renderLightbox();
      resizeNoteInput();
      els.noteInput.focus({ preventScroll: true });
      els.noteInput.setSelectionRange(text.length, text.length);
      scheduleViewportSync();
    }

    function openNoteEditor() {
      const g = state.gallery;
      const item = g.data ? g.data.items[g.index] : null;
      if (!item || g.completing || g.noteOpen || g.mode !== "gallery" || !g.session) {
        return;
      }
      startNoteEditing(item.id, item.note, false);
    }

    // After the automatic reload for an app update the note that was being written is open again.
    function resumeNoteAfterReload() {
      const g = state.gallery;
      const id = g.resumeNoteId;
      if (!id || !g.data || !g.session || g.noteOpen) {
        return;
      }
      g.resumeNoteId = "";
      const at = g.data.items.findIndex((item) => item.id === id);
      if (at >= 0) {
        g.index = at;
      }
      startNoteEditing(id, at >= 0 ? g.data.items[at].note : "", at < 0);
    }

    function endNoteEditing(refocus) {
      const g = state.gallery;
      g.noteOpen = false;
      g.noteTarget = null;
      setGalleryNotice("", "");
      els.noteInput.blur();
      renderLightbox();
      if (refocus) {
        els.noteBtn.focus({ preventScroll: true });
      }
      scheduleViewportSync();
      tryPendingReload();
    }

    // The editor closes only after the server has confirmed the note. Through a conflict, an error or a
    // picture that left the gallery it stays open with the text. Resolves to true once it is closed.
    async function saveNote() {
      const g = state.gallery;
      const session = g.session;
      const target = g.noteTarget;
      if (!g.noteOpen || !target || !session) {
        return true;
      }
      if (target.sent !== null) {
        return false;
      }
      const text = noteText();
      if (target.gone) {
        setGalleryNotice(() => tr("noteTargetGone"), "warn");
        renderLightbox();
        return false;
      }
      if (text === target.original) {
        endNoteEditing(true);
        return true;
      }

      target.sent = text;
      setGalleryNotice("", "");
      const result = await queueReview({ action: "note", note: text }, { id: target.id, values: { note: text } });
      target.sent = null;
      if (g.session !== session || g.noteTarget !== target) {
        // The lightbox was closed meanwhile and parked the draft.
        settleParkedNote(session, target.id, text, result);
        return false;
      }
      if (result.ok) {
        target.original = text;
        if (noteText() === text) {
          endNoteEditing(true);
          return true;
        }
        // Dictation went on while the request was on its way: the rest waits for the next save.
        renderLightbox();
        tryPendingReload();
        return false;
      }

      const item = g.data ? g.data.items.find((entry) => entry.id === target.id) : null;
      target.gone = !item;
      if (!item) {
        setGalleryNotice(() => tr("noteTargetGone"), "warn");
      } else if (result.conflict) {
        // The draft stays in the field, next to what the server holds now.
        const saved = item.note;
        const changed = saved !== target.original && saved !== text;
        target.original = saved;
        setGalleryNotice(() => {
          const now = saved ? tr("noteServerNow", { note: saved }) : tr("noteServerEmpty");
          return tr("noteConflict") + (changed ? " " + now : "");
        }, "warn");
      } else {
        target.original = item.note;
        setGalleryNotice(result.error || (() => tr("noteSaveError")), "error");
      }
      renderLightbox();
      tryPendingReload();
      return false;
    }

    // Closing the lightbox never drops a note: the draft is parked, saved in the background and comes
    // back into the editor of its picture as long as the server has not confirmed it.
    function parkOpenNote() {
      const g = state.gallery;
      const session = g.session;
      const target = g.noteTarget;
      if (!g.noteOpen || !target || !session) {
        return;
      }
      const text = noteText();
      const dirty = noteDirty();
      g.noteOpen = false;
      g.noteTarget = null;
      if (!dirty) {
        return;
      }
      if (target.gone) {
        if (text) {
          showComposerError(tr("noteParked", { note: text }));
        }
        return;
      }
      state.noteDrafts.set(noteDraftKey(session.conductorId, target.id), text);
      if (target.sent !== text) {
        queueReview({ action: "note", note: text }, { id: target.id, values: { note: text } })
          .then((result) => settleParkedNote(session, target.id, text, result));
      }
    }

    function settleParkedNote(session, id, text, result) {
      const key = noteDraftKey(session.conductorId, id);
      if (state.noteDrafts.get(key) !== text) {
        return; // a newer draft or the reopened editor has taken over
      }
      if (result.ok) {
        state.noteDrafts.delete(key);
      } else if (state.selectedId === session.conductorId) {
        showComposerError(tr("noteParked", { note: text }));
      }
      tryPendingReload();
    }

    function closeNoteEditor(save) {
      if (!state.gallery.noteOpen) {
        return;
      }
      if (save) {
        saveNote();
      } else {
        endNoteEditing(true);
      }
    }

    function reviewNoticeText(payload) {
      const summary = payload.summary && typeof payload.summary === "object" ? payload.summary : {};
      const counts = { up: Number(summary.up) || 0, down: Number(summary.down) || 0 };
      if (payload.delivery === "sent") {
        return () => tr("reviewSent", counts);
      }
      if (payload.delivery === "saved") {
        return () => tr("reviewSaved", counts);
      }
      // The check mark is the icon next to the text already.
      return cleanText(payload.message, 200).replace(/^[✓✔]\s*/, "") || (() => tr("reviewDone"));
    }

    async function finishReview() {
      const g = state.gallery;
      const session = g.session;
      if (!session || !g.data || g.completing || g.mode !== "gallery") {
        return;
      }
      if (galleryReviewDone()) {
        dismissOverlay();
        return;
      }
      if (g.noteOpen && !(await saveNote())) {
        return;
      }
      if (g.session !== session || g.completing) {
        return;
      }
      g.completing = true;
      setGalleryNotice("", "");
      const result = await queueReview({ action: "complete" }, null);
      if (g.session !== session) {
        return;
      }
      g.completing = false;
      if (result.ok) {
        setGalleryNotice(reviewNoticeText(result.payload), "ok");
        if (state.activeConductor && state.activeConductor.id === session.conductorId) {
          state.activeConductor.gallery_review_done = true;
          renderChatHeader();
        }
      }
      renderLightbox();
    }

    function showGalleryIndex(next) {
      const g = state.gallery;
      const total = g.data ? g.data.items.length : 0;
      if (next < 0 || next >= total || next === g.index) {
        return false;
      }
      if (g.noteOpen) {
        if (noteDirty()) {
          // Unsaved text is saved first. The picture changes once the server has confirmed it.
          const wanted = g.data.items[next].id;
          saveNote().then((closed) => {
            const at = closed && g.data ? g.data.items.findIndex((item) => item.id === wanted) : -1;
            if (at >= 0) {
              showGalleryIndex(at);
            }
          });
          return false;
        }
        endNoteEditing(false);
      }
      g.enter = next > g.index ? 1 : -1;
      g.index = next;
      renderLightbox();
      return true;
    }

    function stepGallery(delta) {
      return showGalleryIndex(state.gallery.index + delta);
    }

    // The strip thumbnail is painted from the picture that is already loaded: no second download.
    function paintThumb(key, img) {
      const tile = state.gallery.tiles.get(key);
      const width = img.naturalWidth;
      const height = img.naturalHeight;
      if (!tile || tile.painted || !width || !height) {
        return;
      }
      const canvas = document.createElement("canvas");
      canvas.width = THUMB_PX;
      canvas.height = THUMB_PX;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        return;
      }
      const side = Math.min(width, height);
      try {
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(img, (width - side) / 2, (height - side) / 2, side, side, 0, 0, THUMB_PX, THUMB_PX);
      } catch (_) {
        return;
      }
      tile.painted = true;
      tile.el.classList.add("has-thumb");
      tile.el.insertBefore(canvas, tile.el.firstChild);
    }

    // One element per file, kept while the lightbox is open: preloading and showing share the same download.
    function mediaNode(item) {
      const g = state.gallery;
      const key = mediaKey(item);
      let node = g.nodes.get(key);
      if (node) {
        g.nodes.delete(key);
        g.nodes.set(key, node);
        return node;
      }
      const el = document.createElement(item.kind === "video" ? "video" : "img");
      node = { key: key, kind: item.kind, state: "loading", el: el };
      const settle = (next) => {
        if (g.nodes.get(key) !== node) {
          return;
        }
        node.state = next;
        el.classList.toggle("is-ready", next === "ready");
        if (next === "ready" && node.kind === "image") {
          paintThumb(key, el);
        }
        if (g.shownKey === key) {
          renderLightbox();
        }
      };
      if (item.kind === "video") {
        el.controls = true;
        el.playsInline = true;
        el.setAttribute("playsinline", "");
        el.preload = "metadata";
        el.addEventListener("loadedmetadata", () => settle("ready"));
      } else {
        el.alt = item.caption || item.name;
        el.decoding = "async";
        el.draggable = false;
        el.addEventListener("load", () => settle("ready"));
      }
      el.addEventListener("error", () => {
        settle("error");
        // The file behind this address was replaced or left the gallery: one fresh list shows what is there now.
        if (g.nodes.get(key) === node && g.session && g.pendingOps.length === 0 && !g.loading) {
          fetchGallery();
        }
      });
      // The media fragment makes phones paint the first frame instead of a black box before playback.
      el.src = item.kind === "video" ? item.mediaUrl + "#t=0.001" : item.mediaUrl;
      g.nodes.set(key, node);
      for (const oldKey of Array.from(g.nodes.keys())) {
        if (g.nodes.size <= MEDIA_CACHE_LIMIT) {
          break;
        }
        if (oldKey !== g.shownKey && oldKey !== key) {
          g.nodes.delete(oldKey);
        }
      }
      return node;
    }

    // A video stops playing and loading as soon as it leaves the stage.
    function releaseStageVideo() {
      const g = state.gallery;
      const node = g.nodes.get(g.shownKey);
      if (!node || node.kind !== "video") {
        return;
      }
      g.nodes.delete(g.shownKey);
      try {
        node.el.pause();
        node.el.removeAttribute("src");
        node.el.load();
      } catch (_) {
        // The element is discarded either way.
      }
    }

    // Small galleries load completely in the background, large ones only the direct neighbours.
    function preloadNeighbours() {
      const g = state.gallery;
      const items = g.data ? g.data.items : [];
      const reach = items.length <= PRELOAD_ALL_LIMIT ? items.length : 2;
      const queue = [];
      for (let distance = 1; distance < reach; distance += 1) {
        for (const at of [g.index + distance, g.index - distance]) {
          const item = items[at];
          if (item && item.kind === "image" && !item.missing) {
            queue.push(item);
          }
        }
      }
      g.preloadQueue = queue;
      pumpPreload();
    }

    // One picture at a time, nearest first, so the visible one keeps the line to itself.
    function pumpPreload() {
      const g = state.gallery;
      if (g.preloading) {
        return;
      }
      let item = g.preloadQueue.shift();
      while (item && g.nodes.has(mediaKey(item))) {
        item = g.preloadQueue.shift();
      }
      if (!item) {
        return;
      }
      const node = mediaNode(item);
      g.preloading = true;
      const next = () => {
        g.preloading = false;
        pumpPreload();
      };
      node.el.addEventListener("load", next, { once: true });
      node.el.addEventListener("error", next, { once: true });
    }

    function renderStage(item) {
      const g = state.gallery;
      const key = item && !item.missing ? mediaKey(item) : "";
      if (key !== g.shownKey) {
        // Every other picture starts fitted again.
        resetStageZoom(item);
        releaseStageVideo();
        g.shownKey = key;
        els.lightboxMedia.textContent = "";
        els.lightboxMedia.style.transform = "";
        els.lightboxMedia.classList.remove("is-settling", "is-enter-next", "is-enter-prev");
        if (key) {
          els.lightboxMedia.appendChild(mediaNode(item).el);
          if (g.enter) {
            void els.lightboxMedia.offsetWidth; // restarts the entrance animation
            els.lightboxMedia.classList.add(g.enter > 0 ? "is-enter-next" : "is-enter-prev");
          }
        }
        preloadNeighbours();
      }
      g.enter = 0;
      els.lightboxStage.classList.toggle("is-image", Boolean(key) && item.kind === "image");

      let text = "";
      let spinner = false;
      if (!g.data) {
        spinner = g.loading;
        text = g.loading ? tr("galleryLoading") : g.error;
      } else if (!item) {
        text = tr("galleryEmpty");
      } else if (item.missing) {
        text = tr("mediaMissing");
      } else {
        const node = g.nodes.get(key);
        spinner = Boolean(node) && node.state === "loading";
        text = node && node.state === "error" ? tr("mediaError") : "";
      }
      els.lightboxSpinner.hidden = !spinner;
      els.lightboxStatusText.hidden = !text;
      els.lightboxStatusText.textContent = text;
      els.lightboxStatus.hidden = !spinner && !text;
    }

    function renderStrip(items) {
      const g = state.gallery;
      const visible = items.length > 1 && !g.noteOpen;
      els.lightboxStrip.hidden = !visible;
      if (items.length <= 1) {
        return;
      }

      const sig = items.map(mediaKey).join("\u0001");
      const rebuilt = sig !== g.tilesSig;
      if (rebuilt) {
        g.tilesSig = sig;
        g.tiles.clear();
        els.lightboxStripTrack.textContent = "";
        items.forEach((item, position) => {
          const key = mediaKey(item);
          const el = document.createElement("button");
          el.type = "button";
          el.className = "strip-tile";
          if (item.kind === "video") {
            el.appendChild(svgIcon(ICON_PLAY, "icon-svg"));
          } else {
            // The number holds the place until the thumbnail is painted.
            const number = document.createElement("span");
            number.className = "strip-number";
            number.textContent = String(position + 1);
            el.appendChild(number);
          }
          const mark = document.createElement("span");
          mark.className = "strip-vote";
          mark.setAttribute("aria-hidden", "true");
          el.appendChild(mark);
          el.addEventListener("click", () => showGalleryIndex(position));
          els.lightboxStripTrack.appendChild(el);
          g.tiles.set(key, { el: el, painted: false });
          const node = g.nodes.get(key);
          if (node && node.kind === "image" && node.state === "ready") {
            paintThumb(key, node.el);
          }
        });
      }

      let currentEl = null;
      items.forEach((item, position) => {
        const tile = g.tiles.get(mediaKey(item));
        if (!tile) {
          return;
        }
        const current = position === g.index;
        tile.el.classList.toggle("is-current", current);
        tile.el.setAttribute("aria-current", current ? "true" : "false");
        tile.el.dataset.vote = item.vote || "";
        tile.el.setAttribute(
          "aria-label",
          tr("itemOf", { i: position + 1, n: items.length }) + (item.name ? ": " + item.name : "")
        );
        if (current) {
          currentEl = tile.el;
        }
      });

      if (visible && currentEl && (rebuilt || g.stripIndex !== g.index)) {
        const strip = els.lightboxStrip;
        const left = currentEl.offsetLeft - (strip.clientWidth - currentEl.offsetWidth) / 2;
        strip.scrollTo({ left: Math.max(0, left), behavior: rebuilt || g.stripIndex < 0 ? "auto" : "smooth" });
        g.stripIndex = g.index;
      }
    }

    function renderLightbox() {
      if (els.lightbox.hidden) {
        return;
      }
      const g = state.gallery;
      const items = galleryItems();
      const total = items.length;
      if (g.index > total - 1) {
        g.index = Math.max(0, total - 1);
      }
      const item = total > 0 ? items[g.index] : null;
      const summary = gallerySummary(items);

      const preview = g.mode === "preview";
      els.lightbox.setAttribute("aria-label", tr(preview ? "imagePreview" : "gallery"));
      els.lightbox.classList.toggle("is-preview", preview);
      if (preview) {
        els.lightboxCounter.textContent = total > 1 ? (g.index + 1) + " / " + total : tr("imageLabel");
        els.lightboxName.textContent = "";
      } else {
        els.lightboxCounter.textContent = item ? (g.index + 1) + " / " + total : tr("gallery");
        els.lightboxName.textContent = item ? item.name : "";
      }
      els.lightboxSummary.hidden = !item || preview;
      els.lightboxUp.textContent = "▲ " + summary.up;
      els.lightboxDown.textContent = "▼ " + summary.down;
      els.lightboxPrev.disabled = !item || g.index <= 0;
      els.lightboxNext.disabled = !item || g.index >= total - 1;

      renderStage(item);
      renderStrip(items);

      // An open note keeps its place even when its picture, or the last one, has left the gallery.
      els.lightboxDock.hidden = preview || (!item && !g.noteOpen);
      els.lightbox.classList.toggle("is-noting", g.noteOpen);
      els.noteForm.hidden = !g.noteOpen;
      if (!preview) {
        renderLightboxDock(item);
      }
      // A note is never written behind hidden bars.
      if (g.noteOpen && g.zoom.immersive) {
        setImmersive(false);
      }
      renderZoom();
      measureStageBars();
    }

    function renderLightboxDock(item) {
      const g = state.gallery;
      if (!item && !g.noteOpen) {
        return;
      }

      // While a note is written only what concerns the note is shown.
      const done = galleryReviewDone() && !g.completing;
      const notice = g.notice || (done && !g.noteOpen ? { text: tr("reviewDone"), kind: "ok" } : null);
      els.lightboxNotice.hidden = !notice;
      if (notice) {
        els.lightboxNotice.dataset.kind = notice.kind;
        els.lightboxNoticeText.textContent = noticeText(notice);
      }
      const target = g.noteTarget;
      els.noteSave.disabled = Boolean(target && (target.sent !== null || target.gone));

      els.lightboxCaption.hidden = !item || !item.caption || g.noteOpen;
      els.notePreview.hidden = !item || !item.note || g.noteOpen;
      if (!item) {
        return;
      }
      els.lightboxCaption.textContent = item.caption;
      els.notePreviewText.textContent = item.note;

      const parked = Boolean(g.session) && state.noteDrafts.has(noteDraftKey(g.session.conductorId, item.id));
      els.voteUp.setAttribute("aria-pressed", String(item.vote === "up"));
      els.voteDown.setAttribute("aria-pressed", String(item.vote === "down"));
      els.noteBtn.classList.toggle("has-note", Boolean(item.note) || parked);
      els.noteBtn.setAttribute("aria-expanded", String(g.noteOpen));

      // A finished review turns the primary button into the easy way out.
      els.finishBtn.classList.toggle("is-close", done);
      els.finishBtn.classList.toggle("is-busy", g.completing);
      els.finishBtn.disabled = g.completing;
      els.finishLabel.textContent = tr(done ? "close" : "finishReview");
    }

    /* ----------------------------------------------------------------
     * Gallery stage: zoom, panning and the full screen without the bars
     * ---------------------------------------------------------------- */

    function clampTo(value, low, high) {
      return Math.min(high, Math.max(low, value));
    }

    function stageItem() {
      const g = state.gallery;
      return g.data ? g.data.items[g.index] || null : null;
    }

    // The picture on the stage, once it is loaded. Videos and missing files never zoom.
    function stageImage() {
      const g = state.gallery;
      const node = g.shownKey ? g.nodes.get(g.shownKey) : null;
      return node && node.kind === "image" && node.state === "ready" && node.el.isConnected ? node.el : null;
    }

    function pageZoomed() {
      const vv = window.visualViewport;
      return Boolean(vv && vv.scale) && Math.abs(vv.scale - 1) > 0.01;
    }

    function isZoomed() {
      const z = state.gallery.zoom;
      return z.full && z.scale > ZOOM_SWIPE_MAX;
    }

    function formatZoom(scale) {
      const value = Math.round(Math.min(ZOOM_MAX, scale) * 10) / 10;
      return value.toLocaleString(state.lang === "de" ? "de-DE" : "en-US", { maximumFractionDigits: 1 }) + "×";
    }

    // Writes the zoom state to the page: the transform of the picture, the bars and the zoom pill.
    function renderZoom() {
      const z = state.gallery.zoom;
      const img = stageImage();
      if (img) {
        const fitted = z.scale === 1 && z.x === 0 && z.y === 0;
        img.style.transform = fitted
          ? ""
          : "translate3d(" + z.x.toFixed(2) + "px, " + z.y.toFixed(2) + "px, 0) scale(" + z.scale.toFixed(4) + ")";
      }
      els.lightbox.classList.toggle("is-immersive", z.immersive);
      els.lightbox.classList.toggle("is-zoomed", isZoomed());
      const shown = z.full && z.scale > ZOOM_SHOWN;
      const label = shown ? formatZoom(z.scale) : "";
      if (els.zoomPill.hidden === shown) {
        els.zoomPill.hidden = !shown;
      }
      if (shown && els.zoomPillText.textContent !== label) {
        els.zoomPillText.textContent = label;
      }
    }

    // The bars float over the stage. The fitted picture keeps clear of them through the stage padding,
    // which follows their real height.
    function measureStageBars() {
      if (els.lightbox.hidden) {
        return;
      }
      const z = state.gallery.zoom;
      const top = Math.ceil(parseFloat(window.getComputedStyle(els.lightboxTop).height)) || 0;
      const bottom = Math.ceil(parseFloat(window.getComputedStyle(els.lightboxBottom).height)) || 0;
      if (top !== z.insetTop) {
        z.insetTop = top;
        els.lightbox.style.setProperty("--stage-top", top + "px");
      }
      if (bottom !== z.insetBottom) {
        z.insetBottom = bottom;
        els.lightbox.style.setProperty("--stage-bottom", bottom + "px");
      }
    }

    // The bars or the window changed size, for example because the phone was turned. The limits of an
    // enlarged picture are different now, so whatever was moving it stops here and it comes to rest inside
    // the new stage: at the level it had or was heading for, centred on an axis that fits.
    function onStageResize() {
      const z = state.gallery.zoom;
      measureStageBars();
      const move = z.gesture;
      const held = Boolean(move) && (move.mode === "pinch" || move.mode === "pan");
      if (!held && !z.wheel && !z.animTimer && !isZoomed()) {
        return;
      }
      // During an animation the state already holds its destination.
      const scale = z.scale;
      const x = z.x;
      const y = z.y;
      if (held) {
        // The fingers measured against the old stage. They are ignored until they lift.
        z.gesture = { mode: "dead" };
        els.lightbox.classList.remove("is-panning");
      }
      freezeZoom();
      if (!z.full || scale <= ZOOM_SNAP) {
        // On its way to the fitted picture, or a pinch that had not opened it: it ends fitted. The bars stay
        // as they are, only a pinch that had hidden them on its own gives them back.
        restZoom(z.immersive && (!held || z.byTap));
        return;
      }
      const geo = zoomGeometry();
      if (!geo) {
        return;
      }
      const target = Math.min(ZOOM_MAX, scale);
      const limits = zoomLimits(geo, target);
      animateZoom(target, clampTo(x, limits.minX, limits.maxX), clampTo(y, limits.minY, limits.maxY), false);
    }

    function clearStageMotion() {
      els.lightboxMedia.classList.remove("is-settling", "is-enter-next", "is-enter-prev");
      els.lightboxMedia.style.transform = "";
    }

    // An animation that is still running stops where it is, so the next gesture takes over without a jump.
    function freezeZoom() {
      const z = state.gallery.zoom;
      window.clearTimeout(z.animTimer);
      window.clearTimeout(z.wheelTimer);
      z.animTimer = 0;
      z.wheelTimer = 0;
      z.wheel = null;
      const img = stageImage();
      if (!img || !(img.classList.contains("is-zooming") || img.classList.contains("is-gliding"))) {
        return;
      }
      const matrix = new DOMMatrixReadOnly(window.getComputedStyle(img).transform);
      img.classList.remove("is-zooming", "is-gliding");
      z.scale = matrix.a || 1;
      z.x = matrix.e;
      z.y = matrix.f;
      renderZoom();
    }

    function animateZoom(scale, x, y, glide) {
      const z = state.gallery.zoom;
      const img = stageImage();
      const moves = Math.abs(z.scale - scale) > 0.0005 || Math.abs(z.x - x) > 0.25 || Math.abs(z.y - y) > 0.25;
      window.clearTimeout(z.animTimer);
      z.animTimer = 0;
      z.scale = scale;
      z.x = x;
      z.y = y;
      z.goal = scale;
      if (img && moves) {
        void img.offsetWidth; // the transition starts from the transform that is on screen now
        img.classList.remove("is-zooming", "is-gliding");
        img.classList.add(glide ? "is-gliding" : "is-zooming");
        z.animTimer = window.setTimeout(() => {
          z.animTimer = 0;
          img.classList.remove("is-zooming", "is-gliding");
        }, (glide ? ZOOM_GLIDE_MS : ZOOM_ANIM_MS) + 60);
      }
      renderZoom();
    }

    // Switches between the fitted stage, where the bars keep their room, and the full one. The picture
    // stays exactly where it is on screen: scale and position are converted to the new layout.
    // Returns the size of the fitted picture relative to the full one.
    function setStageFull(full) {
      const z = state.gallery.zoom;
      if (z.full === full) {
        return 1;
      }
      const img = stageImage();
      const before = img ? img.getBoundingClientRect() : null;
      z.full = full;
      els.lightbox.classList.toggle("is-full", full);
      if (!before || !before.width) {
        return 1;
      }
      const after = img.getBoundingClientRect();
      if (!after.width) {
        return 1;
      }
      const oldBase = before.width / z.scale;
      const newBase = after.width / z.scale;
      const centreX = after.left + after.width / 2 - z.x;
      const centreY = after.top + after.height / 2 - z.y;
      z.scale = before.width / newBase;
      z.x = before.left + before.width / 2 - centreX;
      z.y = before.top + before.height / 2 - centreY;
      renderZoom();
      return full ? oldBase / newBase : newBase / oldBase;
    }

    // Size and centre of the unscaled picture and the stage around it, in viewport coordinates.
    function zoomGeometry() {
      const z = state.gallery.zoom;
      const img = stageImage();
      const rect = img ? img.getBoundingClientRect() : null;
      if (!rect || !rect.width || !rect.height) {
        return null;
      }
      return {
        width: rect.width / z.scale,
        height: rect.height / z.scale,
        centreX: rect.left + rect.width / 2 - z.x,
        centreY: rect.top + rect.height / 2 - z.y,
        stage: els.lightboxStage.getBoundingClientRect()
      };
    }

    // How far the picture may move at a zoom level. An axis that still fits stays centred, a larger one
    // moves exactly until its picture edge reaches the edge of the visible room. With the bars shown
    // that room ends at the bars, so nothing gets stuck behind them.
    function zoomLimits(geo, scale) {
      const z = state.gallery.zoom;
      const stage = geo.stage;
      let top = stage.top;
      let bottom = stage.bottom;
      if (!z.immersive && stage.height - z.insetTop - z.insetBottom >= 80) {
        top += z.insetTop;
        bottom -= z.insetBottom;
      }
      const axis = (low, high, centre, size) => {
        if (size <= high - low + 0.5) {
          const middle = (low + high) / 2 - centre;
          return [middle, middle];
        }
        return [high - centre - size / 2, low - centre + size / 2];
      };
      const [minX, maxX] = axis(stage.left, stage.right, geo.centreX, geo.width * scale);
      const [minY, maxY] = axis(top, bottom, geo.centreY, geo.height * scale);
      return {
        minX: minX,
        maxX: maxX,
        minY: minY,
        maxY: maxY,
        midX: (stage.left + stage.right) / 2,
        midY: (top + bottom) / 2
      };
    }

    // Every zoom starts on the full stage: the picture keeps its place on screen and can grow under the bars.
    function beginZoom() {
      const z = state.gallery.zoom;
      if (!stageImage()) {
        return null;
      }
      freezeZoom();
      clearStageMotion();
      const fromRest = !isZoomed();
      const fitted = !z.full;
      const ratio = setStageFull(true);
      const geo = zoomGeometry();
      if (!geo) {
        setStageFull(!fitted);
        return null;
      }
      return {
        geo: geo,
        fromRest: fromRest,
        // Came from the fitted picture between the bars, which is `rest` times the size of the full one.
        fitted: fitted,
        rest: fitted ? ratio : 1,
        startScale: z.scale,
        floor: z.immersive ? 1 : fitted ? ratio : 1
      };
    }

    // Zooming in from the fitted picture hides the bars, except while a note is being written.
    function hideBarsForZoom(move) {
      const g = state.gallery;
      const z = g.zoom;
      if (move.fromRest && !z.immersive && !g.noteOpen) {
        z.immersive = true;
        z.byTap = false;
      }
    }

    // Back to the fitted picture, with or without the bars.
    function restZoom(immersive) {
      const g = state.gallery;
      const z = g.zoom;
      const item = stageItem();
      z.immersive = Boolean(immersive) && !g.noteOpen && Boolean(item) && item.kind !== "video";
      if (!z.immersive) {
        z.byTap = false;
      }
      setStageFull(z.immersive);
      animateZoom(1, 0, 0, false);
    }

    // Zooming back to the fitted picture through the pill, a double tap or the zero key always brings
    // the bars back, also when a tap had hidden them before: voting and closing are one touch away again.
    function resetZoom() {
      freezeZoom();
      restZoom(false);
    }

    // Shows or hides the bars. The fitted picture grows into the freed room, an enlarged one keeps its zoom.
    function setImmersive(on) {
      const z = state.gallery.zoom;
      freezeZoom();
      z.byTap = on;
      if (!isZoomed()) {
        restZoom(on);
        return;
      }
      z.immersive = on;
      const geo = zoomGeometry();
      if (!geo) {
        renderZoom();
        return;
      }
      const limits = zoomLimits(geo, z.scale);
      animateZoom(z.scale, clampTo(z.x, limits.minX, limits.maxX), clampTo(z.y, limits.minY, limits.maxY), false);
    }

    function toggleImmersive() {
      const g = state.gallery;
      const item = stageItem();
      if (els.lightbox.hidden || g.noteOpen || !item || item.kind === "video") {
        return;
      }
      setImmersive(!g.zoom.immersive);
    }

    // Animated zoom to a level. The point of the picture under (pointX, pointY) stays where it is,
    // with `centre` it moves to the middle of the visible room.
    function zoomTo(scale, pointX, pointY, centre) {
      const z = state.gallery.zoom;
      const move = beginZoom();
      if (!move) {
        return;
      }
      if (scale <= ZOOM_SNAP) {
        // Down from an enlarged picture the bars return. A fitted one keeps what a tap had chosen.
        restZoom(move.fromRest && z.immersive && z.byTap);
        return;
      }
      hideBarsForZoom(move);
      const target = Math.min(ZOOM_MAX, scale);
      const factor = target / z.scale;
      const geo = move.geo;
      const limits = zoomLimits(geo, target);
      const x = (centre ? limits.midX : pointX) - geo.centreX - (pointX - geo.centreX - z.x) * factor;
      const y = (centre ? limits.midY : pointY) - geo.centreY - (pointY - geo.centreY - z.y) * factor;
      animateZoom(target, clampTo(x, limits.minX, limits.maxX), clampTo(y, limits.minY, limits.maxY), false);
    }

    // Keyboard: plus and minus zoom around the middle of the stage.
    function stepZoom(direction) {
      const z = state.gallery.zoom;
      if (!stageImage()) {
        return;
      }
      // Quick presses add up: each one continues from the level the last one is still heading for.
      const current = z.animTimer ? z.goal : isZoomed() ? z.scale : 1;
      const stage = els.lightboxStage.getBoundingClientRect();
      zoomTo(
        direction > 0 ? current * ZOOM_KEY_STEP : current / ZOOM_KEY_STEP,
        stage.left + stage.width / 2,
        stage.top + stage.height / 2,
        false
      );
    }

    // A finished pinch or wheel zoom comes to rest between 1× and 6× with the picture edges inside the stage.
    function settleZoom(move, pointX, pointY) {
      const g = state.gallery;
      const z = g.zoom;
      if (z.scale > ZOOM_SNAP) {
        hideBarsForZoom(move);
        const target = Math.min(ZOOM_MAX, z.scale);
        const factor = target / z.scale;
        const geo = move.geo;
        const limits = zoomLimits(geo, target);
        const x = pointX - geo.centreX - (pointX - geo.centreX - z.x) * factor;
        const y = pointY - geo.centreY - (pointY - geo.centreY - z.y) * factor;
        animateZoom(target, clampTo(x, limits.minX, limits.maxX), clampTo(y, limits.minY, limits.maxY), false);
        return;
      }
      // Opened only a little on a picture the bars had made smaller: it takes the whole screen.
      const opened = move.fitted && !g.noteOpen && z.scale > move.startScale && z.scale > move.rest * ZOOM_SNAP;
      // Zoomed back from an enlarged picture the bars return. A fitted one keeps what a tap had chosen.
      restZoom(opened || (move.fromRest && z.immersive && z.byTap));
    }

    // Past its limits the picture follows the fingers with growing resistance.
    function resistScale(raw, floor) {
      if (raw < floor) {
        return floor * Math.pow(raw / floor, 0.45);
      }
      if (raw > ZOOM_MAX) {
        return ZOOM_MAX * Math.pow(raw / ZOOM_MAX, 0.45);
      }
      return raw;
    }

    function startPinch() {
      const z = state.gallery.zoom;
      const move = beginZoom();
      if (!move) {
        z.gesture = { mode: "dead" };
        return;
      }
      const [a, b] = Array.from(z.pointers.values());
      move.mode = "pinch";
      move.distance = Math.max(1, Math.hypot(a.x - b.x, a.y - b.y));
      move.pointX = (a.x + b.x) / 2;
      move.pointY = (a.y + b.y) / 2;
      move.lastX = move.pointX;
      move.lastY = move.pointY;
      move.x = z.x;
      move.y = z.y;
      z.gesture = move;
    }

    // The point between both fingers stays under them while they spread, close and move.
    function movePinch(move) {
      const z = state.gallery.zoom;
      const [a, b] = Array.from(z.pointers.values());
      if (!a || !b) {
        return;
      }
      const pointX = (a.x + b.x) / 2;
      const pointY = (a.y + b.y) / 2;
      const raw = move.startScale * Math.hypot(a.x - b.x, a.y - b.y) / move.distance;
      const scale = resistScale(raw, move.floor);
      const factor = scale / move.startScale;
      z.scale = scale;
      z.x = pointX - move.geo.centreX - (move.pointX - move.geo.centreX - move.x) * factor;
      z.y = pointY - move.geo.centreY - (move.pointY - move.geo.centreY - move.y) * factor;
      move.lastX = pointX;
      move.lastY = pointY;
      if (scale > move.rest * ZOOM_SHOWN) {
        hideBarsForZoom(move);
      }
      renderZoom();
    }

    function startPan(move, point, time) {
      const z = state.gallery.zoom;
      freezeZoom();
      const geo = zoomGeometry();
      if (!geo) {
        move.mode = "dead";
        return;
      }
      move.mode = "pan";
      move.limits = zoomLimits(geo, z.scale);
      move.originX = point.x;
      move.originY = point.y;
      move.x = z.x;
      move.y = z.y;
      move.samples = [{ time: time, x: point.x, y: point.y }];
      els.lightbox.classList.add("is-panning");
    }

    // One finger moves the enlarged picture in every direction. An axis that fits stays centred, the
    // other one gives way softly beyond its picture edge and returns on release.
    function movePan(move, point, time) {
      const z = state.gallery.zoom;
      const limits = move.limits;
      const soften = (value, low, high) => {
        if (low === high) {
          return low;
        }
        if (value < low) {
          return low + (value - low) * 0.3;
        }
        return value > high ? high + (value - high) * 0.3 : value;
      };
      z.x = soften(move.x + point.x - move.originX, limits.minX, limits.maxX);
      z.y = soften(move.y + point.y - move.originY, limits.minY, limits.maxY);
      move.samples.push({ time: time, x: point.x, y: point.y });
      while (move.samples.length > 2 && time - move.samples[0].time > 100) {
        move.samples.shift();
      }
      renderZoom();
    }

    // A flick lets the picture glide on a little, a finger that came to rest leaves it where it is.
    // Either way it ends inside its limits.
    function endPan(move, cancelled, time) {
      const z = state.gallery.zoom;
      const limits = move.limits;
      els.lightbox.classList.remove("is-panning");
      let velocityX = 0;
      let velocityY = 0;
      const first = move.samples[0];
      const last = move.samples[move.samples.length - 1];
      const elapsed = last.time - first.time;
      if (!cancelled && elapsed >= 16 && time - last.time < 80) {
        velocityX = limits.minX === limits.maxX ? 0 : clampTo((last.x - first.x) / elapsed, -3, 3);
        velocityY = limits.minY === limits.maxY ? 0 : clampTo((last.y - first.y) / elapsed, -3, 3);
      }
      const glide = Math.hypot(velocityX, velocityY) > 0.2;
      animateZoom(
        z.scale,
        clampTo(z.x + (glide ? velocityX * 240 : 0), limits.minX, limits.maxX),
        clampTo(z.y + (glide ? velocityY * 240 : 0), limits.minY, limits.maxY),
        glide
      );
    }

    function moveSwipe(move, point) {
      const g = state.gallery;
      const dx = point.x - move.x;
      const atEdge = (dx > 0 && g.index === 0) || (dx < 0 && g.index === g.data.items.length - 1);
      move.dx = dx;
      els.lightboxMedia.style.transform = "translate3d(" + Math.round(atEdge ? dx * 0.3 : dx) + "px, 0, 0)";
    }

    function settleStage() {
      els.lightboxMedia.classList.add("is-settling");
      els.lightboxMedia.style.transform = "";
      window.setTimeout(() => els.lightboxMedia.classList.remove("is-settling"), 280);
    }

    function endSwipe(move, cancelled, time) {
      const distance = Math.abs(move.dx);
      const elapsed = Math.max(1, time - move.time);
      const flick = distance > 28 && distance / elapsed > 0.45;
      const far = distance > Math.max(56, move.width * 0.2);
      if (cancelled || !(flick || far) || !stepGallery(move.dx < 0 ? 1 : -1)) {
        settleStage();
      }
    }

    function singleGesture(id, point, time, flags) {
      return Object.assign({
        mode: "",
        id: id,
        x: point.x,
        y: point.y,
        dx: 0,
        time: time,
        width: els.lightboxStage.clientWidth || 1,
        video: false,
        mouse: false,
        second: false,
        tap: true
      }, flags);
    }

    function onStagePointerDown(event) {
      const g = state.gallery;
      const z = g.zoom;
      if (!g.data || g.data.items.length === 0 || z.pointers.size >= 2) {
        return;
      }
      if (event.pointerType === "mouse" && event.button !== 0) {
        return;
      }
      // A zoomed page pans and zooms with the browser.
      if (pageZoomed()) {
        return;
      }
      const target = event.target;
      if (target && target.closest && target.closest(".lightbox-arrow")) {
        return;
      }
      const video = Boolean(target) && target.tagName === "VIDEO";
      if (video) {
        // Mouse clicks and the native timeline and buttons at the lower edge stay with the player.
        if (event.pointerType === "mouse" || event.clientY > target.getBoundingClientRect().bottom - VIDEO_CONTROLS_PX) {
          return;
        }
      } else {
        try {
          // Moves keep arriving when the finger leaves the stage or the picture is replaced.
          els.lightboxStage.setPointerCapture(event.pointerId);
        } catch (_) {
          // The gesture works without capture as long as it stays on the stage.
        }
      }
      if (event.isPrimary && z.pointers.size > 0) {
        // A first finger or the mouse starts over: a touch whose end never arrived must not count as a second finger.
        z.pointers.clear();
        z.gesture = null;
        els.lightbox.classList.remove("is-panning");
      }
      const point = { x: event.clientX, y: event.clientY };
      z.pointers.set(event.pointerId, point);
      if (z.pointers.size === 2) {
        const running = z.gesture;
        z.gesture = null;
        window.clearTimeout(z.tapTimer);
        z.tapTimer = 0;
        z.lastTap = null;
        if (running && running.mode === "swipe") {
          settleStage();
        } else if (running && running.mode === "pan") {
          els.lightbox.classList.remove("is-panning");
        }
        startPinch();
        return;
      }
      const last = z.lastTap;
      const second = Boolean(last) &&
        event.timeStamp - last.time < DOUBLE_TAP_MS &&
        Math.hypot(point.x - last.x, point.y - last.y) < DOUBLE_TAP_PX;
      if (second) {
        // The single tap waits for what this second touch turns into.
        window.clearTimeout(z.tapTimer);
        z.tapTimer = 0;
      }
      z.gesture = singleGesture(event.pointerId, point, event.timeStamp, {
        video: video,
        mouse: event.pointerType === "mouse",
        second: second
      });
    }

    function onStagePointerMove(event) {
      const g = state.gallery;
      const z = g.zoom;
      const point = z.pointers.get(event.pointerId);
      if (!point) {
        return;
      }
      point.x = event.clientX;
      point.y = event.clientY;
      const move = z.gesture;
      if (!move || !g.data) {
        return;
      }
      if (move.mode === "pinch") {
        movePinch(move);
        return;
      }
      if (move.id !== event.pointerId || move.mode === "dead") {
        return;
      }
      if (!move.mode) {
        const dx = point.x - move.x;
        const dy = point.y - move.y;
        if (Math.abs(dx) < TAP_SLOP_PX && Math.abs(dy) < TAP_SLOP_PX) {
          return;
        }
        if (!move.video && isZoomed()) {
          // An enlarged picture owns the finger: it moves, the gallery never turns the page.
          startPan(move, point, event.timeStamp);
        } else if (!move.mouse && !move.swipeOff && Math.abs(dx) > Math.abs(dy) * 1.2) {
          // Only a clearly horizontal drag on a fitted picture becomes a swipe.
          move.mode = "swipe";
          els.lightboxMedia.classList.remove("is-settling", "is-enter-next", "is-enter-prev");
        } else {
          move.mode = "dead";
        }
      }
      if (move.mode === "pan") {
        movePan(move, point, event.timeStamp);
      } else if (move.mode === "swipe") {
        moveSwipe(move, point);
      }
    }

    function onStagePointerEnd(event) {
      const z = state.gallery.zoom;
      if (!z.pointers.delete(event.pointerId)) {
        return;
      }
      const cancelled = event.type === "pointercancel";
      const move = z.gesture;
      if (!move) {
        return;
      }
      if (move.mode === "pinch") {
        z.gesture = null;
        settleZoom(move, move.lastX, move.lastY);
        const rest = Array.from(z.pointers.entries())[0];
        if (rest) {
          // The finger that stays can go on moving an enlarged picture, but it never taps or swipes.
          z.gesture = singleGesture(rest[0], rest[1], event.timeStamp, { tap: false, swipeOff: true });
        }
        return;
      }
      if (move.id !== event.pointerId) {
        return;
      }
      z.gesture = null;
      if (move.mode === "pan") {
        endPan(move, cancelled, event.timeStamp);
      } else if (move.mode === "swipe") {
        endSwipe(move, cancelled, event.timeStamp);
      } else if (!move.mode && !cancelled && move.tap && !move.video && event.timeStamp - move.time < TAP_MAX_MS) {
        onStageTap(move, event);
      }
    }

    // One tap hides or shows the bars once it is clear that no second tap follows. Two taps zoom at once.
    function onStageTap(move, event) {
      const z = state.gallery.zoom;
      window.clearTimeout(z.tapTimer);
      z.tapTimer = 0;
      if (move.second) {
        z.lastTap = null;
        onStageDoubleTap(event.clientX, event.clientY);
        return;
      }
      z.lastTap = { time: event.timeStamp, x: event.clientX, y: event.clientY };
      z.tapTimer = window.setTimeout(() => {
        z.tapTimer = 0;
        z.lastTap = null;
        toggleImmersive();
      }, DOUBLE_TAP_MS);
    }

    function onStageDoubleTap(pointX, pointY) {
      if (!stageImage()) {
        return;
      }
      freezeZoom();
      if (isZoomed()) {
        resetZoom();
      } else {
        zoomTo(ZOOM_DOUBLE_TAP, pointX, pointY, true);
      }
    }

    // Trackpad pinch and Ctrl or Cmd with the wheel zoom around the pointer. A plain wheel moves an enlarged picture.
    function onStageWheel(event) {
      const z = state.gallery.zoom;
      if (!stageImage() || pageZoomed()) {
        return;
      }
      const zooming = event.ctrlKey || event.metaKey;
      if (!zooming && !isZoomed()) {
        return;
      }
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? window.innerHeight : 1;
      if (!zooming) {
        freezeZoom();
        const geo = zoomGeometry();
        if (geo) {
          const limits = zoomLimits(geo, z.scale);
          z.x = clampTo(z.x - event.deltaX * unit, limits.minX, limits.maxX);
          z.y = clampTo(z.y - event.deltaY * unit, limits.minY, limits.maxY);
          renderZoom();
        }
        return;
      }
      let move = z.wheel;
      if (!move) {
        move = beginZoom();
        if (!move) {
          return;
        }
        z.wheel = move;
      }
      const geo = move.geo;
      if (move.pointX !== event.clientX || move.pointY !== event.clientY) {
        // The spot of the picture under the pointer is the anchor for as long as the pointer rests.
        move.pointX = event.clientX;
        move.pointY = event.clientY;
        move.anchorX = (event.clientX - geo.centreX - z.x) / z.scale;
        move.anchorY = (event.clientY - geo.centreY - z.y) / z.scale;
      }
      const scale = clampTo(z.scale * Math.exp(-clampTo(event.deltaY * unit, -40, 40) * 0.01), move.floor, ZOOM_MAX);
      const barsShown = !z.immersive;
      if (scale > move.rest * ZOOM_SHOWN) {
        hideBarsForZoom(move);
      }
      // The anchor stays under the pointer wherever the picture edges allow it. No black shows inside the stage.
      const limits = zoomLimits(geo, scale);
      const x = clampTo(event.clientX - geo.centreX - move.anchorX * scale, limits.minX, limits.maxX);
      const y = clampTo(event.clientY - geo.centreY - move.anchorY * scale, limits.minY, limits.maxY);
      if (barsShown && z.immersive) {
        // The bars just left and the visible room grew: this one step is eased instead of jumping.
        animateZoom(scale, x, y, false);
      } else {
        z.scale = scale;
        z.x = x;
        z.y = y;
        renderZoom();
      }
      window.clearTimeout(z.wheelTimer);
      z.wheelTimer = window.setTimeout(() => {
        z.wheelTimer = 0;
        z.wheel = null;
        settleZoom(move, move.pointX, move.pointY);
      }, WHEEL_SETTLE_MS);
    }

    // Another picture, or the closed gallery: the zoom is gone at once. Bars hidden by a tap stay hidden
    // from picture to picture, a video always gets them back.
    function resetStageZoom(nextItem) {
      const g = state.gallery;
      const z = g.zoom;
      window.clearTimeout(z.tapTimer);
      window.clearTimeout(z.animTimer);
      window.clearTimeout(z.wheelTimer);
      z.tapTimer = 0;
      z.animTimer = 0;
      z.wheelTimer = 0;
      z.lastTap = null;
      z.gesture = null;
      z.wheel = null;
      const node = g.shownKey ? g.nodes.get(g.shownKey) : null;
      if (node) {
        node.el.classList.remove("is-zooming", "is-gliding");
        node.el.style.transform = "";
      }
      const keep = z.immersive && z.byTap && !g.noteOpen && Boolean(nextItem) && nextItem.kind !== "video";
      z.scale = 1;
      z.x = 0;
      z.y = 0;
      z.immersive = keep;
      z.byTap = keep;
      z.full = keep;
      els.lightbox.classList.toggle("is-full", keep);
      els.lightbox.classList.remove("is-panning");
      els.lightbox.classList.toggle("is-immersive", keep);
      els.lightbox.classList.remove("is-zoomed");
      els.zoomPill.hidden = true;
    }

    /* ----------------------------------------------------------------
     * New conductor sheet: one tap with the defaults, options on demand
     * ---------------------------------------------------------------- */

    function defaultNewForm(options) {
      return {
        agent: options.defaultAgent,
        cwd: options.defaultCwd,
        sessionMode: options.sessions.length > 0 ? "existing" : "new",
        sessionId: options.defaultSessionId,
        sessionName: "",
        windowName: "",
        model: "",
        effort: ""
      };
    }

    function newAgent() {
      const s = state.newSheet;
      return s.options ? s.options.agents.find((agent) => agent.id === s.form.agent) || null : null;
    }

    // A model can bring its own effort levels, otherwise the agent's list applies.
    function newEfforts() {
      const agent = newAgent();
      if (!agent) {
        return [];
      }
      const model = agent.models.find((entry) => entry.slug === state.newSheet.form.model);
      return model && model.efforts.length > 0 ? model.efforts : agent.efforts;
    }

    // Keeps every selection inside what the server offers right now.
    function reconcileNewForm() {
      const s = state.newSheet;
      const options = s.options;
      const form = s.form;
      if (!options) {
        return;
      }
      if (!options.agents.some((agent) => agent.id === form.agent)) {
        form.agent = options.defaultAgent;
      }
      const agent = newAgent();
      if (!agent || !agent.models.some((model) => model.slug === form.model)) {
        form.model = "";
      }
      if (newEfforts().indexOf(form.effort) < 0) {
        form.effort = "";
      }
      if (!options.sessions.some((session) => session.id === form.sessionId)) {
        form.sessionId = options.defaultSessionId;
      }
      if (options.sessions.length === 0) {
        form.sessionMode = "new";
      }
    }

    function updateNewForm(patch) {
      const s = state.newSheet;
      Object.assign(s.form, patch);
      s.touched = true;
      s.picker = "";
      s.error = "";
      reconcileNewForm();
      renderNewSheet();
    }

    function syncInput(input, value) {
      if (input.value !== value) {
        input.value = value;
      }
    }

    function fillChoices(container, entries, selected, className, onPick) {
      const sig = entries
        .map((entry) => [entry.value, entry.label, entry.title || "", entry.disabled ? 1 : 0].join("\u0002"))
        .join("\u0001");
      if (container._sig !== sig) {
        container._sig = sig;
        container.textContent = "";
        for (const entry of entries) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = className;
          btn.dataset.value = entry.value;
          btn.textContent = entry.label;
          btn.disabled = Boolean(entry.disabled);
          if (entry.title) {
            btn.title = entry.title;
          }
          btn.addEventListener("click", () => onPick(entry.value));
          container.appendChild(btn);
        }
      }
      const role = container.getAttribute("role");
      for (const btn of Array.from(container.children)) {
        const on = btn.dataset.value === selected;
        btn.classList.toggle("is-selected", on);
        if (role === "radiogroup") {
          btn.setAttribute("role", "radio");
          btn.setAttribute("aria-checked", String(on));
        } else if (role === "listbox") {
          btn.setAttribute("role", "option");
          btn.setAttribute("aria-selected", String(on));
        } else {
          btn.setAttribute("aria-pressed", String(on));
        }
      }
    }

    // An inline dropdown in the look of the sheet instead of a native select: WebKit reports a CSP error for the
    // internal stylesheet of a select under the strict style-src, and its popup would not follow the theme.
    function renderPicker(name, toggle, valueEl, list, entries, selected, onPick) {
      const open = state.newSheet.picker === name;
      const current = entries.find((entry) => entry.value === selected) || entries[0];
      valueEl.textContent = current ? current.label : "";
      toggle.setAttribute("aria-expanded", String(open));
      list.hidden = !open;
      fillChoices(list, entries, selected, "picker-option", onPick);
    }

    function togglePicker(name, list) {
      const s = state.newSheet;
      s.picker = s.picker === name ? "" : name;
      renderNewSheet();
      if (s.picker) {
        // The opened list is brought fully into view.
        const overflow = list.offsetTop + list.offsetHeight + 10 - (els.newBody.scrollTop + els.newBody.clientHeight);
        if (overflow > 0) {
          els.newBody.scrollTo({ top: els.newBody.scrollTop + overflow, behavior: "smooth" });
        }
      }
    }

    function renderNewSheet() {
      if (els.sheetScrim.hidden) {
        return;
      }
      const s = state.newSheet;
      const options = s.options;
      const form = s.form;
      const agent = newAgent();
      const usable = Boolean(options && agent);

      let statusText = "";
      if (!options) {
        statusText = tr(s.loadError ? "optionsError" : "optionsLoading");
      } else if (!agent) {
        statusText = tr("noAgents");
      }
      els.newStatus.hidden = usable;
      els.newStatusText.textContent = statusText;
      els.newStatusSpinner.hidden = usable || !s.loading;
      els.newRetry.hidden = usable || s.loading;
      els.newSummary.hidden = !usable;
      els.newOptionsToggle.hidden = !usable;
      els.newOptionsToggle.setAttribute("aria-expanded", String(s.optionsOpen));
      els.newFields.hidden = !usable || !s.optionsOpen;
      els.newFields.disabled = s.submitting;
      els.newClose.disabled = s.submitting;

      els.newError.hidden = !s.error;
      els.newError.textContent = s.error;
      els.newStart.disabled = !usable || s.submitting;
      els.newStart.classList.toggle("is-busy", s.submitting);
      els.newStartLabel.textContent = tr(s.submitting ? "startingConductor" : "startConductor");
      if (!usable) {
        return;
      }

      const defaultLabel = tr("optDefault");
      const cwd = form.cwd.trim();
      const shortPath = tildePath(cwd, options.homeDir);
      const folderName = pathBaseName(cwd) || shortPath || defaultLabel;
      const session = options.sessions.find((entry) => entry.id === form.sessionId) || null;
      const model = agent.models.find((entry) => entry.slug === form.model) || null;
      const efforts = newEfforts();

      // The calm summary of what one tap on the start button will do.
      els.newSumAgent.textContent = agent.label;
      els.newSumFolder.textContent = folderName;
      els.newSumPath.textContent = shortPath;
      els.newSumPath.hidden = !shortPath || shortPath === folderName;
      els.newSumSession.textContent = form.sessionMode === "new"
        ? [tr("sessionNew"), form.sessionName.trim()].filter(Boolean).join(": ")
        : (session ? session.label : defaultLabel);
      els.newSumModel.textContent = form.model || form.effort
        ? [model ? model.label : defaultLabel, form.effort || defaultLabel].join(" · ")
        : defaultLabel;

      fillChoices(
        els.newFolderChips,
        options.recent.map((folder) => ({
          value: folder.path,
          label: folder.name,
          title: tildePath(folder.path, options.homeDir)
        })),
        cwd,
        "pill-option",
        (path) => updateNewForm({ cwd: path })
      );
      els.newFolderChips.hidden = options.recent.length === 0;
      syncInput(els.newCwd, form.cwd);

      fillChoices(
        els.newSessionMode,
        [
          { value: "existing", label: tr("sessionExisting"), disabled: options.sessions.length === 0 },
          { value: "new", label: tr("sessionNew") }
        ],
        form.sessionMode,
        "segment",
        (mode) => updateNewForm({ sessionMode: mode })
      );
      const existing = form.sessionMode === "existing";
      els.newSessionExisting.hidden = !existing;
      els.newSessionName.hidden = existing;
      renderPicker(
        "session",
        els.newSessionToggle,
        els.newSessionValue,
        els.newSessionList,
        options.sessions.map((entry) => {
          const tabs = entry.windowCount === null
            ? ""
            : " (" + (entry.windowCount === 1 ? tr("tabsOne") : tr("tabsMany", { n: entry.windowCount })) + ")";
          return { value: entry.id, label: entry.label + tabs };
        }),
        form.sessionId,
        (id) => updateNewForm({ sessionId: id })
      );
      syncInput(els.newSessionName, form.sessionName);
      syncInput(els.newWindowName, form.windowName);

      fillChoices(
        els.newAgentChoices,
        options.agents.map((entry) => ({ value: entry.id, label: entry.label })),
        form.agent,
        "segment",
        (id) => updateNewForm({ agent: id, model: "" })
      );

      // The first entry is always the default with an empty value: the launcher then decides itself.
      const presetModel = agent.models.find((entry) => entry.slug === agent.defaultModel);
      const presetModelName = presetModel ? presetModel.label : agent.defaultModel;
      renderPicker(
        "model",
        els.newModelToggle,
        els.newModelValue,
        els.newModelList,
        [{ value: "", label: defaultLabel + (presetModelName ? " (" + presetModelName + ")" : "") }].concat(
          agent.models.map((entry) => ({ value: entry.slug, label: entry.label }))
        ),
        form.model,
        (slug) => updateNewForm({ model: slug })
      );
      fillChoices(
        els.newEffortChoices,
        [{ value: "", label: defaultLabel + (agent.defaultEffort ? " (" + agent.defaultEffort + ")" : "") }].concat(
          efforts.map((effort) => ({ value: effort, label: effort }))
        ),
        form.effort,
        "pill-option",
        (effort) => updateNewForm({ effort: effort })
      );
    }

    async function fetchNewOptions() {
      const s = state.newSheet;
      const seq = ++s.reqSeq;
      s.loading = true;
      s.loadError = false;
      renderNewSheet();
      try {
        const res = await fetch("/api/new-conductor-options", {
          method: "GET",
          cache: "no-store",
          headers: { Accept: "application/json" }
        });
        if (!res.ok) {
          throw new Error("HTTP " + res.status);
        }
        const options = normalizeConductorOptions(await res.json());
        if (seq !== s.reqSeq) {
          return;
        }
        s.options = options;
        if (!s.submitting) {
          // Untouched defaults follow the fresh answer, own choices stay as far as they still exist.
          if (s.touched) {
            reconcileNewForm();
          } else {
            s.form = defaultNewForm(options);
          }
        }
      } catch (_) {
        if (seq !== s.reqSeq) {
          return;
        }
        s.loadError = true;
      } finally {
        if (seq === s.reqSeq) {
          s.loading = false;
          renderNewSheet();
        }
      }
    }

    function openNewSheet() {
      if (state.overlay) {
        return;
      }
      const s = state.newSheet;
      s.returnFocus = document.activeElement;
      s.error = "";
      s.submitting = false;
      s.optionsOpen = false;
      s.touched = false;
      s.picker = "";
      if (s.options) {
        // The last answer shows at once, a fresh one replaces it in the background.
        s.form = defaultNewForm(s.options);
      }
      els.sheetScrim.hidden = false;
      openOverlay(OVERLAY_NEW);
      renderNewSheet();
      els.newStart.focus({ preventScroll: true });
      fetchNewOptions();
    }

    function hideNewSheet() {
      const s = state.newSheet;
      els.sheetScrim.hidden = true;
      restoreFocus(s.returnFocus);
      s.returnFocus = null;
    }

    function dismissNewSheet() {
      // A running start is never interrupted by a stray tap.
      if (state.overlay === OVERLAY_NEW && !state.newSheet.submitting) {
        dismissOverlay();
      }
    }

    async function startConductor() {
      const s = state.newSheet;
      const agent = newAgent();
      if (s.submitting || !s.options || !agent) {
        return;
      }
      const form = s.form;
      const cwd = form.cwd.trim();
      const windowName = form.windowName.trim();
      // No first prompt on purpose: the new conductor starts empty and is written to in its own chat.
      const body = { agent: agent.id, session_mode: form.sessionMode };
      if (cwd) {
        body.cwd = cwd;
      }
      if (form.sessionMode === "existing") {
        if (form.sessionId) {
          body.session_id = form.sessionId;
        }
      } else if (form.sessionName.trim()) {
        body.session_name = form.sessionName.trim();
      }
      if (windowName) {
        body.window_name = windowName;
      }
      if (form.model) {
        body.model = form.model;
      }
      if (form.effort) {
        body.effort = form.effort;
      }

      s.submitting = true;
      s.error = "";
      renderNewSheet();

      let res = null;
      let payload = null;
      try {
        res = await fetch("/api/conductors", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Requested-With": "ah01-web"
          },
          body: JSON.stringify(body)
        });
        try {
          payload = await res.json();
        } catch (_) {
          payload = null;
        }
      } catch (_) {
        res = null;
      }
      s.submitting = false;

      const windowId = payload && typeof payload.window_id === "string" ? payload.window_id : "";
      if (!res || !res.ok || !windowId) {
        s.error = payload && payload.error ? cleanText(String(payload.error), 240) : tr("startErrorFallback");
        renderNewSheet();
        return;
      }

      const listed = payload.conductor && typeof payload.conductor === "object" && typeof payload.conductor.id === "string"
        ? payload.conductor
        : null;
      const conductorId = listed ? listed.id : windowId;
      if (listed && payload.ready === true) {
        if (!state.conductors.some((item) => item.id === conductorId)) {
          state.conductors = [listed].concat(state.conductors);
          state.conductorsLoaded = true;
        }
      } else {
        // Still booting in Rex: the chat opens in a calm waiting state and polling takes over from there.
        state.starting.set(conductorId, {
          since: Date.now(),
          title: windowName,
          meta: [agent.label, pathBaseName(cwd)].filter(Boolean).join(" · ")
        });
      }

      const top = window.history.state;
      const replace = Boolean(top && top.overlay === OVERLAY_NEW);
      if (state.overlay === OVERLAY_NEW) {
        hideOverlay();
      }
      openConductor(conductorId, replace ? { replaceHistory: true } : { pushHistory: true });
      refreshAll(false);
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
        tryPendingReload();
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
      renderComposerAttachments();
      renderLightbox();
      renderNewSheet();
    }

    // Text that exists only in this page: composer drafts, the note being written and notes whose
    // save the server has not confirmed.
    function collectUnsaved() {
      saveCurrentDraft();
      const drafts = Array.from(state.draftByConductor.entries()).filter((entry) => entry[1]);
      const notes = [];
      state.noteDrafts.forEach((text, key) => {
        const cut = key.indexOf("\u0000");
        notes.push({ windowId: key.slice(0, cut), itemId: key.slice(cut + 1), text: text, open: false });
      });
      const g = state.gallery;
      if (g.session && noteDirty()) {
        notes.push({ windowId: g.session.conductorId, itemId: g.noteTarget.id, text: els.noteInput.value, open: true });
      }
      return { drafts: drafts, notes: notes };
    }

    // True only when the page can be thrown away: nothing is unsaved, or all of it was read back from
    // the session storage. A full or disabled storage answers false, and the reload waits.
    function stashForReload() {
      const work = collectUnsaved();
      if (work.drafts.length === 0 && work.notes.length === 0) {
        return true;
      }
      const value = JSON.stringify(work);
      let stored = false;
      try {
        window.sessionStorage.setItem(DRAFTS_STORAGE_KEY, value);
        stored = window.sessionStorage.getItem(DRAFTS_STORAGE_KEY) === value;
      } catch (_) {
        stored = false;
      }
      return stored;
    }

    function restoreStashed() {
      let stored = null;
      try {
        stored = window.sessionStorage.getItem(DRAFTS_STORAGE_KEY);
      } catch (_) {
        return; // no storage, so nothing was stashed either
      }
      if (!stored) {
        return;
      }
      try {
        window.sessionStorage.removeItem(DRAFTS_STORAGE_KEY);
      } catch (_) {
        // The text below is restored either way.
      }
      let data = null;
      try {
        data = JSON.parse(stored);
      } catch (_) {
        return;
      }
      // An array is the format of the previous app version, which stashed composer drafts only.
      const drafts = Array.isArray(data) ? data : data && Array.isArray(data.drafts) ? data.drafts : [];
      for (const entry of drafts) {
        if (Array.isArray(entry) && typeof entry[0] === "string" && typeof entry[1] === "string") {
          state.draftByConductor.set(entry[0], entry[1]);
        }
      }
      const notes = data && !Array.isArray(data) && Array.isArray(data.notes) ? data.notes : [];
      for (const note of notes) {
        if (!note || typeof note.text !== "string" || !note.windowId || !note.itemId
            || typeof note.windowId !== "string" || typeof note.itemId !== "string") {
          continue;
        }
        state.noteDrafts.set(noteDraftKey(note.windowId, note.itemId), note.text.slice(0, NOTE_MAX_LENGTH));
        if (note.open === true) {
          state.noteResume = { windowId: note.windowId, itemId: note.itemId };
        }
      }
    }

    let swReloading = false;

    // A new app version reloads the page once, but never over text that could not be kept. A postponed
    // reload gets its next chance after sending, saving or closing, or the next time the app is opened.
    function tryPendingReload() {
      if (!state.swPendingReload || swReloading) {
        return;
      }
      const target = state.gallery.noteTarget;
      if (state.sending || state.uploading || (target && target.sent !== null)) {
        return; // a request with this text is on its way; its answer comes back here
      }
      if (hasUnsentAttachments()) {
        return; // chosen pictures live only in this page; the reload waits until they are sent or removed
      }
      if (!stashForReload()) {
        return;
      }
      swReloading = true;
      window.location.reload();
    }

    function registerServiceWorker() {
      if (!("serviceWorker" in navigator)) {
        return;
      }
      // A new app version takes over an open page exactly once. The very first install has no
      // controller yet and must not restart the app.
      const hadController = Boolean(navigator.serviceWorker.controller);
      navigator.serviceWorker.addEventListener("controllerchange", () => {
        if (!hadController) {
          return;
        }
        state.swPendingReload = true;
        tryPendingReload();
      });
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
      if (!els.composerInput.value) {
        tryPendingReload();
      }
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

    // Keep the keyboard where it is: the picker opens from the button, not from the text field.
    els.attachBtn.addEventListener("mousedown", (event) => {
      event.preventDefault();
    });
    els.attachBtn.addEventListener("click", () => {
      if (!els.attachBtn.disabled) {
        els.fileInput.click();
      }
    });
    els.fileInput.addEventListener("change", () => {
      const files = els.fileInput.files ? Array.from(els.fileInput.files) : [];
      // Cleared at once, so the same photo can be chosen again later.
      els.fileInput.value = "";
      if (files.length > 0) {
        addFiles(files);
      }
    });

    [els.fontBtn, els.chatFontBtn].forEach((btn) => {
      btn.addEventListener("click", () => toggleFontPopover(btn));
    });
    els.fontSmaller.addEventListener("click", () => setFontStep(fontStep - 1));
    els.fontLarger.addEventListener("click", () => setFontStep(fontStep + 1));
    els.fontReset.addEventListener("click", () => setFontStep(FONT_DEFAULT_STEP));

    els.galleryBtn.addEventListener("click", () => openGallery(""));
    els.lightboxClose.addEventListener("click", dismissOverlay);
    els.lightboxPrev.addEventListener("click", () => stepGallery(-1));
    els.lightboxNext.addEventListener("click", () => stepGallery(1));
    els.voteUp.addEventListener("click", () => castVote("up"));
    els.voteDown.addEventListener("click", () => castVote("down"));
    els.noteBtn.addEventListener("click", openNoteEditor);
    els.notePreview.addEventListener("click", openNoteEditor);
    els.noteCancel.addEventListener("click", () => closeNoteEditor(false));
    els.finishBtn.addEventListener("click", finishReview);

    els.noteForm.addEventListener("submit", (event) => {
      event.preventDefault();
      closeNoteEditor(true);
    });

    els.noteInput.addEventListener("input", () => {
      updateNoteCounter();
      resizeNoteInput();
    });

    els.noteInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        closeNoteEditor(true);
      }
    });

    els.noteInput.addEventListener("focus", scheduleViewportSync);
    els.noteInput.addEventListener("blur", scheduleViewportSync);

    els.zoomPill.addEventListener("click", resetZoom);
    els.lightboxStage.addEventListener("pointerdown", onStagePointerDown);
    els.lightboxStage.addEventListener("pointermove", onStagePointerMove);
    els.lightboxStage.addEventListener("pointerup", onStagePointerEnd);
    els.lightboxStage.addEventListener("pointercancel", onStagePointerEnd);
    els.lightboxStage.addEventListener("wheel", onStageWheel, { passive: false });

    els.newConductorBtn.addEventListener("click", openNewSheet);
    els.emptyNewBtn.addEventListener("click", openNewSheet);
    els.newClose.addEventListener("click", dismissNewSheet);
    els.newRetry.addEventListener("click", fetchNewOptions);
    els.newStart.addEventListener("click", startConductor);

    els.sheetScrim.addEventListener("click", (event) => {
      if (event.target === els.sheetScrim) {
        dismissNewSheet();
      }
    });

    els.newOptionsToggle.addEventListener("click", () => {
      const s = state.newSheet;
      s.optionsOpen = !s.optionsOpen;
      renderNewSheet();
      if (s.optionsOpen) {
        // The opened options move up so all of them are in view.
        els.newBody.scrollTo({ top: els.newOptionsToggle.offsetTop - 4, behavior: "smooth" });
      }
    });

    els.newCwd.addEventListener("input", () => updateNewForm({ cwd: els.newCwd.value }));
    els.newSessionName.addEventListener("input", () => updateNewForm({ sessionName: els.newSessionName.value }));
    els.newWindowName.addEventListener("input", () => updateNewForm({ windowName: els.newWindowName.value }));
    els.newSessionToggle.addEventListener("click", () => togglePicker("session", els.newSessionList));
    els.newModelToggle.addEventListener("click", () => togglePicker("model", els.newModelList));

    // "Done" on the phone keyboard closes it. Starting stays a deliberate tap on the button.
    [els.newCwd, els.newSessionName, els.newWindowName].forEach((input) => {
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          input.blur();
        }
      });
    });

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
      if (state.overlay === OVERLAY_GALLERY) {
        const tag = event.target && event.target.tagName;
        if (event.key === "Escape") {
          event.preventDefault();
          if (state.gallery.noteOpen) {
            closeNoteEditor(false);
          } else {
            dismissOverlay();
          }
        } else if (tag !== "TEXTAREA" && tag !== "INPUT" && tag !== "VIDEO") {
          if (event.key === "ArrowLeft") {
            event.preventDefault();
            stepGallery(-1);
          } else if (event.key === "ArrowRight") {
            event.preventDefault();
            stepGallery(1);
          } else if (!event.ctrlKey && !event.metaKey && !event.altKey && stageImage()) {
            // Plus and minus zoom the picture, zero fits it again. With Ctrl or Cmd they stay browser shortcuts.
            if (event.key === "+" || event.key === "=") {
              event.preventDefault();
              stepZoom(1);
            } else if (event.key === "-") {
              event.preventDefault();
              stepZoom(-1);
            } else if (event.key === "0" && isZoomed()) {
              event.preventDefault();
              resetZoom();
            }
          }
        }
        return;
      }
      if (state.overlay === OVERLAY_NEW) {
        if (event.key === "Escape") {
          event.preventDefault();
          dismissNewSheet();
        }
        return;
      }
      if (event.key === "Escape" && state.fontTrigger) {
        closeFontPopover(true);
      }
    });

    window.addEventListener("popstate", () => {
      // The entry of an overlay that was closed through its own controls is consumed silently.
      if (state.skipPop > 0) {
        state.skipPop -= 1;
        return;
      }
      if (state.overlay) {
        hideOverlay();
        return;
      }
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
      const stageObserver = new ResizeObserver(onStageResize);
      stageObserver.observe(els.lightboxStage);
      stageObserver.observe(els.lightboxTop);
      stageObserver.observe(els.lightboxBottom);
    }

    applyStaticTranslations();
    updateThemeLabel();
    restoreStashed();
    registerServiceWorker();

    const initialId = parseHashConductorId();
    if (initialId) {
      openConductor(initialId, { pushHistory: false });
      if (state.noteResume && state.noteResume.windowId === initialId) {
        openGallery(state.noteResume.itemId);
      }
    } else {
      applyViewState();
    }
    state.noteResume = null;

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
