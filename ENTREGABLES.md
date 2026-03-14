# Entregables — Agente de IA: Reporte Diario de Ventas
**Alumno:** Kevin Méndez  
**Fecha de ejecución:** 14 de marzo de 2026  
**Proyecto:** TechGuate BI Pipeline

---

## 1. Configuración del Agente y Tools Utilizadas

### Nombre del Agente
**TechGuate BI Agent** — Ingeniero de Datos + Especialista en IA

### Objetivo del Agente
Ejecutar de forma autónoma y secuencial un pipeline de Business Intelligence que:
1. Extrae ventas del día desde una base de datos PostgreSQL
2. Analiza los datos y genera gráficas
3. Produce un reporte PDF profesional
4. Lo almacena localmente
5. Notifica por Telegram y correo electrónico al finalizar

---

### Tools / MCP Servers Utilizadas

| # | Tool / Librería | Rol dentro del flujo |
|---|-----------------|----------------------|
| 1 | **psycopg2-binary** | Conexión a PostgreSQL y ejecución de queries SQL |
| 2 | **pandas** | Procesamiento y análisis de los datos de ventas |
| 3 | **matplotlib** | Generación de gráfica de barras y gráfica de pastel |
| 4 | **reportlab** | Creación del reporte PDF con tablas, KPIs y gráficas |
| 5 | **Filesystem (pathlib / open)** | Almacenamiento del PDF en `./reports/` |
| 6 | **Telegram Bot API** (via `requests`) | Envío de mensaje de confirmación + PDF adjunto a @kevn_ml |
| 7 | **Email SMTP** (via `smtplib`) | Envío de correo HTML + PDF adjunto a kevnml12@gmail.com |
| 8 | **python-dotenv** | Gestión segura de credenciales desde `.env` |

---

### Función de cada Tool dentro del flujo

```
┌─────────────────────────────────────────────────────────────┐
│                   PIPELINE SECUENCIAL                       │
├──────────┬──────────────────────────────────────────────────┤
│ FASE 1   │ psycopg2 → Conecta a PostgreSQL                  │
│ EXTRAC.  │           → Introspección automática del esquema  │
│          │           → Query: SELECT ... WHERE fecha=HOY     │
├──────────┼──────────────────────────────────────────────────┤
│ FASE 2   │ pandas    → Agrupa ventas por producto            │
│ ANÁLISIS │           → Calcula total, ticket promedio        │
│          │ matplotlib→ Genera gráfica de barras (Top 10)     │
│          │           → Genera gráfica de pastel (distribución│
├──────────┼──────────────────────────────────────────────────┤
│ FASE 3   │ reportlab → Encabezado con logo y título          │
│ PDF      │           → Tabla de KPIs (ingresos, transacc.)   │
│          │           → Tabla detallada por producto           │
│          │           → Inserción de ambas gráficas            │
│          │           → Pie de página con timestamp            │
├──────────┼──────────────────────────────────────────────────┤
│ FASE 4   │ Filesystem→ Crea carpeta ./reports/ si no existe  │
│ ALMACEN. │           → Guarda PDF con nombre fechado          │
├──────────┼──────────────────────────────────────────────────┤
│ FASE 5   │ Telegram  → Envía mensaje Markdown con resumen    │
│ NOTIF.   │           → Adjunta PDF como documento             │
│          │ SMTP      → Genera correo HTML responsivo          │
│          │           → Adjunta PDF y envía vía Gmail          │
└──────────┴──────────────────────────────────────────────────┘
```

**Restricción implementada:** Si la query no retorna datos, el agente genera
automáticamente un reporte de "Ventas en Cero" y notifica igualmente por
ambos canales.

---

## 2. Prompt Principal del Agente

```
"Actúa como un Ingeniero de Datos y Especialista en IA. Tu flujo de trabajo
es estrictamente secuencial y debe seguir estas reglas:

Fase de Extracción: Conéctate a la base de datos PostgreSQL
(IP: 81.17.101.197, Puerto: 55433, DB: bd_parcial). Ejecuta una consulta
para obtener las ventas del día actual.

Fase de Análisis y Gráfica: Procesa los datos para identificar el total de
ingresos y los productos más vendidos. Genera una representación visual
(gráfica de barras o pastel).

Fase de Generación: Utiliza la capacidad de generación de documentos para
crear un reporte PDF profesional titulado 'Reporte Diario de Ventas -
TechGuate'. Incluye la gráfica generada.

Fase de Almacenamiento: Usa la tool Filesystem para guardar el PDF en la
ruta ./reports/.

Fase de Notificación: Una vez guardado, usa la tool de Email o Telegram para
enviar un mensaje confirmando la finalización, adjuntando el reporte.

Restricción: Si la consulta SQL no devuelve datos, genera un reporte
indicando 'Ventas en Cero' y notifica de igual forma."
```

