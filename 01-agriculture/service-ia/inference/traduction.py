"""Traduction locale français ↔ fon (finanfa, int8)."""

import logging

from inference import enregistrer, obtenir

logger = logging.getLogger("service.ia.traduction")


class PaireNonSupportee(ValueError):
    """Paire de langues sans modèle."""


class _TraducteurFon:
    """finanfa-tech/nllb-fr-fon-v1 — CTranslate2 int8, fait au Bénin."""

    def __init__(self) -> None:
        import ctranslate2
        from config import reglages
        from huggingface_hub import snapshot_download
        from transformers import AutoTokenizer

        chemin = snapshot_download(
            reglages.modele_trad_fon,
            revision=reglages.revision_trad_fon,
            local_files_only=True,
        )
        self.translator = ctranslate2.Translator(chemin, device="cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(
            chemin, revision=reglages.revision_trad_fon
        )

    def traduire(self, texte: str, src: str, tgt: str) -> str:
        # Codes du modèle finanfa : fra_Latn ↔ fon_Latn
        self.tokenizer.src_lang = src
        jetons = self.tokenizer.convert_ids_to_tokens(self.tokenizer.encode(texte))
        resultats = self.translator.translate_batch(
            [jetons],
            target_prefix=[[tgt]],
            beam_size=4,
            max_decoding_length=256,
        )
        hyp = resultats[0].hypotheses[0][1:]  # [0] = jeton de langue cible
        return self.tokenizer.decode(
            self.tokenizer.convert_tokens_to_ids(hyp), skip_special_tokens=True
        ).strip()


def _charger_fon() -> _TraducteurFon:
    return _TraducteurFon()


def traduire(texte: str, src: str, tgt: str) -> str:
    """Traduit entre français et fon.

    - identité ou texte vide → renvoyé tel quel ;
    - toute autre paire → PaireNonSupportee.
    """
    if src == tgt or not texte.strip():
        return texte

    if {src, tgt} != {"fr", "fon"}:
        raise PaireNonSupportee(f"paire {src}→{tgt} non prise en charge")
    modele: object = obtenir("trad_fon")
    entree, sortie = (
        ("fra_Latn", "fon_Latn") if src == "fr" else ("fon_Latn", "fra_Latn")
    )
    traduit = modele.traduire(texte, entree, sortie)
    if not traduit:
        raise RuntimeError("traduction vide")
    return traduit


enregistrer("trad_fon", _charger_fon)
