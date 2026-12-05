"""Translated text. The installer sets LANGUAGE in instance/config.py ("en" unless it says
otherwise); the console never chooses. The English is the text in the code, so "en" needs no translation file.

Templates use {{ _("...") }} and {% trans %}; Python uses `from .i18n import _`. Translations live in
app/translations/<lang>/LC_MESSAGES/messages.po (and the compiled .mo); babel.cfg says how to update them."""
import gettext
import pathlib

DIR = pathlib.Path(__file__).parent / "translations"
_t = gettext.NullTranslations()


def _(text):
    return _t.gettext(text)


def ngettext(one, many, n):
    return _t.ngettext(one, many, n)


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
    """Show `translations` in `app` (one language per process)."""
    global _t
    _t = translations
    app.jinja_env.install_gettext_translations(translations, newstyle=True)


def init(app):
    lang = app.config.setdefault("LANGUAGE", "en")
    try:
        t = gettext.translation("messages", DIR, [lang])
    except OSError:
        if lang != "en":
            app.logger.warning("No translation for LANGUAGE = %r: showing English", lang)
        t = gettext.NullTranslations()
    app.jinja_env.add_extension("jinja2.ext.i18n")
    use(app, t)
    app.context_processor(lambda: {"language": app.config["LANGUAGE"].replace("_", "-"),   # pgAdmin's codes (pt_BR, zh_Hans_CN) -> BCP 47
                                   "js_text": js_text()})
