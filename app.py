# ==============================================================================
# CONFIGURACIÓN INICIAL, LIBRERÍAS Y DATOS GEOGRÁFICOS BASE
# ==============================================================================
import os
import streamlit as st
import sqlite3
import pandas as pd
import math
from datetime import datetime
import folium
from streamlit_folium import st_folium

try:
    from streamlit_js_eval import get_geolocation
    GPS_DISPONIBLE = True
except ImportError:
    GPS_DISPONIBLE = False

try:
    import psycopg2
except ImportError:
    psycopg2 = None

st.set_page_config(page_title="Baches Calle Tizimín", layout="wide")

DB_NAME = "tizimin_estructuras_v8.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USAR_POSTGRES = bool(DATABASE_URL and psycopg2 is not None)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "tizimin2026")

ESQUINAS_TIZIMIN = [
    ("1. Av. Maní (Inicio del tramo)", 19.28828, -99.23615),
    ("2. Calle Kopomá", 19.28832, -99.23535),
    ("3. Calle Tecoh", 19.28836, -99.23455),
    ("4. Calle Sotuta", 19.28840, -99.23375),
    ("5. Calle Tetiz", 19.28844, -99.23295),
    ("6. Calle Panabá", 19.28848, -99.23215),
    ("7. Calle Sudzal", 19.28852, -99.23135),
    ("8. Calle Cansahcab", 19.28856, -99.23055),
    ("9. Calle Bokobá", 19.28860, -99.22975),
    ("10. Calle Chicoasén", 19.28865, -99.22895),
    ("11. Calle Pomuch", 19.28870, -99.22815),
    ("12. Calle Seyé", 19.28875, -99.22735),
    ("13. Calle Sacalum", 19.28880, -99.22655),
    ("14. Calle Tulum", 19.28885, -99.22575),
    ("15. Calle Tekax", 19.28890, -99.22495),
    ("16. Calle Tekit", 19.28895, -99.22435),
    ("17. Calle Bekal", 19.28900, -99.22375),
    ("18. Calle Bochil", 19.28905, -99.22315),
    ("19. Calle Yobaín", 19.28910, -99.22255),
    ("20. Calle Hopelchén", 19.28915, -99.22195),
    ("21. Calle Izamal", 19.28920, -99.22135),
    ("22. Calle Akil", 19.28925, -99.22075),
    ("23. Calle Yucalpetén", 19.28930, -99.22015),
    ("24. Calle Contoy", 19.28935, -99.21955),
    ("25. Calle Cancún", 19.28948, -99.21910),
    ("26. Calle Kinchil", 19.28953, -99.21875),
    ("27. Calle Calkiní", 19.28958, -99.21845),
    ("28. Calle Huehuetán", 19.28962, -99.21820),
    ("29. Calle Tzinal", 19.28966, -99.21798),
    ("30. Calle Pichucalco", 19.28970, -99.21780),
    ("31. Calle Citilcún", 19.28973, -99.21765),
    ("32. Carretera / Blvd. Picacho-Ajusco (Fin)", 19.28976, -99.21750),
]

DICT_ESQUINAS = {nombre: (lat, lon) for nombre, lat, lon in ESQUINAS_TIZIMIN}
NOMBRES_ESQUINAS = [nombre for nombre, _, _ in ESQUINAS_TIZIMIN]

DESPLAZAMIENTO_ESQUINA = {
    "Esquina norte (carril hacia Picacho-Ajusco)": (0.000025, 0.000025),
    "Contraesquina sur (carril hacia Av. Maní)": (-0.000025, -0.000025),
    "Esquina lado oeste (antes de cruzar la calle)": (0.000025, -0.000025),
    "Esquina lado este (pasando el cruce)": (-0.000025, 0.000025),
    "A mitad de cuadra entre esta calle y la siguiente": (0.0, 0.0),
}

def fecha_actual():
    return datetime.now().isoformat(" ", "minutes")


