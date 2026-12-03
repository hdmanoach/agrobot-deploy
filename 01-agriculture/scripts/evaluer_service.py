"""Évaluation du service IA : santé, latences, succès des 3 endpoints.

Le service doit tourner (voir service-ia/README.md) :

    SERVICE_IA_CLE=... python scripts/evaluer_service.py \\
        --url http://localhost:7860

Options :
    --url    URL du service (défaut : AI_SERVICE_URL ou http://localhost:7860)
    --cle    Clé API (défaut : SERVICE_IA_CLE puis AI_SERVICE_KEY)
    --audio  Fichier audio à transcrire (sinon : aller-retour TTS → STT)

Exit 0 si tous les tests passent, 1 sinon.
"""

import argparse
import base64
import os
import re
import sys
import time

import httpx

TRADUCTIONS = [
    ("fr", "fon", "Quel est le prix du soja a Bohicon ?"),
    ("fr", "yoruba", "Combien coute le mais au marche ?"),
    ("fon", "fr", "kpo wa olin soja la?"),
    ("yoruba", "fr", "450 francs ni ke oja"),
]

SYNTHESES = [
    ("fr", "Le prix du soja est de 450 francs au marche de Bohicon."),
    ("fon", "Olin soja la 450 francs le Bohicon."),
    ("yoruba", "Ke soja ni 450 francs ni oja Bohicon."),
]

# Chevauchement minimal attendu entre la phrase TTS et sa re-transcription
SEUIL_CHEVAUCHEMENT = 0.5


def _mots(texte: str) -> set[str]:
    return set(re.findall(r"[\w']+", texte.lower()))


def _chevauchement(reference: str, obtenu: str) -> float:
    ref, obs = _mots(reference), _mots(obtenu)
    if not ref:
        return 0.0
    return len(ref & obs) / len(ref)


class Eval:
    """Collecte (nom, ok, latence_ms, détail) puis affiche le rapport."""

    def __init__(self, url: str, cle: str, timeout: float):
        self.entetes = {"X-API-Key": cle} if cle else {}
        self.client = httpx.Client(
            base_url=url.rstrip("/"),
            headers=self.entetes,
            timeout=timeout,
            follow_redirects=True,
        )
        self.lignes: list[tuple[str, bool, float, str]] = []

    def ajouter(self, nom: str, ok: bool, debut: float, detail: str) -> None:
        self.lignes.append((nom, ok, (time.perf_counter() - debut) * 1000, detail))
        etat = "OK  " if ok else "ECHEC"
        print(f"  [{etat}] {nom:<42} {self.lignes[-1][2]:>8.0f} ms  {detail}")

    def tester(self, nom: str, fonction) -> object | None:
        debut = time.perf_counter()
        try:
            resultat = fonction()
        except httpx.HTTPStatusError as exc:
            detail = f"HTTP {exc.response.status_code}"
            try:
                detail += f" {exc.response.json().get('detail', '')}"[:60]
            except Exception:  # noqa: BLE001 — corps non JSON
                pass
            self.ajouter(nom, False, debut, detail)
            return None
        except Exception as exc:  # noqa: BLE001 — rapport complet
            self.ajouter(nom, False, debut, f"{type(exc).__name__}: {exc}"[:80])
            return None
        self.ajouter(nom, True, debut, "")
        return resultat

    def bilan(self) -> int:
        ok = sum(1 for _, reussi, _, _ in self.lignes if reussi)
        total = len(self.lignes)
        print(f"\n=> {ok}/{total} tests reussis")
        if ok < total:
            print("Echecs :")
            for nom, reussi, _, detail in self.lignes:
                if not reussi:
                    print(f"  - {nom} : {detail}")
        return 0 if ok == total else 1


