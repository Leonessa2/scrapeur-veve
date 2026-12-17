"""Banc du collecteur des comptes VeVe (17/12/2026). Hors reseau."""
from scraper import comptes_veve as cv

PAGE = """const ACCOUNTS = Object.freeze({
  __proto__: null,
""" + "".join(f"  '{a}': ['{n}', '{r}'],\n" for a, (n, r) in cv.INTEGREE.items()) + "});"


def test_analyse_les_16_comptes():
    lu = cv.analyser(PAGE)
    assert lu == {a: v for a, v in cv.INTEGREE.items()}
    assert cv.verifier(lu) == ""


def test_liste_trop_courte_refusee():
    lu = dict(list(cv.analyser(PAGE).items())[:5])
    assert "seulement 5" in cv.verifier(lu)


def test_role_inconnu_refuse():
    lu = cv.analyser(PAGE)
    lu["0x" + "1" * 40] = ("Truc", "Nouveau role")
    assert "role" in cv.verifier(lu)


def test_compte_retire_du_site_est_garde(tmp_path):
    ancien = {a: (n, r, "2026-12-17") for a, (n, r) in cv.INTEGREE.items()}
    lu = dict(cv.INTEGREE)
    retire = "0xaa138c4ac900a15d8658efda9aeb5b856916862f"
    del lu[retire]
    neuf = "0x" + "2" * 40
    lu[neuf] = ("Nouveau", "VeVe account")
    table = cv.fusionner(ancien, lu, "2026-12-21")
    assert retire in table and table[neuf][2] == "2026-12-21"
    assert table["0x39e3816a8c549ec22cd1a34a8cf7034b3941d8b1"][2] == "2026-12-17"
    d = list(cv.differences(ancien, lu))
    assert any(x.startswith("NOUVEAU") for x in d)
    assert any(x.startswith("PLUS SUR LE SITE") for x in d)


def test_ecrire_relire_et_charger(tmp_path):
    f = tmp_path / "c.csv"
    table = {a: (n, r, "2026-12-17") for a, (n, r) in cv.INTEGREE.items()}
    table["0x" + "3" * 40] = ("X", "VeVe account", "2026-12-21")
    cv.ecrire(table, str(f))
    assert cv.lire_fichier(str(f)) == table
    assert cv.charger(str(f)) == set(table)


def test_charger_sans_fichier_garde_la_liste_integree(tmp_path):
    assert cv.charger(str(tmp_path / "absent.csv")) == set(cv.INTEGREE)


def test_fichier_du_depot_couvre_la_liste_integree():
    assert set(cv.INTEGREE) <= set(cv.lire_fichier())
