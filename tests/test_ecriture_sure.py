"""24/12/2026 — reecrire un onglet sans le vider, et sans laisser d'ancienne valeur.

Le faux onglet se comporte comme Google sur les deux points qui ont mordu :
`None` = cellule NON TOUCHEE, et une ecriture refusee ne change rien."""
import importlib.util, os, re
import pytest
from gspread.utils import a1_to_rowcol
from scraper.ecriture_sure import reecrire, rectangle


class Google:
    def __init__(self, g, lignes=None, cols=None):
        self.row_count = lignes or len(g)
        self.col_count = cols or max(len(l) for l in g)
        self.c = [[(g[i][j] if i < len(g) and j < len(g[i]) else "") for j in range(self.col_count)]
                  for i in range(self.row_count)]
        self.tombe_au = None; self.ecritures = 0

    def clear(self): raise AssertionError("jamais de clear")

    def resize(self, rows=None, cols=None):
        r, k = rows or self.row_count, cols or self.col_count
        self.c = [[(self.c[i][j] if i < self.row_count and j < self.col_count else "") for j in range(k)]
                  for i in range(r)]
        self.row_count, self.col_count = r, k

    def update(self, range_name, values, value_input_option):
        self.ecritures += 1
        if self.tombe_au == self.ecritures: raise RuntimeError("409")
        l0, c0 = a1_to_rowcol(range_name)
        assert l0 - 1 + len(values) <= self.row_count, "exceeds grid limits"
        for i, l in enumerate(values):
            for j, v in enumerate(l):
                if v is not None: self.c[l0 - 1 + i][c0 - 1 + j] = v

    def batch_clear(self, plages):
        for p in plages:
            (a, b), (d, e) = (a1_to_rowcol(x) for x in p.split(":"))
            for i in range(a - 1, d):
                for j in range(b - 1, e): self.c[i][j] = ""


def test_un_trou_n_herite_pas_de_la_ligne_d_avant():
    ws = Google([["id", "type"], ["a", "FA"], ["b", "FE"]])
    reecrire(ws, [["id", "type"], ["neuf", None], ["a", "FA"], ["b", "FE"]])
    assert ws.c == [["id", "type"], ["neuf", ""], ["a", "FA"], ["b", "FE"]]


def test_ligne_courte_completee():
    ws = Google([["id", "x", "y"], ["a", 1, 2]])
    reecrire(ws, [["id", "x", "y"], ["b"]])
    assert ws.c[1] == ["b", "", ""]
    assert rectangle([[1, 2], [None]]) == [[1, 2], ["", ""]]


def test_ce_qui_depasse_est_vide_en_bas_et_a_droite():
    ws = Google([["id", "x", "vieux"], ["a", 1, 9], ["b", 2, 9], ["c", 3, 9]], lignes=6, cols=4)
    reecrire(ws, [["id", "x"], ["a", 1]])
    assert ws.c[0] == ["id", "x", "", ""] and ws.c[1] == ["a", 1, "", ""]
    assert all(v == "" for l in ws.c[2:] for v in l)


def test_echec_ne_vide_rien():
    ws = Google([["id"], ["a"], ["b"]]); ws.tombe_au = 1
    with pytest.raises(RuntimeError): reecrire(ws, [["id"], ["c"], ["d"]])
    assert ws.c == [["id"], ["a"], ["b"]]


def test_par_morceaux_et_agrandissement():
    ws = Google([["id"], ["a"]])
    n = reecrire(ws, [["id"]] + [[i] for i in range(25)], pas=10)
    assert n == 26 and [l[0] for l in ws.c] == ["id"] + list(range(25)) and ws.ecritures == 3


def test_grille_vide_refusee():
    ws = Google([["id"], ["a"]])
    for g in ([], [[]]):
        with pytest.raises(ValueError): reecrire(ws, g)
    assert ws.c == [["id"], ["a"]]


def test_normalise_ne_rend_plus_de_none():
    from scraper import sheets
    r = sheets._normalise({"category": "comic", "veve_uuid": "x", "edition_type": 0, "edition": None})
    assert all(r[c] == "" for c in ("edition_type", "veve_brand", "veve_licensor", "veve_series_name"))


# Les onglets qui gardent leur historique dans le Sheet : plus aucun `clear()`.
@pytest.mark.parametrize("fichier,fonctions", [
    ("blog.py", None), ("sheets.py", None), ("stackr.py", None), ("wallet_registry.py", None),
    ("market_universe.py", None), ("veve_tx.py", None)])
def test_plus_de_clear_d_onglet(fichier, fonctions):
    src = open(os.path.join("scraper", fichier), encoding="utf-8").read()
    code = "\n".join(l.split("#")[0] for l in src.splitlines())
    assert not re.search(r"\b\w*ws\.clear\(\)", code)


def _outil():
    s = importlib.util.spec_from_file_location("rep", "outils/repare_edition_type.py")
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


def test_reparation_ne_vide_que_la_valeur_glissee():
    m = _outil()
    lignes, autres = m.a_vider(["veve_uuid", "a", "b", "c", "d", "e"], ["edition_type", "FA", "FE", "2", "", "X"],
                               {"a": "FA", "b": "CE", "c": "2", "d": "FA", "e": "*"})
    assert lignes == [2, 4, 6] and autres == [3]
    assert m.plages([9, 4, 5], "F") == ["F4:F5", "F9:F9"]
