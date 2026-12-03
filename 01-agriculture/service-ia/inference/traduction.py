"""Traduction locale : fr↔yoruba (NLLB-200) et fr↔fon (finanfa, int8).

Le NLLB-200 ne couvre pas le fon → deux modèles distincts :
- yoruba ↔ fr : facebook/nllb-200-distilled-600M (transformers) ;
- fon ↔ fr    : finanfa-tech/nllb-fr-fon-v1 (CTranslate2 int8, CPU).
"""

import logging

from inference import enregistrer, obtenir
from inference.langues import NLLB

logger = logging.getLogger("service.ia.traduction")


class PaireNonSupportee(ValueError):
    """Paire de langues sans modèle (ex. fon → yoruba direct)."""


class _TraducteurNLLB:
    """NLLB-200 distilled 600 M, bidirectionnel via src_lang / tgt_lang."""

    def __init__(self) -> None:
        from config import reglages
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        modele = reglages.modele_trad_yor
        self.tokenizer = AutoTokenizer.from_pretrained(
            modele, revision=reglages.revision_trad_yor
        )
        self.model = AutoModelForSeq2SeqLM.from_pretrained(
            modele, revision=reglages.revision_trad_yor
        )
        self.model.eval()

    def traduire(self, texte: str, src: str, tgt: str) -> str:
        import torch

        self.tokenizer.src_lang = src
        enc = self.tokenizer(texte, return_tensors="pt", truncation=True)
        cible = self.tokenizer.convert_tokens_to_ids(tgt)
        with torch.no_grad():
            sortie = self.model.generate(
                **enc, forced_bos_token_id=cible, max_new_tokens=256
            )
        return self.tokenizer.decode(sortie[0], skip_special_tokens=True).strip()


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
        # src/tgt ici sont des codes NLLB : fra_Latn ↔ fon_Latn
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


def _charger_nllb() -> _TraducteurNLLB:
    return _TraducteurNLLB()


def _charger_fon() -> _TraducteurFon:
    return _TraducteurFon()


def traduire(texte: str, src: str, tgt: str) -> str:
    """Traduit entre « fr », « fon » et «yoruba » (codes application).

    - identité ou texte vide → renvoyé tel quel ;
    - fr ↔ fon → finanfa ; fr ↔ yoruba → NLLB ;
    - fon ↔ yoruba (sans fr) → PaireNonSupportee.
    """
    if src == tgt or not texte.strip():
        return texte

    if "fon" in (src, tgt):
        if {src, tgt} != {"fr", "fon"}:
            raise PaireNonSupportee(
                f"paire {src}→{tgt} sans modèle (traduisez via le fr)"
            )
        modele: object = obtenir("trad_fon")
        entree, sortie = (
            ("fra_Latn", "fon_Latn") if src == "fr" else ("fon_Latn", "fra_Latn")
        )
    else:
        if src not in NLLB or tgt not in NLLB:
            raise PaireNonSupportee(f"paire {src}→{tgt} sans modèle")
        modele = obtenir("trad_yor")
        entree, sortie = NLLB[src], NLLB[tgt]

    traduit = modele.traduire(texte, entree, sortie)
    if not traduit:
        raise RuntimeError("traduction vide")
    return traduit


enregistrer("trad_yor", _charger_nllb)
enregistrer("trad_fon", _charger_fon)
