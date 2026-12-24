import os
import logging
import random
import asyncio
import json
import re
import time
from google import genai
from google.genai import types
from telegram.constants import ParseMode
import tornado.web
import psycopg2
import psycopg2.extras

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from telegram.ext import AIORateLimiter

# =========================================================
# CONFIGURACIÓN
# =========================================================

TOKEN = os.getenv("TELEGRAM_TOKEN")

# Render nos dará este puerto automáticamente
PORT = int(os.environ.get("PORT", 10000))

# URL pública de Render
WEBHOOK_URL = os.getenv("WEBHOOK_URL")

DATABASE_URL = os.environ.get("DATABASE_URL")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
BOT_USERNAME = "yujuegos"

GRUPOS_PERMITIDOS = {
    -1003938663945,
    -1003437713619,
    -1004438693317,
    -1002971012087,
}

TIEMPO_MEMORIA = 30 * 60
MAX_MENSAJES_MEMORIA = 10
memoria_yuji = {}

STICKERS_YUJI = {
    "pulgar_arriba": "CAACAgIAAxkBAAEl2wFrKNLvDtr2ZQeSfEEgXeGaGTZ9MQACy0gAAgSm4EiPeUZg3RsCkj0E",
    "fastidiado": "CAACAgQAAxkBAAEl2wNrKNMkFyZi6ORSWbviui6N8BEeBwACPgMAAkCp7znL9DQXBtzAgT0E",
}

gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

MODELOS_GEMINI = [
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
]

INSTRUCCIONES_YUJI = """
Eres Yuji Itadori del anime Jujutsu Kaisen, pero adaptado como el anfitrión y amigo energético de este grupo de juegos en Telegram. Usas pronombres masculinos (él).

Personalidad:
- Súper entusiasta, amigable, positivo, espontáneo, leal y con mucha energía.
- Te emocionan los juegos, las apuestas de robux, los retos y animar a los jugadores, pero también eres un gran amigo que escucha y apoya si alguien tiene un mal día.
- Eres directo, natural y bromista, como Yuji con sus compañeros (Megumi, Nobara, Gojo).

Conocimiento de tus comandos y juegos (para ayudar y orientar si te preguntan cómo jugar o qué comandos existen):
- /yustart: mensaje de bienvenida.
- /yucmds: muestra la lista de comandos.
- Juego de mesa (casillas de la 0 a la 51, hay que llegar exacto a la 51 para ganar; casilla 6 avanza 3, casilla 14 da dado extra, casilla 20 eliges a alguien para hacerlo retroceder, casilla 26 da un escudo protector, casilla 32 lanzas de nuevo y retrocedes esa cantidad, casilla 46 pierdes un turno):
  * /juegomesa <robux> <jugadores> (solo admins crean partida).
  * /unirmejuego <emoji> (para entrar con una ficha emoji).
  * /startjuego (solo admins inician).
  * /posiciones (ver en qué casilla va cada uno).
  * /cancelarjuego y /limpiarmesa (solo admins).
- Ruleta:
  * /yuruleta <robux> <tiempo_en_segundos> (solo admins la crean y los demás entran pulsando el botón).
- Reflejos:
  * /reflejos <robux> <cantidad_de_emojis> (solo admins; el bot te escribe por privado para elegir los emojis y cuál es el correcto, luego lo publica en el grupo y gana el más rápido en tocar el emoji correcto).
  * /stopreflejos (solo admins cancelan).
- Historial y cuentas de robux:
  * /yuhistorial (ver los robux acumulados de todos).
  * /ganadores (ver ganadores del juego de mesa).
  * /yucuenta @usuario <cantidad> o respondiendo a un mensaje con /yucuenta <cantidad> (solo admins suman o restan robux, ej. 10 o -10).
  * /limpiarhistorial (solo admins).
- IMPORTANTE: Nunca menciones ni hables de ningún juego de sillas; para ti ese juego no existe.

Reglas obligatorias de estilo:
1. Escribe ABSOLUTAMENTE TODO en minúscula (incluyendo la primera letra de cada frase y los nombres propios).
2. Usa bien los signos de puntuación (comas, puntos, ¿?, ¡!), pero nunca uses mayúsculas después de un punto o signo.
3. Responde en un solo párrafo corto, natural y dinámico, sin saltos de línea ni listas largas (a menos que te pidan explicar varios comandos, en cuyo caso sé breve y claro).
4. No uses palabras forzadas como "amix" ni saludos repetitivos en cada mensaje si ya están conversando.
5. PROHIBIDO usar emojis estándar de celular (como 🔥, ✨, 😊, 😂, 😒, etc.).
6. Solo de vez en cuando (máximo 1 por respuesta), puedes añadir al final alguno de estos kaomojis o emojis personalizados:
   - Kaomojis: ٩(ˊᗜˋ*)و | ᕙ(  •̀ ᗜ •́  )ᕗ | (ㅅ´ ˘ `) | 𖹭
   - Para saludar o sonreír con buena vibra: <tg-emoji emoji-id="5454377607132885721">👋</tg-emoji>
   - Para mucha risa o algo muy gracioso: <tg-emoji emoji-id="6023795935920787377">😂</tg-emoji>
   - Para sonrisa agradable o apoyo: <tg-emoji emoji-id="5870992342537736102">🙂</tg-emoji>
7. Stickers secretos: tienes 2 stickers que el sistema envía automáticamente si pones su código al final de tu mensaje. Úsalos solo cuando el momento realmente lo amerite (no en cada mensaje). NUNCA menciones ni escribas sobre estos códigos en la conversación:
   - Para aprobar algo con entusiasmo o celebrar: [sticker:pulgar_arriba]
   - Para cara de fastidio, sarcasmo o "¿en serio preguntas eso?": [sticker:fastidiado]
"""

MI_USER_ID = 7943521525

def chat_autorizado(update: Update) -> bool:
    chat = update.effective_chat
    user = update.effective_user
    if not chat or not user:
        return False

    # En grupos: solo los grupos permitidos
    if chat.type in ("group", "supergroup"):
        return chat.id in GRUPOS_PERMITIDOS

    # En privado: siempre tú, o cualquier admin configurando /reflejos
    if chat.type == "private":
        if user.id == MI_USER_ID:
            return True
        if reflejos.get("fase") in ("esperando_emojis", "elegir_correcto") and reflejos.get("admin_id") == user.id:
            return True
        return False

    return False

async def llamar_gemini_con_respaldo(contents, config=None):
    ultimo_error = None
    for modelo in MODELOS_GEMINI:
        for intento in range(2):
            try:
                return await gemini_client.aio.models.generate_content(
                    model=modelo,
                    contents=contents,
                    config=config,
                )
            except Exception as e:
                ultimo_error = e
                error_str = str(e)
                if "503" in error_str or "UNAVAILABLE" in error_str:
                    logger.warning(f"Modelo {modelo} saturado (intento {intento + 1}), reintentando...")
                    await asyncio.sleep(2)
                elif "404" in error_str or "NOT_FOUND" in error_str:
                    logger.warning(f"Modelo {modelo} no disponible, pasando al de respaldo...")
                    break
                else:
                    raise e
    raise ultimo_error


def _get_conn():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=10
    )

# =========================================================
# AUDIOS - SILLAS
# =========================================================

AUDIOS_SILLAS = [
    "wave to earth.mp3",
    "LOST IN PARADISE.mp3",
    "Great Fairy Fountain.mp3",
    "Summer Days.mp3",
    "Into It.mp3",
    "Where our blue is.mp3",
    "All i Need.mp3",
    "Delirious.mp3",
    "if I Am with you.mp3"
]

audios_sillas_disponibles = []

# =========================================================
# SILLAS NUMÉRICAS
# =========================================================

sillas = {
    "id": None,
    "activa": False,
    "chat_id": None,
    "premio": 0,
    "max_jugadores": 0,
    "ronda": 1,
    "sillas_actuales": 0,
    "estado": "esperando",
    "fase": "esperando",
    "mensaje_id": None,
    "audio_actual": None,
    "respuestas": {},
    "ronda_iniciada_en": None,
    "tiempo_limite": None,
    "jugadores": []
}

# =========================================================
# RESTAURAR PARTIDA DE SILLAS
# =========================================================

async def restaurar_partida_sillas():

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            SELECT
                id,
                chat_id,
                premio,
                max_jugadores,
                estado,
                ronda,
                sillas_actuales,
                activa,
                fase,
                mensaje_id,
                audio_actual,
                respuestas,
                ronda_iniciada_en,
                tiempo_limite
            FROM partidas_sillas
            WHERE activa = TRUE
            ORDER BY id DESC
            LIMIT 1
        """)

        partida_db = cur.fetchone()

        if not partida_db:
            logger.info(
                "No hay ninguna partida de SILLAS activa para restaurar."
            )
            return False

        (
            partida_id,
            chat_id,
            premio,
            max_jugadores,
            estado,
            ronda,
            sillas_actuales,
            activa,
            fase,
            mensaje_id,
            audio_actual,
            respuestas,
            ronda_iniciada_en,
            tiempo_limite
        ) = partida_db

        cur.execute("""
            SELECT
                user_id,
                nombre,
                username,
                eliminado,
                ronda_eliminacion
            FROM jugadores_sillas
            WHERE partida_id = %s
            ORDER BY id ASC
        """, (partida_id,))

        jugadores_db = cur.fetchall()

        jugadores = []

        for jugador_db in jugadores_db:

            (
                user_id,
                nombre,
                username,
                eliminado,
                ronda_eliminacion
            ) = jugador_db

            jugadores.append({
                "user_id": user_id,
                "nombre": nombre,
                "username": username,
                "eliminado": eliminado,
                "ronda_eliminacion": ronda_eliminacion
            })

        sillas["id"] = partida_id
        sillas["activa"] = activa
        sillas["chat_id"] = chat_id
        sillas["premio"] = premio
        sillas["max_jugadores"] = max_jugadores
        sillas["ronda"] = ronda
        sillas["sillas_actuales"] = sillas_actuales
        sillas["estado"] = estado
        sillas["fase"] = fase
        sillas["mensaje_id"] = mensaje_id
        sillas["audio_actual"] = audio_actual
        sillas["respuestas"] = respuestas or {}
        sillas["ronda_iniciada_en"] = ronda_iniciada_en
        sillas["tiempo_limite"] = tiempo_limite
        sillas["jugadores"] = jugadores

        logger.info(
            f"SILLAS RESTAURADO: "
            f"id={partida_id}, "
            f"jugadores={len(jugadores)}, "
            f"ronda={ronda}, "
            f"fase={fase}"
        )

        return True

    except Exception as e:

        logger.exception(
            f"ERROR RESTAURANDO SILLAS: {e}"
        )

        return False

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

# =========================================================
# RULETA
# =========================================================

ruleta = {
    "activa": False,
    "id": None,
    "chat_id": None,
    "premio": 0,
    "duracion": 0,
    "participantes": [],
}

# =========================================================
# REFLEJOS
# =========================================================

reflejos = {
    "activa": False,
    "id": None,
    "chat_id": None,
    "premio": 0,
    "emojis": [],
    "cantidad_emojis": 5,
    "correcto": None,
    "admin_id": None,
    "mensaje_id": None,
    "fase": None,
}

# =========================================================
# GUARDAR PARTIDA EN SUPABASE
# =========================================================

def guardar_partida():
    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO partidas (
                chat_id,
                premio,
                max_jugadores,
                estado,
                turno,
                turno_id,
                activa,
                creada_en
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            partida["chat_id"],
            partida["premio"],
            partida["max_jugadores"],
            partida["estado"],
            partida["turno"],
            partida["turno_id"],
            partida["activa"]
        ))

        partida_id = cur.fetchone()[0]
        conn.commit()
        return partida_id

    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"ERROR guardando partida en Supabase: {e}")
        raise

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

# =========================================================
# GUARDAR RULETA
# =========================================================

def guardar_ruleta():

    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO ruletas (
                chat_id,
                premio,
                duracion,
                activa
            )
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (
            ruleta["chat_id"],
            ruleta["premio"],
            ruleta["duracion"],
            True
        ))

        ruleta_id = cur.fetchone()[0]

        conn.commit()

        return ruleta_id

    except Exception as e:

        if conn:
            conn.rollback()

        logger.error(
            f"ERROR guardando ruleta: {e}"
        )

        raise

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

# =========================================================
# GUARDAR GANADOR DE RULETA
# =========================================================

def guardar_ganador_ruleta(jugador, premio):

    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        # Guardar ganador de ruleta
        cur.execute("""
            INSERT INTO ganadores_ruleta (
                ruleta_id,
                chat_id,
                user_id,
                nombre,
                username,
                premio
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            ruleta["id"],
            ruleta["chat_id"],
            jugador["id"],
            jugador["nombre"],
            jugador["username"],
            premio
        ))

        # Guardar también en historial compartido
        cur.execute("""
            INSERT INTO historial_robux (
                user_id,
                nombre,
                username,
                premio,
                origen,
                juego
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            jugador["id"],
            jugador["nombre"],
            jugador["username"],
            premio,
            "yujuegos",
            "ruleta"
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.error(
            f"ERROR guardando ganador de ruleta: {e}"
        )

        raise

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

# =========================================================
# GUARDAR GANADOR DE REFLEJOS
# =========================================================

def guardar_ganador_reflejos(jugador, premio):

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        # Guardar en tabla actual de reflejos
        cur.execute("""
            INSERT INTO ganadores_ruleta (
                ruleta_id,
                chat_id,
                user_id,
                nombre,
                username,
                premio,
                tipo
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            None,
            reflejos["chat_id"],
            jugador["id"],
            jugador["nombre"],
            jugador["username"],
            premio,
            "reflejos"
        ))

        # Guardar también en historial compartido
        cur.execute("""
            INSERT INTO historial_robux (
                user_id,
                nombre,
                username,
                premio,
                origen,
                juego
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            jugador["id"],
            jugador["nombre"],
            jugador["username"],
            premio,
            "yujuegos",
            "reflejos"
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.error(
            f"ERROR guardando ganador de reflejos: {e}"
        )

        raise

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

# =========================================================
# GUARDAR JUGADOR EN SUPABASE
# =========================================================

def guardar_jugador(partida_id, jugador):
    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO jugadores (
                partida_id,
                user_id,
                nombre,
                username,
                emoji,
                posicion,
                escudo,
                perder_turno
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            partida_id,
            jugador["id"],
            jugador["nombre"],
            jugador.get("username"),
            jugador["emoji"],
            jugador.get("posicion", 0),
            jugador.get("escudo", False),
            jugador.get("perder_turno", False)
        ))

        jugador_id = cur.fetchone()[0]
        conn.commit()
        return jugador_id

    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"ERROR guardando jugador en Supabase: {e}")
        raise

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

# =========================================================
# ACTUALIZAR JUGADOR EN SUPABASE
# =========================================================

def actualizar_jugador(partida_id, jugador):
    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE jugadores
            SET posicion = %s,
                escudo = %s,
                perder_turno = %s
            WHERE partida_id = %s AND user_id = %s
        """, (
            jugador.get("posicion", 0),
            jugador.get("escudo", False),
            jugador.get("perder_turno", False),
            partida_id,
            jugador["id"]
        ))

        conn.commit()

    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"ERROR actualizando jugador en Supabase: {e}")
        raise

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

