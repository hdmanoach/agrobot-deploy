"""Messages fixes de l'assistant.

Structure i18n : français fonctionnel, fon et yoruba prêts à recevoir
leurs traductions (les clés manquantes retombent sur le français).
"""

from app.i18n.fr import MESSAGES as FR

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
