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

    # 1) versions du Sheet
    revs, tok = [], None
    while True:
        p = {"fields": "nextPageToken,revisions(id,modifiedTime,exportLinks)", "pageSize": 1000}
        if tok: p["pageToken"] = tok
        r = sess.get(f"https://www.googleapis.com/drive/v3/files/{sid}/revisions", params=p, timeout=120)
        if r.status_code != 200:
            try:
                e = r.json().get("error", {}); raisons = [x.get("reason") for x in e.get("errors", [])] + [d.get("reason") for d in e.get("details", []) if isinstance(d, dict)]
            except Exception:
                e, raisons = {}, []
            sys.exit(f"ERREUR Drive {r.status_code} : status={e.get('status')} raisons={raisons}")
        j = r.json()
        revs += j.get("revisions", []); tok = j.get("nextPageToken")
        if not tok: break
    print(f"Versions du Sheet : {len(revs)} (de {revs[0]['modifiedTime']} a {revs[-1]['modifiedTime']})")
    avant_l = [v for v in revs if v["modifiedTime"] < avant]
    if not avant_l:
        sys.exit("ERREUR : aucune version avant " + avant)
    rev = avant_l[-1]
    for v in revs:
        if v["modifiedTime"] >= avant_l[max(0, len(avant_l)-3)]["modifiedTime"] and v["modifiedTime"] <= "2026-12-03T03:00:00Z":
            print("   version", v["id"], v["modifiedTime"], "<- prise" if v is rev else "")
    url = (rev.get("exportLinks") or {}).get(XLSX)
    if not url:
        sys.exit("ERREUR : pas de lien d'export xlsx pour cette version")
    r = sess.get(url, timeout=600); r.raise_for_status()
    print(f"Export xlsx de la version {rev['id']} ({rev['modifiedTime']}) : {len(r.content)/1e6:.1f} Mo")
    wb = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True, data_only=True)
    if TAB not in wb.sheetnames:
        sys.exit(f"ERREUR : onglet {TAB} absent de la version")
    it = wb[TAB].iter_rows(values_only=True)
    h_rev = [("" if c is None else str(c)) for c in next(it)]
    def norm(v):
        if v is None: return ""
        if isinstance(v, float) and v.is_integer(): return int(v)
        if hasattr(v, "isoformat"): return v.isoformat()
        return v
    rows_rev = []
    for row in it:
        d = {h_rev[i]: norm(v) for i, v in enumerate(row) if i < len(h_rev) and h_rev[i]}
        if str(d.get(CLE, "")).strip(): rows_rev.append(d)
    print(f"Version : {len(rows_rev)} fiches, {len(h_rev)} colonnes")

    # 2) onglet actuel
    gc = gspread.authorize(creds); sh = gc.open_by_key(sid); ws = sh.worksheet(TAB)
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
