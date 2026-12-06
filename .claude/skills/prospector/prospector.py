#!/usr/bin/env python3
"""
Prospector: Scrape Google Maps leads via Apify → Airtable base con botón WhatsApp
Usage: python3 prospector.py --niche NICHE --zone ZONE

Las credenciales se leen de las variables de entorno APIFY_TOKEN y
AIRTABLE_TOKEN o, si faltan, del archivo ~/.config/prospector/env
(líneas KEY=VALUE). Nunca se pasan por línea de comandos.
"""
import argparse
import os
import time
import sys
import requests

ACTOR_ID = "nwua9Gu5YrADL7ZDj"  # compass/crawler-google-places
APIFY_API = "https://api.apify.com/v2"
ENV_FILE = os.path.expanduser("~/.config/prospector/env")


# ─── Credenciales ─────────────────────────────────────────────────────────────

def _read_env_file(path):
    values = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                if key.startswith("export "):
                    key = key[len("export "):].strip()
                values[key] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return values


def load_credentials():
    """Devuelve (apify_token, airtable_token) sin imprimirlos nunca."""
    file_values = _read_env_file(ENV_FILE)
    apify = os.environ.get("APIFY_TOKEN") or file_values.get("APIFY_TOKEN")
    airtable = os.environ.get("AIRTABLE_TOKEN") or file_values.get("AIRTABLE_TOKEN")
    missing = [n for n, v in (("APIFY_TOKEN", apify), ("AIRTABLE_TOKEN", airtable)) if not v]
    if missing:
        sys.exit(
            f"❌ Faltan credenciales: {', '.join(missing)}.\n"
            f"   Defínelas como variables de entorno o en {ENV_FILE}\n"
            "   (una por línea, formato KEY=valor). No las pegues en el chat."
        )
    return apify, airtable


def _check(r, service):
    """Como raise_for_status, pero sin volcar URL ni cabeceras al error."""
    if r.status_code >= 400:
        sys.exit(f"❌ {service} respondió {r.status_code}: {r.text[:200]}")


# ─── Geocoding ────────────────────────────────────────────────────────────────

def geocode_zone(zone):
    """Devuelve (lat, lng, country_code) de la zona via Nominatim (OSM, sin key)."""
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": zone, "format": "json", "limit": 1, "addressdetails": 1},
            headers={"User-Agent": "prospector-skill/1.0"},
            timeout=10,
        )
        r.raise_for_status()
        results = r.json()
        if results:
            lat = float(results[0]["lat"])
            lng = float(results[0]["lon"])
            cc = results[0].get("address", {}).get("country_code", "").upper()
            return lat, lng, cc
    except Exception as e:
        print(f"   ⚠️  Geocoding falló ({e}), se scrapea sin coordenadas")
    return None, None, None


# ─── Apify ────────────────────────────────────────────────────────────────────

def scrape_leads(api_key, niche, zone, max_results):
    # El token va en la cabecera Authorization, nunca en la URL: así no aparece
    # en mensajes de error, logs de proxies ni historiales.
    apify = requests.Session()
    apify.headers["Authorization"] = f"Bearer {api_key}"

    query = f"{niche} en {zone}"
    print(f"🔍 Scrapeando '{niche}' en '{zone}'...")

    lat, lng, country_code = geocode_zone(zone)
    if lat:
        print(f"   📍 {lat:.4f}, {lng:.4f} ({country_code})")
    else:
        print(f"   ⚠️  Sin coordenadas — los resultados podrían incluir otras zonas")

    payload = {
        "searchStringsArray": [query],
        "maxCrawledPlaces": max_results,
        "language": "es",
        "maxImages": 0,
        "maxReviews": 0,
        "includeHistogram": False,
        "includeOpeningHours": False,
        "includeWebResults": False,
    }
    if lat:
        payload["lat"] = lat
        payload["lng"] = lng
        payload["zoom"] = 12

    r = apify.post(f"{APIFY_API}/acts/{ACTOR_ID}/runs", json=payload, timeout=30)
    _check(r, "Apify")
    run_id = r.json()["data"]["id"]
    print(f"   Run: {run_id}")

    while True:
        r = apify.get(f"{APIFY_API}/actor-runs/{run_id}", timeout=15)
        _check(r, "Apify")
        data = r.json()["data"]
        status = data["status"]
        count = data.get("stats", {}).get("itemCount", 0)
        print(f"   Estado: {status} | Leads: {count}", end="\r", flush=True)

        if status == "SUCCEEDED":
            print()
            break
        if status in ("FAILED", "ABORTED", "TIMED-OUT"):
            print()
            sys.exit(f"❌ Apify falló: {status}")
        time.sleep(8)

    r = apify.get(f"{APIFY_API}/actor-runs/{run_id}/dataset/items", timeout=60)
    _check(r, "Apify")
    leads = r.json()

    if country_code:
        before = len(leads)
        leads = [
            l for l in leads
            if (l.get("countryCode") or "").upper() == country_code
        ]
        removed = before - len(leads)
        if removed:
            print(f"   🗑️  {removed} leads de otros países descartados")

    print(f"✅ {len(leads)} leads de {zone}\n")
    return leads