---

## 3. Evidencia del Proceso Ejecutado

### 3.1 Log completo de ejecución

```
2026-03-14 15:46:01 [INFO] ╔══════════════════════════════════════╗
2026-03-14 15:46:01 [INFO] ║  PIPELINE REPORTE DIARIO DE VENTAS   ║
2026-03-14 15:46:01 [INFO] ╚══════════════════════════════════════╝
2026-03-14 15:46:01 [INFO] Fecha de ejecución: 14/03/2026

── FASE 1 — EXTRACCIÓN ──────────────────────────────────
2026-03-14 15:46:02 [INFO] Conectando a 81.17.101.197:55433 / bd_parcial
2026-03-14 15:46:02 [INFO] Tablas encontradas: ['ventas']
2026-03-14 15:46:03 [INFO] Ejecutando consulta:
                           SELECT total, producto_nombre, cantidad
                           FROM ventas
                           WHERE fecha = CURRENT_DATE
                           ORDER BY fecha DESC;
2026-03-14 15:46:03 [INFO] Registros obtenidos: 50

── FASE 2 — ANÁLISIS Y GRÁFICAS ─────────────────────────
2026-03-14 15:46:03 [INFO] Total ingresos: Q5,175.00 | Transacciones: 50

── FASE 3 — GENERACIÓN DE PDF ───────────────────────────
2026-03-14 15:46:03 [INFO] PDF generado correctamente.

── FASE 4 — ALMACENAMIENTO ──────────────────────────────
2026-03-14 15:46:03 [INFO] PDF guardado en: reports\ReporteVentas_TechGuate_20260314_000000.pdf (154.8 KB)

── FASE 5 — NOTIFICACIÓN ────────────────────────────────
2026-03-14 15:46:07 [INFO] [Telegram] Notificación enviada a Chat ID 1517744916.
2026-03-14 15:46:12 [INFO] [Email] Reporte enviado a kevnml12@gmail.com correctamente.

── PIPELINE COMPLETADO ───────────────────────────────────
  PDF      : reports\ReporteVentas_TechGuate_20260314_000000.pdf
  Telegram : Enviado (@kevn_ml)
  Email    : Enviado a kevnml12@gmail.com
  Ingresos : Q5,175.00
```

### 3.2 Métricas del reporte generado

| Métrica | Valor |
|---------|-------|
| **Fecha del reporte** | 14/03/2026 |
| **Total de ingresos** | Q 5,175.00 |
| **Número de transacciones** | 50 |
| **Ticket promedio** | Q 103.50 |
| **Tabla de origen** | `ventas` (bd_parcial) |
| **Archivo generado** | `ReporteVentas_TechGuate_20260314_000000.pdf` |
| **Tamaño del PDF** | 154.8 KB |

### 3.3 Archivos generados

```
reports/
├── ReporteVentas_TechGuate_20260314.pdf          (154.8 KB)
└── ReporteVentas_TechGuate_20260314_000000.pdf   (154.8 KB)
```

### 3.4 Canales de notificación confirmados

| Canal | Destinatario | Estado |
|-------|-------------|--------|
| **Telegram** | @kevn_ml (Chat ID: 1517744916) | ✅ Enviado con PDF adjunto |
| **Email** | kevnml12@gmail.com | ✅ Enviado con HTML + PDF adjunto |

---

## 4. Estructura del Proyecto

```
p1ia/
├── reporte_ventas.py     ← Pipeline principal (5 fases)
├── setup_telegram.py     ← Asistente de configuración Telegram
├── requirements.txt      ← Dependencias Python
├── .env                  ← Credenciales (no incluir en repositorio)
└── reports/
    └── ReporteVentas_TechGuate_20260314_000000.pdf
```

### Dependencias (`requirements.txt`)

```
psycopg2-binary>=2.9.11
pandas>=3.0.1
matplotlib>=3.10.8
reportlab>=4.4.10
python-dotenv>=1.2.2
requests>=2.32.5
pillow>=12.1.1
```

---

*Reporte generado automáticamente por el sistema de BI de TechGuate — 14/03/2026*
