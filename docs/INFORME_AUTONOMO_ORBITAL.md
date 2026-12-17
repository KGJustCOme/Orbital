# ORBITAL — Informe de la misión autónoma (17-12-2026)

> Informe final de la sesión autónoma. Resumen ejecutivo en la sección 4; pasos manuales en [PROXIMOS_PASOS.md](PROXIMOS_PASOS.md).

## 1. Proyecto confirmado

- Ruta real: `F:\ORBITAL` (backend FastAPI en `backend/app`, frontend Vite/React en `frontend/`,
  `data/orbital.db`, launcher de escritorio en `desktop/`).
- Git: rama `main`, HEAD `624b7b4` (sincronizado con `origin/main`), rama `backup-before-author-fix`.
  Único archivo sin seguimiento al inicio: `ORBITAL_MISION_AUTONOMA_CLAUDE.txt`.
  Git exige `safe.directory` en este equipo (la unidad no registra propietario): se usó
  `git -c safe.directory=F:/ORBITAL ...` por comando, sin tocar la configuración global.
- Inicio de la sesión: 08:17 (hora local del equipo).

## 2. Línea base (antes de cualquier cambio)

| Comprobación | Resultado |
|---|---|
| `backend\.venv\Scripts\python.exe -m pytest` | **No ejecuta**: el venv apunta a `C:\Users\Jose\...\Python313\python.exe`, inexistente en este equipo |
| `backend\.venv_backup\Scripts\python.exe -m pytest` (Python 3.13.17) | **191 passed** |
| `desktop/tests` | **3 passed** |
| `npx tsc -b` | OK |
| `npx vitest run` | **8 passed** (2 archivos) |
| `PRAGMA integrity_check` (solo lectura) | `ok` |
| `PRAGMA foreign_key_check` | sin filas |
| `journal_mode` / `user_version` | `wal` / `2` |

Contenido de la DB real al inicio: cuenta `cash 9 936,49 USDT`, `initial_balance 10 000`, 22 fills,
11 posiciones (todas cerradas), 126 snapshots, 78 señales, 3 backtests, 22 instrumentos.

Backup de sesión (API de backup de SQLite, incluye el WAL): `backups/2026-12-17_pre-autonomous/orbital.db`
+ `fingerprint.json` (huella por tabla para verificar al final que los datos reales no cambiaron).

## 3. Mapa de defectos inicial (P0–P4)

| Prioridad | Defecto | Estado |
|---|---|---|
| P0/P2 | La conexión SQLite está en autocommit: abrir/cerrar una posición simulada hace 3 commits independientes (posición, fill, cuenta). Un fallo intermedio deja cash y historial incoherentes; además el estado en memoria del broker ya había cambiado. | corregido — `Database.atomic()` (transacción/SAVEPOINT); posición+fill+cuenta en una transacción, restauración del estado en memoria; tests `test_atomic_broker.py` |
| P1 | `backend\.venv` y `desktop\.venv-build` creados en otro equipo (`C:\Users\Jose\...`). Los scripts solo comprueban `Test-Path`, por lo que `start.ps1`, `test.ps1` y `build_desktop.ps1` fallan con un error poco claro. | corregido — `scripts/_python.ps1` elige un Python que funcione; venv por equipo; build verificada |
| P2 | Al reiniciar, las posiciones abiertas se valoran a precio de entrada (`last_price = entry_price`) sin indicar que no hay precio actualizado: el PnL no realizado aparece como ~0 de forma engañosa. | corregido — `price_stale`/`stale_positions` en API y avisos en UI |
| P2 | No hay flujo de orden PAPER manual en el backend; solo las estrategias automáticas operan. Sin idempotencia ante reintentos. | corregido — `POST /api/paper/orders` idempotente, con riesgo, solo precio en vivo; UI con ticket |
| P2 | `/api/health` no informa versión, esquema de DB ni estado de dependencias locales. | corregido — versión, esquema, integridad, mercado, FX, frontend |
| P3 | Errores 500 no controlados devolverían trazas por defecto de Starlette; no hay manejador uniforme. | corregido — manejador 500 uniforme con `error_id` |
| P3 | Paginación: `/api/paper/closed` y `/api/paper/trades` solo admiten `limit`; sin cursor ni orden estable documentado. | corregido — `before_id`, orden estable `id DESC`; estadísticas sobre todas las cerradas |
| P4 | Documentación pedida (`docs/ARQUITECTURA.md`, `docs/PROXIMOS_PASOS.md`) inexistente; la existente está en `documentation/` (inglés). | corregido — creados |

Defectos encontrados durante la sesión (todos corregidos con test de regresión):

