"""Sémaphore : une seule inférence à la fois, places toujours rendues."""

import threading

import pytest
from pool import ServiceOccupe, occuper_place, recreer, semaphore


class TestConcurrence:
    def test_une_place_par_defaut(self):
        recreer(1)
        with occuper_place(attendre_s=0):
            pass  # obtenue puis rendue

    def test_deuxieme_place_refusee_sans_attente(self):
        recreer(1)
        with occuper_place(attendre_s=0):
            with pytest.raises(ServiceOccupe):
                with occuper_place(attendre_s=0):
                    pass

    def test_concurrence_reelle_limitee(self):
        recreer(2)
        simultane = 0
        pic = 0
        verrou = threading.Lock()

        def _tache():
            nonlocal simultane, pic
            with occuper_place(attendre_s=5):
                with verrou:
                    simultane += 1
                    pic = max(pic, simultane)
                threading.Event().wait(0.02)  # simulation de calcul
                with verrou:
                    simultane -= 1

        fils = [threading.Thread(target=_tache) for _ in range(6)]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
        assert pic <= 2

    def test_place_rendue_meme_en_erreur(self):
        recreer(1)
        with pytest.raises(ValueError):
            with occuper_place(attendre_s=0):
                raise ValueError("boom")
        # La place doit être libre après l'erreur
        with occuper_place(attendre_s=0):
            pass

    def test_attente_expiree(self):
        recreer(1)
        with occuper_place(attendre_s=0):
            with pytest.raises(ServiceOccupe):
                with occuper_place(attendre_s=0.01):
                    pass

    def test_recreer_minimal(self):
        recreer(0)  # ramené à 1
        with occuper_place(attendre_s=0):
            with pytest.raises(ServiceOccupe):
                with occuper_place(attendre_s=0):
                    pass

    def test_semaphore_unique(self):
        assert semaphore() is semaphore()
