"""Country packs: each country's payroll rules (Jamaica, Trinidad and Tobago,
Barbados and Guyana), and its profile (server/countries/profile.py)."""

PACKS = {"JM": ("server.countries.jm", "JamaicaPack"), "TT": ("server.countries.tt", "TrinidadPack"),
         "BB": ("server.countries.bb", "BarbadosPack"), "GY": ("server.countries.gy", "GuyanaPack")}


def get_pack(code: str = "JM"):
    import importlib

    try:
        module, cls = PACKS[(code or "JM").upper()]
    except KeyError:
        raise ValueError(f"No payroll rules for country {code}") from None
    return getattr(importlib.import_module(module), cls)()


def pack_for(db):
    """The payroll rules for this company's country."""
    from server.countries.profile import code_of

    return get_pack(code_of(db))
