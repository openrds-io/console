"""Translated text. Each request is shown in one language: the visitor's `lang` cookie (set from
the Language menu), else their browser's Accept-Language, else LANGUAGE in instance/config.py (the installer's
default, "en" unless it says otherwise). The English is
the text in the code, so "en" needs no translation file.

Templates use {{ _("...") }} and {% trans %}; Python uses `from .i18n import _`. Translations live in
app/translations/<lang>/LC_MESSAGES/messages.po (and the compiled .mo); babel.cfg says how to update them."""
import gettext
import pathlib
import re

from flask import Blueprint, abort, current_app, g, has_request_context, redirect, request

DIR = pathlib.Path(__file__).parent / "translations"
# The Language menu: every language the console has, each named in itself.
LANGUAGES = {"en": "English", "cs": "Čeština", "de": "Deutsch", "es": "Español", "fr": "Français",
             "id": "Bahasa Indonesia", "it": "Italiano", "ja": "日本語", "ko": "한국어", "pl": "Polski",
             "pt_BR": "Português (Brasil)", "ru": "Русский", "sv": "Svenska", "sw": "Kiswahili",
             "zh_Hans_CN": "简体中文", "zh_Hant_TW": "繁體中文"}
# A browser's language tag (lower case, "-") -> ours, where the first part alone isn't enough.
_TAGS = {"zh": "zh_Hans_CN", "zh-cn": "zh_Hans_CN", "zh-sg": "zh_Hans_CN", "zh-hans": "zh_Hans_CN",
         "zh-tw": "zh_Hant_TW", "zh-hk": "zh_Hant_TW", "zh-mo": "zh_Hant_TW", "zh-hant": "zh_Hant_TW", "pt": "pt_BR"}
_t = gettext.NullTranslations()   # the installed language's: outside a request, and when a request names none
_loaded = {}                       # code -> its translations, read once at start


def current():
    """The translations this request is shown in (outside a request: the installed language's)."""
    return g.get("translations", _t) if has_request_context() else _t


def current_language():
    return g.get("lang") if has_request_context() and g.get("lang") else current_app.config["LANGUAGE"]


def _(text):
    return current().gettext(text)


def ngettext(one, many, n):
    return current().ngettext(one, many, n)


def _from_browser(accept):
    """The best of our languages in an Accept-Language header ("fr-CA,en;q=0.5"), or None."""
    wanted = []
    for i, part in enumerate((accept or "")[:1000].split(",")):
        tag, _sep, params = part.partition(";")
        tag, params = tag.strip().lower(), params.strip().replace(" ", "")
        q = re.fullmatch(r"q=(0(\.\d{0,3})?|1(\.0{0,3})?)", params) if params else None
        q = float(q.group(1)) if q else (1.0 if not params else 0)
        if q > 0 and re.fullmatch(r"[a-z]{1,8}(-[a-z0-9]{1,8})*", tag):
            wanted.append((-q, i, tag))
    for _q, _i, tag in sorted(wanted):
        parts = tag.split("-")
        for key in ("-".join(parts[:2]), parts[0]):
            code = _TAGS.get(key, key)
            if code in LANGUAGES:
                return code
    return None


def pick(cookie, accept, default):
    """This request's language: the `lang` cookie if it names one of ours, else the browser's, else `default`."""
    if cookie in LANGUAGES:
        return cookie
    return _from_browser(accept) or default


def N_(text):
    """Marks text for translation where it's defined (a table loaded with the module); `_()` translates it where
    it's shown."""
    return text


