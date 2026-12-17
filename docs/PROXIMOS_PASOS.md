# ORBITAL — Próximos pasos (priorizados)

Estado al 17-12-2026, tras la **segunda** sesión autónoma. Lee antes
[INFORME_SEGUNDA_MISION_ORBITAL.md](INFORME_SEGUNDA_MISION_ORBITAL.md) (y, para el contexto anterior,
[INFORME_AUTONOMO_ORBITAL.md](INFORME_AUTONOMO_ORBITAL.md)).

## Para el propietario (acciones manuales, en este orden)

1. **Revisar el diff** (`git -c safe.directory=F:/ORBITAL status` / `diff` + archivos nuevos). Las dos
   sesiones están sin confirmar: no se ha hecho ningún commit. Decide tú qué confirmar.
2. **Primera ejecución con el código nuevo** (`scripts\start.ps1` o un exe reconstruido): la DB real
   `data/orbital.db` sigue en esquema **v2**. Al arrancar migrará a **v4** (añade `paper_orders`,
   `risk_state`, `position_splits`; solo `CREATE`), con backup verificado previo en `data/backups/`.
   Ensayado sobre copias de la DB real (también con el exe): ninguna tabla existente cambia.
   Hay además un backup manual en `backups/2026-12-17_pre-autonomous/`.
3. **Pausa automática al arrancar**: tu cuenta tiene 5 pérdidas seguidas = el límite. El motor arrancará
   en pausa automática (ya ocurría antes). Ahora se guarda; para seguir: *Riesgo → Reconocer y
   reanudar*. No volverá a pausar por la misma racha, solo si es más larga.
4. **Reconstruir la distribución oficial** si quieres el exe nuevo:
   `powershell -ExecutionPolicy Bypass -File scripts\build_desktop.ps1` (sobrescribe `desktop\dist` y
   crea el ZIP en `desktop\release`). Las sesiones solo generaron builds de verificación en carpetas
   temporales/ignoradas (`desktop\build\verify-dist` de la primera sesión se puede borrar).
5. Opcional: borrar `%TEMP%\orbital-perf-2vj37b2m` y `%TEMP%\orbital-perf-0q903gbv` (datos sintéticos
   de rendimiento de esta sesión) y los venv antiguos `backend\.venv` / `desktop\.venv-build`.

### Restaurar un backup (procedimiento probado en `tests/test_backup_restore.py`)

1. Cierra ORBITAL. 2. Comprueba el backup: `python -c "from app.database.db import verify_backup;
print(verify_backup(r'RUTA\orbital-v2-....db'))"` desde `backend\`. 3. Mueve la DB actual (y sus
`-wal`/`-shm`) a otra carpeta — nunca la borres. 4. Copia el archivo del backup como
`data\orbital.db`. 5. Arranca: si es de un esquema anterior migrará otra vez, con un backup nuevo.

## P1 — siguiente trabajo técnico recomendado

| # | Tarea | Motivo |
|---|---|---|
| 1 | Test E2E de navegador (Playwright) de compra → venta parcial → pausa/reanudar | Hoy cubierto por tests de API y de componente. |
| 2 | Traducir las explicaciones de señales de las estrategias | Las genera el backend en inglés; hacerlo con claves + parámetros (no texto libre) para que la UI las traduzca sin romper el histórico. |
| 4 | Estadística opcional «por posición» además de «por cierre» | Hoy cada venta parcial cuenta como un cierre en la tasa de acierto (las reglas de riesgo ya agrupan por posición). |

## P2

| # | Tarea | Motivo |
|---|---|---|
| 5 | Paginar también «Posiciones cerradas» en la UI (`before_id` en `/api/paper/closed`) | Hoy se muestran las 1 000 más recientes (las estadísticas sí cubren todas). |
| 8 | Reloj local ~80 s detrás de Binance en este PC | No afecta a la lógica; conviene sincronizar la hora de Windows. |
| 9 | Caché de estadísticas de `/api/paper/closed` (misma huella que usan las reglas de riesgo) | Solo relevante con historiales muy grandes. |

## P3

* Advertencias de PyInstaller por `pycparser.lextab/yacctab` (inocuas).
* `vitest` sugiere `pool: 'vmThreads'` para acelerar los tests.
* Documentación técnica en inglés (`documentation/`) y de gestión en español (`docs/`): decidir un
  único idioma a medio plazo.

## Hecho en la segunda sesión (antes P1)

* Pausa manual persistente y separada de la automática (`risk_state`, v4).
* Interfaz unificada en español con formato numérico y de fechas español.
* Ventas parciales por cantidad o porcentaje.
* (antes P1) Índice `idx_positions_status_exit` (incluido en v4): página de cierres 101 ms → 1,8 ms con 50 000 cierres.
* (antes P2) Bundle dividido por rutas (`React.lazy`): JS inicial 579 kB → 310 kB.
* (antes P2) `drawdown_pct()` es ahora una lectura pura; el pico se actualiza en `mark()` y en cada fill.
* (antes P2) Historial de ejecuciones paginado en *Cartera → Ejecuciones simuladas*.

## Bloqueos conocidos

* Ninguno. No se probó en un segundo PC físico: la portabilidad se verificó con builds ejecutadas con
  `ORBITAL_HOME` temporal sobre copias de la DB.