def evaluer(url: str, cle: str, audio: str, timeout: float) -> int:
    ev = Eval(url, cle, timeout)
    print(f"=== Service IA — {url}\n")

    # 1. Sante
    def _sante():
        reponse = ev.client.get("/health")
        reponse.raise_for_status()
        corps = reponse.json()
        chargees = ", ".join(corps.get("modeles_chargees") or []) or "aucun (lazy)"
        return f"modeles: {chargees}"

    detail = ev.tester("sante GET /health", _sante)

    # 2. Traductions (les 4 sens couverts par le service)
    for src, tgt, phrase in TRADUCTIONS:
        nom = f"trad {src}->{tgt} : {phrase[:24]}"

        def _trad(phrase=phrase, src=src, tgt=tgt):
            reponse = ev.client.post(
                "/texte/traduire", json={"texte": phrase, "src": src, "tgt": tgt}
            )
            reponse.raise_for_status()
            traduit = reponse.json()["texte"]
            if not traduit.strip():
                raise ValueError("reponse vide")
            return traduit[:60]

        ev.tester(nom, _trad)

    # 3. Syntheses (OGG Opus attendu)
    audio_fr: bytes | None = None
    for langue, phrase in SYNTHESES:
        nom = f"tts {langue}"

        def _tts(phrase=phrase, langue=langue):
            reponse = ev.client.post(
                "/voix/sortie",
                json={"texte": phrase, "langue": langue, "src": langue},
            )
            reponse.raise_for_status()
            audio = base64.b64decode(reponse.json()["audio_base64"])
            if not audio.startswith(b"OggS"):
                raise ValueError(f"pas d'OGG ({audio[:4]!r})")
            if langue == "fr":
                nonlocal audio_fr
                audio_fr = audio
            return f"{len(audio)} octets OGG"

        ev.tester(nom, _tts)

    # 4. STT : fichier fourni ou aller-retour TTS(fr) → STT
    if audio:
        with open(audio, "rb") as fichier:
            octets = fichier.read()
        nom = f"stt fichier {os.path.basename(audio)}"

        def _stt_fichier(octets=octets):
            reponse = ev.client.post(
                "/voix/entree", files={"fichier": ("entree.ogg", octets, "audio/ogg")}
            )
            reponse.raise_for_status()
            corps = reponse.json()
            return f"[{corps['langue']}] {corps['texte'][:60]}"

        ev.tester(nom, _stt_fichier)
    elif audio_fr:
        phrase_fr = SYNTHESES[0][1]
        nom = "stt aller-retour TTS(fr) -> STT"

        def _retour():
            reponse = ev.client.post(
                "/voix/entree",
                files={"fichier": ("retour.ogg", audio_fr, "audio/ogg")},
            )
            reponse.raise_for_status()
            texte = reponse.json()["texte"]
            ratio = _chevauchement(phrase_fr, texte)
            if ratio < SEUIL_CHEVAUCHEMENT:
                raise ValueError(
                    f"chevauchement {ratio:.0%} < {SEUIL_CHEVAUCHEMENT:.0%} "
                    f"({texte[:50]!r})"
                )
            return f"chevauchement {ratio:.0%}"

        ev.tester(nom, _retour)

    return ev.bilan()


def main() -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument(
        "--url",
        default=os.environ.get("AI_SERVICE_URL") or "http://localhost:7860",
        help="URL du service IA",
    )
    parseur.add_argument(
        "--cle",
        default=os.environ.get("SERVICE_IA_CLE")
        or os.environ.get("AI_SERVICE_KEY")
        or "",
        help="Cle API (SERVICE_IA_CLE)",
    )
    parseur.add_argument("--audio", default="", help="Fichier audio pour /voix/entree")
    parseur.add_argument(
        "--timeout", type=float, default=120.0, help="Timeout HTTP (s)"
    )
    args = parseur.parse_args()
    if not args.cle:
        print(
            "Attention : aucune cle (SERVICE_IA_CLE) — le service la refuse en 401.",
            file=sys.stderr,
        )
    return evaluer(args.url, args.cle, args.audio, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