def js_text():
    """The words app.js and console.js show, translated; base.html hands them to the scripts."""
    return {"Copied": _("Copied"), "Just now": _("Just now"), "Yesterday": _("Yesterday"),
            "%(n)s min ago": _("%(n)s min ago"), "%(n)s hr ago": _("%(n)s hr ago"),
            "Now": _("Now"), "In under a minute": _("In under a minute"), "In %(n)s min": _("In %(n)s min"),
            "Tomorrow, %(time)s": _("Tomorrow, %(time)s"),
            "%(time)s your time": _("%(time)s your time"), "%(value)s at %(time)s": _("%(value)s at %(time)s"),
            "Connecting…": _("Connecting…"), "Connected": _("Connected"), "Session ended": _("Session ended"),
            "Couldn't connect": _("Couldn't connect"), "Disconnected": _("Disconnected"),
            "[session ended]": _("[session ended]"), "[disconnected]": _("[disconnected]"),
            "Following": _("Following"), "Stop following": _("Stop following"), "Follow": _("Follow"),
            "Reconnect": _("Reconnect"), "The log ended.": _("The log ended."),
            "The connection ended.": _("The connection ended.")}


def extract(fileobj, keywords, comment_tags, options):
    """pybabel's extractor for this file (babel.cfg): its own strings, then openrds-api's messages (openrds/
    messages.py), each with its code as a comment for translators. The console shows those by code (rds.api_text)."""
    import re
    from babel.messages.extract import extract_python
    from openrds.messages import MESSAGES
    yield from extract_python(fileobj, keywords, comment_tags, options)
    for code, text in MESSAGES.items():
        if not re.fullmatch(r"\{\w+\}", text):   # just a value ("{detail}"): nothing to translate
            yield 0, None, text, [code]


def use(app, translations):
    """Show `translations` where a request names no language of its own (the installed language; tests use it too)."""
    global _t
    _t = translations


def _choose():
    default = current_app.config["LANGUAGE"]
    g.lang = pick(request.cookies.get("lang"), request.headers.get("Accept-Language"), default)
    g.translations = _t if g.lang == default else _loaded.get(g.lang, _t)


bp = Blueprint("language", __name__)
COOKIE_SECONDS = 365 * 24 * 3600


@bp.post("/language")
def choose():
    """The Language menu: remember the visitor's choice in the `lang` cookie, then back to the page they were on."""
    from .auth import _safe_next   # auth imports this module
    lang = request.form.get("lang", "")
    if lang not in LANGUAGES:
        abort(400)
    resp = redirect(_safe_next(request.form.get("next", "")))
    resp.set_cookie("lang", lang, max_age=COOKIE_SECONDS, samesite="Lax", httponly=True,
                    secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")))
    return resp


def _here():
    """Where the Language menu comes back to: this page; or, for a page that answered a POST (a wrong password, a
    form with errors), the page the form was on, as the Referer says if it's this site's (else home)."""
    from urllib.parse import urlsplit
    if request.method == "GET":
        return request.full_path if request.query_string else request.path
    ref = urlsplit(request.referrer or "")
    if ref.netloc != request.host or not ref.path.startswith("/"):
        return ""
    return ref.path + ("?" + ref.query if ref.query else "")


def _vary(resp):
    resp.vary.add("Cookie")
    resp.vary.add("Accept-Language")
    return resp


def init(app):
    global _loaded
    lang = app.config.setdefault("LANGUAGE", "en")
    _loaded = {code: gettext.translation("messages", DIR, [code], fallback=True) for code in LANGUAGES}
    _loaded["en"] = gettext.NullTranslations()
    try:
        t = gettext.translation("messages", DIR, [lang])
    except OSError:
        if lang != "en":
            app.logger.warning("No translation for LANGUAGE = %r: showing English", lang)
        t = gettext.NullTranslations()
    app.jinja_env.add_extension("jinja2.ext.i18n")
    app.jinja_env.install_gettext_callables(lambda s: current().gettext(s),
                                            lambda s, p, n: current().ngettext(s, p, n), newstyle=True)
    use(app, t)
    app.before_request(_choose)
    app.after_request(_vary)
    app.context_processor(lambda: {"language": current_language().replace("_", "-"),   # pgAdmin's codes (pt_BR, zh_Hans_CN) -> BCP 47
                                   "lang_code": current_language(), "languages": LANGUAGES, "lang_next": _here(), "js_text": js_text()})
