from datetime import date, timedelta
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

# True: envía 1 resumen diario con el mejor precio encontrado aunque no haya baja nueva
AVISAR_SIN_BAJA = True


def cargar_json(ruta_archivo, default):
    if not ruta_archivo.exists():
        return default
    with ruta_archivo.open("r", encoding="utf-8") as f:
        return json.load(f)


def guardar_json(ruta_archivo, data):
    with ruta_archivo.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def generar_combinaciones_fechas(ruta):
    ida_base = date.fromisoformat(ruta["ida"])
    vuelta_base = date.fromisoformat(ruta["vuelta"])
    flex_ida = int(ruta.get("flex_ida_dias", 0))
    flex_vuelta = int(ruta.get("flex_vuelta_dias", 0))
    dur_min = ruta.get("duracion_min")
    dur_max = ruta.get("duracion_max")

    idas = [ida_base + timedelta(days=d) for d in range(-flex_ida, flex_ida + 1)]
    vueltas = [vuelta_base + timedelta(days=d) for d in range(-flex_vuelta, flex_vuelta + 1)]

    combinaciones = []
    for f_ida in idas:
        for f_vuelta in vueltas:
            dias_viaje = (f_vuelta - f_ida).days
            if dias_viaje <= 0:
                continue
            if dur_min is not None and dias_viaje < int(dur_min):
                continue
            if dur_max is not None and dias_viaje > int(dur_max):
                continue
            combinaciones.append((f_ida.isoformat(), f_vuelta.isoformat()))

    return combinaciones


def construir_link_fallback(origen, destino, ida, vuelta):
    query = quote(f"Vuelos de {origen} a {destino} del {ida} al {vuelta}")
    return f"https://www.google.com/travel/flights?q={query}"


def buscar_mejor_vuelo(origen, destino, ida, vuelta, max_escalas=None):
    url = "https://serpapi.com/search.json"
    params = {
        "engine": "google_flights",
        "departure_id": origen,
        "arrival_id": destino,
        "outbound_date": ida,
        "return_date": vuelta,
        "currency": "USD",
        "hl": "es",
        "api_key": SERPAPI_KEY,
    }
    if max_escalas is not None:
        mapa_stops = {0: 1, 1: 2, 2: 3}
        if max_escalas in mapa_stops:
            params["stops"] = mapa_stops[max_escalas]

    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    vuelos = data.get("best_flights") or data.get("other_flights") or []
    link_oferta = (
        data.get("search_metadata", {}).get("google_flights_url")
        or construir_link_fallback(origen, destino, ida, vuelta)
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
    combinaciones = generar_combinaciones_fechas(ruta)
    print(f"\n=== {nombre} ({len(combinaciones)} combinaciones de fechas) ===")

    hubo_cambios = False
    mejor_del_dia = None  # Guarda (precio, ida, vuelta, aerolinea, link)

    for ida, vuelta in combinaciones:
        print(f"Consultando {ruta['origen']} -> {ruta['destino']} | {ida} al {vuelta}...")
        mejor, link_oferta = buscar_mejor_vuelo(
            ruta["origen"],
            ruta["destino"],
            ida,
            vuelta,
            ruta.get("max_escalas"),
        )
        if not mejor:
            print("  Sin vuelos disponibles.")
            continue

        precio = mejor.get("price")
        primer_tramo = mejor["flights"][0]
        aerolinea = primer_tramo.get("airline", "Desconocida")
        escalas = len(mejor["flights"]) - 1
        print(f"  Mejor precio: USD {precio} ({aerolinea}, {escalas} escalas)")

        if precio is not None:
            if mejor_del_dia is None or precio < mejor_del_dia[0]:
                mejor_del_dia = (precio, ida, vuelta, aerolinea, link_oferta)

        if precio is None or precio > ruta["precio_objetivo"]:
            continue

        clave_ruta = f"{ruta['origen']}-{ruta['destino']}_{ida}_{vuelta}"
        ultimo_alertado = historial.get(clave_ruta, {}).get("ultimo_precio_alertado")

        if ultimo_alertado is not None and precio >= ultimo_alertado:
            print(f"  Ya alertado a USD {ultimo_alertado} o menos.")
            continue

        texto = (
            f"✈️ <b>¡Alerta de vuelo barato!</b>\n"
            f"<b>Búsqueda:</b> {nombre}\n"
            f"<b>Ruta:</b> {ruta['origen']} → {ruta['destino']}\n"
            f"<b>Fechas:</b> {ida} al {vuelta}\n"
            f"<b>Aerolínea:</b> {aerolinea}\n"
            f"<b>Escalas (ida):</b> {escalas}\n"
            f"<b>Precio actual:</b> USD {precio}"
        )
        if ultimo_alertado is not None:
            texto += f"\n<i>(Antes alertado a USD {ultimo_alertado})</i>"
        if link_oferta:
            texto += f'\n\n🔗 <a href="{link_oferta}">Abrir oferta en Google Flights</a>'

        enviar_telegram(texto)
        print("  -> Alerta enviada a Telegram.")

        historial[clave_ruta] = {
            "nombre": nombre,
            "ultimo_precio_alertado": precio,
            "aerolinea": aerolinea,
        }
        hubo_cambios = True

    if mejor_del_dia:
        p, f_ida, f_vuelta, aero, lnk = mejor_del_dia
        resumenes.append(
            f"• <b>{nombre}:</b> mejor opción USD {p} ({aero}, {f_ida} al {f_vuelta}) — tope USD {ruta['precio_objetivo']}. "
            f'<a href="{lnk}">Ver</a>'
        )
    else:
        resumenes.append(f"• <b>{nombre}:</b> sin vuelos disponibles en el rango.")

    return hubo_cambios, len(combinaciones)


def main():
    rutas = cargar_json(RUTAS_FILE, [])
    if not rutas:
        print("No hay rutas configuradas en rutas.json.")
        return

    historial = cargar_json(HISTORIAL_FILE, {})
    hubo_cambios = False
    resumenes = []
    consultas_totales = 0

    for ruta in rutas:
        if not ruta.get("activa", True):
            continue
        cambio_ruta, n_consultas = procesar_ruta(ruta, historial, resumenes)
        consultas_totales += n_consultas
        if cambio_ruta:
            hubo_cambios = True

    print(f"\nTotal de consultas SerpApi usadas en esta corrida: {consultas_totales}")

    if hubo_cambios:
        guardar_json(HISTORIAL_FILE, historial)

    if AVISAR_SIN_BAJA and resumenes:
        cuerpo = "\n".join(resumenes)
        enviar_telegram(
            f"ℹ️ <b>Resumen diario ({consultas_totales} búsquedas):</b>\n{cuerpo}"
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error en la ejecución: {e}", file=sys.stderr)
        sys.exit(1)
