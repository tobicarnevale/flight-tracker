import json
import os
import sys
from pathlib import Path
from urllib.parse import quote
import requests

SERPAPI_KEY = os.environ["SERPAPI_KEY"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

RUTAS_FILE = Path("rutas.json")
HISTORIAL_FILE = Path("historial_precios.json")

# Cambiar a False cuando no quieras recibir resumen en corridas sin bajas nuevas
AVISAR_SIN_BAJA = True


def cargar_json(ruta_archivo, default):
    if not ruta_archivo.exists():
        return default
    with ruta_archivo.open("r", encoding="utf-8") as f:
        return json.load(f)


def guardar_json(ruta_archivo, data):
    with ruta_archivo.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def construir_link_fallback(ruta):
    query = quote(
        f"Vuelos de {ruta['origen']} a {ruta['destino']} del {ruta['ida']} al {ruta['vuelta']}"
    )
    return f"https://www.google.com/travel/flights?q={query}"


def buscar_mejor_vuelo(ruta):
    url = "https://serpapi.com/search.json"
    params = {
        "engine": "google_flights",
        "departure_id": ruta["origen"],
        "arrival_id": ruta["destino"],
        "outbound_date": ruta["ida"],
        "return_date": ruta["vuelta"],
        "currency": "USD",
        "hl": "es",
        "api_key": SERPAPI_KEY,
    }
    if "max_escalas" in ruta and ruta["max_escalas"] is not None:
        mapa_stops = {0: 1, 1: 2, 2: 3}
        if ruta["max_escalas"] in mapa_stops:
            params["stops"] = mapa_stops[ruta["max_escalas"]]

    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    vuelos = data.get("best_flights") or data.get("other_flights") or []
    link_oferta = (
        data.get("search_metadata", {}).get("google_flights_url")
        or construir_link_fallback(ruta)
    )
    return (vuelos[0], link_oferta) if vuelos else (None, link_oferta)


def enviar_telegram(mensaje):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": mensaje,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
    )
    resp.raise_for_status()


def procesar_ruta(ruta, historial, resumenes):
    nombre = ruta.get("nombre", f"{ruta['origen']}-{ruta['destino']}")
    print(f"\n--- Evaluando: {nombre} ---")

    mejor, link_oferta = buscar_mejor_vuelo(ruta)
    if not mejor:
        msg = f"• <b>{nombre}:</b> sin vuelos disponibles."
        print(msg)
        resumenes.append(msg)
        return False

    precio = mejor.get("price")
    primer_tramo = mejor["flights"][0]
    aerolinea = primer_tramo.get("airline", "Desconocida")
    escalas = len(mejor["flights"]) - 1

    print(f"Mejor precio actual: USD {precio} ({aerolinea}, {escalas} escalas)")

    if precio is None or precio > ruta["precio_objetivo"]:
        print(f"Por encima del objetivo (USD {ruta['precio_objetivo']}).")
        resumenes.append(
            f"• <b>{nombre}:</b> USD {precio} ({aerolinea}) — por encima del tope de USD {ruta['precio_objetivo']}."
        )
        return False

    clave_ruta = f"{ruta['origen']}-{ruta['destino']}_{ruta['ida']}_{ruta['vuelta']}"
    ultimo_alertado = historial.get(clave_ruta, {}).get("ultimo_precio_alertado")

    if ultimo_alertado is not None and precio >= ultimo_alertado:
        print(f"Ya alertado a USD {ultimo_alertado} o menos. Sin cambios.")
        resumenes.append(
            f"• <b>{nombre}:</b> USD {precio} ({aerolinea}) — sin baja nueva (historial: USD {ultimo_alertado}). "
            f'<a href="{link_oferta}">Ver</a>'
        )
        return False

    texto = (
        f"✈️ <b>¡Alerta de vuelo barato!</b>\n"
        f"<b>Búsqueda:</b> {nombre}\n"
        f"<b>Ruta:</b> {ruta['origen']} → {ruta['destino']}\n"
        f"<b>Fechas:</b> {ruta['ida']} al {ruta['vuelta']}\n"
        f"<b>Aerolínea:</b> {aerolinea}\n"
        f"<b>Escalas (ida):</b> {escalas}\n"
        f"<b>Precio actual:</b> USD {precio}"
    )
    if ultimo_alertado is not None:
        texto += f"\n<i>(Antes alertado a USD {ultimo_alertado})</i>"
    if link_oferta:
        texto += f'\n\n🔗 <a href="{link_oferta}">Abrir oferta en Google Flights</a>'

    enviar_telegram(texto)
    print("Alerta enviada a Telegram.")

    historial[clave_ruta] = {
        "nombre": nombre,
        "ultimo_precio_alertado": precio,
        "aerolinea": aerolinea,
    }
    return True


def main():
    rutas = cargar_json(RUTAS_FILE, [])
    if not rutas:
        print("No hay rutas configuradas en rutas.json.")
        return

    historial = cargar_json(HISTORIAL_FILE, {})
    hubo_cambios = False
    resumenes = []

    for ruta in rutas:
        if not ruta.get("activa", True):
            continue
        if procesar_ruta(ruta, historial, resumenes):
            hubo_cambios = True

    if hubo_cambios:
        guardar_json(HISTORIAL_FILE, historial)

    if AVISAR_SIN_BAJA and resumenes:
        cuerpo = "\n".join(resumenes)
        enviar_telegram(f"ℹ️ <b>Chequeo de vuelos (sin bajas nuevas):</b>\n{cuerpo}")
        print("Resumen enviado a Telegram.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error en la ejecución: {e}", file=sys.stderr)
        sys.exit(1)
