"""In-memory wiki compilation. No state persists beyond the Markdown files."""
import datetime
import difflib
import json
import math
import re
from collections import Counter, defaultdict, deque

from .i18n import t
from .memory_model import FOLDERS, SecretError, VaultError, digest, find_secret, key, parse_page


def safe_path(path):
    stem = path.rstrip("/")
    if stem.casefold().endswith(".md"):
        stem = stem[:-3]
    return path if path.isprintable() and not find_secret(path, stem) else "…"


def invalid_page(path, error):
    return t("Invalid page {path}: {error}", path=safe_path(path), error=error)


def tokens(text):
    return re.findall(r"[^\W_]+", key(text))


def card(page, compact=False):
    data = {"name": page.name, "type": page.meta["type"], "status": page.meta["status"]}
    if not compact:
        data.update(page.meta, title=page.title, path=page.path, revision=page.revision)
    return data


def similar(left, right):
    def close(a, b):
        a, b = key(a), key(b)
        if a == b:
            return True
        if min(len(a), len(b)) < 8:
            return False
        x, y = set(tokens(a)), set(tokens(b))
        if x and len(x & y) / len(x | y) >= .85:
            return True
        matcher = difflib.SequenceMatcher(None, a, b)
        return matcher.quick_ratio() >= .91 and matcher.ratio() >= .91

    return close(left.meta["summary"], right.meta["summary"]) or any(
        close(a, b) for a in left.names for b in right.names)


def _edge(page, link):
    return dict(name=page.name, path=page.path, relation=link.relation,
                context=link.context, anchor=link.anchor)


class Snapshot:
    def __init__(self, files, lang, skipped=None):
        self.lang = lang
        self.pages = {}
        self.names = {}
        self.outgoing = defaultdict(list)
        self.incoming = defaultdict(list)
        self.skipped = dict(skipped or {})
        self._recoverable = {}
        self.ambiguous = set()
        self.errors = list(self.skipped.values())
        for path in sorted(files, key=key):
            try:
                page = parse_page(path, files[path], lang)
            except VaultError as exc:
                self.skipped[path] = invalid_page(path, exc)
                self.errors.append(self.skipped[path])
                if not isinstance(exc, SecretError) and "\x00" not in files[path]:
                    self._recoverable[path] = files[path]
                continue
            self.pages[path] = page
            for name in {*map(key, page.names), key(path[:-3])}:
                if name in self.names:
                    self.ambiguous.add(name)
                    self.errors.append(t("Ambiguous name, title or alias on {path}.", path=path))
                self.names[name] = page

        for page in self.pages.values():
            for link in page.links:
                target = self.resolve(page, link)
                if (not target or link.anchor and sum(key(h.title) == key(link.anchor) for h in target.headings) != 1
                        or link.relation == "superseded_by" and target is page):
                    self.errors.append(t("Broken link or heading in {path}.", path=page.path))
                    continue
                self.outgoing[page.path].append(_edge(target, link))
                self.incoming[target.path].append(_edge(page, link))

    def require_complete(self):
        if self.skipped:
            raise VaultError("\n".join(self.skipped.values()))

    def validate(self):
        if self.errors:
            raise VaultError("\n".join(self.errors))
        return self

    def resolve(self, page, link):
        if not link.target:
            return page
        target = key(link.target).removesuffix(".md")
        dest = None if target in self.ambiguous else self.names.get(target)
        if dest and (target in (key(dest.name), key(dest.path[:-3])) or link.relation == "superseded_by"):
            return dest
        return None

    def lookup(self, name, *, raw=False):
        target = key(name).removesuffix(".md")
        if target in self.ambiguous:
            raise VaultError(t("Ambiguous page name. Use the relative path."))
        page = self.names.get(target)
        if page:
            return page.text if raw else page

        # Only match names discovered during the scan. Never open a user-supplied path.
        matches = [p for p in self.skipped if p.casefold().endswith(".md")
                   and target in (key(p[:-3]), key(p[:-3].split("/")[-1]))]
        if not matches:
            raise VaultError(t("Page not found."))
        if len(matches) > 1:
            raise VaultError(t("Ambiguous page name. Use the relative path."))
        path = matches[0]
        if raw and path in self._recoverable:
            return self._recoverable[path]
        raise VaultError(self.skipped[path])

    def links(self, page):
        return dict(card(page), outgoing=self.outgoing[page.path], backlinks=self.incoming[page.path])

    def warnings(self):
        for page in self.pages.values():
            if not self.incoming[page.path] and not self.outgoing[page.path]:
                yield t("Isolated page: {path}", path=page.path)

    def neighbors(self, path):
        for direction, edges in (("out", self.outgoing), ("in", self.incoming)):
            for edge in edges[path]:
                yield dict(edge, direction=direction, source=self.pages[path].name)

    def select(self, kind=None, status=None, project=None, since=None, show_all=False, search=False):
        scope = None
        if project:
            root = self.lookup(project)
            if root.meta["type"] != "project":
                raise VaultError(t("The project filter requires a project page."))
            scope = {root.path, *(e["path"] for e in self.neighbors(root.path))}
        hidden = {"archived"} if search else {"archived", "superseded"}
        return [page for page in self.pages.values()
                if (not kind or page.meta["type"] == kind)
                and (page.meta["status"] == status if status else show_all or page.meta["status"] not in hidden)
                and (not since or page.meta["updated"] >= since)
                and (scope is None or page.path in scope)]

    def search(self, query, depth=0, limit=10, **filters):
        candidates = self.select(search=True, **filters)
        ranked = rank(candidates, query)
        hits = ranked[:limit]
        queue = deque((hit["path"], 0) for hit in hits)
        seen = {path for path, _ in queue}
        allowed = {p.path for p in candidates}
        related = []
        while queue and len(related) < limit:
            path, distance = queue.popleft()
            if distance >= depth:
                continue
            for edge in self.neighbors(path):
                dest = edge["path"]
                if dest in seen or dest not in allowed:
                    continue
                seen.add(dest)
                related.append(dict(edge, depth=distance + 1))
                queue.append((dest, distance + 1))
                if len(related) >= limit:
                    break
        return dict(total=len(ranked), returned=len(hits), results=hits, related=related)

    def index(self, pages=None, compact=False):
        lines = ["# Index", ""]
        pages = self.select() if pages is None else pages
        for kind, folder in FOLDERS[self.lang].items():
            lines.extend(["## " + folder, ""])
            for p in sorted((p for p in pages if p.meta["type"] == kind), key=lambda p: key(p.name)):
                row = f"`{p.name}` · {kind} · {p.meta['status']}"
                if not compact:
                    if p.title != p.name:
                        row += " · " + _escape(p.title)
                    targets = sorted({e["name"] for e in self.outgoing[p.path]}, key=key)
                    names = ", ".join(f"`{name}`" for name in targets[:3]) or "0"
                    if len(targets) > 3:
                        names += f" +{len(targets)-3}"
                    count = len({e["path"] for e in self.incoming[p.path]})
                    row += f" · {p.meta['updated']} · {_escape(p.meta['summary'])} · → {names} · ← {count}"
                lines.append("- " + row)
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def render(self):
        pairs = sorted((p.path, p.revision) for p in self.pages.values())
        source = digest(json.dumps(pairs, ensure_ascii=False, separators=(",", ":")).encode())
        body = self.index()
        return f"<!-- ah01:index v=1 source={source} body={digest(body.encode())} -->\n" + body


