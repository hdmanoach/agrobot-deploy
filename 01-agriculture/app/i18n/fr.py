"""Comportements et messages propres au français."""

import re
import unicodedata
from datetime import date

CODE = "fr"

MESSAGES = {
    "accueil": (
        "Bonjour ! Envoyez un message comme « prix soja Bohicon » "
        "pour recevoir le comparatif des prix."
    ),
    "precision_produit": "Quel produit ? Ex. : soja, riz, piment, maïs.",
    "precision_commune": "Dans quelle commune ? Ex. : Bohicon, Cotonou, Parakou.",
    "position_requise": (
        "Partagez votre localisation pour rechercher les marchés les plus proches."
    ),
    "marches_proches": "Les marchés les plus proches de votre position :",
    "aucun_marche_geolocalise": "Aucun marché géolocalisé n'est disponible.",
    "distance_approximative": "Distances approximatives à vol d'oiseau.",
    "aucune_donnee": (
        "Aucun prix disponible pour le moment. Je n'affiche aucun prix inventé."
    ),
    "erreur": "Désolé, une erreur est survenue. Réessayez dans un instant.",
    "audio_bientot": (
        "Les notes vocales arrivent bientôt ! "
        "Pour l'instant, envoyez un texte : « prix soja Bohicon »."
    ),
}

_MARQUEURS = frozenset(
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


def reconnaitre_localement(texte: str) -> bool:
    """Reconnaît quelques marqueurs français sans appel externe."""
    sans_accents = "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", texte.lower())
        if not unicodedata.combining(caractere)
    )
    mots = set(re.findall(r"\b[\w']+\b", sans_accents))
    return bool(mots & _MARQUEURS)


def aucun_prix(produit: str) -> str:
    return (
        f"Aucun prix disponible pour « {produit} » : "
        "aucun relevé en base pour cette recherche. "
        "Je n'affiche aucun prix inventé."
    )


def precision_commune_produit(produit: str) -> str:
    """Demande la commune associée à un produit d'une requête multiple."""
    return (
        f"Pour « {produit} », dans quelle commune souhaitez-vous le prix ? "
        "Ex. : Bohicon, Cotonou, Parakou."
    )


def titre_comparatif(produit: str) -> str:
    return f"Comparatif des prix — {produit}"


def ligne_prix(
    marche: str,
    prix: float,
    unite: str,
    date_releve: date,
    source: str,
    ancien: bool,
) -> str:
    mention = " — ANCIEN relevé" if ancien else ""
    return (
        f"• {marche} : {prix:g} FCFA/{unite} — "
        f"relevé du {date_releve.strftime('%d/%m/%Y')} — "
        f"source {source}{mention}"
    )


def marche_le_plus_proche(nom: str, distance_km: float | None) -> str:
    distance = f" ({distance_km:.1f} km)" if distance_km is not None else ""
    return f"Marché le plus proche : {nom}{distance}."


def ligne_marche_proche(nom: str, commune: str, distance_km: float) -> str:
    return f"• {nom} ({commune}) — {distance_km:.1f} km"


def avertissement_prix_anciens(nombre: int, delai_jours: int) -> str:
    return (
        f"Attention : {nombre} relevé(s) ont plus de {delai_jours} jours, "
        "les prix ont pu changer."
    )


def phraser_pour_voix(texte: str) -> str:
    """Convertit une réponse française en phrases naturelles pour le TTS."""
    resultat = texte
    resultat = re.sub(
        r"relevé du (\d{1,2})/(\d{1,2})/(\d{4})", _date_parlee, resultat
    )
    resultat = re.sub(r"\s\((relevé[^)]*)\)", r", \1", resultat)
    resultat = resultat.replace("FCFA/kg", "francs CFA le kilo").replace(
        "FCFA", "francs CFA"
    )
    resultat = resultat.replace("Ex. :", "Par exemple :")
    resultat = re.sub(
        rf"^Comparatif des prix — {_PRODUITS}(?=[\s.,]|$)",
        r"Comparatif des prix pour le \1",
        resultat,
        flags=re.IGNORECASE,
    )
    resultat = re.sub(
        r"^Comparatif des prix — ", "Comparatif des prix pour ", resultat
    )
    resultat = resultat.replace(" — ", ", ")
    resultat = re.sub(r"^Prix du ", "Le prix du ", resultat)
    resultat = re.sub(
        r"^(Le prix du [^:]+?) : ", r"\1 est de ", resultat
    )
    resultat = re.sub(
        r"Marché de ([A-ZÉÈÀÂÎÔÛ][^:,.]+?) : ",
        r"Au marché de \1, ",
        resultat,
    )
    resultat = resultat.replace("Marché le plus proche :", "Le marché le plus proche est")
    resultat = re.sub(r"\((\d+[.,]?\d*) km\)", r", à \1 kilomètres", resultat)
    resultat = resultat.replace("est Marché ", "est le Marché ")
    resultat = resultat.replace(" • ", ". ").replace("• ", "")
    resultat = re.sub(r"\s+([,.;])", r"\1", resultat)
    resultat = re.sub(r"\.\s+\.", ".", resultat)
    resultat = re.sub(r"\.{2,}", ".", resultat)
    resultat = re.sub(r"\s+", " ", resultat).strip()
    if resultat and resultat[-1] not in ".?!":
        resultat += "."
    return resultat


def resumer_pour_voix(texte: str) -> str:
    """Garde les informations utiles d'un comparatif pour la réponse orale."""
    lignes = texte.splitlines()
    resume: list[str] = []
    for ligne in lignes:
        ligne = ligne.strip()
        if not ligne:
            continue
        if ligne.startswith("Comparatif des prix"):
            resume.append(ligne + ".")
        elif ligne.startswith("•"):
            resume.append(ligne.lstrip("• ").split(" — ")[0] + ".")
        elif ligne.startswith("Marché le plus proche"):
            resume.append(
                ligne if ligne.endswith((".", "!", "?")) else ligne + "."
            )
        elif "Aucun prix" in ligne:
            resume.append(ligne)
    return " ".join(resume) if resume else texte


_MOIS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
_PRODUITS = r"(mais|maïs|soja|riz|piment|manioc|ananas)"


def _date_parlee(match: re.Match) -> str:
    jour, mois, annee = int(match.group(1)), int(match.group(2)), match.group(3)
    if not 1 <= mois <= 12:
        return match.group(0)
    return f"relevé le {jour} {_MOIS[mois - 1]} {annee}"
