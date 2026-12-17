# ORBITAL — Informe de la segunda misión autónoma

Fecha: 17-12-2026. Misión: `ORBITAL_SEGUNDA_MISION_AUTONOMA_CLAUDE.txt` (fases A–G).
Todo en modo **PAPER / SIMULADO**. Sin commits, pushes, publicaciones ni operaciones reales.

## 1. Tiempo efectivo real

* Inicio: **11:41**; fin: **14:19** (hora local) → **2 h 38 min de reloj**.
* La sesión se interrumpió una vez por el límite de uso de la cuenta; no se midió cuánto duró, así que
  el tiempo efectivo real es **como máximo** 2 h 38 min. No llega a las 3–4 h orientativas: se
  completaron las fases A–G y varias mejoras del backlog, y se cerró cuando lo pendiente ya era
  trabajo de P1 que merece su propia sesión (E2E, explicaciones traducibles), en lugar de alargarlo.

## 2. Estado inicial y comandos ejecutados

Verificado (fase A, solo lectura) antes de tocar nada:

* `data/orbital.db`: `user_version` **2**, `integrity_check` ok, cash **9 936,49** USDT, 11 posiciones
  cerradas, 0 abiertas, 22 fills. Huella por tabla idéntica a la del final de la primera misión.
* Tests de partida: backend 251, desktop 3, frontend 32 — todos OK; `tsc` limpio.
* Comandos usados (Python del proyecto: `backend\.venv_backup\Scripts\python.exe`):
  `python -m pytest -p no:warnings -o addopts="" -q tests`, `npx tsc -b`, `npx vitest run`,
  `npm run build`, `scripts\test.ps1`, `scripts\build_desktop.ps1 -SkipFrontend -NoZip -DistDir <temporal>`,
  `git -c safe.directory=F:/ORBITAL status/diff` (sin tocar la configuración global de git).

## 3. Cambios y archivos

Backend
* `app/database/db.py` — migración **v4** (solo `CREATE`): `risk_state`, `position_splits` + índices
  (`idx_position_splits_parent`, `idx_positions_status_exit`).
* `app/risk/engine.py` — dos capas de pausa (manual / automática), reconocimientos persistentes,
  `to_state/load_state`, `resume(scope)` devuelve lista de eventos, reglas que se rearman solo si la
  condición empeora; reglas sobre posiciones con las partes de ventas parciales agrupadas; una sola
  pasada por el historial.
* `app/database/repository.py` — `load/save_risk_state`, splits, `closed_positions` con `partial_of`,
  `closed_stats_rows` con `root_id`, `closed_fingerprint`.
* `app/core/engine.py` — estado de riesgo restaurado al arrancar, cambios de riesgo atómicos (estado +
  eventos) con *fail closed*, `pause/resume/enable_strategy` que devuelven si hubo cambio, ventas
  parciales en `place_manual_order`, reglas sobre el historial completo con caché por huella.
* `app/paper_trading/broker.py` — `reduce_position` (venta parcial atómica con restauración).
* `app/paper_trading/metrics.py` — `merge_partials`.
* `app/api/routes.py` — `ResumeBody(scope)`, `changed`, `qty`/`percent` en órdenes, respuesta con
  `partial`, `closed_position_id`, `remaining_qty`.
* `app/market_data/providers.py` — `close_timeout=2` en el WebSocket (cierre de la app 10,8 s → 2,8 s).

Frontend
* Nuevo `components/SellDialog.tsx` (+ `SellDialog.test.tsx`).
* Traducidos al español: `Shell`, `ui`, `OrderTicket`, páginas `Home`, `Overview`, `Scanner`,
  `Strategies`, `Signals`, `PaperTrading`, `Risk`, `Analytics`, `Activity`, `Settings`, gráficos
  (`PriceChart`, `TimeSeriesChart`), `index.html` (`lang="es"`).
* `lib/format.ts` — formato `es-ES`, `parseNum` (acepta coma decimal), `serverText`/`exitReason`
  (traducción de mensajes conocidos del backend), nombres de estrategias.