# ==============================================================================
# BLOQUE 1: ESTRUCTURA DE DATOS Y PROGRAMACIÓN ORIENTADA A OBJETOS (POO)
# Temas: Clases, Métodos Especiales (__eq__, __hash__, __str__),
#        Pila (LIFO), Cola sin Prioridad (FIFO) y Cola con Prioridad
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
        self.misma_esquina = 0      # Contraesquinas en el mismo cruce
        self.vecinos_5m = 0         # Baches distintos a <= 5 metros
        self.prioridad = 0
        self.historial = PilaHistorial()
        self.recalcular_prioridad()

    def distancia_a(self, otro_bache):
        """Calcula la distancia geodésica en metros entre dos objetos Bache (Haversine)."""
        R = 6371000
        phi1, phi2 = math.radians(self.lat), math.radians(otro_bache.lat)
        dphi = math.radians(otro_bache.lat - self.lat)
        dlambda = math.radians(otro_bache.lon - self.lon)
        a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
        return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    def comparte_cruce_con(self, otro_bache):
        """Verifica si ambos objetos Bache están en contraesquinas del mismo cruce."""
        return self.esquina == otro_bache.esquina

    def recalcular_prioridad(self):
        """Severidad + Zonas críticas + Contraesquinas (+15 c/u) + Vecinos <=5m (+10 c/u)."""
        base = self.severidad * 10
        bono_contraesquina = min(self.misma_esquina * 15, 30)
        bono_cercania = min(self.vecinos_5m * 10, 20)
        self.prioridad = min(base + self.pts_zonas + bono_contraesquina + bono_cercania, 100)

    def es_critico(self):
        return self.prioridad >= 70

    def __eq__(self, otro):
        """Igualdad entre objetos Bache: mismo folio o distancia <= 2.0 metros."""
        if not isinstance(otro, Bache):
            return False
        if self.folio > 0 and otro.folio > 0:
            return self.folio == otro.folio
        return self.distancia_a(otro) <= 2.0

    def __hash__(self):
        """Permite indexar objetos Bache en conjuntos (set) o diccionarios."""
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
    """TDA Cola con Prioridad: agrupa por contraesquina o radio <= 5m y extrae el más urgente."""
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
# BLOQUE 2: CÁLCULO INTEGRAL, PROBABILIDAD Y CONTABILIDAD FINANCIERA
# Temas: Integral definida de degradación acumulada, Teorema de Bayes y
#        Análisis Costo-Beneficio (Bacheo Preventivo vs. Costo por Inacción)
# ==============================================================================
def calcular_degradacion_integral(area_inicial, severidad, num_zonas=0, dias=30):
    """Calcula el desgaste acumulado integrando la tasa de deterioro r(t) en [0, dias]."""
    k_sev = 0.35 * severidad
    k_trafico = 0.20 * (1 + num_zonas)
    k_agua = 0.25
    tasa_total = k_sev + k_trafico + k_agua
    desgaste_acumulado = 0.5 * tasa_total * (dias ** 2)
    area_30d = round(area_inicial + desgaste_acumulado, 1)
    indice_deg = min(round((desgaste_acumulado / 1800.0) * 100, 1), 100.0)
    return area_30d, indice_deg

def probabilidad_riesgo_bayes(severidad, num_zonas):
    """Estima la probabilidad posterior de accidente o siniestro vial mediante Bayes."""
    prior = 0.15 + (severidad * 0.10)
    verosimilitud = 0.85 if num_zonas > 0 else 0.45
    numerador = prior * verosimilitud
    denominador = numerador + ((1 - prior) * (1 - verosimilitud))
    return round((numerador / denominador) * 100, 1)

def modelo_financiero_completo(area_cm2, severidad, num_zonas):
    """Evalúa inversión preventiva hoy frente al costo total por inacción a 30 días."""
    m2_hoy = area_cm2 / 10000.0
    costo_preventivo_hoy = max(420.0, round(m2_hoy * 1050.0, 2))
    area_30d, _ = calcular_degradacion_integral(area_cm2, severidad, num_zonas, 30)
    m2_30d = area_30d / 10000.0
    costo_reencarpetado = max(950.0, round(m2_30d * 2100.0, 2))
    base_danos_terceros = 1800.0 * severidad
    factor_lugar = 1.0 + (0.35 * num_zonas)
    costo_danos_terceros = round(base_danos_terceros * factor_lugar, 2)
    costo_total_no_reparar = round(costo_reencarpetado + costo_danos_terceros, 2)
    ahorro_neto = round(costo_total_no_reparar - costo_preventivo_hoy, 2)
    return costo_preventivo_hoy, costo_reencarpetado, costo_danos_terceros, costo_total_no_reparar, ahorro_neto


