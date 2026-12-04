"""Messages fixes de l'assistant, en français avec repli français pour le fon."""

from app.i18n.fr import MESSAGES as FR

# Traductions à compléter — pour l'instant on retombe sur FR via msg().
FON: dict[str, str] = {}

MESSAGES: dict[str, dict[str, str]] = {
    "fr": FR,
    "fon": FON,
}


def msg(cle: str, langue: str = "fr") -> str:
    """Retourne le message dans `langue`, avec repli français."""
    table = MESSAGES.get(langue) or FR
    return table.get(cle) or FR[cle]