* `lib/api.ts` — tipos nuevos (pausas, ventas parciales), `resumeTrading(scope)`.
* Guardas síncronas anti doble envío en `OrderTicket` y `SellDialog`.
* `App.tsx` — páginas cargadas bajo demanda (`React.lazy` + `Suspense` + recuperación si un trozo no
  carga): JS inicial **579 kB → 310 kB**; la librería de gráficos solo se carga en las páginas que la usan.
* `PaperTrading.tsx` — historial de ejecuciones paginado («Cargar ejecuciones anteriores»).

Mejoras del backlog tras completar las fases
* `broker.drawdown_pct()` ya no modifica estado al leer (antes era un getter con efecto lateral); el
  pico se actualiza en `mark()` y en cada fill dentro de su transacción (test nuevo).
* Verificación visual con Edge *headless* sobre un backend local con mercado simulado y DB temporal:
  Cartera, Riesgo, Estrategias y Mercados se ven en español y con las páginas cargadas bajo demanda.

Tests nuevos: `test_risk_persistence.py` (11), `test_partial_sells.py` (14), `test_financial_audit.py`
(7), `test_backup_restore.py` (2), `SellDialog.test.tsx` (12), `test_calculations.py` (+1),
`OrderTicket.test.tsx` (+1, doble clic en el mismo lote de React). Ajustados: `test_migration_v2/v3`,
`test_api_orders`, `test_risk_db_backtest`, `format.test.ts`, `OrderTicket.test.tsx`, `ui.test.tsx`,
`api.test.ts`.

Documentación: `documentation/API.md`, `documentation/SIMULATION.md`, `docs/ARQUITECTURA.md`,
`README.md`, `docs/PROXIMOS_PASOS.md` y este informe.

## 4. Pausa persistente (fase B)

* Tabla `risk_state` (una fila): pausa **manual** (motivo, hora) y pausa **automática** (tipo, motivo,
  hora, valor) separadas, reconocimientos y estrategias desactivadas.
* Al arrancar se restaura tal cual y **nunca** se reactiva nada solo; se anota un aviso en el log.
* Reanudar es explícito y por capa: `POST /api/risk/resume {"scope":"manual"|"automatic"}`. Quitar la
  pausa manual **no** quita una automática (test).
* Defecto de diseño encontrado y corregido: antes, reanudar tras una racha de pérdidas se volvía a
  pausar en segundos por el bucle periódico. Ahora el reconocimiento se guarda y la regla solo se
  rearma si la condición empeora (racha más larga, caída ≥ 1 pp mayor) o desaparece y vuelve.
* Auditoría: cada cambio genera eventos con hora y `layer` (manual/automatic) en la misma transacción
  que el estado. Si la DB falla: la API devuelve error (no hay falsa confirmación) y se restaura el
  estado anterior en memoria; una pausa automática se mantiene (*fail closed*) y se reintenta guardar.
* Idempotente: pausar dos veces o reanudar sin pausa devuelve `changed: false` sin eventos.
* El reinicio de cuenta conserva la pausa manual y limpia la automática.
* Verificado también con el **exe**: tras reiniciarlo sobre la misma copia, la pausa automática seguía
  activa (señales `rejected_risk`) sin duplicar el evento.

## 5. Ventas parciales (fase C)

* SELL por `percent` (0 < p ≤ 100) o `qty` (> 0, finita, ≤ abierta); nunca ambos; sin ninguno =
  venta total. Rechazados (y registrados en `paper_orders` con su motivo): cero, negativos, exceso,
  venta o resto por debajo del importe mínimo.
* Modelo: la parte vendida se convierte en una **posición cerrada nueva** (precio de entrada igual,
  su parte proporcional de la comisión de entrada y del riesgo, su comisión de salida y su P&L); la
  abierta conserva el resto. El histórico no se reescribe; `position_splits` enlaza parte → origen.
