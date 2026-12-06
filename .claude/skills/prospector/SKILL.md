---
name: prospector
description: "Scrapes local business leads from Google Maps using Apify and creates an Airtable base with all relevant data and a WhatsApp URL field per lead. Use when the user says /prospector, wants to prospect leads, scrape businesses into Airtable, or build a lead database. Requires APIFY_TOKEN and AIRTABLE_TOKEN set by the user outside the chat, plus niche and zone."
---

# Skill: Prospector

Scrapes Google Maps leads via Apify → crea una base Airtable `Leads [Nicho] [Zona]` con datos relevantes y un campo WhatsApp con link directo por lead.

## Credenciales

El script lee dos variables: `APIFY_TOKEN` y `AIRTABLE_TOKEN`. Las busca primero
en el entorno y, si faltan, en `~/.config/prospector/env` (una por línea,
formato `KEY=valor`).

**Nunca pidas los tokens en el chat ni los pongas en un comando.** Lo que se
escribe en la conversación o en la línea de comandos queda en el historial.
Si faltan, el script se detiene con un aviso: pide al usuario que cree el
archivo él mismo, desde su terminal y fuera de la conversación:

```bash
mkdir -p ~/.config/prospector
cat > ~/.config/prospector/env   # pegar las dos líneas y cerrar con Ctrl+D
chmod 600 ~/.config/prospector/env
```

| Variable | Dónde se obtiene |
|---|---|
| `APIFY_TOKEN` | apify.com → Settings → API & Integrations |
| `AIRTABLE_TOKEN` | airtable.com/create/tokens. Scopes: `schema.bases:write`, `schema.bases:read`, `data.records:write` |

## Inputs

Pide al usuario lo que falte antes de ejecutar:

| Input | Notas |
|---|---|
| `niche` | Ej.: "clínicas dentales", "restaurantes", "inmobiliarias" |
| `zone` | Ej.: "Madrid", "Valencia", "Sevilla" |
| `max_results` | Opcional, 200 por defecto |
| `workspace_id` | Opcional. Se detecta solo; si falla, abre cualquier base en Airtable y copia el `wsp…` de la URL |

## Ejecución

El script está en este mismo directorio. Ejecútalo desde ahí, sin copiarlo a
otro sitio:

```bash
pip3 install -q requests
python3 .claude/skills/prospector/prospector.py \
  --niche "NICHE" \
  --zone "ZONE" \
  --max-results 200
```

La ruta es relativa a la raíz del repositorio. Si la skill está instalada en
`~/.claude/skills/`, usa `~/.claude/skills/prospector/prospector.py`.

Si falla con `workspace_id not found`, añade `--workspace-id "wspXXXXXXXX"`.

### Requisitos de red

El script necesita salida HTTPS hacia `api.apify.com`, `api.airtable.com` y
`nominatim.openstreetmap.org`. En entornos con política de egress restringida
(por ejemplo Claude Code en la web) esos hosts pueden estar bloqueados y el
proxy responde `403` al CONNECT. En ese caso, ejecutá la skill en local.

### Cobertura geográfica

El script geocodifica `zone` y le pasa a Apify `zoom: 12`, que cubre
aproximadamente el radio de una ciudad. Para una provincia o región amplia,
corré una vez por ciudad en lugar de usar el nombre de la provincia, y
consolidá las bases después.

## Campos que crea en Airtable

| Campo | Tipo |
|---|---|
| Empresa | Texto |
| Teléfono | Teléfono |
| Rating | Número (1 decimal) |
| Reseñas | Número |
| Categoría | Texto |
| Dirección | Texto |
| Ciudad | Texto |
| Web | URL |
| Google Maps | URL |
| WhatsApp | Fórmula URL (clickeable) |

### Fórmula del campo WhatsApp

```
"https://wa.me/" & SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({Teléfono}, "+", ""), " ", ""), "-", ""), "(", "") & "?text=Hola%2C%20hablo%20con%20" & SUBSTITUTE({Empresa}, " ", "%20") & "%3F"
```

## Botón WhatsApp verde (paso manual — 30 seg)

La API de Airtable no soporta crear campos Button programáticamente. El script crea el campo WhatsApp como fórmula URL funcional. Para convertirlo en botón verde visual:

1. Abrí la base → click en **+** al final de las columnas
2. Tipo: **Button** · Nombre: `WhatsApp` · Label: `WhatsApp` · Color: verde
3. Action: **Open URL** → activar fórmula → pegar la fórmula de arriba
4. Save

## Manejo de errores

| Error | Causa | Solución |
|---|---|---|
| Faltan credenciales | `APIFY_TOKEN` o `AIRTABLE_TOKEN` sin definir | Ver «Credenciales»; no pedirlos en el chat |
| Apify 401 | Token inválido | Verificar en apify.com |
| Apify FAILED / 0 resultados | Scraper falló o término sin resultados | Reintentar con nicho más genérico |
| Airtable 403 | Token sin permisos | Agregar scopes `schema.bases:write`, `data.records:write`, `schema.bases:read` |
| workspace_id not found | Sin bases existentes para auto-detectar | Crear una base vacía en Airtable primero, o pasar `--workspace-id` |
| ProxyError / 403 al CONNECT | Host bloqueado por la política de red del entorno | Ejecutar en local (ver "Requisitos de red") |