def _escape(text):
    return re.sub(r"([\\`*_<>\[\]])", r"\\\1", text)


def fields(page):
    return ((" ".join((page.name, page.title)), 10),
            (" ".join(page.meta.get("aliases", [])), 7),
            (page.meta["summary"], 5),
            (" ".join([h.title for h in page.headings[1:]] + [e.context for e in page.links if e.relation]), 3),
            (page.prose, 1))


def rank(pages, query):
    """BM25 per field. Document frequency counts a page only once per term."""
    terms = list(dict.fromkeys(tokens(query)))
    if not terms:
        raise VaultError(t("Enter at least one search term."))
    docs, df, lengths, populated = [], Counter(), Counter(), Counter()
    for page in pages:
        matches = defaultdict(list)
        for text, weight in fields(page):
            counts = Counter(tokens(text))
            length = sum(counts.values())
            if not length:
                continue
            populated[weight] += 1
            lengths[weight] += length
            for term in terms:
                tf = counts[term]
                if not tf and len(term) >= 3:
                    tf = .45 * sum(count for word, count in counts.items() if term in word)
                if tf:
                    matches[term].append((weight, tf, length, text))
        docs.append((page, matches))
        df.update(matches.keys())
    ranked = []
    for page, matches in docs:
        exact = key(query) in map(key, page.names)
        if not exact and len(matches) < math.ceil(len(terms) / 2):
            continue
        score, best, snippet = 0, 0, ""
        for term, occurrences in matches.items():
            idf = math.log(1 + (len(pages) - df[term] + .5) / (df[term] + .5))
            top = 0
            for weight, tf, length, text in occurrences:
                avg = lengths[weight] / populated[weight]
                value = weight * idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * length / avg))
                top = max(top, value)
                if value > best:
                    best = value
                    at = max(0, key(text).find(term) - 60)
                    snippet = text[at:at+180]
            score += top
        if page.meta["status"] == "superseded":
            score *= .25
        order = (-int(exact), -len(matches), -score,
                 -datetime.date.fromisoformat(page.meta["updated"]).toordinal(), key(page.name))
        ranked.append((order, dict(card(page), score=round(score, 6), snippet=snippet)))
    return [hit for _, hit in sorted(ranked, key=lambda pair: pair[0])]