* Cifras comprobadas a mano (comisión 0,1 %, sin deslizamiento): vender el 25 % de 10 uds compradas a
  10 y vendidas a 12 → realizado **4,945**, resto con coste base **75,075**, cash **929,87**.
  Varias parciales al mismo precio = mismo total que un cierre único. Precisión probada con
  precios 0,00001234 y 97 123,45 (sin asumir decimales fijos).
* Una sola transacción (posición nueva + posición reducida + split + fill + orden + cuenta); si falla,
  DB y memoria quedan como antes (test). Idempotencia por `client_order_id` (test de API).
* UI (`SellDialog`): accesos 25/50/75/100 %, porcentaje o cantidad (acepta coma decimal), disponible,
  a vender, valor y resultado estimados, tipo de cierre (parcial/total con lo que queda), precio de
  referencia, validación inline, reintento seguro con el mismo identificador tras error de red, sin
  doble envío (guarda síncrona; un doble clic rápido enviaba dos peticiones — corregido y probado).

## 6. Traducción (fase D)

* Toda la interfaz en español con terminología única: saldo/valor total, efectivo, cartera, posición,
  beneficio/pérdida (resultado realizado / no realizado), operación simulada, riesgo, historial,
  caída (drawdown), tasa de acierto, factor de beneficio. Tickers, exchanges y protocolos sin traducir.
* Números y fechas en formato español (`1.234,56`, `+1,23 %`, `dd/mm/aaaa HH:MM`), también en los ejes
  de los gráficos; los datos internos no cambian. Los formularios aceptan coma decimal.
* Decisión: la API, los logs y la DB siguen en inglés (contrato y auditoría). La UI traduce los mensajes
  conocidos con `serverText` (órdenes, rechazos, comprobaciones y eventos de riesgo, ciclo de vida del
  motor) y muestra el original como *tooltip*; uno desconocido se muestra tal cual.
* Limitación documentada: las **explicaciones** que generan las estrategias para cada señal y algunos
  logs técnicos siguen en inglés (se indica en la cabecera de la tabla de señales).
* Sin sustituciones globales a ciegas: cambios de texto exactos y revisados; no se tocaron variables,
  rutas, tipos ni contratos de la API. Verificado con `tsc`, tests y `npm run build`.

## 7. Auditoría financiera y de riesgo (fase E)

Ya correcto y cubierto (comprobado): identidad `equity = cash + posiciones = inicial + realizado +
no realizado`; deslizamiento no cobrado dos veces; posiciones sin precio valoradas a la entrada y
marcadas como provisionales; estadísticas sobre **todas** las posiciones cerradas (no la página);
rechazos sin efecto en el saldo.

Defectos encontrados y corregidos (con tests de regresión en `test_financial_audit.py`):
1. **Ventas parciales inflaban la racha de pérdidas**: vender una posición perdedora en 5 partes contaba
   como 5 pérdidas y podía pausar la operativa automáticamente. Las reglas de riesgo (racha y
   degradación) agrupan ahora las partes por posición. Las estadísticas visibles siguen contando cada
   parte como un cierre (documentado en la UI y en `SIMULATION.md`).
2. **Reglas de riesgo dependientes de la paginación**: la evaluación periódica leía solo los últimos 500
   cierres mientras que la reactivación de estrategias contaba todos: con más de 500 cierres una
   estrategia reactivada no volvía a desactivarse nunca. Ahora las reglas ven todo el historial.

## 8. Tests

| Conjunto | Inicio de la misión | Final |
|---|---|---|
| Backend (pytest) | 251 | **286** |
| Desktop (pytest) | 3 | **3** |
| Frontend (vitest) | 32 | **50** |
| `tsc -b` | limpio | limpio |
| `npm run build` | OK | OK |

`scripts\test.ps1` completo ejecutado **dos veces seguidas** al final, con resultados idénticos:
backend **286 passed**, desktop **3 passed**, frontend **6 archivos / 50 tests passed**, «All tests
passed». Además `npx tsc -b` limpio y `npm run build` correcto.

## 9. Build y portabilidad (fase F)

