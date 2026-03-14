"""
Reporte Diario de Ventas - TechGuate
=====================================
Pipeline secuencial:
  1. Extracción      → PostgreSQL (ventas del día)
  2. Análisis        → Pandas + Matplotlib (totales y gráficas)
  3. Generación      → ReportLab (PDF profesional)
  4. Almacenamiento  → ./reports/
  5. Notificación    → Telegram Bot  y/o  Email SMTP
"""

import os
import io
import sys
import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text      import MIMEText
from email.mime.application import MIMEApplication

# Forzar UTF-8 en stdout/stderr para evitar errores en consolas Windows (cp1252)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from datetime import datetime, date
from pathlib import Path

import psycopg2
import psycopg2.extras
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from dotenv import load_dotenv
import requests

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    Image as RLImage, HRFlowable
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

# ─────────────────────────────────────────────────────────────────────────────
# Configuración
# ─────────────────────────────────────────────────────────────────────────────

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "81.17.101.197"),
    "port":     int(os.getenv("DB_PORT", 55433)),
    "dbname":   os.getenv("DB_NAME", "bd_parcial"),
    "user":     os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
    "connect_timeout": 10,
}

TELEGRAM_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

EMAIL_TO         = os.getenv("EMAIL_TO", "kmendezl5@miumg.edu.gt")
EMAIL_FROM       = os.getenv("EMAIL_FROM", "")
EMAIL_PASSWORD   = os.getenv("EMAIL_PASSWORD", "")
EMAIL_SMTP_HOST  = os.getenv("EMAIL_SMTP_HOST", "smtp.gmail.com")
EMAIL_SMTP_PORT  = int(os.getenv("EMAIL_SMTP_PORT", 587))

NOTIFY_CHANNEL   = os.getenv("NOTIFY_CHANNEL", "ambos").lower()   # telegram | email | ambos

COMPANY_NAME     = os.getenv("COMPANY_NAME", "TechGuate")
REPORTS_DIR      = Path(os.getenv("REPORTS_DIR", "./reports"))
HOY              = date.today()


# ─────────────────────────────────────────────────────────────────────────────
# FASE 1 — Extracción de datos
# ─────────────────────────────────────────────────────────────────────────────

def descubrir_esquema(cursor) -> dict:
    """Introspección del esquema para localizar tablas de ventas."""
    log.info("Descubriendo esquema de la base de datos...")
    cursor.execute("""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
        ORDER BY table_name;
    """)
    # Compatible con RealDictCursor y cursor estándar
    filas = cursor.fetchall()
    tablas = [r["table_name"] if hasattr(r, "keys") else r[0] for r in filas]
    log.info(f"Tablas encontradas: {tablas}")

    esquema = {}
    for tabla in tablas:
        cursor.execute("""
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name=%s
            ORDER BY ordinal_position;
        """, (tabla,))
        filas_cols = cursor.fetchall()
        esquema[tabla] = [
            (r["column_name"] if hasattr(r, "keys") else r[0],
             r["data_type"]   if hasattr(r, "keys") else r[1])
            for r in filas_cols
        ]
    return esquema


