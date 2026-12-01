import os
import math
import sqlite3
from datetime import datetime
import pandas as pd
import streamlit as st
import folium
from streamlit_folium import st_folium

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

def fecha_actual():
    return datetime.now().isoformat(" ", "minutes")

# ==============================================================================
# BLOQUE 1: ESTRUCTURA DE DATOS Y PROGRAMACIÓN ORIENTADA A OBJETOS (POO)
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
    """Adapta automáticamente los placeholders (? vs %s) entre SQLite y PostgreSQL."""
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

    # Catálogo inicial de zonas cercanas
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
            "SELECT fecha, movimiento, detalle FROM historial_bache WHERE id_bache = ? ORDER BY id_historial ASC;",
            (folio,)
        )
        for h_fecha, h_mov, h_det in cur.fetchall():
            obj.historial.apilar({"Fecha": h_fecha, "Movimiento": h_mov, "Detalle": h_det})

        if est != "Reparado":
            cola_fifo.encolar(obj)
            cola_prioridad.encolar(obj)

    cur.close()
    conn.close()
    return cola_fifo, cola_prioridad


def guardar_nuevo_bache_db(esquina, entre_calles, severidad, area_cm2, nombres_zonas, lat, lon, detalle_usuario):
    """Guarda el reporte en Render PostgreSQL (o SQLite) o lo apila si ya existe a <= 2.0m."""
    cola_fifo, cola_prioridad = cargar_datos_desde_db()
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
            (duplicado.folio, ahora, "Nuevo reporte ciudadano", f"Confirmado en el mismo punto (<= 2 m). {detalle_usuario}")
        )
        conn.commit()
        cur.close()
        conn.close()
        return False, duplicado.folio

    # Inserción de bache nuevo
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


def eliminar_o_reparar_bache_db(id_bache, eliminar_definitivo=False):
    conn = conectar_db()
    cur = conn.cursor()
    if eliminar_definitivo:
        ejecutar_sql(cur, "DELETE FROM bache WHERE id_bache = ?;", (id_bache,))
    else:
        ejecutar_sql(cur, "UPDATE bache SET estatus = ? WHERE id_bache = ?;", ("Reparado", id_bache))
        ejecutar_sql(
            cur,
            "INSERT INTO historial_bache (id_bache, fecha, movimiento, detalle) VALUES (?, ?, ?, ?);",
            (id_bache, fecha_actual(), "Atendido por cuadrilla", "Bache reparado y cerrado en sistema.")
        )
    conn.commit()
    cur.close()
    conn.close()


# ==============================================================================
# CATÁLOGOS DE UBICACIÓN Y TAMAÑOS CLAROS (CON USO CORRECTO DE LA "Ñ")
# ==============================================================================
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

LADOS_ESQUINA = {
    "Esquina norte (carril hacia Picacho-Ajusco)": (0.000025, 0.000025),
    "Contraesquina sur (carril hacia Av. Maní)": (-0.000025, -0.000025),
    "Esquina lado oeste (antes de cruzar la calle)": (0.000025, -0.000025),
    "Esquina lado este (pasando el cruce)": (-0.000025, 0.000025),
}

# Rangos claros y fáciles de entender para cualquier persona
TAMANOS_BACHE = {
    "Chico — entre 15 cm y 30 cm de ancho (tamaño aproximado de un plato o balón)": (2, 650.0),
    "Mediano — entre 31 cm y 70 cm de ancho (tamaño aproximado de una llanta de auto)": (3, 2500.0),
    "Grande — entre 71 cm y 150 cm de ancho (abarca medio carril o más)": (5, 9500.0),
}

# ==============================================================================
# CÁLCULO INTEGRAL, PROBABILIDAD BAYESIANA Y CONTABILIDAD FINANCIERA
# ==============================================================================
def analizar_impacto_financiero(bache_obj, dias=30):
    # Cálculo integral definido sobre t = 30 días para expansión del área dañada
    tasa_diaria = (0.35 * bache_obj.severidad + 0.20 * (1 + bache_obj.pts_zonas / 10.0) + 0.25) / 100.0
    area_inicial_m2 = bache_obj.area_cm2 / 10000.0
    area_30d_m2 = area_inicial_m2 * (1 + tasa_diaria * dias)

    # Probabilidad Bayesiana de siniestro vial
    prior = min(0.10 + (bache_obj.prioridad / 130.0), 0.85)
    verosimilitud = 0.85 if bache_obj.es_critico() else 0.55
    evidencia = prior * verosimilitud + (1 - prior) * 0.20
    prob_accidente = (prior * verosimilitud) / evidencia

    # Costos oficiales SOBSE / SICT y Ley de Responsabilidad Patrimonial (CEJUR)
    costo_preventivo = max(area_inicial_m2 * 1050.0, 420.0)
    costo_reencarpetado_30d = max(area_30d_m2 * 2100.0, 950.0)
    danos_terceros = 1800.0 * bache_obj.severidad * (1 + 0.35 * (bache_obj.pts_zonas / 10.0)) * prob_accidente
    costo_inaccion = costo_reencarpetado_30d + danos_terceros
    ahorro_neto = costo_inaccion - costo_preventivo

    return {
        "area_hoy_m2": round(area_inicial_m2, 3),
        "area_30d_m2": round(area_30d_m2, 3),
        "prob_accidente": round(prob_accidente * 100, 1),
        "costo_preventivo": round(costo_preventivo, 2),
        "costo_inaccion": round(costo_inaccion, 2),
        "ahorro_neto": round(ahorro_neto, 2),
    }


