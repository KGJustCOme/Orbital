# ORBITAL — Arquitectura (resumen en español)

Documentación detallada en inglés: [documentation/ARCHITECTURE.md](../documentation/ARCHITECTURE.md),
[SIMULATION.md](../documentation/SIMULATION.md), [API.md](../documentation/API.md),
[DESKTOP.md](../documentation/DESKTOP.md). Este documento resume el sistema y los flujos añadidos el 17-12-2026.

## Componentes

```
 Navegador / ventana WebView2 ──HTTP + WebSocket (127.0.0.1)──►  FastAPI (backend/app/main.py)
                                                                  │  LocalOriginGuard (modo código fuente)
                                                                  │  SessionGuard     (modo escritorio)
                                                                  ▼
  api/routes.py ──► core/engine.py (ORBITAL CORE) ──► market_data/ (Binance WS+REST, OKX failover)
                       │        │                     indicators/, strategies/, risk/engine.py
                       │        ▼
                       │   paper_trading/broker.py (cuenta simulada en memoria)
                       ▼        │  cada fill = 1 transacción
                  database/repository.py ──► database/db.py (SQLite WAL, migraciones v1→v4)
```

| Capa | Ubicación | Responsabilidad |
|---|---|---|
| Configuración | `backend/app/config.py` | Rutas (sobrescribibles con `ORBITAL_*`), ajustes validados con Pydantic |
| API | `backend/app/api/routes.py` | REST + `/ws`; validación de entrada; errores JSON uniformes |
| Motor | `backend/app/core/engine.py` | Ciclo de vida, pipeline por vela cerrada, órdenes manuales, reset |
| Broker simulado | `backend/app/paper_trading/broker.py` | Fills con slippage y comisión, PnL, valoración; **nunca** envía órdenes |
| Riesgo | `backend/app/risk/engine.py` | Comprobaciones previas, pausas, bloqueos por símbolo y degradación |
| Persistencia | `backend/app/database/` | SQL parametrizado, migraciones aditivas con backup verificado |
| Frontend | `frontend/src/` | React + TypeScript (Vite), páginas en `pages/`, cliente en `lib/api.ts` |
| Escritorio | `desktop/orbital_desktop.py` | pywebview + uvicorn en hilo, puerto aleatorio, token de sesión, datos en `%LOCALAPPDATA%\ORBITAL` |

## Base de datos

`data/orbital.db` (o `%LOCALAPPDATA%\ORBITAL\data\orbital.db` en la versión de escritorio). WAL,
`foreign_keys=ON`, `busy_timeout=5000`, una conexión compartida protegida por `RLock`.

* **v1**: ajustes, velas, tickers, señales, posiciones, fills (`trades`), cuenta, snapshots, riesgo, logs, backtests.
* **v2**: capa multi-mercado (instrumentos, barras, cotizaciones, huecos, tipos de cambio BCE).
* **v3**: `paper_orders` — una fila por `client_order_id` (único) con resultado y motivo.
* **v4** (segunda misión): `risk_state` (fila única: pausa manual y pausa automática separadas, reconocimientos y estrategias desactivadas; se restaura al arrancar sin reactivar nada) y `position_splits` (vínculo parte vendida → posición abierta de origen en ventas parciales) + índice `positions(status, exit_time)` para el historial de cierres. Solo `CREATE`.

Cada migración: backup en línea verificado (SHA-256 + manifiesto) **antes**, transacción `BEGIN IMMEDIATE`,
y verificación de que todas las tablas existentes quedan idénticas byte a byte; si no, se revierte.

`Database.atomic()` (nuevo) es una transacción anidable (SAVEPOINT dentro de otra transacción). El broker
la usa para que posición + fill + cuenta se confirmen juntos; si algo falla, se revierte la DB y el
estado en memoria del broker. Si una orden falla después del fill (p. ej. al guardar el registro de la
orden), el motor recarga la cuenta desde la DB, que es la fuente de verdad.

## Flujo: orden PAPER manual

1. La UI (`components/OrderTicket.tsx`) valida, pide confirmación y genera un `client_order_id`.
   Un reintento tras un fallo de red reutiliza el mismo id; el diálogo vive fuera del `<form>` para que
   sus botones no puedan disparar un envío nuevo.
2. `POST /api/paper/orders` → Pydantic valida forma (BUY exige `notional`, SELL exige `position_id`).
3. `OrbitalCore.place_manual_order` bajo un `asyncio.Lock`: si el id ya existe devuelve el resultado
   guardado; si no, toma el **precio en vivo** (rechaza si falta o está desactualizado), pasa las
   comprobaciones de riesgo y ejecuta en el broker.
4. En una sola transacción: posición + fill + cuenta + fila de `paper_orders` (aceptada o rechazada).
5. Respuesta `201`/`409` con el motivo; eventos WebSocket `position`/`account` refrescan la UI.

## Flujo: arranque y parada

* Código fuente: `scripts\start.ps1` → elige un Python que funcione en este PC (`scripts\_python.ps1`),
  comprueba que el puerto está libre y lanza uvicorn en `127.0.0.1`.
* Escritorio: `ORBITAL.exe` → instancia única (mutex), backend en hilo con puerto libre aleatorio,
  ventana WebView2 que entra con token de sesión; al cerrar la ventana el motor se detiene guardando
  estado y el proceso termina (verificado: `exit 0`, sin procesos huérfanos).

## Seguridad

* Solo trading simulado: no hay credenciales, endpoints de cuenta ni código de envío de órdenes.
* Escucha únicamente en loopback. Sin CORS. Escritorio: cookie de sesión `SameSite=Strict` + `Host` loopback.
  Código fuente: `LocalOriginGuard` rechaza `Host` no loopback y peticiones/WebSockets cross-site.
* Errores 500 sin trazas hacia el cliente (identificador de error + log local).
* Todo el SQL es parametrizado; los nombres de columna vienen de listas fijas del código.