* Build de escritorio en carpeta **temporal** (`-DistDir` en el scratchpad de la sesión, `-NoZip`).
  `desktop\dist` y el exe de producción **no** se tocaron.
* El exe se ejecutó con `ORBITAL_HOME` temporal y una **copia** del backup previo de la DB real:
  migró v2 → v4 con backup verificado previo, `integrity_check` ok, 11 cierres y 22 fills intactos.
  Tras el último cambio de v4 (índice) se repitió el ensayo con el código final sobre otra copia:
  v2 → v4, backup verificado, tablas existentes idénticas, cash 9 936,49, 11 cierres.
* Seguridad local: solo escucha en `127.0.0.1`; sin cookie de sesión → **403**; `Host` ajeno → **421**.
* Cierre: limpio, sin procesos huérfanos ni puerto ocupado. Se detectó que el cierre tardaba ~10 s:
  causa medida = cierre del WebSocket de Binance esperando `close_timeout` (10 s por defecto).
  Con `close_timeout=2` el apagado interno pasa de 10,8 s a 2,8 s (medido en el exe).
* Rendimiento con 50 000 posiciones cerradas (DB temporal sintética): una evaluación de riesgo costaba
  ~0,5 s de CPU en el bucle de eventos en cada vela y cada minuto; con la caché por huella y la
  pasada única baja a **~28 ms** (huella 19 ms + reglas 9 ms) mientras no cambie el historial.
  Con el índice nuevo `positions(status, exit_time)` la página de 200 cierres pasa de 101 ms a **1,8 ms**
  (sin ordenación temporal; test que lo fija). Las estadísticas de `GET /api/paper/closed` siguen leyendo
  todos los cierres (~0,3 s con 50 000; caché en el backlog).
* Modo PAPER visible en todas las pantallas (etiqueta «Simulado» en la barra) y en cada diálogo de orden.

## 10. Backups y migraciones

* v4 es solo `CREATE` (tablas nuevas + índice), con backup verificado (SHA-256 + manifiesto) antes de
  migrar y comprobación de que las tablas existentes no cambian; ensayada sobre copias.
* Nuevo test de ida y vuelta: backup previo a la migración → `verify_backup` → restaurar en ruta nueva →
  datos idénticos a antes de migrar → reabrir (migra de nuevo con **otro** backup, sin sobrescribir).
  Un backup manipulado (1 byte) se rechaza.
* Procedimiento de restauración documentado en `PROXIMOS_PASOS.md`.

## 11. Bloqueos y pendientes

* Ningún bloqueo. Pendientes priorizados en [PROXIMOS_PASOS.md](PROXIMOS_PASOS.md).
* El hook de seguridad del entorno no permitió borrar dos carpetas sintéticas de rendimiento creadas
  por esta sesión: `%TEMP%\orbital-perf-2vj37b2m` y `%TEMP%\orbital-perf-0q903gbv` (solo datos de
  prueba, fuera del proyecto). Se pueden borrar a mano.

## 12. Estado de la DB real

`data/orbital.db` **no se ha modificado**: huella por tabla idéntica a la de referencia al final (14:18)
(account 1, trades 22, positions 11, snapshots 126, signals 78…). Sigue en esquema **v2**; migrará a
**v4** al primer arranque con el código nuevo (backup verificado previo). Con su historial (5 pérdidas
seguidas) el motor arrancará con **pausa automática**, como antes, pero ahora persistida y reconocible
desde *Riesgo → Reconocer y reanudar*.

## 13. Confirmaciones

* No se ha hecho **ninguna** operación real, depósito, retirada ni firma; ORBITAL sigue solo PAPER.
* No se ha hecho **ningún** commit, push, release ni publicación. No se han consumido APIs de pago
  (solo los datos públicos de mercado que la app usa normalmente, y solo en las pruebas del exe).
* No se han borrado ni sobrescrito historiales, DB, configuración ni backups. No se tocó
  `%LOCALAPPDATA%\ORBITAL`. No quedan procesos en ejecución.

**Propietario: revisa este informe y [PROXIMOS_PASOS.md](PROXIMOS_PASOS.md).**
