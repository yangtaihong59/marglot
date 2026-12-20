"""语言档案：钩子 lang.profile 由内置插件提供 zh/en/es，核心只合并、不认语言名。"""

from marglot import langs
from marglot.ext.lang_profiles import LANG_PROFILES


class Host:
    def __init__(self, providers):
        self.providers = providers

    def hooks(self, name):
        return self.providers if name == "lang.profile" else []


def provider():
    from marglot.ext import lang_profiles
    return lambda: {c: dict(p) for c, p in lang_profiles.PROFILES.items()}


def test_builtin_profiles_cover_zh_en_es():
    from marglot.ext import lang_profiles
    assert {"zh", "en", "es"} <= set(lang_profiles.PROFILES)
    assert LANG_PROFILES.name == "lang-profiles"


def test_profiles_merge_and_fallback():
    host = Host([provider(), lambda: {"es": {"native": "Español!"}}])
    merged = langs.profiles(host, ["zh", "es", "fr"])
    assert merged["es"]["native"] == "Español!"
    assert merged["fr"] == langs.minimal("fr")
    front = langs.frontend(merged)
    assert set(front["zh"]) <= set(langs.FRONTEND_FIELDS)
    assert langs.profiles(None, ["xx"])["xx"]["name"] == "xx"
