"""Tests de la page /demo (interface conversation)."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_demo_200_et_agrobot():
    r = client.get("/demo")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    corps = r.text
    assert "AgroBot" in corps
    assert "Simulation de démonstration" in corps
    # éléments clés de l'UI
    for morceau in ("#thread", "#composer", "/chat", "/chat/voice", "MediaRecorder"):
        assert morceau in corps, f"manquant : {morceau}"
    assert "Passer en français" in corps
    assert "Passer en fon" in corps
    assert 'value="yoruba"' not in corps
    assert "langue_reponse" in corps
    assert "nouvelleConversation" in corps
    assert "marchés les plus proches" in corps


def test_note_vocale_enregistrement_puis_envoi_au_clic():
    corps = client.get("/demo").text
    assert 'sendBtn.addEventListener("click"' in corps
    assert 'if (recorder && recorder.state === "recording")' in corps
    assert "if (blob.size > 0) envoyerAudio(blob)" in corps
    assert "pointerdown" not in corps
    assert "pointerup" not in corps


def test_puce_marche_proche_n_envoie_pas_une_demande_de_prix():
    corps = client.get("/demo").text
    assert '"Marché le plus proche": "Marché le plus proche"' in corps
    assert '"Marché le plus proche": "prix soja Bohicon"' not in corps


def test_demo_sans_ressource_distante():
    """Aucune police / image / JS externe (usage 2G + hors ligne)."""
    corps = client.get("/demo").text
    for interdit in ("http://", "https://fonts", "cdn.", "unpkg", "jsdelivr"):
        assert interdit not in corps, f"ressource distante : {interdit}"


def test_demo_poids_legere():
    corps = client.get("/demo").content
    assert len(corps) < 100 * 1024, f"trop lourd : {len(corps)} octets"


def test_racine_redirige_vers_demo():
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (307, 302, 308)
    assert r.headers["location"] == "/demo"


def test_docs_sur_api():
    r = client.get("/api", follow_redirects=False)
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "AgroBot" in r.text


def test_ancien_docs_redirige():
    r = client.get("/docs", follow_redirects=False)
    assert r.status_code in (307, 302, 308)
    assert r.headers["location"] == "/api"


def test_favicon_agrobot():
    """Icône d'onglet : route + balise link dans la démo."""
    r = client.get("/favicon.svg")
    assert r.status_code == 200
    assert "image/svg+xml" in r.headers["content-type"]
    assert b"<svg" in r.content
    corps = client.get("/demo").text
    assert 'rel="icon"' in corps
    assert "/favicon.svg" in corps