def construir_query(esquema: dict) -> tuple[str, str]:
    """
    Genera la consulta SQL adaptada al esquema real.
    Prioriza columnas de fecha de tipo date/timestamp sobre created_at.
    Retorna (query, tabla_usada).
    """
    palabras_venta  = ["venta", "sale", "orden", "order", "factura", "invoice", "pedido"]
    palabras_fecha  = ["fecha", "sale_date", "order_date", "invoice_date"]
    palabras_ts     = ["created_at", "created", "timestamp", "date_created", "hora"]
    palabras_total  = ["total", "monto", "amount", "subtotal", "valor"]
    palabras_prod   = ["producto_nombre", "product_name", "nombre", "producto", "product",
                       "descripcion", "description", "item"]
    palabras_cant   = ["cantidad", "qty", "quantity", "unidades", "units"]

    def coincidir(cols, palabras):
        """Retorna la primera columna cuyo nombre contenga alguna de las palabras."""
        for p in palabras:
            for col, dtype in cols:
                if col.lower() == p or col.lower().startswith(p):
                    return col
        for p in palabras:
            for col, dtype in cols:
                if p in col.lower():
                    return col
        return None

    def elegir_fecha(cols):
        """Devuelve (col_fecha, es_timestamp) eligiendo la más representativa."""
        # Preferir columnas explícitas de fecha de venta
        for p in palabras_fecha:
            for col, dtype in cols:
                if p in col.lower():
                    return col, "timestamp" in dtype
        # Fallback a created_at u otros timestamps
        for p in palabras_ts:
            for col, dtype in cols:
                if p in col.lower():
                    return col, "timestamp" in dtype
        return None, False

    for tabla, cols in esquema.items():
        if any(p in tabla.lower() for p in palabras_venta):
            col_fecha, es_ts = elegir_fecha(cols)
            col_total = coincidir(cols, palabras_total)
            col_prod  = coincidir(cols, palabras_prod)
            col_cant  = coincidir(cols, palabras_cant)

            if col_fecha and col_total:
                select_prod = f", {col_prod}" if col_prod else ""
                select_cant = f", {col_cant}" if col_cant else ""
                where_fecha = f"DATE({col_fecha} AT TIME ZONE 'America/Guatemala') = CURRENT_DATE" \
                              if es_ts else f"{col_fecha} = CURRENT_DATE"
                query = f"""
                    SELECT {col_total}{select_prod}{select_cant}
                    FROM {tabla}
                    WHERE {where_fecha}
                    ORDER BY {col_fecha} DESC;
                """.strip()
                return query, tabla

    # Fallback general
    for tabla, cols in esquema.items():
        col_fecha, es_ts = elegir_fecha(cols)
        col_total = coincidir(cols, palabras_total)
        if col_fecha and col_total:
            where_fecha = f"DATE({col_fecha}) = CURRENT_DATE"
            return f"SELECT * FROM {tabla} WHERE {where_fecha} LIMIT 200;", tabla

    return "", ""


def extraer_datos() -> pd.DataFrame:
    """Fase 1: Conecta a PostgreSQL y extrae ventas del día actual."""
    log.info("═" * 60)
    log.info("FASE 1 — EXTRACCIÓN")
    log.info("═" * 60)
    log.info(f"Conectando a {DB_CONFIG['host']}:{DB_CONFIG['port']} / {DB_CONFIG['dbname']}")

    conn = psycopg2.connect(**DB_CONFIG)
    cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    esquema = descubrir_esquema(cur)

    if not esquema:
        log.warning("No se encontraron tablas en el esquema público.")
        cur.close(); conn.close()
        return pd.DataFrame()

    query, tabla = construir_query(esquema)

    if not query:
        log.warning("No se pudo construir una consulta automática.")
        cur.close(); conn.close()
        return pd.DataFrame()

    log.info(f"Ejecutando consulta sobre tabla '{tabla}':")
    log.info(query)
    cur.execute(query)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    df = pd.DataFrame(rows)
    log.info(f"Registros obtenidos: {len(df)}")
    return df


# ─────────────────────────────────────────────────────────────────────────────
# FASE 2 — Análisis y Gráficas
# ─────────────────────────────────────────────────────────────────────────────

COLORES_PRIMARIOS = [
    "#2563EB", "#7C3AED", "#DB2777", "#EA580C",
    "#16A34A", "#CA8A04", "#0891B2", "#9333EA",
]

def detectar_columnas(df: pd.DataFrame) -> dict:
    """Detecta columnas clave en el DataFrame."""
    cols = {c.lower(): c for c in df.columns}
    resultado = {}
    for alias, palabras in {
        "total":    ["total", "monto", "amount", "precio", "price", "subtotal", "valor"],
        "producto": ["producto", "product", "nombre", "name", "descripcion", "item"],
        "cantidad": ["cantidad", "qty", "quantity", "unidades", "units"],
    }.items():
        for p in palabras:
            for c_lower, c_real in cols.items():
                if p in c_lower:
                    resultado[alias] = c_real
                    break
            if alias in resultado:
                break
    return resultado