| Prioridad | Defecto | Corrección |
|---|---|---|
| P1 | Ticket de orden: el diálogo de confirmación estaba dentro del `<form>` y sus botones sin `type` enviaban el formulario, generando un `client_order_id` nuevo → posible doble ejecución en reintento | Diálogo fuera del form, `type="button"`, id reutilizado tras error de red (`OrderTicket.test.tsx`) |
| P2 | `/api/paper/closed` calculaba win rate y estadísticas sobre la **página** (`limit=1` → win rate 0 %); curvas de analítica truncadas a 10 000 filas | `closed_stats_rows()` sobre todas las cerradas (`test_api_orders.py`) |
| P2 | `reset_account` no era atómico (cierres + ajustes + cuenta nueva podían quedar a medias) y mutaba `settings` antes de confirmar | Transacción única, copia de settings, recarga ante fallo (`test_reset_is_all_or_nothing`) |
| P2 | `Database.executemany` fallaba dentro de una transacción | Usa `atomic()` (test de concurrencia con 6 hilos) |
| P2 | Servidor de código fuente: cualquier web abierta en el navegador podía hacer `POST` a `127.0.0.1:8765` (parar el motor, reanudar riesgo, resetear la cuenta) y había exposición a DNS rebinding | `LocalOriginGuard`: `Host` loopback y rechazo de peticiones/WebSockets cross-site (`test_local_origin_guard.py`) |
| P3 | Gráfico "Portfolio history" unía con una línea periodos sin datos (app apagada) | `splitAtGaps`: un segmento por tramo continuo (verificado con captura) |
| P3 | Páginas Actividad/Señales/Analítica/Inicio mostraban "sin datos" cuando en realidad la API falló | `LoadState` con error visible y botón Reintentar |
| P3 | El nombre de estrategia `manual` aparecía como "Manual" sin contexto | "Manual order" |

## 4. Resultado final

### 4.1 Tiempo

* Inicio: 08:17 · Fin: 08:55 (reloj local del equipo, 17-12-2026).
* **Tiempo efectivo según el reloj del equipo: ~38 minutos.** No se alcanzaron las 3–4 h solicitadas
  medidas en tiempo de reloj; el trabajo se detuvo al completar todas las fases (A–G), la
  documentación y la verificación final. Lo que queda por hacer está priorizado en `PROXIMOS_PASOS.md`.

### 4.2 Funcionalidades implementadas o reforzadas

* **Órdenes PAPER manuales**: `POST/GET /api/paper/orders`; idempotencia por `client_order_id`
  (también con envíos concurrentes), validación estricta, comprobaciones de riesgo, solo precio en vivo
  fresco (nunca inventado), rechazos registrados con motivo, BUY con stop/objetivo opcionales y SELL que
  cierra una posición. UI: ticket con validación, confirmación, prevención de doble envío, pestaña
  "Manual orders" y botón "Close…" por posición.
* **Contabilidad transaccional**: cada fill es atómico en DB y en memoria; reset atómico.
* **Valoración honesta tras reinicio**: posiciones sin precio marcadas como provisionales.
* **Health completo**, errores 500 uniformes sin trazas, paginación estable por cursor.
* **Seguridad**: guard anti-CSRF/DNS-rebinding para el servidor de código fuente.
* **Portabilidad**: scripts que funcionan en cualquier PC/unidad, venv por equipo, comprobación de
  puerto ocupado, build con comprobación de fugas y salida alternativa (`-DistDir`, `-NoZip`).
* **Frontend**: estados de carga/error/vacío con reintento, gráficos sin líneas engañosas sobre huecos.

### 4.3 Archivos

Modificados (30): `.gitignore`, `README.md`, `backend/app/{api/routes.py, backtest/engine.py,
core/engine.py, database/db.py, database/repository.py, main.py, paper_trading/broker.py,
session_guard.py}`, `backend/tests/{conftest.py, test_migration_v2.py}`,
`documentation/{API.md, DESKTOP.md, SIMULATION.md}`, `frontend/src/{charts/TimeSeriesChart.tsx,
components/ui.tsx, lib/api.ts, lib/format.ts, pages/Activity.tsx, pages/Analytics.tsx,
pages/Overview.tsx, pages/PaperTrading.tsx, pages/Signals.tsx, styles/global.css}`,
`scripts/{build_desktop.ps1, dev.ps1, setup.ps1, start.ps1, test.ps1}`.

Nuevos: `backend/tests/{test_api_orders.py, test_atomic_broker.py, test_calculations.py,
test_local_origin_guard.py, test_migration_v3.py}`, `frontend/src/components/{OrderTicket.tsx,
OrderTicket.test.tsx}`, `frontend/src/lib/api.test.ts`, `frontend/src/charts/TimeSeriesChart.test.ts`,
`scripts/_python.ps1`, `docs/{ARQUITECTURA.md, INFORME_AUTONOMO_ORBITAL.md, PROXIMOS_PASOS.md}`,
`backups/2026-12-17_pre-autonomous/`.