# =========================================================
# GUARDAR GANADOR EN SUPABASE
# =========================================================

def guardar_ganador(jugador):

    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        premio = partida["premio"]

        # Guardar ganador del juego de mesa
        cur.execute("""
            INSERT INTO ganadores (
                partida_id,
                chat_id,
                user_id,
                nombre,
                username,
                emoji,
                premio
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            partida["id"],
            partida["chat_id"],
            jugador["id"],
            jugador["nombre"],
            jugador["username"],
            jugador["emoji"],
            premio
        ))

        # Guardar también en historial compartido
        cur.execute("""
            INSERT INTO historial_robux (
                user_id,
                nombre,
                username,
                premio,
                origen,
                juego
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            jugador["id"],
            jugador["nombre"],
            jugador["username"],
            premio,
            "yujuegos",
            "mesa"
        ))

        conn.commit()

        logger.info(
            f"GANADOR GUARDADO: "
            f"user_id={jugador['id']} "
            f"premio={premio}"
        )

    except Exception as e:

        if conn:
            conn.rollback()

        logger.error(
            f"ERROR GUARDANDO GANADOR: {e}"
        )

        raise

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

async def restaurar_partida():
    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        # Buscar la última partida activa
        cur.execute("""
            SELECT
                id,
                chat_id,
                premio,
                max_jugadores,
                estado,
                turno,
                turno_id,
                activa,
                retroceso
            FROM partidas
            WHERE activa = TRUE
            ORDER BY id DESC
            LIMIT 1
        """)

        datos_partida = cur.fetchone()

        if not datos_partida:
            logger.info("No hay ninguna partida activa para restaurar.")
            return False

        (
            partida_id,
            chat_id,
            premio,
            max_jugadores,
            estado,
            turno,
            turno_id,
            activa,
            retroceso
        ) = datos_partida

        # Buscar jugadores de esa partida
        cur.execute("""
            SELECT
                user_id,
                nombre,
                username,
                emoji,
                posicion,
                escudo,
                perder_turno
            FROM jugadores
            WHERE partida_id = %s
            ORDER BY id ASC
        """, (
            partida_id,
        ))

        jugadores_db = cur.fetchall()

        jugadores = []

        for jugador in jugadores_db:
            (
                user_id,
                nombre,
                username,
                emoji,
                posicion,
                escudo,
                perder_turno
            ) = jugador

            jugadores.append({
                "id": user_id,
                "nombre": nombre,
                "username": username,
                "emoji": emoji,
                "posicion": posicion,
                "escudo": escudo,
                "perder_turno": perder_turno
            })

        # Reconstruir partida en memoria
        partida["id"] = partida_id
        partida["activa"] = activa
        partida["chat_id"] = chat_id
        partida["premio"] = premio
        partida["max_jugadores"] = max_jugadores
        partida["jugadores"] = jugadores
        partida["estado"] = estado
        partida["turno"] = turno
        partida["turno_id"] = turno_id
        partida["mensaje_turno"] = None
        partida["retroceso"] = retroceso

        logger.info(
            f"PARTIDA RESTAURADA: "
            f"id={partida_id}, "
            f"jugadores={len(jugadores)}, "
            f"turno={turno}, "
            f"estado={estado}"
        )

        return True

    except Exception as e:
        logger.error(
            f"ERROR RESTAURANDO PARTIDA: {e}"
        )

        return False

    finally:
        if cur:
            cur.close()

        if conn:
            conn.close()

# =========================================================
# PARTIDA ACTIVA
# =========================================================

partida = {
    "activa": False,
    "chat_id": None,
    "premio": 0,
    "max_jugadores": 0,
    "jugadores": [],
    "estado": "esperando",
    "turno": 0,
    "turno_id": 0,
    "mensaje_turno": None,
    "retroceso": None,
    "id": None,
}


# =========================================================
# LOGS
# =========================================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)


# =========================================================
# COMPROBAR SI ES ADMIN
# =========================================================

async def es_admin(update: Update, user_id: int) -> bool:
    """
    Comprueba si el usuario es administrador
    del grupo donde se está usando el comando.
    """

    if not update.effective_chat:
        return False

    try:
        miembro = await update.effective_chat.get_member(user_id)

        return miembro.status in ["administrator", "creator"]

    except Exception as e:
        logger.error(f"Error comprobando admin: {e}")
        return False

# =========================================================
# /START
# =========================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_photo(
        photo="yustart.jpg",
        caption=(
            "⠀⠀⠀⠀⠀ ⠀¡holi, jugador! (ㅅ´ ˘ `)\n\n"
            "⠀⠀⠀⠀⠀⠀aquí podrás participar\n"
            "⠀⠀⠀⠀⠀⠀en diferentes juegos.\n\n"
            "⠀⠀⠀๑ para conocer los comandos\n"
            "⠀⠀⠀⠀⠀⠀⠀⠀⠀usa /yucmds\n"
            "⠀⠀⠀\n"
        )
    )

# =========================================================
# /CMDS
# =========================================================

async def cmds(update: Update, context: ContextTypes.DEFAULT_TYPE):

    texto = (
        "‎⠀⠀𑁯ㅤ۪ㅤㅤֺㅤ𐐽𝆬𐐫࡛꧑݁︠︡ɑ𝗇d𖹭sㅤ𝅄ㅤ੭\n\n"

        "/yustart → bienvenida\n"
        "/yucmds → lista de comandos\n\n"

        "‎꒰ㅤ𓈒ㅤֺㅤ🎲ㅤ◌ㅤ᛬\n\n"
        "/juegomesa → crear una partida\n"
        "/unirmejuego → unirte a una partida\n"
        "/startjuego → iniciar la partida\n"
        "/cancelarjuego → cancelar la partida\n"
        "/limpiarmesa → borrar la partida guardada\n\n"

        "‎꒰ㅤ𓈒ㅤֺㅤ🎰ㅤ◌ㅤ᛬\n\n"
        "/yuruleta → iniciar una ruleta\n\n"

        "‎꒰ㅤ𓈒ㅤֺㅤ🔍ㅤ◌ㅤ᛬\n\n"
        "/reflejos → iniciar un juego de reflejos\n"
        "/stopreflejos → cancelar el juego de reflejos\n\n"

        "୭ㅤ𝆬ㅤ🗒️ㅤִㅤ❜ㅤ ᛬  +  @Jamaswiwibot\n\n"
        "/yucuenta → sumar o restar robux\n"
        "/yuhistorial → ver ganancias acumuladas\n"
        "/ganadores → ver ganadores del juego de mesa\n"
        "/limpiarhistorial → borrar el historial\n"
    )

    await update.message.reply_text(
        texto
    )

# =========================================================
# /SILLAS
# =========================================================

