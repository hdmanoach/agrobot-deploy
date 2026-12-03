"""Codes de langue de l'application ↔ ISO 639-3 + détection heuristique.

L'application parle de "fr" / "fon" / "yoruba" ; les modèles veulent
fra / fon / yor (MMS) ou fra_Latn / yor_Latn (NLLB).
"""

# Application → ISO 639-3 (MMS adapters, NLLB)
VERS_ISO: dict[str, str] = {"fr": "fra", "fon": "fon", "yoruba": "yor"}

# Application → code NLLB (flores-200) ; le fon n'existe pas en NLLB-200
NLLB: dict[str, str] = {"fr": "fra_Latn", "yoruba": "yor_Latn"}

# ISO → application
ISO_VERS: dict[str, str] = {v: k for k, v in VERS_ISO.items()}

_MARQUEURS_FR = frozenset(
    {
        "bonjour",
        "combien",
        "cout",
        "de",
        "des",
        "du",
        "est",
        "je",
        "la",
        "le",
        "les",
        "marche",
        "marches",
        "merci",
        "mon",
        "pour",
        "prix",
        "proche",
        "quelle",
        "quel",
        "quels",
        "quelles",
        "souhaiterais",
        "vous",
    }
)


def _sans_accents(texte: str) -> str:
    import unicodedata

    return "".join(
        c
        for c in unicodedata.normalize("NFKD", texte.lower())
        if not unicodedata.combining(c)
    )


def _mots(texte: str) -> set[str]:
    import re

    return set(re.findall(r"\b[\w']+\b", _sans_accents(texte)))


def _a_caraacteres(texte: str, ensemble: str) -> bool:
    return any(c in texte for c in ensemble)


def deviner_langue(texte: str) -> str:
    """« fr » par défaut ; « fon » / «yoruba » si l'orthographe le trahit.

    Heuristique locale, sans modèle : elle sert de repli quand aucun indice
    de langue n'a été fourni avec l'audio.
    """
    if not texte or not texte.strip():
        return "fr"
    # Yoruba : lettres sous-pointées (ṣ, ẹ, ọ) — avant le fon (ɛ, ɔ)
    if _a_caraacteres(texte, "ṣẹọ"):
        return "yoruba"
    # Fon : ɛ (e ouvert), ɔ (o ouvert), ɖ (d barré)
    if _a_caraacteres(texte, "ɛɔɖ"):
        return "fon"
    if _mots(texte) & _MARQUEURS_FR:
        return "fr"
    return "fr"


def francais_reconnu(texte: str) -> bool:
    """Vrai si le texte porte des marqueurs français identifiables.

    Sert d'indice « confiant » pour éviter d'interroger les adapters
    locaux sur un message déjà clairement français.
    """
    return bool(_mots(texte) & _MARQUEURS_FR)


def est_francais(texte: str) -> bool:
    return deviner_langue(texte) == "fr"
