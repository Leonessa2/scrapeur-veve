# ⚠️ DEPOT : Leonessa2/scrapeur-veve · CHEMIN : outils/repare_comics.py (04/12/2026)
"""🩹 Reparation de l'onglet 🟢C-COMICS (incident du 03/12/2026).

Ce qui s'est passe : le 03/12 a 00:21 UTC, un `daily` (cron tardif de la veille)
a vide l'onglet (ws.clear) puis son ecriture a echoue (APIError 409). Le daily
suivant a relu un onglet vide et n'y a remis que les fiches du tracker du jour
(141, puis 235). 18 495 fiches avant l'incident.

Methode : on reprend l'onglet dans l'historique des versions du Sheet (Drive v3,
derniere version AVANT l'incident, export xlsx = valeurs typees), puis on
FUSIONNE avec l'onglet actuel : pour une fiche presente des deux cotes, la valeur
actuelle non vide gagne (plus fraiche), sauf `first_seen` (on garde l'origine).
Ecriture SANS effacement prealable (resize + update) : un echec en route ne vide
plus rien.

Env : GOOGLE_SERVICE_ACCOUNT_JSON, SHEET_ID, AVANT (ISO UTC, defaut
2026-12-03T00:20:00Z), APPLIQUER (oui/non, defaut non), MIN_LIGNES (18495).
"""
import io, json, os, sys
from google.oauth2.service_account import Credentials
from google.auth.transport.requests import AuthorizedSession
import gspread
import openpyxl

TAB = "🟢C-COMICS"
CLE = "veve_uuid"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

def main():
    sid = os.environ["SHEET_ID"].strip()
    avant = os.environ.get("AVANT", "2026-12-03T00:20:00Z").strip()
    appliquer = os.environ.get("APPLIQUER", "non").strip().lower() == "oui"
    min_lignes = int(os.environ.get("MIN_LIGNES", "18495"))
    creds = Credentials.from_service_account_info(
        json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive.readonly"])
    sess = AuthorizedSession(creds)

    if os.environ.get("COMPTER", "") == "oui":
        g = gspread.authorize(creds).open_by_key(sid)
        for t in (TAB, "🔵C-COLLECTIBLE"):
            v = g.worksheet(t).col_values(1)
            print(f"COMPTE {t} : {len([x for x in v[1:] if str(x).strip()])} fiches (lignes de la grille : {g.worksheet(t).row_count})")
        return
    # 1) SOURCE : une COPIE du Sheet faite par Preda depuis l'historique des
    #    versions (l'API Drive ne rend que les versions recentes). Retrouvee par
    #    son NOM (aucun identifiant dans le chat) parmi les fichiers partages
    #    avec la cle.
    nom = os.environ.get("COPIE_NOM", "Sauvegarde C-COMICS 02-12").strip()
    q = "name = '" + nom.replace("'", "\\'") + "' and mimeType = 'application/vnd.google-apps.spreadsheet' and trashed = false"
    r = sess.get("https://www.googleapis.com/drive/v3/files", params={"q": q, "fields": "files(id,name,createdTime,modifiedTime)", "includeItemsFromAllDrives": "true", "supportsAllDrives": "true"}, timeout=120)
    if r.status_code != 200:
        sys.exit(f"ERREUR Drive {r.status_code}")
    fichiers = r.json().get("files", [])
    print(f"Copies trouvees au nom « {nom} » : {len(fichiers)}")
    if len(fichiers) != 1:
        sys.exit("ERREUR : il faut exactement UNE copie a ce nom, partagee avec la cle.")
    gc = gspread.authorize(creds)
    src = gc.open_by_key(fichiers[0]["id"])
    print(f"Copie creee le {fichiers[0]['createdTime']}")
    vals_rev = src.worksheet(TAB).get_all_values(value_render_option="UNFORMATTED_VALUE")
    h_rev = [str(c) for c in vals_rev[0]]
    rows_rev = []
    for row in vals_rev[1:]:
        d = {h_rev[i]: row[i] for i in range(min(len(row), len(h_rev))) if h_rev[i]}
        if str(d.get(CLE, "")).strip(): rows_rev.append(d)
    print(f"Copie : {len(rows_rev)} fiches, {len(h_rev)} colonnes")

    # 2) onglet actuel
    sh = gc.open_by_key(sid); ws = sh.worksheet(TAB)
    vals = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
    h_cur = [str(c) for c in vals[0]]
    rows_cur = [dict(zip(h_cur, r)) for r in vals[1:] if r and str(dict(zip(h_cur, r)).get(CLE, "")).strip()]
    print(f"Actuel : {len(rows_cur)} fiches, {len(h_cur)} colonnes")
    manquent = [c for c in h_cur if c not in h_rev]
    if manquent: print(f"  colonnes actuelles absentes de la version (laissees vides pour les anciennes fiches) : {manquent}")

    # 3) fusion
    fus = {str(d[CLE]).strip(): {c: d.get(c, "") for c in h_cur} for d in rows_rev}
    n_both = n_new = 0
    for d in rows_cur:
        k = str(d[CLE]).strip()
        if k in fus:
            n_both += 1; base = fus[k]
            for c in h_cur:
                v = d.get(c, "")
                if c == "first_seen" and str(base.get(c, "")).strip():
                    continue
                if str(v).strip() != "":
                    base[c] = v
        else:
            n_new += 1; fus[k] = {c: d.get(c, "") for c in h_cur}
    recs = sorted(fus.values(), key=lambda r: (str(r.get("releaseDate", "")), str(r.get("name", ""))), reverse=True)
    print(f"Fusion : {len(recs)} fiches ({len(rows_rev)} de la version, {n_both} mises a jour par l'actuel, {n_new} nouvelles)")
    if len(recs) < min_lignes:
        sys.exit(f"ERREUR : {len(recs)} < {min_lignes} — rien ecrit.")
    if not appliquer:
        print("SIMULATION : rien ecrit (APPLIQUER=oui pour ecrire)."); return
    grid = [h_cur] + [[r.get(c, "") for c in h_cur] for r in recs]
    if ws.row_count < len(grid):
        ws.resize(rows=len(grid))
    ws.update(range_name="A1", values=grid, value_input_option="RAW")
    n = len([x for x in ws.col_values(1)[1:] if str(x).strip()])
    print(f"✅ Ecrit : {len(grid)-1} fiches ; relu : {n} fiches dans {TAB}.")
    if n < min_lignes:
        sys.exit("ERREUR : relecture insuffisante")

if __name__ == "__main__":
    main()