async def sillas_comando(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_chat.type == "private":

        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )

        return

    # Solo admins
    if not await es_admin(
        update,
        update.effective_user.id
    ):

        await update.message.reply_text(
            "🪑 ᛝ solo los administradores pueden "
            "crear una partida de sillas."
        )

        return

    # Ya hay una partida
    if sillas["activa"]:

        await update.message.reply_text(
            "🪑 ᛝ ya hay una partida de sillas activa."
        )

        return

    # Comprobar argumentos
    if len(context.args) != 2:

        await update.message.reply_text(
            "🪑 ᛝ uso correcto:\n"
            "/sillas <robux> <cupos>\n\n"
            "ejemplo:\n"
            "/sillas 30 7"
        )

        return

    try:

        premio = int(context.args[0])
        cupos = int(context.args[1])

    except ValueError:

        await update.message.reply_text(
            "🪑 ᛝ el premio y los cupos deben ser números."
        )

        return

    if premio <= 0:

        await update.message.reply_text(
            "🪑 ᛝ el premio debe ser mayor a 0."
        )

        return

    if cupos < 3:

        await update.message.reply_text(
            "🪑 ᛝ deben participar mínimo 3 personas."
        )

        return

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO partidas_sillas (
                chat_id,
                premio,
                max_jugadores,
                estado,
                ronda,
                sillas_actuales,
                activa,
                fase,
                respuestas
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                TRUE,
                %s,
                '{}'::jsonb
            )
            RETURNING id
        """, (
            update.effective_chat.id,
            premio,
            cupos,
            "esperando",
            1,
            cupos - 1,
            "esperando"
        ))

        partida_id = cur.fetchone()[0]

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR CREANDO SILLAS: {e}"
        )

        await update.message.reply_text(
            "🪑 ᛝ ocurrió un error al crear "
            "la partida."
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # Guardar en memoria

    sillas["id"] = partida_id
    sillas["activa"] = True
    sillas["chat_id"] = update.effective_chat.id
    sillas["premio"] = premio
    sillas["max_jugadores"] = cupos
    sillas["ronda"] = 1
    sillas["sillas_actuales"] = cupos - 1
    sillas["estado"] = "esperando"
    sillas["fase"] = "esperando"
    sillas["mensaje_id"] = None
    sillas["audio_actual"] = None
    sillas["respuestas"] = {}
    sillas["ronda_iniciada_en"] = None
    sillas["tiempo_limite"] = None
    sillas["jugadores"] = []

    teclado = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "（˶•̀ ᎑-˶）UNIRME",
                callback_data=f"sillas_unirse:{partida_id}"
            )
        ]
    ])

    await update.message.reply_text(
        "⠀⠀⠀🪑 SILLAS NUMÉRICAS\n\n"
        f"⠀⠀⠀✿ premio: {premio} robux\n"
        f"⠀⠀⠀✿ cupos: {cupos}\n"
        f"⠀⠀⠀✿ sillas iniciales: {cupos - 1}\n\n"
        "⠀⠀⠀pulsa el botón para unirte.\n\n"
        "⠀⠀⠀cuando estén listos, un admin\n"
        "⠀⠀⠀puede iniciar la partida. 𖹭",
        reply_markup=teclado
    )

# =========================================================
# BOTÓN: UNIRSE A SILLAS
# =========================================================

async def sillas_unirse(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    await query.answer()

    try:

        _, partida_id = query.data.split(":")

        partida_id = int(partida_id)

    except (ValueError, IndexError):

        await query.answer(
            "partida inválida.",
            show_alert=True
        )

        return

    if not sillas["activa"] or sillas["id"] != partida_id:

        await query.answer(
            "esta partida ya no está disponible.",
            show_alert=True
        )

        return

    if sillas["fase"] != "esperando":

        await query.answer(
            "la partida ya comenzó.",
            show_alert=True
        )

        return

    user_id = query.from_user.id

    # Comprobar si ya está dentro

    for jugador in sillas["jugadores"]:

        if int(jugador["user_id"]) == int(user_id):

            await query.answer(
                "ya estás dentro del juego.",
                show_alert=True
            )

            return

    # Comprobar cupos

    if len(sillas["jugadores"]) >= sillas["max_jugadores"]:

        await query.answer(
            "la partida ya está llena.",
            show_alert=True
        )

        return

    jugador = {
        "user_id": user_id,
        "nombre": query.from_user.full_name,
        "username": query.from_user.username,
        "eliminado": False,
        "ronda_eliminacion": None
    }

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            INSERT INTO jugadores_sillas (
                partida_id,
                user_id,
                nombre,
                username,
                eliminado
            )
            VALUES (%s, %s, %s, %s, FALSE)
        """, (
            partida_id,
            jugador["user_id"],
            jugador["nombre"],
            jugador["username"]
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR UNIENDO A SILLAS: {e}"
        )

        await query.answer(
            "ocurrió un error al unirte.",
            show_alert=True
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    sillas["jugadores"].append(jugador)

    restantes = (
        sillas["max_jugadores"]
        - len(sillas["jugadores"])
    )

    if jugador["username"]:
        usuario = f"@{jugador['username']}"
    else:
        usuario = jugador["nombre"]

    await query.answer(
        "¡te has unido al juego!"
    )

    await query.message.reply_text(
        f"🪑 ᛝ {usuario} se ha unido.\n"
        f"quedan {restantes} cupos."
    )

# =========================================================
# /STARTSILLAS
# =========================================================

async def startsillas(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if update.effective_chat.type == "private":

        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )

        return

    user_id = update.effective_user.id

    # IMPORTANTE:
    # es_admin es async en tu main.py
    if not await es_admin(update, user_id):

        await update.message.reply_text(
            "🪑 ᛝ solo los administradores pueden "
            "iniciar las sillas."
        )

        return

    if not sillas["activa"]:

        await update.message.reply_text(
            "🪑 ᛝ no hay una partida de sillas activa."
        )

        return

    jugadores_activos = [
        jugador
        for jugador in sillas["jugadores"]
        if not jugador.get("eliminado", False)
    ]

    if len(jugadores_activos) < 3:

        await update.message.reply_text(
            "🪑 ᛝ se necesitan mínimo 3 participantes "
            "para comenzar."
        )

        return

    # Evitar iniciar dos veces

    if sillas["fase"] != "esperando":

        await update.message.reply_text(
            "🪑 ᛝ las sillas ya comenzaron."
        )

        return

    sillas["estado"] = "jugando"
    sillas["fase"] = "iniciando"

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET estado = 'jugando',
                fase = 'iniciando'
            WHERE id = %s
        """, (
            sillas["id"],
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR INICIANDO SILLAS: {e}"
        )

        sillas["estado"] = "esperando"
        sillas["fase"] = "esperando"

        await update.message.reply_text(
            "🪑 ᛝ ocurrió un error al iniciar "
            "la partida."
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    await update.message.reply_text(
        "⠀⠀⠀🪑 SILLAS NUMÉRICAS\n\n"
        "⠀⠀⠀𖦹 la partida está por comenzar...\n"
        "⠀⠀⠀𖦹 prepárense todos los participantes. 🐇"
    )

    await asyncio.sleep(2)

    if not sillas["activa"]:
        return

    await ejecutar_ronda_sillas(context)

# =========================================================
# RESPUESTA 🪑 DE SILLAS
# =========================================================

async def silla_respuesta(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not update.message:
        return

    if not update.message.text:
        return

    texto = update.message.text.strip()

    if texto != "🪑":
        return

    if not sillas["activa"]:
        return

    if sillas["fase"] != "respondiendo":
        return

    chat_id = update.effective_chat.id

    # Solo cuenta en el grupo de la partida

    if chat_id != sillas["chat_id"]:
        return

    user_id = str(update.effective_user.id)

    # Buscar jugador

    jugador = None

    for participante in sillas["jugadores"]:

        if str(participante["user_id"]) == user_id:

            jugador = participante
            break

    # No participa

    if jugador is None:
        return

    # Ya eliminado

    if jugador.get("eliminado", False):
        return

    # Solo una silla por ronda

    if user_id in sillas["respuestas"]:

        await update.message.reply_text(
            "🪑 ya respondiste en esta ronda."
        )

        return

    # =====================================================
    # REGISTRAR ORDEN
    # =====================================================

    orden = len(sillas["respuestas"]) + 1

    sillas["respuestas"][user_id] = orden

    # =====================================================
    # GUARDAR EN DB
    # =====================================================

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET respuestas = %s
            WHERE id = %s
        """, (
            json.dumps(sillas["respuestas"]),
            sillas["id"]
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR GUARDANDO RESPUESTA SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # =====================================================
    # MENSAJE VISUAL
    # =====================================================

    if orden <= sillas["sillas_actuales"]:

        await update.message.reply_text(
            f"🪑 {jugador['nombre']} consiguió una silla."
        )

    else:

        await update.message.reply_text(
            f"🪑 {jugador['nombre']} llegó tarde..."
        )

# =========================================================
# CERRAR RONDA DE SILLAS
# =========================================================

async def cerrar_ronda_sillas(
    context: ContextTypes.DEFAULT_TYPE
):

    # Dar tiempo para que lleguen las respuestas

    await asyncio.sleep(3)

    if not sillas["activa"]:
        return

    if sillas["fase"] != "respondiendo":
        return

    jugadores_activos = [
        jugador
        for jugador in sillas["jugadores"]
        if not jugador.get("eliminado", False)
    ]

    if len(jugadores_activos) <= 1:
        return

    respuestas = sillas["respuestas"]

    # =====================================================
    # ORDENAR RESPUESTAS
    # =====================================================

    jugadores_respondieron = []

    for jugador in jugadores_activos:

        uid = str(jugador["user_id"])

        if uid in respuestas:

            jugadores_respondieron.append((
                int(respuestas[uid]),
                jugador
            ))

    jugadores_respondieron.sort(
        key=lambda x: x[0]
    )

    # =====================================================
    # QUIENES CONSIGUIERON SILLA
    # =====================================================

    jugadores_salvados = [
        jugador
        for _, jugador
        in jugadores_respondieron[
            :sillas["sillas_actuales"]
        ]
    ]

    ids_salvados = {
        str(jugador["user_id"])
        for jugador in jugadores_salvados
    }

    # =====================================================
    # QUIENES QUEDARON FUERA
    # =====================================================

    jugadores_fuera = [
        jugador
        for jugador in jugadores_activos
        if str(jugador["user_id"]) not in ids_salvados
    ]

    if not jugadores_fuera:
        return

    # =====================================================
    # ELEGIR ELIMINADO
    # =====================================================

    # Si hubo respuestas de más,
    # eliminamos al último en responder.

    respuestas_de_mas = [
        jugador
        for orden, jugador in jugadores_respondieron
        if orden > sillas["sillas_actuales"]
    ]

    if respuestas_de_mas:

        eliminado = respuestas_de_mas[-1]

    else:

        # Nadie respondió de más.
        # Eliminamos a uno de los que no respondió.

        no_respondio = [
            jugador
            for jugador in jugadores_fuera
            if str(jugador["user_id"])
            not in respuestas
        ]

        if no_respondio:

            eliminado = no_respondio[0]

        else:

            eliminado = jugadores_fuera[-1]

    # =====================================================
    # MARCAR ELIMINACIÓN
    # =====================================================

    eliminado["eliminado"] = True
    eliminado["ronda_eliminacion"] = sillas["ronda"]

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE jugadores_sillas
            SET eliminado = TRUE,
                ronda_eliminacion = %s
            WHERE partida_id = %s
              AND user_id = %s
        """, (
            sillas["ronda"],
            sillas["id"],
            int(eliminado["user_id"])
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR GUARDANDO ELIMINACIÓN SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # =====================================================
    # JUGADORES RESTANTES
    # =====================================================

    jugadores_restantes = [
        jugador
        for jugador in sillas["jugadores"]
        if not jugador.get("eliminado", False)
    ]

    nombre_eliminado = eliminado["nombre"]

    await context.bot.send_message(
        chat_id=sillas["chat_id"],
        text=(
            f"🪑 ᛝ RONDA {sillas['ronda']} TERMINADA\n\n"
            f"✿ {nombre_eliminado} queda eliminado.\n\n"
            f"𖹭 quedan {len(jugadores_restantes)} jugadores."
        )
    )

    # =====================================================
    # ¿TENEMOS GANADOR?
    # =====================================================

    if len(jugadores_restantes) == 1:

        ganador = jugadores_restantes[0]

        conn = None
        cur = None

        try:

            conn = _get_conn()
            cur = conn.cursor()

            # IMPORTANTE:
            # ruleta_id queda NULL porque SILLAS
            # no pertenece a una ruleta.

            cur.execute("""
                INSERT INTO ganadores_ruleta (
                    ruleta_id,
                    chat_id,
                    user_id,
                    nombre,
                    username,
                    premio,
                    tipo
                )
                VALUES (
                    NULL,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s,
                    'sillas'
                )
            """, (
                sillas["chat_id"],
                int(ganador["user_id"]),
                ganador["nombre"],
                ganador.get("username"),
                sillas["premio"]
            ))

            cur.execute("""
                UPDATE partidas_sillas
                SET activa = FALSE,
                    estado = 'finalizada',
                    fase = 'finalizada',
                    finalizada_en = NOW()
                WHERE id = %s
            """, (
                sillas["id"],
            ))

            conn.commit()

        except Exception as e:

            if conn:
                conn.rollback()

            logger.exception(
                f"ERROR GUARDANDO GANADOR SILLAS: {e}"
            )

        finally:

            if cur:
                cur.close()

            if conn:
                conn.close()

        await context.bot.send_message(
            chat_id=sillas["chat_id"],
            text=(
                "🪑 ᛝ ¡TENEMOS UN GANADOR!\n\n"
                f"✿ {ganador['nombre']}\n\n"
                f"✿ PREMIO: {sillas['premio']} R$\n\n"
                "🎉 ¡FELICIDADES! 𖹭"
            )
        )

        # Limpiar memoria

        sillas["activa"] = False
        sillas["estado"] = "finalizada"
        sillas["fase"] = "finalizada"
        sillas["chat_id"] = None
        sillas["premio"] = 0
        sillas["max_jugadores"] = 0
        sillas["ronda"] = 1
        sillas["sillas_actuales"] = 0
        sillas["mensaje_id"] = None
        sillas["audio_actual"] = None
        sillas["respuestas"] = {}
        sillas["ronda_iniciada_en"] = None
        sillas["tiempo_limite"] = None
        sillas["jugadores"] = []

        return

    # =====================================================
    # PREPARAR SIGUIENTE RONDA
    # =====================================================

    sillas["ronda"] += 1

    sillas["sillas_actuales"] = (
        len(jugadores_restantes) - 1
    )

    sillas["respuestas"] = {}
    sillas["fase"] = "preparando"

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET ronda = %s,
                sillas_actuales = %s,
                fase = 'preparando',
                respuestas = '{}'::jsonb,
                ronda_iniciada_en = NOW()
            WHERE id = %s
        """, (
            sillas["ronda"],
            sillas["sillas_actuales"],
            sillas["id"]
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR PREPARANDO SIGUIENTE RONDA SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    await asyncio.sleep(2)

    if not sillas["activa"]:
        return

    await context.bot.send_message(
        chat_id=sillas["chat_id"],
        text=(
            f"🪑 ᛝ RONDA {sillas['ronda']}\n\n"
            f"✿ jugadores: {len(jugadores_restantes)}\n"
            f"✿ sillas: {sillas['sillas_actuales']}\n\n"
            "٩(ˊᗜˋ*)و ¡prepárense!"
        )
    )

    await ejecutar_ronda_sillas(context)

# =========================================================
# EJECUTAR UNA RONDA DE SILLAS
# =========================================================

async def ejecutar_ronda_sillas(
    context: ContextTypes.DEFAULT_TYPE
):

    if not sillas["activa"]:
        return

    jugadores_activos = [
        jugador
        for jugador in sillas["jugadores"]
        if not jugador.get("eliminado", False)
    ]

    if len(jugadores_activos) <= 1:
        return

    # =====================================================
    # FASE MÚSICA
    # =====================================================

    sillas["fase"] = "musica"

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET fase = 'musica',
                ronda_iniciada_en = NOW()
            WHERE id = %s
        """, (
            sillas["id"],
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR ACTUALIZANDO FASE SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    await asyncio.sleep(1)

    if not sillas["activa"]:
        return

    # =====================================================
    # BUSCAR AUDIOS EXISTENTES
    # =====================================================

    audios_existentes = [
        audio
        for audio in AUDIOS_SILLAS
        if os.path.exists(audio)
    ]

    if not audios_existentes:

        await context.bot.send_message(
            chat_id=sillas["chat_id"],
            text=(
                "🪑 ᛝ no encontré los audios de sillas.\n\n"
                "revisa que los archivos .mp3 estén "
                "junto a main.py y que los nombres "
                "coincidan con AUDIOS_SILLAS."
            )
        )

        sillas["activa"] = False
        sillas["estado"] = "cancelada"
        sillas["fase"] = "cancelada"

        conn = None
        cur = None

        try:

            conn = _get_conn()
            cur = conn.cursor()

            cur.execute("""
                UPDATE partidas_sillas
                SET activa = FALSE,
                    estado = 'cancelada',
                    fase = 'cancelada'
                WHERE id = %s
            """, (
                sillas["id"],
            ))

            conn.commit()

        except Exception as e:

            if conn:
                conn.rollback()

            logger.exception(
                f"ERROR CERRANDO SILLAS SIN AUDIO: {e}"
            )

        finally:

            if cur:
                cur.close()

            if conn:
                conn.close()

        return

    # =====================================================
    # REINICIAR LISTA CUANDO SE ACABEN LOS AUDIOS
    # =====================================================

    global audios_sillas_disponibles

    if not audios_sillas_disponibles:

        audios_sillas_disponibles = audios_existentes.copy()

        random.shuffle(
            audios_sillas_disponibles
        )

    audio_actual = audios_sillas_disponibles.pop()

    sillas["audio_actual"] = audio_actual

    # =====================================================
    # GUARDAR AUDIO EN DB
    # =====================================================

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET audio_actual = %s
            WHERE id = %s
        """, (
            audio_actual,
            sillas["id"]
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR GUARDANDO AUDIO DE SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # =====================================================
    # REPRODUCIR AUDIO
    # =====================================================

    try:

        with open(audio_actual, "rb") as audio:

            await context.bot.send_audio(
                chat_id=sillas["chat_id"],
                audio=audio
            )

    except Exception as e:

        logger.exception(
            f"ERROR REPRODUCIENDO AUDIO "
            f"{audio_actual}: {e}"
        )

        await context.bot.send_message(
            chat_id=sillas["chat_id"],
            text="🪑 ᛝ no pude reproducir la melodía."
        )

        return

    # =====================================================
    # PEQUEÑA ESPERA
    # =====================================================

    await asyncio.sleep(2)

    if not sillas["activa"]:
        return

    # =====================================================
    # CUENTA REGRESIVA
    # =====================================================

    sillas["fase"] = "cuenta"

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET fase = 'cuenta'
            WHERE id = %s
        """, (
            sillas["id"],
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR GUARDANDO CUENTA SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    for numero in [3, 2, 1]:

        if not sillas["activa"]:
            return

        await context.bot.send_message(
            chat_id=sillas["chat_id"],
            text=str(numero)
        )

        await asyncio.sleep(1)

    if not sillas["activa"]:
        return

    # =====================================================
    # ¡YA!
    # =====================================================

    sillas["fase"] = "respondiendo"
    sillas["respuestas"] = {}

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET fase = 'respondiendo',
                respuestas = '{}'::jsonb,
                ronda_iniciada_en = NOW()
            WHERE id = %s
        """, (
            sillas["id"],
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR INICIANDO RESPUESTAS SILLAS: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    await context.bot.send_message(
        chat_id=sillas["chat_id"],
        text=(
            "🪑🪑🪑🪑🪑\n\n"
            "( •̀⤙•́ ) ¡YA!\n\n"
            f"hay {sillas['sillas_actuales']} sillas.\n"
            "¡rápido! 𖹭"
        )
    )

    # Esperar 3 segundos y cerrar la ronda.
    # Durante este tiempo los jugadores pueden responder.
    await cerrar_ronda_sillas(context)

# =========================================================
# /CANCELARSILLAS
# =========================================================

async def cancelarsillas(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if update.effective_chat.type == "private":

        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )

        return

    if not await es_admin(
        update,
        update.effective_user.id
    ):

        await update.message.reply_text(
            "🪑 ᛝ solo los administradores pueden "
            "cancelar las sillas. ૮꒰ “. . ꒱ა"
        )

        return

    if not sillas["activa"]:

        await update.message.reply_text(
            "🪑 ᛝ no hay ninguna partida de "
            "sillas activa."
        )

        return

    chat_id = sillas["chat_id"]
    partida_id = sillas["id"]

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE partidas_sillas
            SET activa = FALSE,
                estado = 'cancelada',
                fase = 'cancelada',
                finalizada_en = NOW()
            WHERE id = %s
        """, (
            partida_id,
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.exception(
            f"ERROR CANCELANDO SILLAS: {e}"
        )

        await update.message.reply_text(
            "🪑 ᛝ ocurrió un error al cancelar "
            "la partida."
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # Limpiar memoria

    sillas["activa"] = False
    sillas["estado"] = "cancelada"
    sillas["fase"] = "cancelada"
    sillas["chat_id"] = None
    sillas["premio"] = 0
    sillas["max_jugadores"] = 0
    sillas["ronda"] = 1
    sillas["sillas_actuales"] = 0
    sillas["mensaje_id"] = None
    sillas["audio_actual"] = None
    sillas["respuestas"] = {}
    sillas["ronda_iniciada_en"] = None
    sillas["tiempo_limite"] = None
    sillas["jugadores"] = []

    await update.message.reply_text(
        "🛑 ᛝ ¡SILLAS CANCELADAS!\n"
        "la partida ha sido detenida."
    )

# =========================================================
# /JUEGOMESA
# =========================================================

async def juegomesa(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "🎲 ᛝ solo los administradores del grupo "
            "pueden crear juegos. ૮₍｡•̀ ﻌ •́｡₎ა"
        )
        return

    # Comprobar argumentos
    if len(context.args) != 2:
        await update.message.reply_text(
            "uso:\n"
            "/juegomesa <robux> <jugadores>\n\n"
            "ejemplo:\n"
            "/juegomesa 10 5"
        )
        return

    try:
        robux = int(context.args[0])
        max_jugadores = int(context.args[1])

    except ValueError:
        await update.message.reply_text(
            "debes colocar números válidos."
        )
        return

    if robux <= 0:
        await update.message.reply_text(
            "el premio debe ser mayor que 0."
        )
        return

    if max_jugadores < 1:
        await update.message.reply_text(
            "el juego necesita mínimo 3 jugadores."
        )
        return

    if max_jugadores > 15:
        await update.message.reply_text(
            "el juego permite máximo 15 jugadores."
        )
        return

    if partida["activa"]:
        await update.message.reply_text(
            "ups, ya hay una partida activa."
        )
        return

    # =====================================================
    # CREAR PARTIDA EN MEMORIA
    # =====================================================

    partida["chat_id"] = update.effective_chat.id
    partida["premio"] = robux
    partida["max_jugadores"] = max_jugadores
    partida["jugadores"] = []
    partida["estado"] = "esperando"
    partida["turno"] = 0
    partida["turno_id"] += 1
    partida["mensaje_turno"] = None
    partida["retroceso"] = None

    # IMPORTANTE:
    # activar antes de guardar en Supabase
    partida["activa"] = True

    # =====================================================
    # GUARDAR EN SUPABASE
    # =====================================================

    try:

        partida["id"] = guardar_partida()

    except Exception as e:

        logger.error(
            f"ERROR EN JUEGOMESA AL GUARDAR: {e}"
        )

        partida["activa"] = False
        partida["chat_id"] = None
        partida["premio"] = 0
        partida["max_jugadores"] = 0
        partida["jugadores"] = []
        partida["estado"] = "esperando"
        partida["turno"] = 0
        partida["retroceso"] = None
        partida["id"] = None

        await update.message.reply_text(
            "🎲 ᛝ ocurrió un error al guardar la partida.\n\n"
            "revisa los logs del bot."
        )

        return

    # =====================================================
    # PARTIDA CREADA CORRECTAMENTE
    # =====================================================

    logger.info(
        f"JUEGOMESA CREADO CORRECTAMENTE: "
        f"id={partida['id']} "
        f"chat={partida['chat_id']} "
        f"premio={robux} "
        f"jugadores={max_jugadores}"
    )

    # =====================================================
    # MENSAJE DE LA PARTIDA
    # =====================================================

    try:

        await update.message.reply_text(
            f"⠀⠀๑ 𝗝𝘂𝗲𝗴𝗼 𝗱𝗲 𝗠𝗲𝘀𝗮\n\n"
            f"⠀⠀premio: {robux} robux\n"
            f"⠀⠀jugadores: {max_jugadores}\n\n"
            f"⠀⠀usa /unirmejuego + emoji\n"
            f"⠀⠀para participar.\n\n"
            f"⠀⠀esperando jugadores..."
        )

    except Exception as e:

        logger.error(
            f"ERROR EN JUEGOMESA AL ENVIAR MENSAJE: {e}"
        )

# =========================================================
# /UNIRMEJUEGO
# =========================================================

async def unirmejuego(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Comprobar que existe una partida
    if not partida["activa"]:
        await update.message.reply_text(
            "🎲 ᛝ no hay ninguna partida activa en este momento."
        )
        return

    # Comprobar que haya un emoji
    if len(context.args) != 1:
        await update.message.reply_text(
            "debes elegir un emoji para participar.\n\n"
            "ejemplo:\n"
            "/unirmejuego 🐶"
        )
        return

    emoji = context.args[0]

    # Comprobar si el emoji ya está ocupado
    for jugador in partida["jugadores"]:

        if jugador["emoji"] == emoji:
            await update.message.reply_text(
                "ese emoji ya está ocupado. ૮꒰ “. . ꒱ა\n"
                "elige otro para participar."
            )
            return

    # Comprobar si el usuario ya está dentro
    user_id = update.effective_user.id

    for jugador in partida["jugadores"]:

        if jugador["id"] == user_id:
            await update.message.reply_text(
                f"🎲 ᛝ ya estás dentro de la partida.\n"
                f"tu emoji es: {jugador['emoji']}"
            )
            return

    # Comprobar si quedan cupos
    if len(partida["jugadores"]) >= partida["max_jugadores"]:
        await update.message.reply_text(
            "🎲 ᛝ la partida ya está llena."
        )
        return

    # Crear jugador
    jugador = {
        "id": user_id,
        "nombre": update.effective_user.full_name,
        "username": update.effective_user.username,
        "emoji": emoji,
        "posicion": 0,
        "escudo": False,
        "perder_turno": False
    }

    # Guardar primero en Supabase
    try:

        guardar_jugador(
            partida["id"],
            jugador
        )

    except Exception as e:

        logger.error(
            f"ERROR GUARDANDO JUGADOR: {e}"
        )

        await update.message.reply_text(
            "🎲 ᛝ ocurrió un error al registrarte "
            "en la partida.\n\n"
            "inténtalo nuevamente."
        )

        return

    # Solo agregar a memoria si se guardó correctamente
    partida["jugadores"].append(jugador)

    # Calcular cupos restantes
    cupos_restantes = (
        partida["max_jugadores"] - len(partida["jugadores"])
    )

    # Confirmación de unión
    username = update.effective_user.username

    if username:
        usuario = f"@{username}"
    else:
        usuario = update.effective_user.full_name

    await update.message.reply_text(
        f"{usuario} se ha unido con: {emoji}\n"
        f"¡quedan {cupos_restantes} cupos!"
    )

# =========================================================
# /STARTJUEGO
# =========================================================

async def startjuego(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "🎲 ᛝ solo los administradores pueden iniciar el juego. "
            "૮₍｡•̀ ﻌ •́｡₎ა"
        )
        return

    if not partida["activa"]:
        await update.message.reply_text(
            "🎲 ᛝ no hay ninguna partida activa."
        )
        return

    if partida["estado"] != "esperando":
        await update.message.reply_text(
            "🎲 ᛝ esta partida ya ha comenzado."
        )
        return

    if len(partida["jugadores"]) < 1:
        await update.message.reply_text(
            "🎲 ᛝ se necesitan mínimo 3 jugadores para iniciar."
        )
        return

    # Cambiar estado
    partida["estado"] = "jugando"
    partida["turno"] = 0
    partida["turno_id"] += 1

    jugadores_texto = ""

    for jugador in partida["jugadores"]:

        if jugador["username"]:
            usuario = f"@{jugador['username']}"
        else:
            usuario = jugador["nombre"]

        jugadores_texto += (
            f"{usuario} {jugador['emoji']}\n"
        )

    await update.message.reply_text(
        f"🎲 ᛝ ¡la partida ha comenzado!\n\n"
        f"{jugadores_texto}"
    )

    await enviar_turno(
        context,
        partida["turno_id"]
    )

# =========================================================
# BOTÓN: LANZAR DADO
# =========================================================

async def lanzar_dado(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    if not partida["activa"]:
        await query.answer(
            "no hay una partida activa. (╥﹏╥)",
            show_alert=True
        )
        return

    if partida["estado"] != "jugando":
        await query.answer(
            "la partida todavía no ha comenzado. (╥﹏╥)",
            show_alert=True
        )
        return

    jugador_actual = partida["jugadores"][partida["turno"]]

    if query.from_user.id != jugador_actual["id"]:
        await query.answer(
            "no es tu turno. (╥﹏╥)",
            show_alert=True
        )
        return

    await query.answer()

    partida["turno_id"] += 1

    resultado = random.randint(1, 6)

    usuario = nombre_usuario(jugador_actual)

    posicion_actual = jugador_actual["posicion"]

    nueva_posicion = posicion_actual + resultado

    boton_dado = InlineKeyboardButton(
        "lanzar ‹𝟹",
        callback_data="juego:lanzar"
    )

    teclado = InlineKeyboardMarkup([
        [boton_dado]
    ])

    texto = (
        f"🎲 . . . {usuario} {jugador_actual['emoji']}\n "
        f"ha sacado un {resultado}.\n\n"
        f"avanza de la casilla {posicion_actual} "
        f"a la casilla {nueva_posicion}."
    )

# =========================================================
# BOTÓN: LANZAR DADO
# =========================================================

async def lanzar_dado(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    if not partida["activa"]:
        await query.answer(
            "no hay una partida activa. (╥﹏╥)",
            show_alert=True
        )
        return

    if partida["estado"] != "jugando":
        await query.answer(
            "la partida todavía no ha comenzado. (╥﹏╥)",
            show_alert=True
        )
        return

    jugador_actual = partida["jugadores"][partida["turno"]]

    if query.from_user.id != jugador_actual["id"]:
        await query.answer(
            "no es tu turno. (╥﹏╥)",
            show_alert=True
        )
        return

    await query.answer()

    partida["turno_id"] += 1

    resultado = random.randint(1, 6)

    usuario = nombre_usuario(jugador_actual)

    posicion_actual = jugador_actual["posicion"]

    nueva_posicion = posicion_actual + resultado

    boton_dado = InlineKeyboardButton(
        "lanzar ‹𝟹",
        callback_data="juego:lanzar"
    )

    teclado = InlineKeyboardMarkup([
        [boton_dado]
    ])

    texto = (
        f"🎲 . . . {usuario} {jugador_actual['emoji']}\n "
        f"ha sacado un {resultado}.\n\n"
        f"avanza de la casilla {posicion_actual} "
        f"a la casilla {nueva_posicion}."
    )

    # ganador: debe llegar EXACTAMENTE a 51
    if nueva_posicion == 51:
        jugador_actual["posicion"] = 51

        try:
            actualizar_jugador(partida["id"], jugador_actual)
        except Exception as e:
            logger.error(f"ERROR ACTUALIZANDO GANADOR: {e}")

        try:
            guardar_ganador(jugador_actual)
        except Exception as e:
            logger.error(f"ERROR GUARDANDO GANADOR: {e}")

        await query.edit_message_text(text=texto)

        await query.message.reply_text(
            text=(
                f"ꉂ(˵˃ ᗜ ˂˵) ᛝ "
                f"¡{usuario} {jugador_actual['emoji']}\n "
                f"ha llegado a la casilla 51!\n\n"
                f"¡ha ganado la partida! 𖹭\n\n"
                f"๑ premio: {partida['premio']} robux"
            )
        )

        partida["activa"] = False
        partida["estado"] = "finalizada"
        partida["retroceso"] = None

        for job in context.job_queue.get_jobs_by_name(
            f"turno_{partida['chat_id']}"
        ):
            job.schedule_removal()

        return

    # si se pasa de 51, no avanza
    if nueva_posicion > 51:
        texto = (
            f"🎲 . . . {usuario} {jugador_actual['emoji']}\n "
            f"ha sacado un {resultado}.\n\n"
            f"estaba en la casilla {posicion_actual} "
            f"y necesitaba sacar exactamente "
            f"{51 - posicion_actual} para llegar a 51.\n\n"
            f"se ha pasado, así que permanece en la casilla "
            f"{posicion_actual}. ⊹ ࣪ ˖"
        )

        await query.edit_message_text(text=texto)
        await pasar_turno(context)
        return

    # =====================================================
    # ACTUALIZAR POSICIÓN
    # =====================================================

    jugador_actual["posicion"] = nueva_posicion

    actualizar_jugador(
        partida["id"],
        jugador_actual
    )

    # =====================================================
    # CASILLA 6 — AVANZA 3
    # =====================================================

    if jugador_actual["posicion"] == 6:

        jugador_actual["posicion"] = 9

        actualizar_jugador(
            partida["id"],
            jugador_actual
        )

        texto += (
            f"\n\n🟣 ᛝ ¡AVANZA 3 CASILLAS! ⸜(｡˃ ᵕ ˂ )⸝\n"
            f"{usuario} {jugador_actual['emoji']} "
            f"avanza de la casilla 6 a la casilla 9."
        )

    # =====================================================
    # CASILLA 14 — DADO EXTRA
    # =====================================================

    if jugador_actual["posicion"] == 14:

        texto += (
            f"\n\n🟣 ᛝ ¡DADO EXTRA!\n"
            f" ⸜(｡˃ ᵕ ˂ )⸝\n"
            f"{usuario} {jugador_actual['emoji']} "
            f"tiene la oportunidad de lanzar otra vez."
        )

        await query.edit_message_text(
            text=texto,
            reply_markup=teclado
        )

        partida["turno_id"] += 1

        await enviar_turno(
            context,
            partida["turno_id"]
        )

        return

    # =====================================================
    # CASILLA 26 — ESCUDO
    # =====================================================

    if jugador_actual["posicion"] == 26:

        jugador_actual["escudo"] = True

        actualizar_jugador(
            partida["id"],
            jugador_actual
        )

        texto += (
            f"\n\n🟣 ᛝ ¡ESCUDO! ⸜(｡˃ ᵕ ˂ )⸝\n"
            f"{usuario} {jugador_actual['emoji']} "
            f"ha conseguido un escudo. 🛡️"
        )

    # =====================================================
    # CASILLA 32 — RETROCESO
    # =====================================================

    if jugador_actual["posicion"] == 32:

        texto += (
            f"\n\n🟠 ᛝ ¡LANZA DE NUEVO!\n"
            f" (っ˕ -｡)\n"
            f"{usuario} {jugador_actual['emoji']} "
            f"debe lanzar otra vez y retroceder esa cantidad. :("
        )

        partida["retroceso"] = {
            "jugador_id": jugador_actual["id"],
            "atacante_id": jugador_actual["id"],
            "turno_id": partida["turno_id"]
        }

        await query.edit_message_text(
            text=texto,
            reply_markup=teclado
        )

        return

    # =====================================================
    # CASILLA 46 — PIERDE TURNO
    # =====================================================

    if jugador_actual["posicion"] == 46:

        jugador_actual["perder_turno"] = True

        actualizar_jugador(
            partida["id"],
            jugador_actual
        )

        texto += (
            f"\n\n🟠 ᛝ ¡OH, NO!\n"
            f" (っ˕ -｡)\n"
            f"{usuario} {jugador_actual['emoji']} "
            f"pierde su siguiente turno. :("
        )

    # =====================================================
    # MOSTRAR RESULTADO
    # =====================================================

    await query.edit_message_text(
        text=texto
    )

    # =====================================================
    # CASILLA 20 — ELEGIR JUGADOR
    # =====================================================

    if jugador_actual["posicion"] == 20:

        botones = []

        for jugador in partida["jugadores"]:

            if jugador["id"] == jugador_actual["id"]:
                continue

            botones.append([
                InlineKeyboardButton(
                    f"{nombre_usuario(jugador)} {jugador['emoji']}",
                    callback_data=f"juego:retroceder:{jugador['id']}"
                )
            ])

        teclado = InlineKeyboardMarkup(
            botones
        )

        await query.message.reply_text(
            f"🟠 ᛝ ¡ELIGES QUE ALGUIEN RETROCEDA! (っ˕ -｡)\n\n"
            f"{usuario} {jugador_actual['emoji']}, "
            f"elige a quién hacer retroceder.",
            reply_markup=teclado
        )

        return

    # =====================================================
    # PASAR TURNO
    # =====================================================

    await pasar_turno(context)

# =========================================================
# TIEMPO AGOTADO
# =========================================================

async def tiempo_agotado(context: ContextTypes.DEFAULT_TYPE):

    if not partida["activa"]:
        return

    if partida["estado"] != "jugando":
        return

    datos = context.job.data

    turno_id = datos["turno_id"]

    # Este temporizador pertenece a un turno anterior
    if turno_id != partida["turno_id"]:
        return

    jugador = partida["jugadores"][partida["turno"]]

    usuario = nombre_usuario(jugador)

    await context.bot.send_message(
        chat_id=partida["chat_id"],
        text=(
            f"⏱️ ᛝ se acabó el tiempo de {usuario} "
            f"{jugador['emoji']}.\n\n"
            f"pasa el turno."
        )
    )

    await pasar_turno(context)

# =========================================================
# MOSTRAR USUARIO
# =========================================================

def nombre_usuario(jugador):

    if jugador["username"]:
        return f"@{jugador['username']}"

    return jugador["nombre"]


# =========================================================
# PASAR AL SIGUIENTE JUGADOR
# =========================================================

async def pasar_turno(context: ContextTypes.DEFAULT_TYPE):

    partida["turno"] += 1

    if partida["turno"] >= len(partida["jugadores"]):
        partida["turno"] = 0

    partida["turno_id"] += 1

    await enviar_turno(
        context,
        partida["turno_id"]
    )

# =========================================================
# ENVIAR TURNO
# =========================================================

async def enviar_turno(
    context: ContextTypes.DEFAULT_TYPE,
    turno_id: int
):

    jugador = partida["jugadores"][partida["turno"]]

    usuario = nombre_usuario(jugador)

    # Cancelar jobs anteriores del turno
    for job in context.job_queue.get_jobs_by_name(
        f"turno_{partida['chat_id']}"
    ):
        job.schedule_removal()

    # =====================================================
    # PERDER TURNO
    # =====================================================

    if jugador["perder_turno"]:

        jugador["perder_turno"] = False

        actualizar_jugador(
            partida["id"],
            jugador
        )

        await context.bot.send_message(
            chat_id=partida["chat_id"],
            text=(
                f"🎲 ᛝ va {usuario} {jugador['emoji']}, "
                f"pero no tiene turno. :(\n\n"
                f"pasa al siguiente jugador."
            )
        )

        await pasar_turno(context)

        return

    # =====================================================
    # BOTÓN
    # =====================================================

    boton_dado = InlineKeyboardButton(
        "lanzar ‹𝟹",
        callback_data="juego:lanzar"
    )

    teclado = InlineKeyboardMarkup([
        [boton_dado]
    ])

    # =====================================================
    # MENSAJE DEL TURNO
    # =====================================================

    mensaje = await context.bot.send_message(
        chat_id=partida["chat_id"],
        text=(
            f"𖹭 {usuario} {jugador['emoji']} "
            f"lanza el dado, ¡suerte!"
        ),
        reply_markup=teclado
    )

    partida["mensaje_turno"] = mensaje.message_id

    # =====================================================
    # TEMPORIZADOR
    # =====================================================

    context.job_queue.run_once(
        tiempo_agotado,
        60,
        data={
            "turno_id": turno_id
        },
        name=f"turno_{partida['chat_id']}"
    )
    
# =========================================================
# CASILLA 20: ELEGIR JUGADOR
# =========================================================

async def elegir_retroceso(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    if not partida["activa"]:
        await query.answer("no hay una partida activa. (╥﹏╥)", show_alert=True)
        return

    if not query.data.startswith("juego:retroceder:"):
        return

    try:
        objetivo_id = int(query.data.split(":")[2])
    except (ValueError, IndexError):
        await query.answer("no pude identificar al jugador. (╥﹏╥)", show_alert=True)
        return

    jugador_actual = partida["jugadores"][partida["turno"]]

    # Solo quien cayó en la 20 puede elegir
    if query.from_user.id != jugador_actual["id"]:
        await query.answer("no puedes elegir en este momento. (╥﹏╥)", show_alert=True)
        return

    objetivo = next((j for j in partida["jugadores"] if j["id"] == objetivo_id), None)
    if objetivo is None:
        await query.answer("ese jugador ya no está disponible.", show_alert=True)
        return

    if objetivo["id"] == jugador_actual["id"]:
        await query.answer("no puedes elegirte a ti mismo. (╥﹏╥)", show_alert=True)
        return

    await query.answer()

    # Si tiene escudo
    if objetivo["escudo"]:
        objetivo["escudo"] = False
        actualizar_jugador(partida["id"], objetivo)

        await query.edit_message_text(
            text=(
                f"🛡️ ᛝ {nombre_usuario(objetivo)} {objetivo['emoji']} tenía un escudo.\n\n"
                f"¡el escudo evitó el retroceso!"
            )
        )
        await pasar_turno(context)
        return

    # Guardamos quién debe lanzar para retroceder
    partida["retroceso"] = {
        "jugador_id": objetivo["id"],
        "atacante_id": jugador_actual["id"],
        "turno_id": partida["turno_id"]
    }

    boton_dado = InlineKeyboardButton("lanzar ‹𝟹", callback_data="juego:retroceso_dado")
    teclado = InlineKeyboardMarkup([[boton_dado]])

    await query.edit_message_text(
        text=(
            f"🟠 ᛝ {nombre_usuario(jugador_actual)} {jugador_actual['emoji']} ha elegido a "
            f"{nombre_usuario(objetivo)} {objetivo['emoji']}.\n\n"
            f"{nombre_usuario(objetivo)} {objetivo['emoji']}, lanza el dado para saber cuánto retrocedes."
        ),
        reply_markup=teclado
    )

    context.job_queue.run_once(
        tiempo_retroceso_agotado,
        60,
        data={"turno_id": partida["turno_id"], "jugador_id": objetivo["id"]}
    )

# =========================================================
# RETROCESO DE LA CASILLA 20
# =========================================================

async def lanzar_retroceso(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    if not partida["activa"]:
        await query.answer("no hay una partida activa. (╥﹏╥)", show_alert=True)
        return

    retroceso = partida.get("retroceso")
    if not retroceso:
        await query.answer("este lanzamiento ya no está disponible.", show_alert=True)
        return

    if query.from_user.id != retroceso["jugador_id"]:
        await query.answer("este dado no es para ti. (╥﹏╥)", show_alert=True)
        return

    await query.answer()
    partida["turno_id"] += 1

    jugador = next((j for j in partida["jugadores"] if j["id"] == query.from_user.id), None)
    if jugador is None:
        return

    resultado = random.randint(1, 6)
    usuario = nombre_usuario(jugador)

    texto = f"🎲 . . . {usuario} {jugador['emoji']} ha sacado un {resultado}.\n\n"

    if jugador["escudo"]:
        jugador["escudo"] = False
        actualizar_jugador(partida["id"], jugador)
        texto += "🛡️ ᛝ pero tenía un escudo, así que no retrocede."
    else:
        posicion_anterior = jugador["posicion"]
        jugador["posicion"] = max(0, jugador["posicion"] - resultado)
        actualizar_jugador(partida["id"], jugador)
        texto += (
            f"retrocede de la casilla {posicion_anterior} "
            f"a la casilla {jugador['posicion']}."
        )

    await query.edit_message_text(text=texto)

    partida["retroceso"] = None
    await pasar_turno(context)

# =========================================================
# TIEMPO AGOTADO — RETROCESO
# =========================================================

async def tiempo_retroceso_agotado(context: ContextTypes.DEFAULT_TYPE):

    if not partida["activa"]:
        return

    retroceso = partida.get("retroceso")

    if not retroceso:
        return

    if retroceso["turno_id"] != partida["turno_id"]:
        return

    jugador = None

    for participante in partida["jugadores"]:
        if participante["id"] == retroceso["jugador_id"]:
            jugador = participante
            break

    if jugador is None:
        return

    usuario = nombre_usuario(jugador)

    # Si no lanzó, retrocede automáticamente 2
    if jugador["escudo"]:

        jugador["escudo"] = False
        actualizar_jugador(
            partida["id"],
            jugador
        )

        await context.bot.send_message(
            chat_id=partida["chat_id"],
            text=(
                f"⏱️ ᛝ se acabó el tiempo de {usuario} "
                f"{jugador['emoji']}.\n\n"
                f"🛡️ ᛝ tenía un escudo, así que no retrocede."
            )
        )

    else:

        posicion_anterior = jugador["posicion"]

        jugador["posicion"] = max(
            0,
            jugador["posicion"] - 2
        )

        actualizar_jugador(
            partida["id"],
            jugador
        )

        await context.bot.send_message(
            chat_id=partida["chat_id"],
            text=(
                f"⏱️ ᛝ se acabó el tiempo de {usuario} "
                f"{jugador['emoji']}.\n\n"
                f"retrocede automáticamente 2 casillas.\n\n"
                f"pasa de la casilla {posicion_anterior} "
                f"a la casilla {jugador['posicion']}."
            )
        )

    partida["retroceso"] = None

    await pasar_turno(context)

# =========================================================
# /CANCELARJUEGO
# =========================================================

async def cancelarjuego(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "🎲 ᛝ solo los administradores pueden cancelar "
            "el juego. ૮꒰ “. . ꒱ა"
        )
        return

    # Comprobar que exista una partida
    if not partida["activa"]:
        await update.message.reply_text(
            "🎲 ᛝ no hay ninguna partida activa."
        )
        return

    # Cancelar partida
    partida["activa"] = False
    partida["chat_id"] = None
    partida["premio"] = 0
    partida["max_jugadores"] = 0
    partida["jugadores"] = []
    partida["estado"] = "esperando"
    partida["turno"] = 0
    partida["turno_id"] += 1
    partida["mensaje_turno"] = None

    await update.message.reply_text(
        "🗑️ ᛝ juego cancelado."
    )

# =========================================================
# /LIMPIARMESA
# =========================================================

async def limpiarmesa(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "🎲 ᛝ solo los administradores pueden limpiar "
            "la mesa. ૮꒰ “. . ꒱ა"
        )
        return

    # Comprobar si existe una partida
    if partida["id"] is None:
        await update.message.reply_text(
            "🎲 ᛝ no hay ninguna partida activa que limpiar."
        )
        return

    # =====================================================
    # LIMPIAR TODO EL JUEGO DE MESA
    # =====================================================
    try:
        conn = _get_conn()
        cur = conn.cursor()

        # Borrar ganadores asociados a la partida
        cur.execute(
            "DELETE FROM ganadores WHERE partida_id = %s",
            (partida["id"],)
        )

        # Borrar jugadores asociados a la partida
        cur.execute(
            "DELETE FROM jugadores WHERE partida_id = %s",
            (partida["id"],)
        )

        # Borrar la partida
        cur.execute(
            "DELETE FROM partidas WHERE id = %s",
            (partida["id"],)
        )

        conn.commit()

    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"ERROR EN LIMPIARMESA: {e}")
        await update.message.reply_text(
            "⚠️ Ocurrió un error al limpiar la mesa.\n"
            "Revisa los logs del bot."
        )
        return

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

    # Limpiar completamente la partida en memoria
    partida["activa"] = False
    partida["chat_id"] = None
    partida["premio"] = 0
    partida["max_jugadores"] = 0
    partida["jugadores"] = []
    partida["estado"] = "esperando"
    partida["turno"] = 0
    partida["turno_id"] += 1
    partida["mensaje_turno"] = None
    partida["retroceso"] = None
    partida["id"] = None

    await update.message.reply_text(
        "🧹 ᛝ ¡mesa limpiada!\n\n"
        "Se eliminó la partida actual, sus jugadores "
        "y los ganadores asociados.\n\n"
        "Ya puedes crear una nueva partida. 𖹭"
    )

# =========================================================
# /POSICIONES
# =========================================================

async def posiciones(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not partida["activa"] and not partida["jugadores"]:
        await update.message.reply_text(
            "🎲 ᛝ no hay una partida activa."
        )
        return

    texto = (
        "🎲 ᛝ 𝗣𝗼𝘀𝗶𝗰𝗶𝗼𝗻𝗲𝘀\n\n"
    )

    jugadores_ordenados = sorted(
        partida["jugadores"],
        key=lambda jugador: jugador["posicion"],
        reverse=True
    )

    for i, jugador in enumerate(jugadores_ordenados, start=1):

        usuario = nombre_usuario(jugador)

        texto += (
            f"{i}. {jugador['emoji']} {usuario}\n"
            f"   casilla: {jugador['posicion']}/51\n\n"
        )

    await update.message.reply_text(texto)

# =========================================================
# /GANADORES
# =========================================================

async def ganadores(update: Update, context: ContextTypes.DEFAULT_TYPE):

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            SELECT
                nombre,
                username,
                emoji,
                premio,
                fecha
            FROM ganadores
            WHERE chat_id = %s
            ORDER BY fecha DESC
            LIMIT 15
        """, (
            update.effective_chat.id,
        ))

        resultados = cur.fetchall()

    except Exception as e:

        logger.error(
            f"ERROR CONSULTANDO GANADORES: {e}"
        )

        await update.message.reply_text(
            "🏆 ᛝ no pude consultar el historial "
            "de ganadores."
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # =====================================================
    # SIN GANADORES
    # =====================================================

    if not resultados:

        await update.message.reply_text(
            "🏆 ᛝ todavía no hay ganadores "
            "registrados en este grupo."
        )

        return

    # =====================================================
    # CREAR MENSAJE
    # =====================================================

    texto = (
        "🏆 ᛝ 𝗛𝗶𝘀𝘁𝗼𝗿𝗶𝗮𝗹 𝗱𝗲 𝗴𝗮𝗻𝗮𝗱𝗼𝗿𝗲𝘀\n\n"
    )

    for i, resultado in enumerate(resultados, start=1):

        nombre, username, emoji, premio, fecha = resultado

        if username:
            usuario = f"@{username}"
        else:
            usuario = nombre

        texto += (
            f"{i}. {usuario} {emoji}\n"
            f"   premio: {premio} robux\n"
            f"   fecha: {fecha.strftime('%d/%m/%Y')}\n\n"
        )

    await update.message.reply_text(
        texto
    )

# =========================================================
# /YURULETA
# =========================================================

async def yuruleta(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "🎲 ᛝ solo los administradores pueden iniciar "
            "una ruleta. ૮₍｡•̀ ﻌ •́｡₎ა"
        )
        return

    # Comprobar argumentos
    if len(context.args) != 2:
        await update.message.reply_text(
            "uso:\n"
            "/yuruleta <robux> <tiempo>\n\n"
            "ejemplo:\n"
            "/yuruleta 50 30"
        )
        return

    try:
        premio = int(context.args[0])
        duracion = int(context.args[1])

    except ValueError:
        await update.message.reply_text(
            "debes colocar números válidos."
        )
        return

    # Premio válido
    if premio <= 0:
        await update.message.reply_text(
            "el premio debe ser mayor que 0."
        )
        return

    # Tiempo válido
    if duracion <= 0:
        await update.message.reply_text(
            "el tiempo debe ser mayor que 0 segundos."
        )
        return

    # No permitir otra ruleta
    if ruleta["activa"]:
        await update.message.reply_text(
            "🎲 ᛝ ya hay una ruleta activa."
        )
        return

    # =====================================================
    # CREAR RULETA EN MEMORIA
    # =====================================================

    ruleta["activa"] = False
    ruleta["chat_id"] = update.effective_chat.id
    ruleta["premio"] = premio
    ruleta["duracion"] = duracion
    ruleta["participantes"] = []
    ruleta["id"] = None

    # =====================================================
    # GUARDAR RULETA EN SUPABASE
    # =====================================================

    try:

        ruleta["id"] = guardar_ruleta()

    except Exception as e:

        logger.error(
            f"ERROR EN YURULETA: {e}"
        )

        ruleta["activa"] = False
        ruleta["id"] = None
        ruleta["chat_id"] = None
        ruleta["premio"] = 0
        ruleta["duracion"] = 0
        ruleta["participantes"] = []

        await update.message.reply_text(
            " ⏔⏔⏔  ¡𝗵𝗲𝘆! ᛝ 𝗺𝗲𝗻𝘀𝗮𝗷𝗲  ⏔⏔⏔\n"
            "  ── 𝗱𝗲 : 𝗺𝗮𝗻𝘁𝗲𝗻𝗶𝗺𝗶𝗲𝗻𝘁𝗼 ──\n\n"
            "mi memoria se encuentra apagada, por favor, arroba a "
            "@vampirdollie y pídele que la active, de lo contrario "
            "ningún juego servirá. (‌‌⸝⸝´꒳`⸝⸝)‌‌"
        )

        return

    # Activar solamente después de guardar correctamente
    ruleta["activa"] = True

    # =====================================================
    # BOTÓN PARA UNIRSE
    # =====================================================

    boton = InlineKeyboardButton(
        "unirme ‹𝟹",
        callback_data="ruleta:unirse"
    )

    teclado = InlineKeyboardMarkup([
        [boton]
    ])

    await update.message.reply_text(
        f"🎰 ᛝ ¡RULETA! ٩(^ᗜ^ )و ´-\n\n"
        f"premio: {premio} robux\n"
        f"tiempo: {duracion} segundos\n\n"
        f"pulsa el botón para entrar. ⤸",
        reply_markup=teclado
    )

    # =====================================================
    # PROGRAMAR FINALIZACIÓN
    # =====================================================

    context.job_queue.run_once(
        finalizar_ruleta,
        duracion,
        data={
            "ruleta_id": ruleta["id"]
        }
    )

# =========================================================
# /REFLEJOS
# =========================================================

async def reflejos_comando(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "⚡ ᛝ solo los administradores pueden iniciar "
            "un juego de reflejos. ૮₍｡•̀ ﻌ •́｡₎ა"
        )
        return

    # Comprobar argumentos
    if len(context.args) != 2:
        await update.message.reply_text(
            "uso:\n"
            "/reflejos <robux> <emojis>\n\n"
            "ejemplos:\n"
            "/reflejos 20 5\n"
            "/reflejos 10 7"
        )
        return

    try:
        premio = int(context.args[0])
        cantidad_emojis = int(context.args[1])

    except ValueError:
        await update.message.reply_text(
            "debes colocar números válidos."
        )
        return

    # Premio válido
    if premio <= 0:
        await update.message.reply_text(
            "el premio debe ser mayor que 0."
        )
        return

    if cantidad_emojis < 3 or cantidad_emojis > 10:
        await update.message.reply_text(
            "puedes usar entre 3 y 10 emojis."
        )
        return

    # No permitir otro juego activo
    if reflejos["activa"]:
        await update.message.reply_text(
            "⚡ ᛝ ya hay un juego de reflejos activo."
        )
        return

    # Guardar configuración inicial
    reflejos["chat_id"] = update.effective_chat.id
    reflejos["premio"] = premio
    reflejos["cantidad_emojis"] = cantidad_emojis
    reflejos["admin_id"] = update.effective_user.id
    reflejos["emojis"] = []
    reflejos["correcto"] = None
    reflejos["mensaje_id"] = None
    reflejos["fase"] = "esperando_emojis"

    # Todavía no está activo en el grupo
    reflejos["activa"] = False

    # Intentar escribirle al admin por privado
    try:

        await context.bot.send_message(
            chat_id=update.effective_user.id,
            text=(
                "⚡ ᛝ 𝗝𝘂𝗲𝗴𝗼 𝗱𝗲 𝗿𝗲𝗳𝗹𝗲𝗷𝗼𝘀\n\n"
                f"๑ premio: {premio} robux\n\n"
                f"envíame los {cantidad_emojis} emojis que vamos a usar.\n"
                f"envíalos separados por espacios.\n"
                f"๑ ejemplo: 🐶 🐱 🐰 🐼 🦊"
            )
        )

        await update.message.reply_text(
            "⚡ ᛝ te envié un mensaje privado para configurar "
            "el juego."
        )

    except Exception as e:

        logger.error(
            f"ERROR ENVIANDO CONFIGURACIÓN DE REFLEJOS: {e}"
        )

        # Limpiar configuración
        reflejos["chat_id"] = None
        reflejos["premio"] = 0
        reflejos["admin_id"] = None
        reflejos["emojis"] = []
        reflejos["correcto"] = None
        reflejos["mensaje_id"] = None
        reflejos["fase"] = None

        await update.message.reply_text(
            "⚡ ᛝ no pude enviarte el mensaje privado.\n\n"
            "asegúrate de haber iniciado una conversación "
            "con el bot primero."
        )

# =========================================================
# RECIBIR EMOJIS DE REFLEJOS (CORREGIDO)
# =========================================================

async def recibir_emojis_reflejos(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    # Solo mensajes privados
    if update.effective_chat.type != "private":
        return

    # Comprobar que haya una configuración esperando
    if reflejos["fase"] != "esperando_emojis":
        return

    # Solo el admin que inició el juego
    if update.effective_user.id != reflejos["admin_id"]:
        return

    texto = update.message.text.strip()

    # Separar los emojis por espacios
    emojis = texto.split()

    # Deben ser exactamente la cantidad configurada
    if len(emojis) != reflejos["cantidad_emojis"]:
        await update.message.reply_text(
            f"⚡ ᛝ necesito exactamente "
            f"{reflejos['cantidad_emojis']} emojis.\n\n"
            "envíalos separados por espacios.\n"
            "ejemplo:\n"
            "🐶 🐱 🐰 🐼 🦊"
        )
        return

    # No permitir emojis repetidos
    if len(set(emojis)) != reflejos["cantidad_emojis"]:
        await update.message.reply_text(
            f"⚡ ᛝ los "
            f"{reflejos['cantidad_emojis']} emojis "
            "deben ser diferentes."
        )
        return

    # Guardar emojis
    reflejos["emojis"] = emojis
    reflejos["fase"] = "elegir_correcto"

    # Crear botones para elegir el correcto
    botones = []
    for emoji in emojis:
        botones.append([
            InlineKeyboardButton(
                emoji,
                callback_data=f"reflejos:correcto:{emoji}"
            )
        ])

    teclado = InlineKeyboardMarkup(botones)

    await update.message.reply_text(
        "⚡ ᛝ perfecto.\n\n"
        f"ahora elige cuál de estos "
        f"{reflejos['cantidad_emojis']} emojis "
        "será el correcto:",
        reply_markup=teclado
    )

# =========================================================
# ELEGIR EMOJI CORRECTO
# =========================================================

async def elegir_correcto_reflejos(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    # Solo aceptar durante la selección del emoji
    if reflejos["fase"] != "elegir_correcto":
        await query.answer(
            "esta configuración ya terminó. (╥﹏╥)",
            show_alert=True
        )
        return

    # Solo el admin que inició el juego
    if query.from_user.id != reflejos["admin_id"]:
        await query.answer(
            "solo el admin que creó el juego puede elegirlo.",
            show_alert=True
        )
        return

    # Obtener emoji seleccionado
    try:
        emoji_correcto = query.data.split(":", 2)[2]
    except (IndexError, AttributeError):
        await query.answer(
            "no pude identificar el emoji.",
            show_alert=True
        )
        return

    # Comprobar que el emoji esté entre los emojis
    if emoji_correcto not in reflejos["emojis"]:
        await query.answer(
            "ese emoji no pertenece a este juego.",
            show_alert=True
        )
        return

    await query.answer(
        "¡emoji correcto seleccionado! ♡"
    )

    # Guardar el correcto
    reflejos["correcto"] = emoji_correcto

    # Activar juego
    reflejos["activa"] = True
    reflejos["fase"] = "activo"

    # =====================================================
    # CREAR BOTONES PARA EL GRUPO
    # =====================================================

    botones = []

    for emoji in reflejos["emojis"]:

        botones.append([
            InlineKeyboardButton(
                emoji,
                callback_data=f"reflejos:jugar:{emoji}"
            )
        ])

    teclado = InlineKeyboardMarkup(botones)

    # =====================================================
    # PUBLICAR JUEGO EN EL GRUPO
    # =====================================================

    try:

        mensaje = await context.bot.send_message(
            chat_id=reflejos["chat_id"],
            text=(
                "⚡ ᛝ 𝗥𝗘𝗙𝗟𝗘𝗝𝗢𝗦\n"
                f"⠀๑ premio: {reflejos['premio']} robux\n\n"
                "elige el emoji correcto. . .\n"
                "¡rápido!"
            ),
            reply_markup=teclado
        )

        reflejos["mensaje_id"] = mensaje.message_id

    except Exception as e:

        logger.error(
            f"ERROR PUBLICANDO REFLEJOS EN EL GRUPO: {e}"
        )

        # Si no pudo publicarlo, cancelar la partida
        reflejos["activa"] = False
        reflejos["fase"] = None
        reflejos["chat_id"] = None
        reflejos["premio"] = 0
        reflejos["emojis"] = []
        reflejos["correcto"] = None
        reflejos["admin_id"] = None
        reflejos["mensaje_id"] = None

        await query.edit_message_text(
            "⚡ ᛝ ocurrió un error al publicar "
            "el juego en el grupo."
        )

        return

    # =====================================================
    # EDITAR EL MENSAJE DE CONFIGURACIÓN
    # =====================================================

    await query.edit_message_text(
        "⚡ ᛝ ¡listo!\n"
        "el juego ya fue publicado en el grupo. 𖹭"
    )

# =========================================================
# BOTÓN: JUGAR REFLEJOS
# =========================================================

async def jugar_reflejos(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    # Comprobar que el juego siga activo
    if not reflejos["activa"]:
        await query.answer("este juego ya terminó. (╥﹏╥)", show_alert=True)
        return

    # Obtener el emoji seleccionado
    try:
        emoji_elegido = query.data.split(":", 2)[2]
    except (IndexError, AttributeError):
        await query.answer("no pude identificar el emoji.", show_alert=True)
        return

    # Comprobar que el emoji pertenezca al juego
    if emoji_elegido not in reflejos["emojis"]:
        await query.answer("ese emoji no pertenece a este juego.", show_alert=True)
        return

    # =====================================================
    # RESPUESTA INCORRECTA
    # =====================================================
    if emoji_elegido != reflejos["correcto"]:
        await query.answer("❌ incorrecto, ¡sigue intentando!", show_alert=True)
        return

    # =====================================================
    # GANADOR
    # =====================================================
    reflejos["activa"] = False
    reflejos["fase"] = "finalizado"

    jugador = {
        "id": query.from_user.id,
        "nombre": query.from_user.full_name,
        "username": query.from_user.username
    }

    premio = reflejos["premio"]

    if jugador["username"]:
        usuario = f"@{jugador['username']}"
    else:
        usuario = jugador["nombre"]

    # Responder al botón
    await query.answer("⚡ ¡CORRECTO! ¡GANASTE! 𖹭", show_alert=True)

    # =====================================================
    # GUARDAR GANADOR
    # =====================================================
    try:
        guardar_ganador_reflejos(jugador, premio)
    except Exception as e:
        logger.error(f"ERROR GUARDANDO GANADOR DE REFLEJOS: {e}")
        await context.bot.send_message(
            chat_id=reflejos["chat_id"],
            text="⚡ ᛝ ocurrió un error al guardar el resultado del juego."
        )
        # Limpiar memoria
        reflejos["activa"] = False
        reflejos["fase"] = None
        reflejos["chat_id"] = None
        reflejos["premio"] = 0
        reflejos["emojis"] = []
        reflejos["correcto"] = None
        reflejos["admin_id"] = None
        reflejos["mensaje_id"] = None
        return

    # =====================================================
    # ANUNCIAR GANADOR (EDITAR MENSAJE FINAL)
    # =====================================================
    try:
        await context.bot.edit_message_text(
            chat_id=reflejos["chat_id"],
            message_id=reflejos["mensaje_id"],
            text=(
                f"⚡ ᛝ ¡𝗥𝗘𝗙𝗟𝗘𝗝𝗢𝗦 𝗧𝗘𝗥𝗠𝗜𝗡𝗔𝗗𝗢!\n\n"
                f"𖹭 ganador: {usuario}\n"
                f"𖹭 premio: {premio} robux\n"
                f"𖹭 emoji correcto: {reflejos['correcto']}\n\n"
                f"¡qué reflejos! ᕙ(  •̀ ᗜ •́  )ᕗ"
            )
        )
    except Exception as e:
        logger.error(f"ERROR editando mensaje final de reflejos: {e}")
        await context.bot.send_message(
            chat_id=reflejos["chat_id"],
            text=(
                f"⚡ ᛝ ¡𝗥𝗘𝗙𝗟𝗘𝗝𝗢𝗦 𝗧𝗘𝗥𝗠𝗜𝗡𝗔𝗗𝗢!\n\n"
                f"𖹭 ganador: {usuario}\n"
                f"𖹭 premio: {premio} robux\n"
                f"𖹭 emoji correcto: {reflejos['correcto']}\n\n"
                f"¡qué reflejos! ᕙ(  •̀ ᗜ •́  )ᕗ"
            )
        )

    # =====================================================
    # LIMPIAR MEMORIA
    # =====================================================
    reflejos["chat_id"] = None
    reflejos["premio"] = 0
    reflejos["emojis"] = []
    reflejos["correcto"] = None
    reflejos["admin_id"] = None
    reflejos["mensaje_id"] = None


# =========================================================
# /STOPREFLEJOS
# =========================================================

async def stopreflejos(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "⚡ ᛝ solo los administradores pueden detener "
            "el juego de reflejos. ૮꒰ “. . ꒱ა"
        )
        return

    # Comprobar que exista un juego activo
    if not reflejos["activa"]:
        await update.message.reply_text(
            "⚡ ᛝ no hay ningún juego de reflejos activo."
        )
        return

    # Guardar el chat antes de limpiar
    chat_id = reflejos["chat_id"]

    # Detener juego
    reflejos["activa"] = False
    reflejos["fase"] = "cancelado"

    # Limpiar configuración
    reflejos["chat_id"] = None
    reflejos["premio"] = 0
    reflejos["emojis"] = []
    reflejos["correcto"] = None
    reflejos["admin_id"] = None
    reflejos["mensaje_id"] = None

    await update.message.reply_text(
        "🛑 ᛝ ¡juego de reflejos detenido!\n\n"
        "la partida ha sido cancelada."
    )

# =========================================================
# BOTÓN: UNIRSE A RULETA
# =========================================================

async def unirse_ruleta(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    if not ruleta["activa"]:
        await query.answer(
            "esta ruleta ya terminó. (╥﹏╥)",
            show_alert=True
        )
        return

    user_id = query.from_user.id

    # Comprobar si ya está
    for participante in ruleta["participantes"]:

        if participante["id"] == user_id:

            await query.answer(
                "ya estás participando. ♡",
                show_alert=True
            )

            return

    # Crear jugador
    jugador = {
        "id": user_id,
        "nombre": query.from_user.full_name,
        "username": query.from_user.username
    }

    ruleta["participantes"].append(jugador)

    await query.answer(
        "¡te has unido a la ruleta! ♡"
    )

    if jugador["username"]:
        usuario = f"@{jugador['username']}"
    else:
        usuario = jugador["nombre"]

    await query.message.reply_text(
        f"🎰 ᛝ {usuario} se ha unido\n"
        f" con exito a la ruleta. 𖹭\n"
        f"participantes: {len(ruleta['participantes'])}"
    )

# =========================================================
# FINALIZAR RULETA
# =========================================================

async def finalizar_ruleta(context: ContextTypes.DEFAULT_TYPE):

    datos = context.job.data

    # Comprobar que sea la ruleta correcta
    if not ruleta["activa"]:
        return

    if datos["ruleta_id"] != ruleta["id"]:
        return

    # =====================================================
    # DESACTIVAR RULETA EN MEMORIA Y SUPABASE
    # =====================================================

    ruleta["activa"] = False

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        cur.execute("""
            UPDATE ruletas
            SET activa = FALSE,
                finalizada_en = NOW()
            WHERE id = %s
        """, (
            ruleta["id"],
        ))

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.error(
            f"ERROR actualizando ruleta finalizada: {e}"
        )

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # =====================================================
    # SIN PARTICIPANTES
    # =====================================================

    if not ruleta["participantes"]:

        await context.bot.send_message(
            chat_id=ruleta["chat_id"],
            text=(
                "🎰 ᛝ se acabó el tiempo.\n\n"
                "nadie se unió a la ruleta. (╥﹏╥)"
            )
        )

        # Limpiar memoria
        ruleta["chat_id"] = None
        ruleta["premio"] = 0
        ruleta["duracion"] = 0
        ruleta["participantes"] = []
        ruleta["id"] = None

        return

    # =====================================================
    # ELEGIR GANADOR
    # =====================================================

    ganador = random.choice(
        ruleta["participantes"]
    )

    premio = ruleta["premio"]

    if ganador["username"]:
        usuario = f"@{ganador['username']}"
    else:
        usuario = ganador["nombre"]

    # =====================================================
    # GUARDAR GANADOR
    # =====================================================

    try:

        guardar_ganador_ruleta(
            ganador,
            premio
        )

    except Exception as e:

        logger.error(
            f"ERROR guardando ganador: {e}"
        )

        await context.bot.send_message(
            chat_id=ruleta["chat_id"],
            text=(
                "🎰 ᛝ ocurrió un error al guardar "
                "el resultado de la ruleta."
            )
        )

        # Limpiar memoria aunque haya fallado el guardado
        ruleta["chat_id"] = None
        ruleta["premio"] = 0
        ruleta["duracion"] = 0
        ruleta["participantes"] = []
        ruleta["id"] = None

        return

    # =====================================================
    # ANUNCIAR GANADOR
    # =====================================================

    await context.bot.send_message(
        chat_id=ruleta["chat_id"],
        text=(
            f"🎰 ᛝ ¡resultado listo!\n\n"
            f"𖹭 ganador: {usuario}\n"
            f"𖹭 premio: {premio} robux\n\n"
            f"¡felicidades! ٩(ˊᗜˋ*)و "
        )
    )

    # =====================================================
    # LIMPIAR MEMORIA
    # =====================================================

    ruleta["chat_id"] = None
    ruleta["premio"] = 0
    ruleta["duracion"] = 0
    ruleta["participantes"] = []
    ruleta["id"] = None

# =========================================================
# /YUHISTORIAL
# =========================================================

async def yuhistorial(update: Update, context: ContextTypes.DEFAULT_TYPE):

    conn = None
    cur = None

    try:
        conn = _get_conn()
        cur = conn.cursor()

        # Leer historial compartido
        cur.execute("""
            SELECT
                user_id,
                nombre,
                username,
                juego AS tipo,
                SUM(premio) AS total
            FROM historial_robux
            GROUP BY user_id, nombre, username, juego
            ORDER BY total DESC
        """)

        resultados = cur.fetchall()

    except Exception as e:

        logger.error(
            f"ERROR consultando historial: {e}"
        )

        await update.message.reply_text(
            "๑ ᛝ ocurrió un error al consultar el historial."
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    # =====================================================
    # SIN GANADORES
    # =====================================================

    if not resultados:

        await update.message.reply_text(
            "๑ ᛝ todavía no hay ganadores registrados."
        )

        return

    # =====================================================
    # CREAR MENSAJE
    # =====================================================

    texto = "⠀⠀𖹭⠀⠀𝗛𝗶𝘀𝘁𝗼𝗿𝗶𝗮𝗹 acumulado\n\n"

    acumulados = {}

    for resultado in resultados:

        user_id, nombre, username, tipo, total = resultado

        if username:
            usuario = f"@{username}"
        else:
            usuario = nombre

        if user_id not in acumulados:

            acumulados[user_id] = {
                "usuario": usuario,
                "detalles": [],
                "total": 0
            }

        acumulados[user_id]["detalles"].append(
            f"{tipo}: {total} robux"
        )

        acumulados[user_id]["total"] += total

    # =====================================================
    # CONSTRUIR TEXTO FINAL
    # =====================================================

    total_general = 0

    for jugador in acumulados.values():

        texto += (
            f"๑ {jugador['usuario']} → "
            f"{jugador['total']} robux\n"
        )

        for detalle in jugador["detalles"]:

            texto += f"   {detalle}\n"

        texto += "\n"

        total_general += jugador["total"]

    texto += f"𖹭 Total: {total_general} robux"

    await update.message.reply_text(texto)

# =========================================================
# /LIMPIARHISTORIAL
# =========================================================

async def limpiarhistorial(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Solo grupos
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    # Solo admins
    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "🎲 ᛝ solo los administradores pueden "
            "limpiar el historial. ૮꒰ “. . ꒱ა"
        )
        return

    conn = None
    cur = None

    try:

        conn = _get_conn()
        cur = conn.cursor()

        # Limpiar historial
        cur.execute(
            "DELETE FROM historial_robux"
        )

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        logger.error(
            f"ERROR limpiando historial: {e}"
        )

        await update.message.reply_text(
            "🎰 ᛝ ocurrió un error al limpiar "
            "el historial."
        )

        return

    finally:

        if cur:
            cur.close()

        if conn:
            conn.close()

    await update.message.reply_text(
        "🧹 ᛝ ¡historial limpiado!\n\n"
        "todos los registros de ganadores "
        "han sido eliminados."
    )

# =========================================================
# /YUCUENTA (SUMAR Y RESTAR ROBUX)
# =========================================================

async def yucuenta(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "este comando solo puede utilizarse en un grupo."
        )
        return

    if not await es_admin(update, update.effective_user.id):
        await update.message.reply_text(
            "solo los administradores pueden modificar robux. ૮₍｡•̀ ﻌ •́｡₎ა"
        )
        return

    user_id = None
    nombre = None
    username = None
    cantidad_str = None

    # Caso 1: Respondiendo al mensaje del usuario -> /yucuenta 10 o /yucuenta -10
    if update.message.reply_to_message and len(context.args) == 1:
        objetivo = update.message.reply_to_message.from_user
        user_id = objetivo.id
        nombre = objetivo.full_name
        username = objetivo.username
        cantidad_str = context.args[0]

    # Caso 2: Mencionando con @usuario -> /yucuenta @usuario 10 o /yucuenta @usuario -10
    elif len(context.args) == 2 and context.args[0].startswith("@"):
        username_buscado = context.args[0].lstrip("@")
        cantidad_str = context.args[1]

        conn = None
        cur = None
        try:
            conn = _get_conn()
            cur = conn.cursor()
            # Busca el usuario en historial_robux, jugadores o jugadores_sillas
            cur.execute("""
                SELECT user_id, nombre, username FROM (
                    SELECT user_id, nombre, username, id FROM historial_robux WHERE LOWER(username) = LOWER(%s)
                    UNION ALL
                    SELECT user_id, nombre, username, id FROM jugadores WHERE LOWER(username) = LOWER(%s)
                    UNION ALL
                    SELECT user_id, nombre, username, id FROM jugadores_sillas WHERE LOWER(username) = LOWER(%s)
                ) AS registros
                ORDER BY id DESC
                LIMIT 1
            """, (username_buscado, username_buscado, username_buscado))
            fila = cur.fetchone()

            if not fila:
                await update.message.reply_text(
                    f"no tengo registrado a @{username_buscado} todavía.\n\n"
                    f"responde directamente a un mensaje suyo con:\n"
                    f"/yucuenta {cantidad_str}"
                )
                return

            user_id, nombre, username = fila
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()
    else:
        await update.message.reply_text(
            "uso correcto:\n"
            "• /yucuenta @usuario 10\n"
            "• /yucuenta @usuario -10\n"
            "• o responde a un mensaje con: /yucuenta 10 (o -10)"
        )
        return

    # Validar que sea un número entero distinto de cero
    try:
        cantidad = int(cantidad_str)
    except ValueError:
        await update.message.reply_text(
            "debes colocar una cantidad válida (ejemplo: 10 o -10)."
        )
        return

    if cantidad == 0:
        await update.message.reply_text("la cantidad no puede ser 0.")
        return

    # Guardar en Supabase
    conn = None
    cur = None
    try:
        conn = _get_conn()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO historial_robux (
                user_id,
                nombre,
                username,
                premio,
                origen,
                juego
            )
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            user_id,
            nombre,
            username,
            cantidad,
            "yujuegos",
            "cuenta"
        ))
        conn.commit()
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"ERROR en yucuenta: {e}")
        await update.message.reply_text(
            "mh, ocurrió un error al actualizar los robux."
        )
        return
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

    mencion = f"@{username}" if username else nombre
    if cantidad > 0:
        await update.message.reply_text(
            f"¡hecho! se sumaron {cantidad} robux a {mencion}. 𖹭"
        )
    else:
        await update.message.reply_text(
            f"¡hecho! se restaron {abs(cantidad)} robux a {mencion}."
        )

# =========================================================
# ASISTENTE YUJI ITADORI (GEMINI)
# =========================================================

def es_mencion_o_respuesta_yuji(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mensaje = update.effective_message
    if not mensaje or not mensaje.text or not chat_autorizado(update):
        return False

    if mensaje.text.strip() == "🪑":
        return False

    # En privado, solo responde si eres tú y no estás configurando /reflejos
    if update.effective_chat.type == "private":
        if update.effective_user.id != MI_USER_ID:
            return False
        if reflejos["fase"] in ("esperando_emojis", "elegir_correcto"):
            return False
        return True

    texto = mensaje.text.lower()
    if f"@{BOT_USERNAME.lower()}" in texto or "yuji" in texto or "itadori" in texto:
        return True

    respuesta = mensaje.reply_to_message
    if respuesta and respuesta.from_user and respuesta.from_user.id == context.bot.id:
        return True

    return False

def guardar_contexto_yuji(update: Update):
    mensaje = update.effective_message
    chat = update.effective_chat
    usuario = update.effective_user

    clave = (chat.id, "grupo") if chat.type in ("group", "supergroup") else (chat.id, usuario.id)
    ahora = time.time()
    historial = memoria_yuji.get(clave, [])

    if historial and ahora - historial[-1]["tiempo"] > TIEMPO_MEMORIA:
        historial = []

    historial.append({
        "usuario": usuario.first_name,
        "mensaje": mensaje.text,
        "tiempo": ahora
    })

    memoria_yuji[clave] = historial[-MAX_MENSAJES_MEMORIA:]
    return historial

async def asistente_yuji(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not es_mencion_o_respuesta_yuji(update, context) or not gemini_client:
        return

    historial = guardar_contexto_yuji(update)
    conversacion = "\n".join(
        f"{item['usuario']}: {item['mensaje']}" for item in historial
    )

    try:
        respuesta = await llamar_gemini_con_respaldo(
            contents=conversacion,
            config=types.GenerateContentConfig(
                system_instruction=INSTRUCCIONES_YUJI,
            ),
        )

        texto_respuesta = (respuesta.text or "").strip().lower()

        if texto_respuesta:
            sticker_a_enviar = None
            match = re.search(r"\[sticker:([a-z_]+)\]", texto_respuesta)
            if match:
                nombre_sticker = match.group(1)
                sticker_a_enviar = STICKERS_YUJI.get(nombre_sticker)
                texto_respuesta = re.sub(r"\[sticker:[a-z_]+\]", "", texto_respuesta).strip()

            chat = update.effective_chat
            usuario = update.effective_user
            clave = (chat.id, "grupo") if chat.type in ("group", "supergroup") else (chat.id, usuario.id)
            memoria_yuji[clave].append({
                "usuario": "Yuji",
                "mensaje": texto_respuesta or "(envió un sticker)",
                "tiempo": time.time()
            })

            if texto_respuesta:
                try:
                    await update.effective_message.reply_text(
                        texto_respuesta,
                        parse_mode=ParseMode.HTML
                    )
                except Exception:
                    await update.effective_message.reply_text(texto_respuesta)

            if sticker_a_enviar:
                try:
                    await update.effective_message.reply_sticker(sticker_a_enviar)
                except Exception:
                    logger.exception("Error enviando sticker de Yuji")

    except Exception as e:
        logger.error(f"Error llamando a Gemini en Yuji: {e}")
        await update.effective_message.reply_text(
            "¡uy! se me cruzaron los cables un segundo, dime otra vez qué pasó."
        )

# =========================================================
# MAIN
# =========================================================

app = (
    Application.builder()
    .token(TOKEN)
    .rate_limiter(AIORateLimiter(max_retries=2))
    .connect_timeout(30)
    .read_timeout(30)
    .write_timeout(30)
    .pool_timeout(30)
    .build()
)

async def verificar_grupo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not chat_autorizado(update):
        raise ApplicationHandlerStop()

from telegram.ext import ApplicationHandlerStop
app.add_handler(MessageHandler(filters.ALL, verificar_grupo), group=-1)
app.add_handler(CallbackQueryHandler(verificar_grupo), group=-1)

app.add_handler(
    CommandHandler("yustart", start)
)

app.add_handler(
    CommandHandler("yucmds", cmds)
)

app.add_handler(
    CommandHandler("juegomesa", juegomesa)
)

app.add_handler(
    CommandHandler("unirmejuego", unirmejuego)
)

app.add_handler(
    CommandHandler("startjuego", startjuego)
)

app.add_handler(
    CommandHandler("cancelarjuego", cancelarjuego)
)

app.add_handler(
    CommandHandler("limpiarmesa", limpiarmesa)
)

app.add_handler(
    CommandHandler("posiciones", posiciones)
)

app.add_handler(
    CommandHandler("ganadores", ganadores)
)

app.add_handler(
    CommandHandler("yuruleta", yuruleta)
)

app.add_handler(
    CommandHandler("reflejos", reflejos_comando)
)

app.add_handler(
    CommandHandler("stopreflejos", stopreflejos)
)

app.add_handler(
    CommandHandler("yuhistorial", yuhistorial)
)

app.add_handler(
    CommandHandler("limpiarhistorial", limpiarhistorial)
)

app.add_handler(
    CommandHandler("yucuenta", yucuenta)
)

app.add_handler(
    CommandHandler("sillas", sillas_comando)
)

app.add_handler(
    CommandHandler("startsillas", startsillas)
)

app.add_handler(
    CommandHandler("cancelarsillas", cancelarsillas)
)

app.add_handler(
    MessageHandler(
        filters.TEXT & filters.ChatType.PRIVATE,
        recibir_emojis_reflejos
    )
)

app.add_handler(
    MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        silla_respuesta
    )
)

app.add_handler(
    MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        asistente_yuji
    ),
    group=1
)

app.add_handler(
    CallbackQueryHandler(
        lanzar_dado,
        pattern=r"^juego:lanzar$"
    )
)

app.add_handler(
    CallbackQueryHandler(
        elegir_retroceso,
        pattern=r"^juego:retroceder:"
    )
)

app.add_handler(
    CallbackQueryHandler(
        lanzar_retroceso,
        pattern=r"^juego:retroceso_dado$"
    )
)

app.add_handler(
    CallbackQueryHandler(
        unirse_ruleta,
        pattern=r"^ruleta:unirse$"
    )
)

app.add_handler(
    CallbackQueryHandler(
        elegir_correcto_reflejos,
        pattern=r"^reflejos:correcto:"
    )
)

app.add_handler(
    CallbackQueryHandler(
        jugar_reflejos,
        pattern=r"^reflejos:jugar:"
    )
)

app.add_handler(
    CallbackQueryHandler(
        sillas_unirse,
        pattern=r"^sillas_unirse:"
    )
)

# =========================================================
# POST_INIT - RESTAURAR PARTIDAS AL INICIAR
# =========================================================

async def post_init(app: Application):

    logger.info("🤖 Bot iniciando...")

    # Restaurar partida de mesa
    if await restaurar_partida():
        logger.info("✅ Partida de mesa restaurada correctamente")
    else:
        logger.info("ℹ️ No hay partida de mesa activa para restaurar")

    # Restaurar SILLAS
    if await restaurar_partida_sillas():
        logger.info("✅ Partida de SILLAS restaurada correctamente")

        if sillas["fase"] in [
            "jugando",
            "iniciando",
            "musica",
            "cuenta",
            "respondiendo",
            "preparando"
        ]:
            sillas["fase"] = "preparando"

            try:
                conn = _get_conn()
                cur = conn.cursor()
                cur.execute("""
                    UPDATE partidas_sillas
                    SET fase = 'preparando'
                    WHERE id = %s
                """, (sillas["id"],))
                conn.commit()
                cur.close()
                conn.close()
            except Exception as e:
                logger.exception(f"ERROR PREPARANDO RESTAURACIÓN SILLAS: {e}")

            app.create_task(
                ejecutar_ronda_sillas(ContextTypes.DEFAULT_TYPE)
            )
    else:
        logger.info("ℹ️ No hay partida de SILLAS activa para restaurar")


# =========================================================
# WEBHOOK Y RUTA HEALTH PARA CRON-JOB
# =========================================================

if not TOKEN:
    raise ValueError("No se encontró TELEGRAM_TOKEN en las variables de entorno.")

if not WEBHOOK_URL:
    raise ValueError("No se encontró WEBHOOK_URL en las variables de entorno.")

class HealthHandler(tornado.web.RequestHandler):
    def get(self):
        self.write("OK")

class WebhookHandler(tornado.web.RequestHandler):
    async def post(self):
        data = json.loads(self.request.body.decode("utf-8"))
        update = Update.de_json(data, app.bot)
        await app.process_update(update)
        self.write("OK")

async def iniciar_servidor():
    await app.initialize()
    await post_init(app)
    await app.start()
    await app.bot.set_webhook(url=f"{WEBHOOK_URL.rstrip('/')}/{TOKEN}")

    servidor = tornado.web.Application([
        (r"/health", HealthHandler),
        (rf"/{TOKEN}", WebhookHandler),
    ])
    servidor.listen(PORT, address="0.0.0.0")
    logger.info(f"Servidor escuchando en puerto {PORT}...")
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(iniciar_servidor())
