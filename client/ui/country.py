"""What the company's country calls things (GCT or VAT, TRN or TIN, its tax office),
and its payroll pack, fetched once per company and kept on the API client."""

from __future__ import annotations

from client.api_client import ApiClient, ApiError

JAMAICA = {"code": "JM", "name": "Jamaica", "currency": "JMD", "tax_word": "GCT", "tax_name": "General Consumption Tax",
           "authority": "TAJ", "authority_name": "Tax Administration Jamaica", "tax_id": "TRN",
           "tax_id_hint": "123-456-789", "social_id": "NIS number", "portal": "RAIS eServices",
           "vat_categories": False, "returns": [], "payroll": {}, "can_change": False, "choices": []}


_last: dict = dict(JAMAICA)  # the company signed in to most recently, for screens without an API client


def profile(api=None, refresh: bool = False) -> dict:
    global _last
    if api is None:
        return _last
    key = getattr(api, "company_id", "main")
    cache = getattr(api, "_country_cache", None)
    if cache is None:
        cache = {}
        try:
            setattr(api, "_country_cache", cache)
        except AttributeError:
            pass
    if refresh or key not in cache:
        try:
            cache[key] = api.get("/api/country")
        except (ApiError, AttributeError, TypeError):
            return dict(JAMAICA)
    _last = cache[key]
    return cache[key]


def tax_word(api=None) -> str:
    return profile(api).get("tax_word", "GCT")


def tax_id(api=None) -> str:
    return profile(api).get("tax_id", "TRN")


def say(api, text: str) -> str:
    """Jamaican wording -> the company's country's."""
    p = profile(api)
    if p.get("code", "JM") == "JM":
        return text
    return (text.replace("GCT", p["tax_word"]).replace("TAJ", p["authority"]).replace("TRN", p["tax_id"]))


def w(text: str) -> str:
    """say() for the company signed in to now."""
    return say(None, text)
