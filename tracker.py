import os
import sys
import requests

# Credenciales desde variables de entorno (GitHub Secrets)
SERPAPI_KEY = os.environ["SERPAPI_KEY"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

# Configuración de la búsqueda (v1.0)
ORIGEN = "AEP"          # o "EZE"
DESTINO = "GIG"
IDA = "2027-03-05"
VUELTA = "2027-03-15"
PRECIO_OBJETIVO = 300   # en USD


def buscar_mejor_vuelo():
    url = "https://serpapi.com/search.json"
    params = {
        "engine": "google_flights",
        "departure_id": ORIGEN,
        "arrival_id": DESTINO,
        "outbound_date": IDA,
        "return_date": VUELTA,
        "currency": "USD",
        "hl": "es",
        "api_key": SERPAPI_KEY,
    }
    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    vuelos = data.get("best_flights") or data.get("other_flights") or []
    return vuelos[0] if vuelos else None


def enviar_telegram(mensaje):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": mensaje, "parse_mode": "HTML"},
        timeout=15,
    )
    resp.raise_for_status()


def main():
    mejor = buscar_mejor_vuelo()
    if not mejor:
        print("No se encontraron vuelos para esa ruta/fechas.")
        return

    precio = mejor.get("price")
    primer_tramo = mejor["flights"][0]
    aerolinea = primer_tramo.get("airline", "Desconocida")
    escalas = len(mejor["flights"]) - 1

    print(f"Mejor precio actual: USD {precio} ({aerolinea}, {escalas} escalas)")

    if precio is not None and precio <= PRECIO_OBJETIVO:
        texto = (
            f"✈️ <b>Alerta de vuelo barato</b>\n"
            f"<b>Ruta:</b> {ORIGEN} → {DESTINO}\n"
            f"<b>Fechas:</b> {IDA} al {VUELTA}\n"
            f"<b>Aerolínea:</b> {aerolinea}\n"
            f"<b>Escalas (ida):</b> {escalas}\n"
            f"<b>Precio:</b> USD {precio}"
        )
        enviar_telegram(texto)
        print("Alerta enviada a Telegram.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error en la ejecución: {e}", file=sys.stderr)
        sys.exit(1)
