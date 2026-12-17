"""Comptes VeVe (comptes de VeVe, d'editeurs, compte de burn) — collecteur hebdo.

Source : liste publiee par Collect Explorer (beta de VeVe),
https://explorer.collect.app/assets/js/accounts.js  ([nom, role] par adresse).
Mesure du 17/12/2026 : 16 comptes, dont 10 inconnus de notre code (Craft
Storage ~99 000 jetons gardes, Marvel ~67 000...) et donc comptes jusqu'ici
comme des COLLECTIONNEURS dans les detenteurs, le ledger et les profils.

Ce que fait ce module :
  * `python -m scraper.comptes_veve` lit la liste, la verifie, et ecrit
    `data/comptes_veve.csv` (adresse, nom, role, vu_depuis).
    Code de sortie 0 = liste inchangee ; 3 = liste CHANGEE (fichier reecrit,
    le workflow le committe puis finit en rouge pour que le filet previenne) ;
    1 = lecture impossible ou liste suspecte (rien n'est ecrit).
  * `charger()` rend l'ensemble des adresses a exclure des detenteurs.
    Ne leve jamais : fichier absent ou illisible -> liste integree du 17/12.

Decision de Preda (17/12) : exclusion EN INTERNE seulement, CONTRAT.md
inchange (aucune colonne ajoutee, aucun champ retire).
Pas de CORS sur le site : lecture cote collecteur uniquement. Le client se
presente sous son vrai nom (User-Agent ci-dessous) ; 1 appel par semaine.
"""
from __future__ import annotations

import csv
import datetime as _dt
import os
import re
import sys
import urllib.request
from typing import Dict, Iterable, Set, Tuple

URL = "https://explorer.collect.app/assets/js/accounts.js"
USER_AGENT = "ScrapeurVeVe/1.0 (+https://github.com/Leonessa2/scrapeur-veve)"
FICHIER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "data", "comptes_veve.csv")
ENTETE = ["adresse", "nom", "role", "vu_depuis"]
ROLES_CONNUS = {"VeVe account", "Comic publisher account", "Burn account"}

# Liste lue le 17/12/2026 (confirmee par le site le 14/12). Filet de secours
# si data/comptes_veve.csv manque : on n'exclut jamais MOINS que ceci.
INTEGREE: Dict[str, Tuple[str, str]] = {
    "0x7be178ba43a9828c22997a3ec3640497d88d2fd3": ("VeVe Collection", "VeVe account"),
    "0xb1af72a77b9065c55cda0680b86655a79b62e42c": ("Market Intermediary", "VeVe account"),
    "0x11ecdc0ad75a55b0a70a7c1abb34c399d825a4b0": ("VeVe Minter", "VeVe account"),
    "0xe5e03888702504fe4714b63b226878e6b0369ba5": ("Collect Market", "VeVe account"),
    "0xaa138c4ac900a15d8658efda9aeb5b856916862f": ("Craft Storage", "VeVe account"),
    "0xea5fdaf74298f949fc5ed802620284c5503561ea": ("StackR", "VeVe account"),
    "0x63903c1c20827c4fed58e09b182fdc5235ac0bd0": ("Withholding account", "VeVe account"),
    "0xdb721de5f825fcb3d2dbe3a4778e34e43ae7c095": ("Promo", "VeVe account"),
    "0xdf74f459a70dc6d2658daab742c532c427f2a30e": ("Slot Free", "VeVe account"),
    "0x84d134af1503b50d5f84581e34ecd38ff79ab703": ("Slot Paid", "VeVe account"),
    "0xc4817870a6a75704985be4f9933643a27739afc1": ("VeVe Store", "VeVe account"),
    "0x39e3816a8c549ec22cd1a34a8cf7034b3941d8b1": ("Burn user", "Burn account"),
    "0x9d27b9efd04f8d1566c9886445b04e2050c2c9f5": ("Marvel", "Comic publisher account"),
    "0x5a4bc62fc4c49a946be594abb7d2d84d235d84d3": ("Dynamite Entertainment", "Comic publisher account"),
    "0x140df6ce6aec84792311da49feedcb817e5ea736": ("Humanoids", "Comic publisher account"),
    "0x0ca1228cc9e74a2e09fa6c5e081d1dc305adaba4": ("ABLAZE Publishing", "Comic publisher account"),
}
DATE_INTEGREE = "2026-12-17"