# ==============================================================================
# INTERFAZ DE USUARIO EN STREAMLIT
# ==============================================================================
inicializar_db()
cola_fifo, cola_prioridad = cargar_datos_desde_db()

st.title("🛣️ Plan de Vialidad — Priorización de Baches en Calle Tizimín")
st.caption("Colonia Héroes de Padierna, Alcaldía Tlalpan | Delimitación: Av. Maní a Carretera Picacho-Ajusco")

if USAR_POSTGRES:
    st.success("🟢 Conectado a la base de datos permanente en la nube (PostgreSQL — Render).")
else:
    st.warning("🟡 Modo local (SQLite). Para guardar permanentemente en Render, configura la variable DATABASE_URL.")

tab_vecinos, tab_admin = st.tabs(["📍 Reporte Ciudadano y Mapa en Vivo", "🛠️ Panel de Administración y Análisis Financiero"])

# ------------------------------------------------------------------------------
# PESTAÑA 1: VISTA CIUDADANA
# ------------------------------------------------------------------------------
with tab_vecinos:
    col_form, col_mapa = st.columns([1, 1.4], gap="large")

    with col_form:
        st.subheader("📝 Reportar un bache nuevo")
        st.write("Completa los siguientes datos sencillos para registrar el daño en el mapa:")

        nombres_esquinas = [e[0] for e in ESQUINAS_TIZIMIN]
        esquina_sel = st.selectbox("1. ¿En qué esquina o cruce de la Calle Tizimín está?", nombres_esquinas)
        lado_sel = st.selectbox("2. ¿De qué lado de la esquina se encuentra?", list(LADOS_ESQUINA.keys()))

        tamano_sel = st.selectbox(
            "3. ¿De qué tamaño aproximado es el bache?",
            list(TAMANOS_BACHE.keys())
        )
        severidad_val, area_val = TAMANOS_BACHE[tamano_sel]

        zonas_sel = st.multiselect(
            "4. ¿Qué lugares importantes hay cerca del bache? (Opcional)",
            [
                "Escuela o guardería cercana",
                "Clínica, hospital o farmacia",
                "Parada de transporte público / base",
                "Cruce peatonal muy transitado",
            ]
        )

        detalle_txt = st.text_input(
            "5. Seña o referencia rápida (opcional):",
            placeholder="Ej. Frente a la tienda de la esquina, se llena de agua cuando llueve"
        )

        if st.button("🚀 Guardar reporte de bache", type="primary", use_container_width=True):
            idx_esq = nombres_esquinas.index(esquina_sel)
            _, lat_base, lon_base = ESQUINAS_TIZIMIN[idx_esq]
            d_lat, d_lon = LADOS_ESQUINA[lado_sel]
            lat_final = round(lat_base + d_lat, 6)
            lon_final = round(lon_base + d_lon, 6)

            es_nuevo, folio_res = guardar_nuevo_bache_db(
                esquina_sel, lado_sel, severidad_val, area_val, zonas_sel, lat_final, lon_final, detalle_txt
            )

            if es_nuevo:
                st.toast(f"✅ Bache #{folio_res} guardado correctamente.", icon="✅")
            else:
                st.toast(f"ℹ️ Ya existía el Bache #{folio_res} en ese punto (<= 2 m). Se apiló tu confirmación.", icon="📌")

            # Fuerza la actualización inmediata de la página para mostrar el nuevo marcador
            st.rerun()

    with col_mapa:
        st.subheader("🗺️ Mapa de baches activos en Calle Tizimín")
        baches_ordenados = cola_prioridad.extraer_todos_ordenados()

        mapa = folium.Map(location=[19.2890, -99.2268], zoom_start=15)

        # Línea del tramo de las 32 esquinas
        coords_calle = [[e[1], e[2]] for e in ESQUINAS_TIZIMIN]
        folium.PolyLine(coords_calle, color="#2563eb", weight=5, opacity=0.7, tooltip="Calle Tizimín (32 esquinas)").add_to(mapa)

        for b in baches_ordenados:
            color_pin = "red" if b.es_critico() else ("orange" if b.prioridad >= 45 else "blue")
            popup_html = (
                f"<b>Bache #{b.folio}</b><br>"
                f"Ubicación: {b.esquina}<br>"
                f"Lado: {b.entre_calles}<br>"
                f"Urgencia: <b>{b.prioridad}/100</b><br>"
                f"Contraesquinas: {b.misma_esquina} | Vecinos <= 5m: {b.vecinos_5m}<br>"
                f"Reportes apilados: {len(b.historial.elementos)}"
            )
            folium.Marker(
                location=[b.lat, b.lon],
                popup=folium.Popup(popup_html, max_width=280),
                tooltip=f"Bache #{b.folio} — Urgencia {b.prioridad}/100",
                icon=folium.Icon(color=color_pin, icon="warning-sign")
            ).add_to(mapa)

        st_folium(mapa, width="100%", height=460, returned_objects=[])

        st.subheader("🚨 Orden de atención por urgencia (Cola con Prioridad)")
        if not baches_ordenados:
            st.info("No hay baches pendientes registrados por el momento.")
        else:
            datos_tabla = []
            for pos, b in enumerate(baches_ordenados, 1):
                datos_tabla.append({
                    "Turno": pos,
                    "Folio": f"#{b.folio}",
                    "Ubicación": b.esquina,
                    "Lado": b.entre_calles,
                    "Urgencia": f"{b.prioridad}/100",
                    "Nivel": "🔴 Crítico" if b.es_critico() else "🟡 Moderado",
                    "Contraesquinas": b.misma_esquina,
                    "Confirmaciones (Pila)": len(b.historial.elementos),
                })
            st.dataframe(pd.DataFrame(datos_tabla), use_container_width=True, hide_index=True)

