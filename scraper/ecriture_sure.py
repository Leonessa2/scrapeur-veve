# ⚠️ DEPOT : Leonessa2/scrapeur-veve   ·   CHEMIN : scraper/ecriture_sure.py   (24/12/2026)
"""Reecrire un onglet SANS jamais le vider d'abord.

POURQUOI. Le 03/12/2026, `ws.clear()` est passe puis `ws.update()` a echoue
(APIError 409) : 🟢C-COMICS s'est retrouve vide. Le catalogue a ete corrige le
04/12 ; les autres onglets qui GARDENT LEUR HISTORIQUE DANS LE SHEET (blog,
pseudos, registres au jour le jour) avaient encore le meme enchainement. Un
echec au mauvais moment y perdait ce que personne ne recollecte.

⛔ ET ECRIRE PAR-DESSUS N'EST PAS LA MEME CHOSE QU'ECRIRE DANS DU VIDE.
Pour l'API Google, `None` veut dire « ne touche pas a cette cellule », pas
« vide-la ». Tant qu'un `clear()` precedait, la difference etait invisible. Le
correctif du 04/12 a retire le clear sans traiter les `None` : le type
d'edition d'une fiche glissait sur celle qui prenait sa ligne (753 fiches, du
05/12 au 24/12). Ici, tout trou est ecrit `""`, et les lignes courtes sont
completees : ce qui est a l'ecran est exactement la grille, rien d'avant.
"""
from __future__ import annotations

from typing import Any, List


def rectangle(grille: List[List[Any]]) -> List[List[Any]]:
    """La grille, sans `None` et avec toutes ses lignes a la meme largeur."""
    largeur = max((len(l) for l in grille), default=0)
    return [["" if v is None else v for v in l] + [""] * (largeur - len(l))
            for l in grille]


def reecrire(ws, grille: List[List[Any]], pas: int = 20000,
             value_input_option: str = "RAW") -> int:
    """Ecrit `grille` a partir de A1, PUIS vide ce qui depasse (lignes du bas,
    colonnes de droite). Rend le nombre de lignes ecrites.

    Un echec en route laisse l'ancien contenu, au pire melange au nouveau ;
    jamais un onglet vide. Une grille vide est refusee : ce serait un clear."""
    from gspread.utils import rowcol_to_a1
    lignes = rectangle(grille)
    if not lignes or not lignes[0]:
        raise ValueError("grille vide : ecriture refusee, l'onglet garde son contenu")
    n, largeur = len(lignes), len(lignes[0])
    if ws.row_count < n:
        ws.resize(rows=n)
    if ws.col_count < largeur:
        ws.resize(cols=largeur)
    for i in range(0, n, pas):
        ws.update(range_name=f"A{i + 1}", values=lignes[i:i + pas],
                  value_input_option=value_input_option)
    trop = []
    if ws.row_count > n:
        trop.append(f"A{n + 1}:{rowcol_to_a1(ws.row_count, ws.col_count)}")
    if ws.col_count > largeur:
        trop.append(f"{rowcol_to_a1(1, largeur + 1)}:{rowcol_to_a1(n, ws.col_count)}")
    if trop:
        ws.batch_clear(trop)
    return n
