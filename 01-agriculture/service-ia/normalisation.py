"""Marqueurs de template et préparation des textes pour le TTS.

Les réponses de l'API contiennent parfois des marqueurs ({produit},
{marche}, {prix}, {date}) que la traduction doit faire passer à
l'identique (une occurrence exactement) et que le TTS ne peut pas prononcer.
"""

import re

# Marqueurs tolérés dans les templates de l'API
MARQUEURS: tuple[str, ...] = ("{produit}", "{marche}", "{prix}", "{date}")

# Jetons neutres prononçables (le TTS ne sait pas lire « {produit} »)
_JETONS_NEUTRES: dict[str, str] = {
    "{produit}": "produit",
    "{marche}": "marché",
    "{prix}": "prix",
    "{date}": "date",
}


class TraductionInvalide(ValueError):
    """La traduction a perdu ou dupliqué un marqueur."""


def compter_marqueurs(texte: str) -> dict[str, int]:
    return {m: texte.count(m) for m in MARQUEURS}


def verifier_marqueurs(avant: str, apres: str) -> None:
    """Lève TraductionInvalide si un marqueur présent avant n'est pas
    exactement une fois après (perdu, dupliqué ou déformé)."""
    problems = []
    for marqueur, n in compter_marqueurs(avant).items():
        if n == 0:
            continue
        if compter_marqueurs(apres)[marqueur] != 1:
            problems.append(marqueur)
    if problems:
        raise TraductionInvalide(
            "traduction invalide : marqueur(s) perdu(s) ou dupliqué(s) — "
            + ", ".join(problems)
        )


def neutraliser(texte: str) -> str:
    """Remplace les marqueurs par des jetons neutres prononçables."""
    for marqueur, jeton in _JETONS_NEUTRES.items():
        texte = texte.replace(marqueur, jeton)
    return texte


# --- Chiffres en mots (fr) : le TTS MMS lit mal les chiffres ---

_UNITES = (
    "zéro",
    "un",
    "deux",
    "trois",
    "quatre",
    "cinq",
    "six",
    "sept",
    "huit",
    "neuf",
    "dix",
    "onze",
    "douze",
    "treize",
    "quatorze",
    "quinze",
    "seize",
    "dix-sept",
    "dix-huit",
    "dix-neuf",
)
_DIZAINES = {
    2: "vingt",
    3: "trente",
    4: "quarante",
    5: "cinquante",
    6: "soixante",
}


def _jusqua_99(n: int) -> str:
    if n < 20:
        return _UNITES[n]
    d, u = divmod(n, 10)
    if d == 7:  # 70-79 : soixante-dix, soixante-et-onze…
        if u == 0:
            return "soixante-dix"
        return "soixante" + ("-et-" if u == 1 else "-") + _UNITES[10 + u]
    if d == 8:
        if u == 0:
            return "quatre-vingts"
        return "quatre-vingt" + ("-et-" if u == 1 else "-") + _UNITES[u]
    if d == 9:
        if u == 0:
            return "quatre-vingt-dix"
        return "quatre-vingt" + ("-et-" if u == 1 else "-") + _UNITES[10 + u]
    base = _DIZAINES[d]
    if u == 0:
        return base
    return base + ("-et-" if u == 1 else "-") + _UNITES[u]


def _jusqua_999(n: int) -> str:
    c, reste = divmod(n, 100)
    if c == 0:
        return _jusqua_99(reste)
    tete = "cent" if c == 1 else f"{_UNITES[c]} cent"
    if reste == 0:
        return tete + ("s" if c > 1 else "")
    return f"{tete} {_jusqua_99(reste)}"


def nombre_en_mots(n: int) -> str:
    """0 … 999 999 999 → mots français (hors bornes : chiffres conservés)."""
    if n < 0:
        return "moins " + nombre_en_mots(-n)
    if n < 1_000:
        return _jusqua_999(n)
    if n < 1_000_000:
        haut, bas = divmod(n, 1000)
        prefixe = _jusqua_999(haut) + " mille"
        return prefixe + (f" {_jusqua_999(bas)}" if bas else "")
    if n < 1_000_000_000:
        haut, bas = divmod(n, 1_000_000)
        mot = "million" if haut == 1 else "millions"
        prefixe = f"{_jusqua_999(haut)} {mot}"
        if bas == 0:
            return prefixe
        bas_txt = f" {_jusqua_999(bas // 1000)} mille" if bas >= 1000 else ""
        reste = bas % 1000
        return prefixe + bas_txt + (f" {_jusqua_999(reste)}" if reste else "")
    return str(n)