# ------------------------------------------------------------------------------
# PESTAÑA 2: PANEL DE ADMINISTRACIÓN, ESTRUCTURAS Y FINANZAS
# ------------------------------------------------------------------------------
with tab_admin:
    st.subheader("📊 Comparativa de Estructuras de Datos y Proyección Financiera")
    baches_prio = cola_prioridad.extraer_todos_ordenados()

    if not baches_prio:
        st.info("Aún no hay baches activos para analizar.")
    else:
        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown("**1. Cola con Prioridad (Despacho inteligente por riesgo)**")
            for idx, b in enumerate(baches_prio, 1):
                st.write(f"**{idx}.** {b} — Contraesquinas: `{b.misma_esquina}` | Vecinos ≤ 5 m: `{b.vecinos_5m}`")

        with col_b:
            st.markdown("**2. Cola sin Prioridad — FIFO (Orden estricto de llegada)**")
            for idx, b in enumerate(cola_fifo.items, 1):
                st.write(f"**Turno {idx}:** {b} — Registrado: `{b.fecha}`")

        st.divider()
        st.subheader("💰 Análisis Financiero Preventivo vs. Costo por Inacción (30 días)")
        filas_fin = []
        total_prev = 0.0
        total_inac = 0.0

        for b in baches_prio:
            fin = analizar_impacto_financiero(b, dias=30)
            total_prev += fin["costo_preventivo"]
            total_inac += fin["costo_inaccion"]
            filas_fin.append({
                "Folio": f"#{b.folio}",
                "Esquina": b.esquina,
                "Área hoy (m²)": fin["area_hoy_m2"],
                "Área a 30 días (m²)": fin["area_30d_m2"],
                "Riesgo accidente": f"{fin['prob_accidente']}%",
                "Costo hoy (MXN)": f"${fin['costo_preventivo']:,.2f}",
                "Costo inacción 30d (MXN)": f"${fin['costo_inaccion']:,.2f}",
                "Ahorro neto (MXN)": f"${fin['ahorro_neto']:,.2f}",
            })

        m1, m2, m3 = st.columns(3)
        m1.metric("Inversión preventiva hoy", f"${total_prev:,.2f} MXN")
        m2.metric("Costo por inacción a 30 días", f"${total_inac:,.2f} MXN")
        m3.metric("Ahorro neto estimado", f"${(total_inac - total_prev):,.2f} MXN")

        st.dataframe(pd.DataFrame(filas_fin), use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("🗂️ Bitácora LIFO (PilaHistorial) y Atención de Baches")
        folios_disponibles = {f"Bache #{b.folio} — {b.esquina} (Urgencia: {b.prioridad}/100)": b for b in baches_prio}
        sel_admin = st.selectbox("Selecciona un bache para inspeccionar su historial o cerrarlo:", list(folios_disponibles.keys()))
        b_sel = folios_disponibles[sel_admin]

        st.write("**Historial de movimientos (de más reciente a más antiguo):**")
        for ev in b_sel.historial.obtener_lifo():
            st.write(f"• `[{ev['Fecha']}]` **{ev['Movimiento']}**: {ev['Detalle']}")

        c_btn1, c_btn2 = st.columns(2)
        with c_btn1:
            if st.button("✅ Marcar como REPARADO (Desencolar)", use_container_width=True):
                eliminar_o_reparar_bache_db(b_sel.folio, eliminar_definitivo=False)
                st.toast(f"Bache #{b_sel.folio} marcado como reparado.", icon="✅")
                st.rerun()
        with c_btn2:
            if st.button("🗑️ Eliminar registro de la base de datos", use_container_width=True):
                eliminar_o_reparar_bache_db(b_sel.folio, eliminar_definitivo=True)
                st.toast(f"Bache #{b_sel.folio} eliminado.", icon="🗑️")
                st.rerun()