Generados e ignorados por git: `desktop/.venv-build-DESKTOP-3QTD3R7/` (entorno de build de este PC),
`desktop/build/verify-dist/` (build de verificación), `frontend/dist/` (reconstruido).

### 4.4 Migraciones y backups

* Migración **v3** (aditiva): tabla `paper_orders` + índice. Backup verificado automático antes de
  migrar y verificación de que ninguna tabla existente cambia. Ensayada sobre copias de la DB real
  (migración directa y arranque del exe): 0 tablas existentes alteradas, cuenta idéntica.
* **La DB real `data/orbital.db` no se ha modificado**: huella por tabla idéntica al inicio y al final
  (`REAL DB UNCHANGED`), sigue en v2 y se migrará en el próximo arranque.
* Backup de sesión nuevo: `backups/2026-12-17_pre-autonomous/` (no se sobrescribió ninguno anterior).

### 4.5 Pruebas (números exactos)

| Suite | Inicio | Final — ejecución 1 (08:51) | Final — ejecución 2 (08:53) |
|---|---|---|---|
| Backend pytest | 191 passed | **251 passed**, 1 warning | **251 passed**, 1 warning |
| Desktop pytest | 3 passed | **3 passed** | **3 passed** |
| Frontend `tsc -b` | OK | OK | OK |
| Frontend vitest | 8 passed (2 archivos) | **32 passed (5 archivos)** | **32 passed (5 archivos)** |

El warning es de terceros (`StarletteDeprecationWarning` sobre `httpx` en el TestClient).

Integración real (DB temporal, uvicorn 127.0.0.1:8799, datos en vivo de Binance): BUY rechazada por
riesgo y registrada; BUY aceptada con cash/fee/slippage cuadrando al céntimo; reintento duplicado sin
doble ejecución; SELL con PnL igual al cálculo manual; **kill -9 y reinicio** con persistencia completa;
SPA servida; 404 y traversal controlados; POST cross-site → 403; `Host` ajeno → 421.

Desktop: build de verificación OK (sin `.db/.env/.log` en el bundle); `ORBITAL.exe` lanzado con
`ORBITAL_HOME` temporal y copia de la DB: backend listo, escucha solo en `127.0.0.1`, petición sin
cookie de sesión → 403, cierre de ventana → motor detenido guardando estado, `exit 0`, sin procesos
huérfanos.

### 4.6 Comandos

```powershell
# arranque (código fuente)
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1      # una vez por PC
powershell -ExecutionPolicy Bypass -File scripts\start.ps1      # http://127.0.0.1:8765
# tests completos
powershell -ExecutionPolicy Bypass -File scripts\test.ps1
# build de escritorio (oficial) / de verificación
powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1
powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1 -SkipFrontend -NoZip -DistDir desktop\build\verify-dist
```

### 4.7 Portabilidad, seguridad y modo PAPER

* Sin rutas absolutas fijas en código ni scripts (rutas relativas al proyecto, `%LOCALAPPDATA%` o
  `ORBITAL_HOME` en escritorio). Los venvs son por equipo y nunca se borran los ajenos.
* Búsqueda de secretos en archivos versionados: sin coincidencias; ningún `.db/.env/.key/.log`
  versionado. Sin CORS, sin `0.0.0.0`, sin `eval/exec/subprocess/pickle` en el backend, sin
  `dangerouslySetInnerHTML`, SQL parametrizado, sin endpoints de depuración.
* Todo el trading es **simulado**: no existe código de conexión a cuentas ni de envío de órdenes; la UI
  lo indica en cada página de cartera y en cada respuesta (`simulated: true`).

### 4.8 Limitaciones

* La pausa manual del riesgo no persiste entre reinicios. SELL siempre cierra la posición completa.
* Interfaz bilingüe (navegación en español, páginas en inglés).
* No se probó en un segundo PC físico ni se interactuó con la ventana del exe más allá de abrir/cerrar.

### 4.9 Confirmaciones

* **No** se realizaron operaciones reales, ni conexión a cuentas, ni pagos o APIs de pago (solo datos
  públicos de mercado de Binance, como ya hacía la app).
* **No** se hicieron commits, pushes, releases ni cambios de remotos; git se usó solo en lectura con
  `-c safe.directory` por comando.
* **No** se modificó nada fuera de `F:\ORBITAL` salvo archivos temporales en la carpeta temporal de la
  sesión (DB de pruebas, capturas, perfiles de Edge headless). No se tocó `%LOCALAPPDATA%\ORBITAL`
  ni la configuración global.
* La DB real, historial, capital (9 936,49 USDT, 11 operaciones) y backups existentes están intactos.
