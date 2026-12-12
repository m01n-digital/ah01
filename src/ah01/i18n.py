"""Message translation. The source strings are English, German comes from the catalogs in ah01.lang.

    from .i18n import t
    t("Worker {name!r} is already running as {block}.", name=name, block=block)

The English string is the lookup key and the fallback: a message without a German entry is shown in
English. Placeholders use str.format syntax and are filled after the lookup.

Language: AH01_LANG (set by --lang), otherwise `language` in config.toml, otherwise English.
JSON keys and protocol markers are never translated, only text meant for people.
"""
import contextlib
import importlib
import os
import pkgutil

LANGUAGES = ("en", "de")
DEFAULT_LANGUAGE = "en"

_catalogs = {}
_override = None


def normalize(value):
    """'de', 'DE', 'de_DE.UTF-8', 'german' -> 'de'. Anything unknown -> None."""
    text = str(value or "").strip().lower()
    if text in ("german", "deutsch"):
        return "de"
    if text in ("english", "englisch"):
        return "en"
    code = text.replace("-", "_").split("_")[0].split(".")[0]
    return code if code in LANGUAGES else None


def set_language(lang):
    """Fixes the language for this process (used by --lang). None removes the override."""
    global _override
    _override = normalize(lang) if lang else None


@contextlib.contextmanager
def using_language(lang):
    """Render a document in its own language without changing the caller's preference."""
    previous = _override
    set_language(lang)
    try:
        yield
    finally:
        set_language(previous)


def language(env=None):
    if _override:
        return _override
    env = os.environ if env is None else env
    explicit = normalize(env.get("AH01_LANG"))
    if explicit:
        return explicit
    try:
        from . import config
        return config.load(env).language
    except Exception:  # a broken config never breaks a message
        return DEFAULT_LANGUAGE


def catalog(lang):
    """All messages of a language: the merged MESSAGES dicts of ah01.lang.<lang>_*."""
    if lang not in _catalogs:
        merged = {}
        if lang != "en":
            from . import lang as package
            for info in pkgutil.iter_modules(package.__path__):
                if info.name.startswith(lang + "_"):
                    module = importlib.import_module(f"{package.__name__}.{info.name}")
                    merged.update(getattr(module, "MESSAGES", {}))
        _catalogs[lang] = merged
    return _catalogs[lang]


def t(message, /, **values):
    """Translates `message` into the active language and fills its placeholders. The message itself is
    positional only, so a placeholder may carry any name, also {message}."""
    lang = language()
    text = catalog(lang).get(message, message) if lang != "en" else message
    return text.format(**values) if values else text