# ─── Airtable ─────────────────────────────────────────────────────────────────

def get_workspace_id(token):
    headers = {"Authorization": f"Bearer {token}"}
    r = requests.get("https://api.airtable.com/v0/meta/bases", headers=headers, timeout=15)
    if r.status_code == 200:
        bases = r.json().get("bases", [])
        for base in bases:
            base_id = base.get("id")
            if not base_id:
                continue
            r2 = requests.get(f"https://api.airtable.com/v0/meta/bases/{base_id}", headers=headers, timeout=15)
            if r2.status_code == 200:
                wid = r2.json().get("workspaceId")
                if wid:
                    return wid
    raise SystemExit(
        "❌ No se pudo detectar workspace ID automáticamente.\n"
        "   Solución: abre airtable.com, entrá a tu workspace, mirá la URL\n"
        "   (formato: wspXXXXXXXX) y agregá --workspace-id 'wspXXXXXXXX' al comando."
    )


def _wa_formula():
    return (
        '"https://wa.me/" '
        '& SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({Teléfono}, "+", ""), " ", ""), "-", ""), "(", "") '
        '& "?text=Hola%2C%20hablo%20con%20" & SUBSTITUTE({Empresa}, " ", "%20") & "%3F"'
    )


def _base_fields():
    return [
        {"name": "Empresa",     "type": "singleLineText"},
        {"name": "Teléfono",    "type": "phoneNumber"},
        {"name": "Rating",      "type": "number",    "options": {"precision": 1}},
        {"name": "Reseñas",     "type": "number",    "options": {"precision": 0}},
        {"name": "Categoría",   "type": "singleLineText"},
        {"name": "Dirección",   "type": "singleLineText"},
        {"name": "Ciudad",      "type": "singleLineText"},
        {"name": "Web",         "type": "url"},
        {"name": "Google Maps", "type": "url"},
    ]


def create_base(token, name, workspace_id):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    print(f"📋 Creando base '{name}'...")

    payload = {
        "name": name,
        "workspaceId": workspace_id,
        "tables": [{"name": "Leads", "fields": _base_fields()}],
    }
    r = requests.post("https://api.airtable.com/v0/meta/bases", headers=headers, json=payload, timeout=30)
    _check(r, "Airtable")

    data = r.json()
    base_id = data["id"]
    table_id = data["tables"][0]["id"]
    print(f"   Base ID: {base_id}")

    print(f"   Agregando campo WhatsApp...")
    field_url = f"https://api.airtable.com/v0/meta/bases/{base_id}/tables/{table_id}/fields"
    wa_formula = _wa_formula()

    r = requests.post(field_url, headers=headers, json={
        "name": "WhatsApp",
        "type": "button",
        "options": {
            "label": "💬 Abrir WA",
            "style": {"backgroundColor": "greenDark1", "textColor": "white"},
            "action": {"type": "openUrl", "url": {"type": "formula", "formulaText": wa_formula}},
        }
    }, timeout=15)

    if r.status_code not in (200, 201):
        r = requests.post(field_url, headers=headers, json={
            "name": "WhatsApp",
            "type": "formula",
            "options": {"formula": wa_formula}
        }, timeout=15)
        if r.status_code not in (200, 201):
            print(f"   ⚠️  Campo WhatsApp no se pudo agregar: {r.text[:200]}")
        else:
            print(f"   ✅ Campo fórmula URL agregado (clickeable)")
    else:
        print(f"   ✅ Botón WhatsApp agregado")

    print()
    return base_id, table_id