# --- Règles de normalisation spécifiques au français -------------------------
# MMS-TTS lit FCFA lettre par lettre, / comme "slash", etc.
# Ordre important : du plus long au plus court pour éviter les collisions.
_SUBSTITUTIONS_FR: list[tuple] = [
    # Monnaie
    (re.compile(r"\bFCFA\b", re.IGNORECASE), "francs CFA"),
    (re.compile(r"\bXOF\b", re.IGNORECASE), "francs CFA"),
    # Unités avec barre oblique ex: "350 FCFA/kg"
    (re.compile(r"/\s*kg\b", re.IGNORECASE), " le kilogramme"),
    (re.compile(r"/\s*g\b(?!r)"),              " le gramme"),
    (re.compile(r"/\s*t\b", re.IGNORECASE),  " la tonne"),
    (re.compile(r"/\s*l\b", re.IGNORECASE),  " le litre"),
    (re.compile(r"/\s*sac\b", re.IGNORECASE)," le sac"),
    (re.compile(r"/\s*botte\b", re.IGNORECASE)," la botte"),
    (re.compile(r"/\s*tas\b", re.IGNORECASE)," le tas"),
    # Unités seules
    (re.compile(r"\bkg\b", re.IGNORECASE),    "kilogramme"),
    (re.compile(r"\bkm\b", re.IGNORECASE),    "kilomètre"),
    (re.compile(r"\bkms\b", re.IGNORECASE),   "kilomètres"),
    # Séparateur décimal : "12.5" → "douze virgule cinq"
    (re.compile(r"(\d)\.(\d)"),              r"\1 virgule \2"),
    # Puces de liste
    (re.compile(r"^\s*[•\-]\s*", re.MULTILINE), ""),
    # Slash résiduel
    (re.compile(r"\s*/\s*"),                  " sur "),
    # Symbole %
    (re.compile(r"\s*%"),                      " pour cent"),
    # Guillemets parasites
    (re.compile(r"[«»""''`]"),               ""),
    # Tiret long → virgule
    (re.compile(r"—"),                          ","),
    # Points de suspension
    (re.compile(r"\.\.\.|…"),              ","),
]


def _appliquer_substitutions_fr(texte: str) -> str:
    """Remplace abréviations et symboles par des mots prononçables (FR)."""
    for motif, remplacement in _SUBSTITUTIONS_FR:
        texte = motif.sub(remplacement, texte)
    return texte


# Un entier non adjacent à un autre chiffre / décimale / millier
_ENTIER = re.compile(r"(?<![\d,.])\d{1,9}(?![\d.,])")



def nombres_en_mots(texte: str) -> str:
    """« 450 francs » -> « quatre cent cinquante francs » (français)."""
    return _ENTIER.sub(lambda m: nombre_en_mots(int(m.group())), texte)


# Substitutions minimales communes à fon et yoruba :
# Les chiffres restent en "mots français" car le fon et le yoruba empruntent
# les numéraux du français (zéro, un, deux... quatre cents).
_SUBSTITUTIONS_FON_YOR: list[tuple] = [
    (re.compile(r"\bFCFA\b", re.IGNORECASE), "francs"),
    (re.compile(r"\bXOF\b",  re.IGNORECASE), "francs"),
    (re.compile(r"/\s*kg\b", re.IGNORECASE), ""),
    (re.compile(r"\bkg\b",   re.IGNORECASE), ""),
    (re.compile(r"\bkm\b",   re.IGNORECASE), ""),
    (re.compile(r"(\d)\.(\d)"),             r"\1 \2"),
    (re.compile(r"^\s*[•\-]\s*", re.MULTILINE), ""),
    (re.compile(r"—"),                          ","),
    (re.compile(r"\.\.\.|\u2026"),          ","),
]


def _appliquer_substitutions_fon_yor(texte: str) -> str:
    for motif, remplacement in _SUBSTITUTIONS_FON_YOR:
        texte = motif.sub(remplacement, texte)
    return texte


def normaliser_pour_tts(texte: str, langue: str) -> str:
    """Texte prêt pour le TTS : marqueurs neutralisés + règles par langue.

    Français :
        FCFA -> francs CFA, /kg -> le kilogramme, 400 -> quatre cents,
        12.5 -> douze virgule cinq, puces supprimées, etc.

    Fon / Yoruba :
        Le fon et le yoruba empruntent les numéraux du français
        (ex. fon dit "quatre cents" pour 400).
        On convertit donc les chiffres en mots français pour que le
        modèle MMS-TTS fon/yor puisse les prononcer correctement.
        FCFA -> "francs" (mot court reconnu), /kg et km supprimés.
    """
    sortie = neutraliser(texte)
    if langue == "fr":
        sortie = _appliquer_substitutions_fr(sortie)
        sortie = nombres_en_mots(sortie)
    elif langue in ("fon", "yoruba"):
        sortie = _appliquer_substitutions_fon_yor(sortie)
        # Chiffres arabes résiduels -> mots français (emprunt numéral universel)
        sortie = nombres_en_mots(sortie)
    return sortie