def analizar_y_graficar(df: pd.DataFrame) -> tuple[dict, bytes, bytes]:
    """
    Fase 2: Procesa el DataFrame y genera dos gráficas (barras y pastel).
    Retorna (metricas, imagen_barras_bytes, imagen_pastel_bytes).
    """
    log.info("═" * 60)
    log.info("FASE 2 — ANÁLISIS Y GRÁFICAS")
    log.info("═" * 60)

    sin_datos = df.empty

    if sin_datos:
        metricas = {
            "total_ingresos": 0.0,
            "num_transacciones": 0,
            "ticket_promedio": 0.0,
            "productos": pd.DataFrame(),
            "sin_datos": True,
        }
        img_barras = _grafica_sin_datos("Ventas por Producto")
        img_pastel = _grafica_sin_datos("Distribución de Ingresos")
        return metricas, img_barras, img_pastel

    det = detectar_columnas(df)
    col_total   = det.get("total")
    col_prod    = det.get("producto")
    col_cant    = det.get("cantidad")

    # Convertir total a numérico
    if col_total:
        df[col_total] = pd.to_numeric(df[col_total], errors="coerce").fillna(0)
        total_ingresos = df[col_total].sum()
    else:
        total_ingresos = 0.0

    metricas = {
        "total_ingresos":    round(float(total_ingresos), 2),
        "num_transacciones": len(df),
        "ticket_promedio":   round(float(total_ingresos / len(df)), 2) if len(df) else 0,
        "sin_datos":         False,
    }

    # Agrupar por producto
    if col_prod and col_total:
        productos = (
            df.groupby(col_prod)[col_total]
            .sum()
            .sort_values(ascending=False)
            .reset_index()
            .rename(columns={col_prod: "Producto", col_total: "Total"})
        )
        if col_cant:
            cant_df = df.groupby(col_prod)[col_cant].sum().reset_index()
            cant_df.columns = ["Producto", "Cantidad"]
            productos = productos.merge(cant_df, on="Producto", how="left")
    else:
        productos = pd.DataFrame({"Producto": ["Sin detalle"], "Total": [total_ingresos]})

    metricas["productos"] = productos
    log.info(f"Total ingresos: Q{total_ingresos:,.2f} | Transacciones: {len(df)}")

    img_barras = _grafica_barras(productos)
    img_pastel = _grafica_pastel(productos)
    return metricas, img_barras, img_pastel


def _grafica_barras(productos: pd.DataFrame) -> bytes:
    top = productos.head(10)
    fig, ax = plt.subplots(figsize=(10, 5))
    colores = (COLORES_PRIMARIOS * 10)[:len(top)]
    bars = ax.barh(top["Producto"], top["Total"], color=colores, edgecolor="white", height=0.6)

    for bar, val in zip(bars, top["Total"]):
        ax.text(bar.get_width() + max(top["Total"]) * 0.01, bar.get_y() + bar.get_height() / 2,
                f"Q{val:,.2f}", va="center", ha="left", fontsize=9, fontweight="bold")

    ax.set_xlabel("Ingresos (Q)", fontsize=10)
    ax.set_title("Top Productos por Ingresos", fontsize=13, fontweight="bold", pad=15)
    ax.invert_yaxis()
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_facecolor("#F8FAFC")
    fig.patch.set_facecolor("#F8FAFC")
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"Q{x:,.0f}"))
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def _grafica_pastel(productos: pd.DataFrame) -> bytes:
    top = productos.head(8)
    otros = productos.iloc[8:]["Total"].sum() if len(productos) > 8 else 0
    if otros > 0:
        top = pd.concat([top, pd.DataFrame({"Producto": ["Otros"], "Total": [otros]})], ignore_index=True)

    fig, ax = plt.subplots(figsize=(8, 7))
    colores = (COLORES_PRIMARIOS * 5)[:len(top)]
    wedges, texts, autotexts = ax.pie(
        top["Total"],
        labels=None,
        autopct="%1.1f%%",
        colors=colores,
        startangle=140,
        pctdistance=0.75,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
    )
    for at in autotexts:
        at.set_fontsize(9)
        at.set_fontweight("bold")
        at.set_color("white")

    legend_labels = [f"{row.Producto}  Q{row.Total:,.2f}" for _, row in top.iterrows()]
    ax.legend(wedges, legend_labels, loc="lower center", bbox_to_anchor=(0.5, -0.18),
              ncol=2, fontsize=8, frameon=False)
    ax.set_title("Distribución de Ingresos por Producto", fontsize=12, fontweight="bold", pad=20)
    fig.patch.set_facecolor("#F8FAFC")
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def _grafica_sin_datos(titulo: str) -> bytes:
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.text(0.5, 0.5, "Sin datos para hoy", transform=ax.transAxes,
            ha="center", va="center", fontsize=16, color="#9CA3AF",
            fontweight="bold")
    ax.set_title(titulo, fontsize=12, fontweight="bold")
    ax.axis("off")
    fig.patch.set_facecolor("#F8FAFC")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf.read()