_LIGNE = re.compile(r"'(0x[0-9a-fA-F]{40})'\s*:\s*\[\s*'([^']*)'\s*,\s*'([^']*)'\s*\]")
MINIMUM = 10          # moins que ca = page changee de forme, on n'ecrit rien


def analyser(texte: str) -> Dict[str, Tuple[str, str]]:
    """accounts.js -> {adresse en minuscules: (nom, role)}."""
    return {a.lower(): (n.strip(), r.strip()) for a, n, r in _LIGNE.findall(texte)}


def verifier(comptes: Dict[str, Tuple[str, str]]) -> str:
    """'' si la liste est credible, sinon la raison du refus."""
    if len(comptes) < MINIMUM:
        return f"seulement {len(comptes)} comptes lus (minimum {MINIMUM})"
    inconnus = sorted({r for _, r in comptes.values()} - ROLES_CONNUS)
    if inconnus:
        return f"role(s) inconnu(s) : {inconnus}"
    for a in ("0xb1af72a77b9065c55cda0680b86655a79b62e42c",
              "0x39e3816a8c549ec22cd1a34a8cf7034b3941d8b1"):
        if a not in comptes:
            return f"compte de base absent : {a}"
    return ""


def lire_fichier(chemin: str = FICHIER) -> Dict[str, Tuple[str, str, str]]:
    """data/comptes_veve.csv -> {adresse: (nom, role, vu_depuis)} ({} si absent)."""
    try:
        with open(chemin, newline="", encoding="utf-8") as f:
            return {r["adresse"].strip().lower(): (r["nom"], r["role"], r["vu_depuis"])
                    for r in csv.DictReader(f) if r.get("adresse")}
    except (OSError, KeyError, csv.Error):
        return {}


def charger(chemin: str = FICHIER) -> Set[str]:
    """Adresses a ne JAMAIS compter comme collectionneurs. Ne leve jamais."""
    return set(INTEGREE) | set(lire_fichier(chemin))


def fusionner(ancien: Dict[str, Tuple[str, str, str]],
              lu: Dict[str, Tuple[str, str]], jour: str) -> Dict[str, Tuple[str, str, str]]:
    """Nouvelle table : garde la date d'apparition des comptes deja connus.
    Un compte retire du site est GARDE (on n'exclut jamais moins) ; il est
    signale par `differences`."""
    neuf = dict(ancien)
    for a, (n, r) in lu.items():
        vu = ancien[a][2] if a in ancien else jour
        neuf[a] = (n, r, vu)
    return neuf


def differences(ancien: Dict[str, Tuple[str, str, str]],
                lu: Dict[str, Tuple[str, str]]) -> Iterable[str]:
    for a in sorted(set(lu) - set(ancien)):
        yield f"NOUVEAU {a} {lu[a][0]} ({lu[a][1]})"
    for a in sorted(set(ancien) - set(lu)):
        yield f"PLUS SUR LE SITE (garde) {a} {ancien[a][0]}"
    for a in sorted(set(ancien) & set(lu)):
        if ancien[a][:2] != lu[a]:
            yield f"CHANGE {a} {ancien[a][:2]} -> {lu[a]}"


def ecrire(table: Dict[str, Tuple[str, str, str]], chemin: str = FICHIER) -> None:
    tmp = chemin + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(ENTETE)
        for a in sorted(table):
            w.writerow([a, *table[a]])
    os.replace(tmp, chemin)


def telecharger(url: str = URL) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def main() -> int:
    jour = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    try:
        lu = analyser(telecharger())
    except Exception as e:                       # site en panne : on ne touche a rien
        print(f"::error::lecture impossible de {URL} : {e}")
        return 1
    raison = verifier(lu)
    if raison:
        print(f"::error::liste refusee, rien ecrit : {raison}")
        return 1
    ancien = lire_fichier()
    if not ancien:                               # premier passage
        ancien = {a: (n, r, DATE_INTEGREE) for a, (n, r) in INTEGREE.items()}
    diffs = list(differences(ancien, lu))
    table = fusionner(ancien, lu, jour)
    ecrire(table)
    print(f"collecte {jour} : {len(lu)} comptes lus, {len(table)} dans le fichier")
    if diffs:
        for d in diffs:
            print(f"::warning::{d}")
        return 3
    print("liste inchangee")
    return 0


if __name__ == "__main__":
    sys.exit(main())