def clean_phone(raw):
    if not raw:
        return ""
    return "".join(c for c in raw if c.isdigit() or c == "+")


def upload_records(token, base_id, table_id, leads):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    url = f"https://api.airtable.com/v0/{base_id}/{table_id}"

    records = []
    for lead in leads:
        cat = lead.get("categoryName") or lead.get("category") or ""
        if not cat and lead.get("categories"):
            cat = lead["categories"][0] if isinstance(lead["categories"], list) else str(lead["categories"])

        phone_raw = lead.get("phoneUnformatted") or lead.get("phone") or ""

        fields = {
            "Empresa":   (lead.get("title") or "").strip(),
            "Teléfono":  clean_phone(phone_raw),
            "Categoría": cat,
            "Dirección": lead.get("address") or "",
            "Ciudad":    lead.get("city") or "",
        }
        if lead.get("totalScore") is not None:
            try:
                fields["Rating"] = round(float(lead["totalScore"]), 1)
            except (TypeError, ValueError):
                pass
        if lead.get("reviewsCount") is not None:
            try:
                fields["Reseñas"] = int(lead["reviewsCount"])
            except (TypeError, ValueError):
                pass
        if lead.get("website"):
            fields["Web"] = lead["website"]
        if lead.get("url"):
            fields["Google Maps"] = lead["url"]

        records.append({"fields": fields})

    print(f"⬆️  Subiendo {len(records)} registros...")
    total = 0
    for i in range(0, len(records), 10):
        batch = records[i : i + 10]
        r = requests.post(url, headers=headers, json={"records": batch}, timeout=30)
        if r.status_code != 200:
            print(f"\n   ⚠️  Error en batch {i}: {r.status_code} — {r.text[:200]}")
            continue
        total += len(batch)
        print(f"   Subidos: {total}/{len(records)}", end="\r", flush=True)
        time.sleep(0.2)

    print()
    return total


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(description="Scrape leads → Airtable con botón WhatsApp")
    p.add_argument("--niche",           required=True,  help='Ej: "clínicas dentales"')
    p.add_argument("--zone",            required=True,  help='Ej: "Madrid"')
    p.add_argument("--max-results",     type=int, default=200)
    p.add_argument("--workspace-id",    default=None,   help="Airtable workspace ID (auto-detectado si se omite)")
    args = p.parse_args()
    apify_token, airtable_token = load_credentials()

    base_name = f"Leads {args.niche.title()} {args.zone.title()}"

    leads = scrape_leads(apify_token, args.niche, args.zone, args.max_results)
    if not leads:
        sys.exit("❌ Apify no devolvió resultados. Probá con un nicho o zona diferente.")

    workspace_id = args.workspace_id or get_workspace_id(airtable_token)
    print(f"   Workspace: {workspace_id}")

    base_id, table_id = create_base(airtable_token, base_name, workspace_id)

    uploaded = upload_records(airtable_token, base_id, table_id, leads)

    print(f"\n✅ Listo! {uploaded}/{len(leads)} leads en '{base_name}'")
    print(f"🔗 https://airtable.com/{base_id}")
    print(f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🟢 ÚLTIMO PASO: botón WhatsApp verde (30 seg en Airtable)
   La API de Airtable no permite crear botones programáticamente.

   1. Abrí la base → click en + al final de las columnas
   2. Tipo: Button
   3. Nombre del campo: WhatsApp
   4. Label del botón: WhatsApp
   5. Color: verde
   6. Action: Open URL → activar fórmula → pegar esto:

"https://wa.me/" & SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({{Teléfono}}, "+", ""), " ", ""), "-", ""), "(", "") & "?text=Hola%2C%20hablo%20con%20" & SUBSTITUTE({{Empresa}}, " ", "%20") & "%3F"

   7. Save 🎉
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━""")


if __name__ == "__main__":
    main()
