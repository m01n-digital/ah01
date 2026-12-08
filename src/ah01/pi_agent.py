"""Pi (https://pi.dev) as an optional worker: the models it knows and the model ah01 hands to it.

Read only, and only models.json in Pi's agent folder ($PI_CODING_AGENT_DIR, otherwise ~/.pi/agent).
auth.json next to it is never opened. Of models.json only plain facts of a model are kept (provider, id,
name, context window, output limit, reasoning, input kinds): keys, headers and addresses of a provider
are never read into a result, so nothing of them can reach a report, a cache or the bus.

ah01 always starts Pi with an explicit provider: `--provider <provider> --model <id>`. A model given as
"provider/id" is split at its first slash (an id may hold further slashes, "mlx/org/model"). A model
without a provider must be unique among the models of models.json; otherwise the spawn stops with a
clear message instead of letting Pi (or a wrapper around it) pick something on its own.
"""
import json
import os
import stat
import unicodedata

from .i18n import t

MODELS_FILE = "models.json"
MODELS_MAX_BYTES = 1024 * 1024
TEXT_MAX = 200
NAME_MAX = 120
# What Pi's --thinking accepts of ah01's levels. ultra does not exist there and becomes max.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
INPUTS = ("text", "image")
# Never through a link: models.json that is a symlink (to auth.json, say) is refused, not followed.
OPEN_FLAGS = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)


def agent_dir(env=None):
    """Pi's agent folder: $PI_CODING_AGENT_DIR, otherwise ~/.pi/agent."""
    env = os.environ if env is None else env
    home = env.get("HOME") or os.path.expanduser("~")
    explicit = (env.get("PI_CODING_AGENT_DIR") or "").strip()
    if explicit:
        if explicit == "~" or explicit.startswith("~/"):
            explicit = home + explicit[1:]
        return os.path.abspath(explicit)
    return os.path.join(home, ".pi", "agent")


def models_path(env=None):
    return os.path.join(agent_dir(env), MODELS_FILE)


def plain(value, limit=TEXT_MAX):
    """A provider or model id as text: one word without control or format characters that does not
    start with a dash (it is passed as the value of an option). Otherwise None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if (not text or len(text) > limit or text.startswith("-") or any(char.isspace() for char in text)
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in text)):
        return None
    return text


def _name(value, fallback):
    if not isinstance(value, str):
        return fallback
    text = " ".join("".join(char if char.isprintable() else " " for char in value).split())[:NAME_MAX]
    return text or fallback


def _count(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _model(provider, raw):
    """The plain facts of one model entry, or None. Only the named fields are looked at."""
    if not isinstance(raw, dict):
        return None
    model_id = plain(raw.get("id"))
    if model_id is None:
        return None
    reasoning = raw.get("reasoning")
    inputs = raw.get("input")
    return {"provider": provider, "id": model_id, "slug": f"{provider}/{model_id}",
            "display_name": _name(raw.get("name"), model_id),
            "context_window": _count(raw.get("contextWindow")), "max_tokens": _count(raw.get("maxTokens")),
            "reasoning": reasoning if isinstance(reasoning, bool) else None,
            "input": [kind for kind in inputs if kind in INPUTS] if isinstance(inputs, list) else None}


def read_models(env=None):
    """(models, problem). models is a list of model dicts (see _model), in the order of the file;
    problem is "" (read), "missing", "unreadable" or "invalid". Never raises.

    The file is only read as a regular file of at most MODELS_MAX_BYTES, opened without blocking and
    without following a link: a FIFO or a device in its place is refused instead of waited for, and a
    symlink is refused (ELOOP) without its target ever being opened."""
    path = models_path(env)
    try:
        fd = os.open(path, OPEN_FLAGS)
    except FileNotFoundError:
        return [], "missing"
    except OSError:   # ELOOP for a symlink, EACCES, ...: nothing of the file is read
        return [], "unreadable"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MODELS_MAX_BYTES:
            return [], "unreadable"
        data = os.read(fd, MODELS_MAX_BYTES + 1)
    except OSError:
        return [], "unreadable"
    finally:
        os.close(fd)
    if len(data) > MODELS_MAX_BYTES:
        return [], "unreadable"
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return [], "invalid"
    providers = parsed.get("providers") if isinstance(parsed, dict) else None
    if not isinstance(providers, dict):
        return [], "invalid"
    models = []
    for key, provider in providers.items():
        name = plain(key)
        entries = provider.get("models") if isinstance(provider, dict) else None
        if name is None or "/" in name or not isinstance(entries, list):
            continue
        models += [model for model in (_model(name, raw) for raw in entries) if model]
    return models, ""


def resolve(model, models, path=""):
    """(provider, model id) for a model as ah01 got it. Raises ValueError with a message for the user.

    "provider/id" is split at the first slash and passed on as it is: a built-in provider of Pi has
    models that models.json does not list. A bare id must name exactly one provider in models.json."""
    text = plain(model)
    if text is None:
        raise ValueError(t("{model!r} is no Pi model name. Name it as provider/model, e.g. ollama/qwen3:32b.",
                           model=model))
    provider, slash, model_id = text.partition("/")
    if slash:
        if not provider or not model_id:
            raise ValueError(t("{model!r} is no Pi model name. Name it as provider/model, e.g. ollama/qwen3:32b.",
                               model=model))
        return provider, model_id
    providers = sorted({entry["provider"] for entry in models if entry["id"] == text})
    if len(providers) == 1:
        return providers[0], text
    where = path or MODELS_FILE
    if providers:
        raise ValueError(t("The Pi model {model!r} is in several providers of {path} ({providers}). Name it as "
                           "provider/model.", model=text, path=where, providers=", ".join(providers)))
    raise ValueError(t("The Pi model {model!r} names no provider and is not in {path}. Name it as provider/model, "
                       "e.g. ollama/{model}.", model=text, path=where))


def context_window(provider, model_id, models):
    """The context window of a model as models.json states it, or None (never a default or a guess)."""
    return next((entry["context_window"] for entry in models
                 if entry["provider"] == provider and entry["id"] == model_id), None)


def thinking(effort):
    """Pi's --thinking level for an ah01 effort: ultra becomes max, nothing stays nothing."""
    if not effort:
        return None
    return "max" if effort == "ultra" else effort


_WINDOWS = {}


def models_mark(env=None):
    """(size, mtime) of models.json as lstat sees it, or None: changes when the file does."""
    try:
        info = os.lstat(models_path(env))
    except OSError:
        return None
    return info.st_size, info.st_mtime_ns


def window_for(slug, env=None):
    """The context window of a model given as "provider/id" from models.json, or None. The models are read
    again only when the file changed (see models_mark)."""
    provider, slash, model_id = (slug or "").partition("/")
    if not slash:
        return None
    path, mark = models_path(env), models_mark(env)
    cached = _WINDOWS.get(path)
    if cached is None or cached[0] != mark:
        cached = (mark, read_models(env)[0])
        _WINDOWS.clear()
        _WINDOWS[path] = cached
    return context_window(provider, model_id, cached[1])
