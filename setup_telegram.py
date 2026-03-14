"""
setup_telegram.py — Asistente de configuración para Telegram Bot
================================================================
Pasos que realiza este script:
  1. Solicita (o lee del .env) el token del bot
  2. Llama a getUpdates para encontrar mensajes recientes al bot
  3. Muestra el Chat ID de quien haya escrito al bot
  4. Actualiza automáticamente el .env con TELEGRAM_CHAT_ID

ANTES de ejecutar este script:
  a) Ve a Telegram y busca @BotFather
  b) Envía /newbot  →  elige nombre y username
  c) Copia el token que BotFather te entregue
  d) Envía cualquier mensaje a tu nuevo bot desde tu cuenta
     (la cuenta asociada al número +50245243071)
  e) Ejecuta:  python setup_telegram.py
"""

import sys
import os
import re

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import requests
from dotenv import load_dotenv, set_key

ENV_FILE = ".env"
load_dotenv(ENV_FILE)


def limpiar(texto: str) -> str:
    return texto.strip()


def obtener_token() -> str:
    token_env = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if token_env and token_env != "YOUR_BOT_TOKEN_HERE":
        print(f"[INFO] Token leido del .env: ...{token_env[-10:]}")
        usar = input("Usar este token? (S/n): ").strip().lower()
        if usar in ("", "s", "si", "y", "yes"):
            return token_env

    print("\nPega el token de tu bot Telegram (de @BotFather):")
    token = limpiar(input("Token: "))
    if not re.match(r"^\d+:[A-Za-z0-9_-]{35,}$", token):
        print("[ERROR] El token no tiene el formato correcto. Ejemplo: 123456789:ABCdef...")
        sys.exit(1)
    return token


def verificar_bot(token: str) -> dict:
    r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=10)
    if not r.ok:
        print(f"[ERROR] Token invalido o sin conexion: {r.text}")
        sys.exit(1)
    bot = r.json()["result"]
    print(f"\n[OK] Bot verificado: @{bot['username']} ({bot['first_name']})")
    return bot


def obtener_updates(token: str) -> list:
    r = requests.get(
        f"https://api.telegram.org/bot{token}/getUpdates",
        params={"limit": 20, "allowed_updates": ["message"]},
        timeout=10,
    )
    if not r.ok:
        print(f"[ERROR] No se pudo obtener updates: {r.text}")
        return []
    return r.json().get("result", [])


def seleccionar_chat(updates: list) -> str | None:
    chats_vistos = {}
    for upd in updates:
        msg = upd.get("message") or upd.get("channel_post")
        if not msg:
            continue
        chat     = msg["chat"]
        chat_id  = str(chat["id"])
        nombre   = chat.get("first_name", "") + " " + chat.get("last_name", "")
        username = chat.get("username", "")
        chats_vistos[chat_id] = {"nombre": nombre.strip(), "username": username, "tipo": chat["type"]}

    if not chats_vistos:
        return None

    print("\nChats encontrados que escribieron al bot:")
    opciones = list(chats_vistos.items())
    for i, (cid, info) in enumerate(opciones, 1):
        uname = f"@{info['username']}" if info["username"] else "(sin username)"
        print(f"  [{i}] Chat ID: {cid}  |  {info['nombre']}  |  {uname}  |  {info['tipo']}")

    if len(opciones) == 1:
        return opciones[0][0]

    eleccion = input("\nElige el numero del chat a usar [1]: ").strip()
    if not eleccion:
        eleccion = "1"
    try:
        return opciones[int(eleccion) - 1][0]
    except (ValueError, IndexError):
        print("[ERROR] Seleccion invalida.")
        return None


def guardar_en_env(token: str, chat_id: str):
    set_key(ENV_FILE, "TELEGRAM_BOT_TOKEN", token)
    set_key(ENV_FILE, "TELEGRAM_CHAT_ID", chat_id)
    print(f"\n[OK] .env actualizado:")
    print(f"     TELEGRAM_BOT_TOKEN = ...{token[-10:]}")
    print(f"     TELEGRAM_CHAT_ID   = {chat_id}")


def enviar_prueba(token: str, chat_id: str):
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={
            "chat_id": chat_id,
            "text": (
                "*[TechGuate BI]* Configuracion completada.\n"
                "Este chat recibira los reportes diarios de ventas."
            ),
            "parse_mode": "Markdown",
        },
        timeout=10,
    )
    if r.ok:
        print("[OK] Mensaje de prueba enviado a tu Telegram.")
    else:
        print(f"[WARN] No se pudo enviar mensaje de prueba: {r.text}")


def main():
    print("=" * 55)
    print("   CONFIGURACION DE TELEGRAM — TechGuate BI")
    print("=" * 55)
    print()
    print("REQUISITOS PREVIOS:")
    print("  1. Busca @BotFather en Telegram")
    print("  2. Envia /newbot  y sigue las instrucciones")
    print("  3. Copia el TOKEN que BotFather te da")
    print(f"  4. Desde tu cuenta (+50245243071) envia")
    print("     CUALQUIER mensaje a tu nuevo bot")
    print("  5. Regresa aqui y sigue el asistente")
    print()
    input("Presiona ENTER cuando hayas cumplido los requisitos...")

    token = obtener_token()
    verificar_bot(token)

    print("\nBuscando mensajes recientes al bot...")
    updates = obtener_updates(token)

    if not updates:
        print("\n[AVISO] No se encontraron mensajes al bot todavia.")
        print("  >> Ve a Telegram, busca tu bot y enviale cualquier mensaje.")
        input("Cuando lo hayas hecho, presiona ENTER para reintentar...")
        updates = obtener_updates(token)

    if not updates:
        print("[ERROR] Aun sin mensajes. Asegurate de haber enviado un mensaje al bot.")
        sys.exit(1)

    chat_id = seleccionar_chat(updates)
    if not chat_id:
        print("[ERROR] No se pudo determinar el Chat ID.")
        sys.exit(1)

    guardar_en_env(token, chat_id)
    enviar_prueba(token, chat_id)

    print()
    print("Configuracion lista. Ahora puedes ejecutar:")
    print("  python reporte_ventas.py")
    print("=" * 55)


if __name__ == "__main__":
    main()