# ─────────────────────────────────────────────────────────────────────────────
# FASE 3 — Generación del PDF
# ─────────────────────────────────────────────────────────────────────────────

AZUL_OSCURO  = colors.HexColor("#1E3A5F")
AZUL_MEDIO   = colors.HexColor("#2563EB")
AZUL_CLARO   = colors.HexColor("#DBEAFE")
VERDE        = colors.HexColor("#16A34A")
ROJO         = colors.HexColor("#DC2626")
GRIS_CLARO   = colors.HexColor("#F1F5F9")
GRIS_TEXTO   = colors.HexColor("#475569")


def generar_pdf(metricas: dict, img_barras: bytes, img_pastel: bytes) -> bytes:
    """Fase 3: Genera el PDF profesional con ReportLab."""
    log.info("═" * 60)
    log.info("FASE 3 — GENERACIÓN DE PDF")
    log.info("═" * 60)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
    )

    estilos = getSampleStyleSheet()
    ancho_util = A4[0] - 3.6 * cm

    # Estilos personalizados
    est_titulo = ParagraphStyle("Titulo", parent=estilos["Title"],
                                fontSize=20, textColor=AZUL_OSCURO,
                                spaceAfter=4, alignment=TA_CENTER, leading=24)
    est_subtitulo = ParagraphStyle("Subtitulo", parent=estilos["Normal"],
                                   fontSize=11, textColor=GRIS_TEXTO,
                                   spaceAfter=2, alignment=TA_CENTER)
    est_seccion = ParagraphStyle("Seccion", parent=estilos["Normal"],
                                 fontSize=12, textColor=AZUL_OSCURO,
                                 spaceBefore=14, spaceAfter=6,
                                 fontName="Helvetica-Bold")
    est_normal = ParagraphStyle("Normal2", parent=estilos["Normal"],
                                fontSize=9, textColor=GRIS_TEXTO, leading=14)
    est_alerta = ParagraphStyle("Alerta", parent=estilos["Normal"],
                                fontSize=14, textColor=ROJO,
                                spaceAfter=6, alignment=TA_CENTER,
                                fontName="Helvetica-Bold")

    elementos = []

    # ── Encabezado ──────────────────────────────────────────────────────────
    elementos.append(Paragraph(f"📊 {COMPANY_NAME}", est_titulo))
    elementos.append(Paragraph("Reporte Diario de Ventas", est_titulo))
    elementos.append(Spacer(1, 4))
    elementos.append(Paragraph(
        f"Fecha: {HOY.strftime('%A, %d de %B de %Y').title()} &nbsp;|&nbsp; "
        f"Generado: {datetime.now().strftime('%H:%M:%S')}",
        est_subtitulo,
    ))
    elementos.append(HRFlowable(width="100%", thickness=2, color=AZUL_MEDIO,
                                spaceAfter=10, spaceBefore=8))

    # ── Sin Datos ────────────────────────────────────────────────────────────
    if metricas.get("sin_datos"):
        elementos.append(Spacer(1, 20))
        elementos.append(Paragraph("⚠  VENTAS EN CERO", est_alerta))
        elementos.append(Paragraph(
            f"No se registraron ventas para el día de hoy ({HOY.strftime('%d/%m/%Y')}).",
            ParagraphStyle("alertaDesc", parent=estilos["Normal"],
                           fontSize=10, textColor=GRIS_TEXTO, alignment=TA_CENTER)
        ))
        elementos.append(Spacer(1, 20))
        img_b = RLImage(io.BytesIO(img_barras), width=ancho_util, height=5 * cm)
        elementos.append(img_b)
        pdf_bytes = _compilar(doc, buf, elementos)
        log.info("PDF de 'Ventas en Cero' generado.")
        return pdf_bytes

    # ── KPIs ─────────────────────────────────────────────────────────────────
    elementos.append(Paragraph("Resumen Ejecutivo", est_seccion))

    kpi_data = [
        ["💰 Total Ingresos", "🛒 Transacciones", "🎯 Ticket Promedio"],
        [
            f"Q {metricas['total_ingresos']:,.2f}",
            str(metricas["num_transacciones"]),
            f"Q {metricas['ticket_promedio']:,.2f}",
        ],
    ]
    kpi_tabla = Table(kpi_data, colWidths=[ancho_util / 3] * 3)
    kpi_tabla.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), AZUL_OSCURO),
        ("TEXTCOLOR",     (0, 0), (-1, 0), colors.white),
        ("FONTNAME",      (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",      (0, 0), (-1, 0), 10),
        ("ALIGN",         (0, 0), (-1, -1), "CENTER"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND",    (0, 1), (-1, 1), AZUL_CLARO),
        ("FONTNAME",      (0, 1), (-1, 1), "Helvetica-Bold"),
        ("FONTSIZE",      (0, 1), (-1, 1), 16),
        ("TEXTCOLOR",     (0, 1), (-1, 1), AZUL_OSCURO),
        ("ROWBACKGROUNDS", (0, 1), (-1, 1), [AZUL_CLARO]),
        ("GRID",          (0, 0), (-1, -1), 0.5, colors.white),
        ("ROUNDEDCORNERS", [6]),
        ("TOPPADDING",    (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    elementos.append(kpi_tabla)
    elementos.append(Spacer(1, 12))

    # ── Tabla de Productos ────────────────────────────────────────────────────
    productos_df = metricas.get("productos", pd.DataFrame())
    if not productos_df.empty:
        elementos.append(Paragraph("Detalle por Producto", est_seccion))

        tiene_cant = "Cantidad" in productos_df.columns
        if tiene_cant:
            encabezado = ["#", "Producto", "Cantidad", "Total (Q)", "% del Total"]
        else:
            encabezado = ["#", "Producto", "Total (Q)", "% del Total"]

        total_general = productos_df["Total"].sum()
        filas = [encabezado]
        for i, row in productos_df.head(15).iterrows():
            pct = (row["Total"] / total_general * 100) if total_general else 0
            if tiene_cant:
                filas.append([
                    str(i + 1),
                    str(row["Producto"])[:40],
                    str(int(row.get("Cantidad", 0))),
                    f"Q{row['Total']:,.2f}",
                    f"{pct:.1f}%",
                ])
            else:
                filas.append([
                    str(i + 1),
                    str(row["Producto"])[:40],
                    f"Q{row['Total']:,.2f}",
                    f"{pct:.1f}%",
                ])

        # Fila de total
        if tiene_cant:
            filas.append(["", "TOTAL", "", f"Q{total_general:,.2f}", "100%"])
            col_w = [1 * cm, ancho_util - 7 * cm, 2 * cm, 2.5 * cm, 1.5 * cm]
        else:
            filas.append(["", "TOTAL", f"Q{total_general:,.2f}", "100%"])
            col_w = [1 * cm, ancho_util - 5.5 * cm, 2.5 * cm, 2 * cm]

        tabla_prod = Table(filas, colWidths=col_w)
        tabla_prod.setStyle(TableStyle([
            ("BACKGROUND",   (0, 0), (-1, 0), AZUL_OSCURO),
            ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
            ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",     (0, 0), (-1, -1), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, GRIS_CLARO]),
            ("ALIGN",        (0, 0), (-1, -1), "CENTER"),
            ("ALIGN",        (1, 1), (1, -1), "LEFT"),
            ("GRID",         (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8F0")),
            ("TOPPADDING",   (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING",(0, 0), (-1, -1), 5),
            ("BACKGROUND",   (0, -1), (-1, -1), AZUL_OSCURO),
            ("TEXTCOLOR",    (0, -1), (-1, -1), colors.white),
            ("FONTNAME",     (0, -1), (-1, -1), "Helvetica-Bold"),
        ]))
        elementos.append(tabla_prod)
        elementos.append(Spacer(1, 12))

    # ── Gráficas ─────────────────────────────────────────────────────────────
    elementos.append(Paragraph("Análisis Visual", est_seccion))
    elementos.append(RLImage(io.BytesIO(img_barras), width=ancho_util, height=6 * cm))
    elementos.append(Spacer(1, 8))
    elementos.append(RLImage(io.BytesIO(img_pastel), width=ancho_util * 0.7,
                             height=7 * cm, hAlign="CENTER"))

    # ── Pie de página ─────────────────────────────────────────────────────────
    elementos.append(Spacer(1, 16))
    elementos.append(HRFlowable(width="100%", thickness=1, color=AZUL_CLARO, spaceAfter=6))
    elementos.append(Paragraph(
        f"Reporte generado automáticamente por el sistema de BI de {COMPANY_NAME}  |  "
        f"{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        ParagraphStyle("pie", parent=estilos["Normal"], fontSize=7,
                       textColor=GRIS_TEXTO, alignment=TA_CENTER)
    ))

    pdf_bytes = _compilar(doc, buf, elementos)
    log.info("PDF generado correctamente.")
    return pdf_bytes


def _compilar(doc, buf, elementos) -> bytes:
    doc.build(elementos)
    buf.seek(0)
    return buf.read()


# ─────────────────────────────────────────────────────────────────────────────
# FASE 4 — Almacenamiento
# ─────────────────────────────────────────────────────────────────────────────

def guardar_pdf(pdf_bytes: bytes) -> Path:
    """Fase 4: Guarda el PDF en ./reports/."""
    log.info("═" * 60)
    log.info("FASE 4 — ALMACENAMIENTO")
    log.info("═" * 60)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    nombre = f"ReporteVentas_{COMPANY_NAME}_{HOY.strftime('%Y%m%d_%H%M%S')}.pdf"
    ruta = REPORTS_DIR / nombre

    with open(ruta, "wb") as f:
        f.write(pdf_bytes)

    tam_kb = len(pdf_bytes) / 1024
    log.info(f"PDF guardado en: {ruta}  ({tam_kb:.1f} KB)")
    return ruta


# ─────────────────────────────────────────────────────────────────────────────
# FASE 5 — Notificación (Telegram + Email)
# ─────────────────────────────────────────────────────────────────────────────

def _resumen_metricas(metricas: dict) -> tuple[str, str]:
    """Retorna (estado_texto, resumen_texto) según las métricas."""
    if metricas.get("sin_datos"):
        estado  = "VENTAS EN CERO"
        resumen = "No se registraron ventas para el dia de hoy."
    else:
        estado  = "REPORTE GENERADO"
        resumen = (
            f"Total Ingresos  : Q{metricas['total_ingresos']:,.2f}\n"
            f"Transacciones   : {metricas['num_transacciones']}\n"
            f"Ticket Promedio : Q{metricas['ticket_promedio']:,.2f}"
        )
    return estado, resumen


# ── Telegram ──────────────────────────────────────────────────────────────────

def enviar_telegram(ruta_pdf: Path, metricas: dict) -> bool:
    """Envía mensaje de texto + PDF adjunto via Telegram Bot API."""
    if not TELEGRAM_TOKEN or TELEGRAM_TOKEN == "YOUR_BOT_TOKEN_HERE":
        log.warning("[Telegram] Token no configurado — omitiendo.")
        return False
    if not TELEGRAM_CHAT_ID or TELEGRAM_CHAT_ID == "YOUR_CHAT_ID_HERE":
        log.warning("[Telegram] Chat ID no configurado. Ejecuta: python setup_telegram.py")
        return False

    estado, resumen = _resumen_metricas(metricas)

    mensaje = (
        f"*Reporte Diario de Ventas — {COMPANY_NAME}*\n"
        f"Fecha  : {HOY.strftime('%d/%m/%Y')}\n"
        f"Estado : {estado}\n\n"
        f"{resumen}\n\n"
        f"Archivo: `{ruta_pdf.name}`\n"
        f"Hora   : {datetime.now().strftime('%H:%M:%S')}"
    )

    # Mensaje de texto
    url_msg = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    r = requests.post(url_msg, json={
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mensaje,
        "parse_mode": "Markdown",
    }, timeout=15)

    if not r.ok:
        log.error(f"[Telegram] Error al enviar mensaje: {r.text}")
        return False

    # PDF como documento adjunto
    url_doc = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendDocument"
    with open(ruta_pdf, "rb") as pdf_file:
        r2 = requests.post(url_doc, data={
            "chat_id": TELEGRAM_CHAT_ID,
            "caption": f"Reporte {HOY.strftime('%d/%m/%Y')} — {COMPANY_NAME}",
        }, files={"document": (ruta_pdf.name, pdf_file, "application/pdf")}, timeout=30)

    if r2.ok:
        log.info(f"[Telegram] Notificacion enviada a Chat ID {TELEGRAM_CHAT_ID}.")
        return True
    else:
        log.error(f"[Telegram] Error al enviar documento: {r2.text}")
        return False


# ── Email ─────────────────────────────────────────────────────────────────────

def _html_email(metricas: dict, ruta_pdf: Path) -> str:
    """Genera el cuerpo HTML del correo."""
    estado, _ = _resumen_metricas(metricas)
    if metricas.get("sin_datos"):
        color_badge = "#DC2626"
        kpis_html = "<p style='color:#6B7280;font-size:15px;'>No se registraron ventas para el dia de hoy.</p>"
    else:
        color_badge = "#16A34A"
        kpis_html = f"""
        <table style='width:100%;border-collapse:collapse;margin-top:12px;'>
          <tr>
            <td style='background:#1E3A5F;color:white;text-align:center;padding:10px 6px;font-size:11px;
                       font-family:Arial,sans-serif;border-radius:4px 0 0 0;'>TOTAL INGRESOS</td>
            <td style='background:#1E3A5F;color:white;text-align:center;padding:10px 6px;font-size:11px;
                       font-family:Arial,sans-serif;'>TRANSACCIONES</td>
            <td style='background:#1E3A5F;color:white;text-align:center;padding:10px 6px;font-size:11px;
                       font-family:Arial,sans-serif;border-radius:0 4px 0 0;'>TICKET PROMEDIO</td>
          </tr>
          <tr>
            <td style='background:#DBEAFE;text-align:center;padding:14px 6px;font-size:20px;
                       font-weight:bold;color:#1E3A5F;'>Q {metricas['total_ingresos']:,.2f}</td>
            <td style='background:#DBEAFE;text-align:center;padding:14px 6px;font-size:20px;
                       font-weight:bold;color:#1E3A5F;'>{metricas['num_transacciones']}</td>
            <td style='background:#DBEAFE;text-align:center;padding:14px 6px;font-size:20px;
                       font-weight:bold;color:#1E3A5F;'>Q {metricas['ticket_promedio']:,.2f}</td>
          </tr>
        </table>
        """

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Reporte de Ventas — {COMPANY_NAME}</title></head>
<body style="margin:0;padding:0;background:#F1F5F9;font-family:Arial,Helvetica,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#F1F5F9;padding:30px 0;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0"
             style="background:#ffffff;border-radius:12px;overflow:hidden;
                    box-shadow:0 4px 24px rgba(0,0,0,.10);">

        <!-- Encabezado -->
        <tr><td style="background:linear-gradient(135deg,#1E3A5F 0%,#2563EB 100%);
                        padding:32px 40px;text-align:center;">
          <h1 style="color:white;margin:0;font-size:22px;letter-spacing:1px;">
            Reporte Diario de Ventas
          </h1>
          <p style="color:#BFDBFE;margin:6px 0 0;font-size:14px;">{COMPANY_NAME}</p>
        </td></tr>

        <!-- Badge de estado -->
        <tr><td style="padding:24px 40px 0;text-align:center;">
          <span style="background:{color_badge};color:white;padding:6px 20px;
                       border-radius:20px;font-size:13px;font-weight:bold;">
            {estado}
          </span>
          <p style="color:#64748B;font-size:13px;margin:10px 0 0;">
            Fecha de reporte: <strong>{HOY.strftime('%d/%m/%Y')}</strong>
            &nbsp;|&nbsp; Generado: <strong>{datetime.now().strftime('%H:%M:%S')}</strong>
          </p>
        </td></tr>

        <!-- KPIs -->
        <tr><td style="padding:20px 40px;">{kpis_html}</td></tr>

        <!-- Adjunto -->
        <tr><td style="padding:0 40px 24px;">
          <p style="color:#475569;font-size:13px;margin:0;">
            Se adjunta el reporte completo en PDF:
            <strong style="color:#2563EB;">{ruta_pdf.name}</strong>
          </p>
        </td></tr>

        <!-- Pie -->
        <tr><td style="background:#F8FAFC;padding:18px 40px;text-align:center;
                        border-top:1px solid #E2E8F0;">
          <p style="color:#94A3B8;font-size:11px;margin:0;">
            Este correo fue generado automaticamente por el sistema de BI de {COMPANY_NAME}.<br>
            Por favor no responda a este mensaje.
          </p>
        </td></tr>

      </table>
    </td></tr>
  </table>
</body></html>"""


def enviar_email(ruta_pdf: Path, metricas: dict) -> bool:
    """Envía el reporte PDF por correo electronico via SMTP."""
    if not EMAIL_FROM or EMAIL_FROM in ("", "tu_correo@gmail.com"):
        log.warning("[Email] EMAIL_FROM no configurado en .env — omitiendo.")
        return False
    if not EMAIL_PASSWORD or EMAIL_PASSWORD == "tu_app_password_aqui":
        log.warning("[Email] EMAIL_PASSWORD no configurado en .env — omitiendo.")
        return False

    estado, _ = _resumen_metricas(metricas)
    asunto = (
        f"[{COMPANY_NAME}] Reporte Diario de Ventas — "
        f"{HOY.strftime('%d/%m/%Y')} — {estado}"
    )

    msg = MIMEMultipart("mixed")
    msg["From"]    = f"{COMPANY_NAME} BI <{EMAIL_FROM}>"
    msg["To"]      = EMAIL_TO
    msg["Subject"] = asunto

    # Cuerpo HTML
    cuerpo = MIMEText(_html_email(metricas, ruta_pdf), "html", "utf-8")
    msg.attach(cuerpo)

    # PDF adjunto
    with open(ruta_pdf, "rb") as f:
        adjunto = MIMEApplication(f.read(), _subtype="pdf")
    adjunto.add_header("Content-Disposition", "attachment", filename=ruta_pdf.name)
    msg.attach(adjunto)

    # Envío via SMTP con STARTTLS
    ctx = ssl.create_default_context()
    try:
        with smtplib.SMTP(EMAIL_SMTP_HOST, EMAIL_SMTP_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
            server.login(EMAIL_FROM, EMAIL_PASSWORD)
            server.sendmail(EMAIL_FROM, EMAIL_TO, msg.as_string())
        log.info(f"[Email] Reporte enviado a {EMAIL_TO} correctamente.")
        return True
    except smtplib.SMTPAuthenticationError:
        log.error("[Email] Autenticacion fallida. Verifica EMAIL_FROM y EMAIL_PASSWORD en .env")
        return False
    except Exception as e:
        log.error(f"[Email] Error al enviar correo: {e}")
        return False


# ── Coordinador de notificaciones ─────────────────────────────────────────────

def notificar(ruta_pdf: Path, metricas: dict) -> dict:
    """Fase 5: Envía notificaciones según NOTIFY_CHANNEL (.env)."""
    log.info("=" * 60)
    log.info("FASE 5 — NOTIFICACION")
    log.info("=" * 60)
    log.info(f"Canal configurado: {NOTIFY_CHANNEL}")

    resultados = {"telegram": False, "email": False}

    if NOTIFY_CHANNEL in ("telegram", "ambos"):
        resultados["telegram"] = enviar_telegram(ruta_pdf, metricas)

    if NOTIFY_CHANNEL in ("email", "ambos"):
        resultados["email"] = enviar_email(ruta_pdf, metricas)

    if not any(resultados.values()):
        log.warning("Ninguna notificacion fue enviada. Revisa la configuracion en .env")

    return resultados


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline Principal
# ─────────────────────────────────────────────────────────────────────────────

def main():
    log.info("╔" + "═" * 58 + "╗")
    log.info("║  PIPELINE REPORTE DIARIO DE VENTAS — TECHGUATE" + " " * 10 + "║")
    log.info("╚" + "═" * 58 + "╝")
    log.info(f"Fecha de ejecución: {HOY.strftime('%d/%m/%Y')}")

    # Fase 1
    try:
        df = extraer_datos()
    except Exception as e:
        log.error(f"Error en la extracción: {e}")
        df = pd.DataFrame()

    # Fase 2
    metricas, img_barras, img_pastel = analizar_y_graficar(df)

    # Fase 3
    pdf_bytes = generar_pdf(metricas, img_barras, img_pastel)

    # Fase 4
    ruta_pdf = guardar_pdf(pdf_bytes)

    # Fase 5
    resultados = notificar(ruta_pdf, metricas)

    # Resumen final
    log.info("=" * 60)
    log.info("PIPELINE COMPLETADO")
    log.info(f"  PDF      : {ruta_pdf}")
    log.info(f"  Telegram : {'Enviado' if resultados['telegram'] else 'No configurado / Error'}")
    log.info(f"  Email    : {'Enviado a ' + EMAIL_TO if resultados['email'] else 'No configurado / Error'}")
    if metricas.get("sin_datos"):
        log.info("  Estado   : VENTAS EN CERO")
    else:
        log.info(f"  Ingresos : Q{metricas['total_ingresos']:,.2f}")
    log.info("=" * 60)

    return ruta_pdf


if __name__ == "__main__":
    ruta = main()
    print(f"\n[OK] Reporte guardado en: {ruta}")
