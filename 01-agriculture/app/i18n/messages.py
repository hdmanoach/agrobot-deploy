"""Messages fixes de l'assistant.

Structure i18n : français fonctionnel, fon et yoruba prêts à recevoir
leurs traductions (les clés manquantes retombent sur le français).
"""

FR = {
    "accueil": (
        "Bonjour ! Envoyez un message comme « prix soja Bohicon » "
        "pour recevoir le comparatif des prix."
    ),
    "precision_produit": ("Quel produit ? Ex. : soja, riz, piment, maïs."),
    "precision_commune": ("Dans quelle commune ? Ex. : Bohicon, Cotonou, Parakou."),
    "aucune_donnee": (
        "Aucun prix disponible pour le moment. " "Je n'affiche aucun prix inventé."
    ),
    "erreur": ("Désolé, une erreur est survenue. Réessayez dans un instant."),
    "audio_bientot": (
        "Les notes vocales arrivent bientôt ! "
        "Pour l'instant, envoyez un texte : « prix soja Bohicon »."
    ),
}

# Traductions à compléter — pour l'instant on retombe sur FR via msg().
FON: dict[str, str] = {}
YORUBA: dict[str, str] = {}

MESSAGES: dict[str, dict[str, str]] = {
    "fr": FR,
    "fon": FON,
    "yoruba": YORUBA,
}


def msg(cle: str, langue: str = "fr") -> str:
    """Retourne le message dans `langue`, avec repli français."""
    table = MESSAGES.get(langue) or FR
    return table.get(cle) or FR[cle]
