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
# (Intacto: PilaHistorial, Bache, ColaRecepcion, ColaPrioridadBaches)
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
    """Adapta automáticamente los parámetros (? vs %s) entre SQLite y PostgreSQL."""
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
        ("Clínica, hospital o farmacia", 20),
        ("Parada de transporte público / base", 15),
        ("Cruce peatonal muy transitado", 10),
    ]
    for nombre_z, pts_z in zonas_catalogo:
        if USAR_POSTGRES:
            cur.execute(
                "INSERT INTO zona_importante (nombre, puntos) VALUES (%s, %s) ON CONFLICT (nombre) DO NOTHING;",
                (nombre_z, pts_z)
            )
        else:
            cur.execute(
                "INSERT OR IGNORE INTO zona_importante (nombre, puntos) VALUES (?, ?);",
                (nombre_z, pts_z)
            )

    conn.commit()
    cur.close()
    conn.close()


def cargar_datos_desde_db():
    """Lee las 5 tablas relacionales y reconstruye los objetos Bache y sus colas."""
    conn = conectar_db()
    cur = conn.cursor()

    cur.execute("""
        SELECT b.id_bache, u.esquina, u.entre_calles, b.severidad, b.area_cm2,
               COALESCE(SUM(z.puntos), 0) AS pts_zonas,
               b.estatus, b.fecha_registro, u.lat, u.lon
        FROM bache b
        JOIN ubicacion_bache u ON b.id_bache = u.id_bache
        LEFT JOIN bache_zona bz ON b.id_bache = bz.id_bache
        LEFT JOIN zona_importante z ON bz.id_zona = z.id_zona
        GROUP BY b.id_bache, u.esquina, u.entre_calles, b.severidad, b.area_cm2,
                 b.estatus, b.fecha_registro, u.lat, u.lon
        ORDER BY b.id_bache ASC;
    """)
    filas = cur.fetchall()

    cola_fifo = ColaRecepcion()
    cola_prioridad = ColaPrioridadBaches(radio_metros=5.0)

    for fila in filas:
        folio, esq, entre, sev, area, pts_z, est, fecha, lat, lon = fila
        obj = Bache(folio, esq, entre, int(sev), float(area), min(int(pts_z), 25), est, fecha, float(lat), float(lon))

        ejecutar_sql(
            cur,
            "SELECT id_historial, fecha, movimiento, detalle FROM historial_bache WHERE id_bache = ? ORDER BY id_historial ASC;",
            (folio,)
        )
        for h_id, h_fecha, h_mov, h_det in cur.fetchall():
            obj.historial.apilar({"id": h_id, "Fecha": h_fecha, "Movimiento": h_mov, "Detalle": h_det})

        if est != "Reparado":
            cola_fifo.encolar(obj)
            cola_prioridad.encolar(obj)

    cur.close()
    conn.close()
    return cola_fifo, cola_prioridad


def guardar_nuevo_bache_db(esquina, entre_calles, severidad, area_cm2, nombres_zonas, lat, lon, detalle_usuario):
    """Guarda el reporte en Render PostgreSQL (o SQLite) o lo apila si ya existe a <= 2.0 m."""
    _, cola_prioridad = cargar_datos_desde_db()
    temporal = Bache(0, esquina, entre_calles, severidad, area_cm2, 0, "Reportado", fecha_actual(), lat, lon)

    duplicado = None
    for existente in cola_prioridad.items:
        if temporal == existente:
            duplicado = existente
            break

    conn = conectar_db()
    cur = conn.cursor()
    ahora = fecha_actual()

    if duplicado is not None:
        nueva_sev = max(duplicado.severidad, severidad)
        nueva_area = max(duplicado.area_cm2, area_cm2)
        ejecutar_sql(
            cur,
            "UPDATE bache SET severidad = ?, area_cm2 = ? WHERE id_bache = ?;",
            (nueva_sev, nueva_area, duplicado.folio)
        )
        ejecutar_sql(
            cur,
            "INSERT INTO historial_bache (id_bache, fecha, movimiento, detalle) VALUES (?, ?, ?, ?);",
            (duplicado.folio, ahora, "Confirmación ciudadana", f"Reportado nuevamente en el mismo punto (<= 2 m). {detalle_usuario}")
        )
        conn.commit()
        cur.close()
        conn.close()
        return False, duplicado.folio

    if USAR_POSTGRES:
        cur.execute(
            "INSERT INTO bache (severidad, area_cm2, estatus, fecha_registro) VALUES (%s, %s, %s, %s) RETURNING id_bache;",
            (severidad, area_cm2, "Reportado", ahora)
        )
        nuevo_id = cur.fetchone()[0]
    else:
        cur.execute(
            "INSERT INTO bache (severidad, area_cm2, estatus, fecha_registro) VALUES (?, ?, ?, ?);",
            (severidad, area_cm2, "Reportado", ahora)
        )
        nuevo_id = cur.lastrowid

    ejecutar_sql(
        cur,
        "INSERT INTO ubicacion_bache (id_bache, esquina, entre_calles, lat, lon) VALUES (?, ?, ?, ?, ?);",
        (nuevo_id, esquina, entre_calles, lat, lon)
    )

    for nz in nombres_zonas:
        ejecutar_sql(cur, "SELECT id_zona FROM zona_importante WHERE nombre = ?;", (nz,))
        res_z = cur.fetchone()
        if res_z:
            if USAR_POSTGRES:
                cur.execute(
                    "INSERT INTO bache_zona (id_bache, id_zona) VALUES (%s, %s) ON CONFLICT DO NOTHING;",
                    (nuevo_id, res_z[0])
                )
            else:
                cur.execute(
                    "INSERT OR IGNORE INTO bache_zona (id_bache, id_zona) VALUES (?, ?);",
                    (nuevo_id, res_z[0])
                )

    ejecutar_sql(
        cur,
        "INSERT INTO historial_bache (id_bache, fecha, movimiento, detalle) VALUES (?, ?, ?, ?);",
        (nuevo_id, ahora, "Reporte inicial", f"{esquina} — {entre_calles}. {detalle_usuario}")
    )

    conn.commit()
    cur.close()
    conn.close()
    return True, nuevo_id


def agregar_evento_pila_db(id_bache, movimiento, detalle, nuevo_estatus=None):
    conn = conectar_db()
    cur = conn.cursor()
    if nuevo_estatus:
        ejecutar_sql(cur, "UPDATE bache SET estatus = ? WHERE id_bache = ?;", (nuevo_estatus, id_bache))
    ejecutar_sql(
        cur,
        "INSERT INTO historial_bache (id_bache, fecha, movimiento, detalle) VALUES (?, ?, ?, ?);",
        (id_bache, fecha_actual(), movimiento, detalle)
    )
    conn.commit()
    cur.close()
    conn.close()


def desapilar_ultimo_evento_db(bache_obj):
    """Ejecuta pop() sobre PilaHistorial y elimina ese último evento en la base de datos."""
    if len(bache_obj.historial.elementos) <= 1:
        return None
    ultimo = bache
