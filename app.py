import os
import math
import sqlite3
from datetime import datetime
import pandas as pd
import streamlit as st
import folium
from streamlit_folium import st_folium

try:
    from streamlit_js_eval import get_geolocation
except ImportError:
    get_geolocation = None

try:
    import psycopg2
except ImportError:
    psycopg2 = None

# ==============================================================================
# CONFIGURACIÓN DE PÁGINA
# ==============================================================================
st.set_page_config(
    page_title="Plan de Vialidad — Calle Tizimín",
    page_icon="🛣️",
    layout="wide"
)

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "tizimin2026")

def fecha_actual():
    return datetime.now().isoformat(" ", "minutes")

# ==============================================================================
# BLOQUE 1: ESTRUCTURAS DE DATOS Y PROGRAMACIÓN ORIENTADA A OBJETOS (POO)
# ==============================================================================
class PilaHistorial:
    """TDA Pila (LIFO: Último en entrar, primero en salir) para bitácora y Deshacer."""
    def __init__(self):
        self.elementos = []

    def esta_vacia(self):
        return len(self.elementos) == 0

    def apilar(self, evento):
        self.elementos.append(evento)

    def desapilar(self):
        if self.esta_vacia():
            return None
        return self.elementos.pop()

    def cima(self):
        if self.esta_vacia():
            return None
        return self.elementos[-1]

    def obtener_lifo(self):
        return list(reversed(self.elementos))

    def __eq__(self, otra):
        if not isinstance(otra, PilaHistorial):
            return False
        return self.elementos == otra.elementos


class Bache:
    """Clase que modela cada reporte vial como un objeto con atributos y comportamiento."""
    def __init__(self, folio, esquina, entre_calles, severidad, area_cm2, pts_zonas, estatus, fecha, lat, lon):
        self.folio = folio
        self.esquina = esquina
        self.entre_calles = entre_calles
        self.severidad = severidad
        self.area_cm2 = area_cm2
        self.pts_zonas = pts_zonas
        self.estatus = estatus
        self.fecha = fecha
        self.lat = lat
        self.lon = lon
        self.misma_esquina = 0
        self.vecinos_5m = 0
        self.prioridad = 0
        self.historial = PilaHistorial()
        self.recalcular_prioridad()

    def distancia_a(self, otro_bache):
        R = 6371000
        phi1, phi2 = math.radians(self.lat), math.radians(otro_bache.lat)
        dphi = math.radians(otro_bache.lat - self.lat)
        dlambda = math.radians(otro_bache.lon - self.lon)
        a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
        return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    def comparte_cruce_con(self, otro_bache):
        return self.esquina == otro_bache.esquina

    def recalcular_prioridad(self):
        base = self.severidad * 10
        bono_contraesquina = min(self.misma_esquina * 15, 30)
        bono_cercania = min(self.vecinos_5m * 10, 20)
        self.prioridad = min(base + self.pts_zonas + bono_contraesquina + bono_cercania, 100)

    def es_critico(self):
        return self.prioridad >= 70

    def __eq__(self, otro):
        if not isinstance(otro, Bache):
            return False
        if self.folio > 0 and otro.folio > 0:
            return self.folio == otro.folio
        return self.distancia_a(otro) <= 2.0

    def __hash__(self):
        return hash(self.folio if self.folio > 0 else (round(self.lat, 5), round(self.lon, 5)))

    def __str__(self):
        return f"Bache #{self.folio} — {self.esquina} (Urgencia: {self.prioridad}/100)"


class ColaRecepcion:
    """TDA Cola sin prioridad (FIFO: Primero en llegar, primero en ser revisado)."""
    def __init__(self):
        self.items = []

    def esta_vacia(self):
        return len(self.items) == 0

    def encolar(self, objeto_bache):
        if objeto_bache not in self.items:
            self.items.append(objeto_bache)

    def desencolar(self):
        if self.esta_vacia():
            return None
        return self.items.pop(0)

    def frente(self):
        if self.esta_vacia():
            return None
        return self.items[0]

    def __eq__(self, otra):
        if not isinstance(otra, ColaRecepcion):
            return False
        return self.items == otra.items


