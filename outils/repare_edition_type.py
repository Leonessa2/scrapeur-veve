# ⚠️ DEPOT : Leonessa2/scrapeur-veve · CHEMIN : outils/repare_edition_type.py (24/12/2026)
"""🩹 Vide les types d'edition qui ont glisse d'une fiche a l'autre.

Du 05/12 au 24/12/2026, une fiche SANS type d'edition gardait dans le Sheet le
type de la fiche qui occupait sa ligne la veille (cause et correctif : voir
`scraper/ecriture_sure.py`). La liste `data/edition_type_glissees.csv` vient de
l'historique git du cache d'enrichissement : fiches nees sans type, qui en ont
gagne un depuis, avec la valeur glissee. `*` = fiche encore sans type au cache,
donc toute valeur de l'onglet a glisse.

Une cellule n'est videe que si elle porte ENCORE la valeur glissee : une valeur
arrivee depuis n'est pas touchee. Rien d'autre n'est ecrit.
Env : GOOGLE_SERVICE_ACCOUNT_JSON, SHEET_ID, APPLIQUER (oui/non, defaut non).
"""
import collections, csv, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LISTE = "data/edition_type_glissees.csv"
ONGLETS = ("🟢C-COMICS", "🔵C-COLLECTIBLE")


def charger(chemin=LISTE):
    with open(chemin, encoding="utf-8", newline="") as f:
        return {r["veve_uuid"]: r["valeur_glissee"] for r in csv.DictReader(f)}


def a_vider(uuids, types, glissees):
    """Numeros de ligne (1 = en-tete) dont la cellule porte encore la valeur glissee."""
    lignes, autres = [], []
    for i, uid in enumerate(uuids[1:], start=2):
        faux = glissees.get(str(uid).strip())
        v = str(types[i - 1] if i - 1 < len(types) else "").strip()
        if faux is None or v == "":
            continue
        (lignes if faux == "*" or v == faux else autres).append(i)
    return lignes, autres


def plages(lignes, lettre):
    """Regroupe les lignes qui se suivent : [4,5,9] -> ['F4:F5', 'F9:F9']."""
    out = []
    for n in sorted(lignes):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [f"{lettre}{a}:{lettre}{b}" for a, b in out]


def main():
    from gspread.utils import ValueRenderOption, rowcol_to_a1
    from scraper.sheets import _client
    appliquer = os.environ.get("APPLIQUER", "non").strip().lower() == "oui"
    glissees = charger()
    print(f"Liste : {len(glissees)} fiches.")
    sh = _client().open_by_key(os.environ["SHEET_ID"].strip())
    brut = ValueRenderOption.unformatted
    total = 0
    for nom in ONGLETS:
        ws = sh.worksheet(nom)
        tete = [str(c) for c in ws.row_values(1)]
        iu, it = tete.index("veve_uuid") + 1, tete.index("edition_type") + 1
        uuids = ws.col_values(iu, value_render_option=brut)
        types = ws.col_values(it, value_render_option=brut)
        lignes, autres = a_vider(uuids, types, glissees)
        lettre = rowcol_to_a1(1, it).rstrip("1")
        p = plages(lignes, lettre)
        print(f"{nom} : {len(uuids) - 1} fiches, colonne {lettre} ; {len(lignes)} a vider "
              f"({len(p)} plages) ; {len(autres)} portent une autre valeur (laissees). "
              f"Valeurs : {collections.Counter(str(types[i - 1]) for i in lignes).most_common(6)}")
        for i in autres[:10]:
            print(f"    laissee : ligne {i}, {uuids[i - 1]} = {types[i - 1]!r}, attendu {glissees[uuids[i - 1]]!r}")
        if appliquer and p:
            for k in range(0, len(p), 300):
                ws.batch_clear(p[k:k + 300])
            relu = ws.col_values(it, value_render_option=brut)
            reste, _ = a_vider(ws.col_values(iu, value_render_option=brut), relu, glissees)
            print(f"  ✅ vide ; relu : {len(reste)} restante(s).")
            if reste:
                sys.exit("ERREUR : il reste des cellules glissees.")
        total += len(lignes)
    print(f"Total : {total}. " + ("Ecrit." if appliquer else "SIMULATION : rien ecrit (APPLIQUER=oui)."))


if __name__ == "__main__":
    main()