# ==============================================================================
# BLOQUE 3: BASES DE DATOS RELACIONALES (POSTGRESQL RENDER / SQLITE — 5 TABLAS)
# Temas: DDL/DML en SQL, Llaves Primarias/Foráneas, Relación M:M y Puente BD-TDA
# ==============================================================================
def get_connection():
    if USAR_POSTGRES:
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
        return psycopg2.connect(url)
    conn = sqlite3.connect(DB_NAME, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def ejecutar_sql(cur, query, params=()):
    if USAR_POSTGRES:
        query = query.replace("?", "%s")
    cur.execute(query, params)

def leer_sql_df(query, conn, params=None):
    if USAR_POSTGRES:
        query = query.replace("?", "%s")
    return pd.read_sql_query(query, conn, params=params)

def init_db():
    conn = get_connection()
    cur = conn.cursor()

    if USAR_POSTGRES:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS bache ("
            "id_bache SERIAL PRIMARY KEY, "
            "fecha_registro TEXT NOT NULL, "
            "estatus TEXT DEFAULT 'Reportado', "
            "severidad INTEGER CHECK (severidad BETWEEN 1 AND 5), "
            "area_inicial_cm2 DOUBLE PRECISION DEFAULT 400.0, "
            "baches_cercanos INTEGER DEFAULT 0, "
            "indice_prioridad INTEGER DEFAULT 0);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS ubicacion_bache ("
            "id_bache INTEGER PRIMARY KEY REFERENCES bache(id_bache) ON DELETE CASCADE, "
            "esquina_ref TEXT NOT NULL, "
            "entre_calles TEXT, "
            "latitud DOUBLE PRECISION NOT NULL, "
            "longitud DOUBLE PRECISION NOT NULL, "
            "detalle_ubicacion TEXT, "
            "tiene_foto INTEGER DEFAULT 0);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS historial_bache ("
            "id_evento SERIAL PRIMARY KEY, "
            "id_bache INTEGER NOT NULL REFERENCES bache(id_bache) ON DELETE CASCADE, "
            "fecha_evento TEXT NOT NULL, "
            "tipo_evento TEXT NOT NULL, "
            "detalle TEXT NOT NULL);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS zona_importante ("
            "id_zona SERIAL PRIMARY KEY, "
            "nombre TEXT UNIQUE NOT NULL, "
            "puntos_extra INTEGER NOT NULL);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS bache_zona ("
            "id_bache INTEGER REFERENCES bache(id_bache) ON DELETE CASCADE, "
            "id_zona INTEGER REFERENCES zona_importante(id_zona) ON DELETE RESTRICT, "
            "PRIMARY KEY (id_bache, id_zona));"
        )
    else:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS bache ("
            "id_bache INTEGER PRIMARY KEY AUTOINCREMENT, "
            "fecha_registro TEXT NOT NULL, "
            "estatus TEXT DEFAULT 'Reportado', "
            "severidad INTEGER CHECK (severidad BETWEEN 1 AND 5), "
            "area_inicial_cm2 REAL DEFAULT 400.0, "
            "baches_cercanos INTEGER DEFAULT 0, "
            "indice_prioridad INTEGER DEFAULT 0);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS ubicacion_bache ("
            "id_bache INTEGER PRIMARY KEY, "
            "esquina_ref TEXT NOT NULL, "
            "entre_calles TEXT, "
            "latitud REAL NOT NULL, "
            "longitud REAL NOT NULL, "
            "detalle_ubicacion TEXT, "
            "tiene_foto INTEGER DEFAULT 0, "
            "FOREIGN KEY (id_bache) REFERENCES bache(id_bache) ON DELETE CASCADE);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS historial_bache ("
            "id_evento INTEGER PRIMARY KEY AUTOINCREMENT, "
            "id_bache INTEGER NOT NULL, "
            "fecha_evento TEXT NOT NULL, "
            "tipo_evento TEXT NOT NULL, "
            "detalle TEXT NOT NULL, "
            "FOREIGN KEY (id_bache) REFERENCES bache(id_bache) ON DELETE CASCADE);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS zona_importante ("
            "id_zona INTEGER PRIMARY KEY AUTOINCREMENT, "
            "nombre TEXT UNIQUE NOT NULL, "
            "puntos_extra INTEGER NOT NULL);"
        )

        cur.execute(
            "CREATE TABLE IF NOT EXISTS bache_zona ("
            "id_bache INTEGER, "
            "id_zona INTEGER, "
            "PRIMARY KEY (id_bache, id_zona), "
            "FOREIGN KEY (id_bache) REFERENCES bache(id_bache) ON DELETE CASCADE, "
            "FOREIGN KEY (id_zona) REFERENCES zona_importante(id_zona) ON DELETE RESTRICT);"
        )

    cur.execute("SELECT COUNT(*) FROM zona_importante;")
    if cur.fetchone()[0] == 0:
        zonas = [
            ("🏫 Escuela o Kínder cerca", 20),
            ("🏥 Clínica u Hospital cerca", 25),
            ("🚌 Parada de camión / combi", 15),
            ("🛣️ Cruce muy transitado", 15),
            ("🏪 Mercado, tienda o zona comercial", 10)
        ]
        for z_nom, z_pts in zonas:
            ejecutar_sql(cur, "INSERT INTO zona_importante (nombre, puntos_extra) VALUES (?, ?);", (z_nom, z_pts))

    conn.commit()
    conn.close()

def calcular_coordenada_reporte(esquina_sel, lado_cruce, gps_lat=None, gps_lon=None):
    if gps_lat is not None and gps_lon is not None:
        return gps_lat, gps_lon

    lat_base, lon_base = DICT_ESQUINAS[esquina_sel]

    if lado_cruce.startswith("A mitad de cuadra"):
        idx = NOMBRES_ESQUINAS.index(esquina_sel)
        if idx < len(NOMBRES_ESQUINAS) - 1:
            lat_sig, lon_sig = DICT_ESQUINAS[NOMBRES_ESQUINAS[idx + 1]]
            return round((lat_base + lat_sig) / 2.0, 6), round((lon_base + lon_sig) / 2.0, 6)
        return lat_base, lon_base

    d_lat, d_lon = DESPLAZAMIENTO_ESQUINA[lado_cruce]
    return round(lat_base + d_lat, 6), round(lon_base + d_lon, 6)

def detectar_tramo_por_gps(lat_gps, lon_gps):
    distancias = []
    for nombre, lat_e, lon_e in ESQUINAS_TIZIMIN:
        temp_a = Bache(0, nombre, "", 1, 0, 0, "", "", lat_gps, lon_gps)
        temp_b = Bache(0, nombre, "", 1, 0, 0, "", "", lat_e, lon_e)
        distancias.append((temp_a.distancia_a(temp_b), nombre))
    distancias.sort(key=lambda x: x[0])
    d1, esq1 = distancias[0]
    _, esq2 = distancias[1]
    return d1, esq1, f"GPS cerca de {esq1} (tramo hacia {esq2})"

def construir_estructuras_activas(conn):
    """Consulta las tablas SQL y puebla los TDA (ColaRecepcion, ColaPrioridadBaches, PilaHistorial)."""
    cur = conn.cursor()
    cur.execute(
        "SELECT b.id_bache, u.esquina_ref, u.entre_calles, b.severidad, b.area_inicial_cm2, "
        "b.estatus, b.fecha_registro, u.latitud, u.longitud "
        "FROM bache b JOIN ubicacion_bache u ON b.id_bache = u.id_bache "
        "WHERE b.estatus != 'Reparado' "
        "ORDER BY b.id_bache ASC;"
    )
    filas = cur.fetchall()

    cola_fifo = ColaRecepcion()
    cola_prioridad = ColaPrioridadBaches(radio_metros=5.0)

    for row in filas:
        folio, esq, entre, sev, area, est, fecha, lat, lon = row
        ejecutar_sql(
            cur,
            "SELECT z.puntos_extra FROM bache_zona bz "
            "JOIN zona_importante z ON bz.id_zona = z.id_zona "
            "WHERE bz.id_bache = ?;",
            (folio,)
        )
        pts_zonas = sum(r[0] for r in cur.fetchall())

        obj_bache = Bache(folio, esq, entre, sev, area, pts_zonas, est, fecha, lat, lon)

        ejecutar_sql(
            cur,
            "SELECT id_evento, fecha_evento, tipo_evento, detalle "
            "FROM historial_bache WHERE id_bache = ? ORDER BY id_evento ASC;",
            (folio,)
        )
        for ev in cur.fetchall():
            obj_bache.historial.apilar({
                "id_evento": ev[0],
                "Fecha": ev[1],
                "Movimiento": ev[2],
                "Detalle": ev[3]
            })

        cola_fifo.encolar(obj_bache)
        cola_prioridad.encolar(obj_bache)

    for b in cola_prioridad.items:
        total_vecinos = b.misma_esquina + b.vecinos_5m
        ejecutar_sql(
            cur,
            "UPDATE bache SET baches_cercanos = ?, indice_prioridad = ? WHERE id_bache = ?;",
            (total_vecinos, b.prioridad, b.folio)
        )
    conn.commit()
    return cola_fifo, cola_prioridad

def registrar_reporte_con_tolerancia(esquina, lado_cruce, lat, lon, detalle, severidad, area_cm2, ids_zonas, tiene_foto):
    """Inserta o apila reportes en BD respetando la tolerancia <= 2m y cercanía <= 5m."""
    conn = get_connection()
    _, cola_prioridad = construir_estructuras_activas(conn)
    ahora = fecha_actual()

    nuevo_obj = Bache(0, esquina, lado_cruce, severidad, area_cm2, 0, "Reportado", ahora, lat, lon)

    bache_duplicado = None
    for existente in cola_prioridad.items:
        if nuevo_obj == existente:
            bache_duplicado = existente
            break

    cur = conn.cursor()

    if bache_duplicado is not None:
        bache_duplicado.severidad = max(bache_duplicado.severidad, severidad)
        bache_duplicado.historial.apilar({
            "Fecha": ahora,
            "Movimiento": "Nuevo reporte ciudadano",
            "Detalle": f"Reporte coincidente en este punto (<=2m). {detalle}"
        })
        ejecutar_sql(
            cur,
            "INSERT INTO historial_bache (id_bache, fecha_evento, tipo_evento, detalle) "
            "VALUES (?, ?, 'Nuevo reporte ciudadano', ?);",
            (bache_duplicado.folio, ahora, f"Reporte coincidente en este punto (<=2m). {detalle}")
        )
        ejecutar_sql(
            cur,
            "UPDATE bache SET severidad = ?, estatus = 'En seguimiento' WHERE id_bache = ?;",
            (bache_duplicado.severidad, bache_duplicado.folio)
        )
        conn.commit()
        construir_estructuras_activas(conn)
        conn.close()
        return bache_duplicado.folio, "DUPLICADO"

    if USAR_POSTGRES:
        cur.execute(
            "INSERT INTO bache (fecha_registro, estatus, severidad, area_inicial_cm2) "
            "VALUES (%s, 'Reportado', %s, %s) RETURNING id_bache;",
            (ahora, severidad, area_cm2)
        )
        id_nuevo = cur.fetchone()[0]
    else:
        cur.execute(
            "INSERT INTO bache (fecha_registro, estatus, severidad, area_inicial_cm2) "
            "VALUES (?, 'Reportado', ?, ?);",
            (ahora, severidad, area_cm2)
        )
        id_nuevo = cur.lastrowid

    ejecutar_sql(
        cur,
        "INSERT INTO ubicacion_bache (id_bache, esquina_ref, entre_calles, latitud, longitud, detalle_ubicacion, tiene_foto) "
        "VALUES (?, ?, ?, ?, ?, ?, ?);",
        (id_nuevo, esquina, lado_cruce, lat, lon, detalle, int(tiene_foto))
    )

    for id_z in ids_zonas:
        ejecutar_sql(cur, "INSERT INTO bache_zona (id_bache, id_zona) VALUES (?, ?);", (id_nuevo, id_z))

    ejecutar_sql(
        cur,
        "INSERT INTO historial_bache (id_bache, fecha_evento, tipo_evento, detalle) "
        "VALUES (?, ?, 'Reporte inicial', ?);",
        (id_nuevo, ahora, f"{esquina} — {lado_cruce}. {detalle}")
    )

    conn.commit()
    _, cola_actualizada = construir_estructuras_activas(conn)
    conn.close()

    obj_creado = next((b for b in cola_actualizada.items if b.folio == id_nuevo), None)
    if obj_creado and (obj_creado.misma_esquina > 0 or obj_creado.vecinos_5m > 0):
        return id_nuevo, "NUEVO_CERCANO"
    return id_nuevo, "NUEVO_INDEPENDIENTE"

def cargar_ejemplos_tizimin():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM bache;")
    if cur.fetchone()[0] == 0:
        conn.close()
        lat1, lon1 = calcular_coordenada_reporte("14. Calle Tulum", "Esquina norte (carril hacia Picacho-Ajusco)")
        registrar_reporte_con_tolerancia(
            "14. Calle Tulum", "Esquina norte (carril hacia Picacho-Ajusco)",
            lat1, lon1, "Carril dirección Picacho-Ajusco", 4, 850.0, [1], False
        )
        lat2, lon2 = calcular_coordenada_reporte("24. Calle Contoy", "Contraesquina sur (carril hacia Av. Maní)")
        registrar_reporte_con_tolerancia(
            "24. Calle Contoy", "Contraesquina sur (carril hacia Av. Maní)",
            lat2, lon2, "Justo antes del quiebre de la calle", 3, 500.0, [3], False
        )
    else:
        conn.close()

init_db()
cargar_ejemplos_tizimin()


# ==============================================================================
# BLOQUE 4: PROGRAMACIÓN PARA LA CIENCIA DE DATOS E INTERFAZ WEB (STREAMLIT)
# Temas: Visualización Geoespacial (Folium), DataFrames (Pandas) y App Interactiva
# ==============================================================================
if "es_admin" not in st.session_state:
    st.session_state.es_admin = False

with st.sidebar:
    st.header("📍 Calle Tizimín")
    st.write("Corredor vial: **Av. Maní** hasta **Carretera Picacho-Ajusco** (32 esquinas).")
    if USAR_POSTGRES:
        st.caption("🟢 Base de datos persistente en Render activa")
    else:
        st.caption("🟡 Base de datos local SQLite")
    st.divider()

    if not st.session_state.es_admin:
        with st.expander("🔐 Acceso Administrador"):
            pwd = st.text_input("Contraseña", type="password", key="pwd_input")
            if st.button("Entrar"):
                if pwd == ADMIN_PASSWORD:
                    st.session_state.es_admin = True
                    st.rerun()
                else:
                    st.error("Contraseña incorrecta")
    else:
        st.success("Modo Administrador activo")
        if st.button("Cerrar sesión"):
            st.session_state.es_admin = False
            st.rerun()

st.title("🛣️ Reporte y Seguimiento de Baches — Calle Tizimín")

if "mensaje_reporte" in st.session_state:
    tipo_msg, texto_msg = st.session_state.pop("mensaje_reporte")
    if tipo_msg == "info":
        st.info(texto_msg)
    else:
        st.success(texto_msg)

if st.session_state.es_admin:
    tabs = st.tabs([
        "🗺️ Mapa y Baches Activos",
        "➕ Reportar un Bache",
        "🔒 Panel Admin (Colas, Pilas y Modelos)"
    ])
else:
    tabs = st.tabs([
        "🗺️ Mapa y Baches Activos",
        "➕ Reportar un Bache"
    ])

# ------------------------------------------
# PESTAÑA 1: MAPA INTERACTIVO Y CONSULTA CIUDADANA
# ------------------------------------------
with tabs[0]:
    conn = get_connection()
    _, cola_prioridad = construir_estructuras_activas(conn)
    lista_urgente = cola_prioridad.extraer_todos_ordenados()

    mapa = folium.Map(
        location=[19.28900, -99.22680],
        zoom_start=15,
        min_zoom=14,
        max_bounds=True,
        min_lat=19.2855,
        max_lat=19.2930,
        min_lon