class ColaPrioridadBaches:
    """TDA Cola con Prioridad: agrupa por contraesquina o radio <= 5 m y extrae el más urgente."""
    def __init__(self, radio_metros=5.0):
        self.items = []
        self.radio_metros = radio_metros

    def esta_vacia(self):
        return len(self.items) == 0

    def encolar(self, nuevo_bache):
        for existente in self.items:
            if nuevo_bache.comparte_cruce_con(existente):
                nuevo_bache.misma_esquina += 1
                existente.misma_esquina += 1
                existente.recalcular_prioridad()
            elif nuevo_bache.distancia_a(existente) <= self.radio_metros:
                nuevo_bache.vecinos_5m += 1
                existente.vecinos_5m += 1
                existente.recalcular_prioridad()

        nuevo_bache.recalcular_prioridad()
        self.items.append(nuevo_bache)

    def desencolar(self):
        if self.esta_vacia():
            return None
        indice_max = 0
        for i in range(1, len(self.items)):
            actual = self.items[i]
            mejor = self.items[indice_max]
            criterio_actual = (actual.prioridad, actual.misma_esquina, actual.vecinos_5m)
            criterio_mejor = (mejor.prioridad, mejor.misma_esquina, mejor.vecinos_5m)
            if criterio_actual > criterio_mejor:
                indice_max = i
        return self.items.pop(indice_max)

    def frente(self):
        if self.esta_vacia():
            return None
        return max(self.items, key=lambda b: (b.prioridad, b.misma_esquina, b.vecinos_5m))

    def extraer_todos_ordenados(self):
        copia = ColaPrioridadBaches(self.radio_metros)
        copia.items = list(self.items)
        ordenados = []
        while not copia.esta_vacia():
            ordenados.append(copia.desencolar())
        return ordenados

    def __eq__(self, otra):
        if not isinstance(otra, ColaPrioridadBaches):
            return False
        return self.extraer_todos_ordenados() == otra.extraer_todos_ordenados()


# ==============================================================================
# BLOQUE 2: PERSISTENCIA EN POSTGRESQL (RENDER) CON RESPALDO EN SQLITE
# ==============================================================================
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USAR_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)
DB_LOCAL = "bacheo_tizimin.db"

def conectar_db():
    if USAR_POSTGRES:
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
        return psycopg2.connect(url)
    conn = sqlite3.connect(DB_LOCAL, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def ejecutar_sql(cursor, query, params=()):
    if USAR_POSTGRES:
        query = query.replace("?", "%s")
    cursor.execute(query, params)

def inicializar_db():
    conn = conectar_db()
    cur = conn.cursor()

    if USAR_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS bache (
                id_bache SERIAL PRIMARY KEY,
                severidad INTEGER NOT NULL,
                area_cm2 DOUBLE PRECISION NOT NULL,
                estatus VARCHAR(50) NOT NULL,
                fecha_registro VARCHAR(50) NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ubicacion_bache (
                id_ubicacion SERIAL PRIMARY KEY,
                id_bache INTEGER UNIQUE NOT NULL REFERENCES bache(id_bache) ON DELETE CASCADE,
                esquina VARCHAR(120) NOT NULL,
                entre_calles VARCHAR(150) NOT NULL,
                lat DOUBLE PRECISION NOT NULL,
                lon DOUBLE PRECISION NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS historial_bache (
                id_historial SERIAL PRIMARY KEY,
                id_bache INTEGER NOT NULL REFERENCES bache(id_bache) ON DELETE CASCADE,
                fecha VARCHAR(50) NOT NULL,
                movimiento VARCHAR(100) NOT NULL,
                detalle TEXT NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS zona_importante (
                id_zona SERIAL PRIMARY KEY,
                nombre VARCHAR(100) UNIQUE NOT NULL,
                puntos INTEGER NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS bache_zona (
                id_bache INTEGER NOT NULL REFERENCES bache(id_bache) ON DELETE CASCADE,
                id_zona INTEGER NOT NULL REFERENCES zona_importante(id_zona) ON DELETE CASCADE,
                PRIMARY KEY (id_bache, id_zona)
            );
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS bache (
                id_bache INTEGER PRIMARY KEY AUTOINCREMENT,
                severidad INTEGER NOT NULL,
                area_cm2 REAL NOT NULL,
                estatus TEXT NOT NULL,
                fecha_registro TEXT NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ubicacion_bache (
                id_ubicacion INTEGER PRIMARY KEY AUTOINCREMENT,
                id_bache INTEGER UNIQUE NOT NULL,
                esquina TEXT NOT NULL,
                entre_calles TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                FOREIGN KEY (id_bache) REFERENCES bache(id_bache) ON DELETE CASCADE
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS historial_bache (
                id_historial INTEGER PRIMARY KEY AUTOINCREMENT,
                id_bache INTEGER NOT NULL,
                fecha TEXT NOT NULL,
                movimiento TEXT NOT NULL,
                detalle TEXT NOT NULL,
                FOREIGN KEY (id_bache) REFERENCES bache(id_bache) ON DELETE CASCADE
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS zona_importante (
                id_zona INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT UNIQUE NOT NULL,
                puntos INTEGER NOT NULL
            );
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS bache_zona (
                id_bache INTEGER NOT NULL,
                id_zona INTEGER NOT NULL,
                PRIMARY KEY (id_bache, id_zona),
                FOREIGN KEY (id_bache) REFERENCES bache(id_bache) ON DELETE CASCADE,
                FOREIGN KEY (id_zona) REFERENCES zona_importante(id_zona) ON DELETE CASCADE
            );
        """)

    zonas_catalogo = [
        ("Escuela o guardería cercana", 20),
        ("Clínica, hospital o farm
