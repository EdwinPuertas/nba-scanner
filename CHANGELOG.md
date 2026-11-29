# Changelog

## 0.2.0 — 2026-11-29
- Capa de plugins (`core/registry.py`): chequeos, banderas y conectores se registran solos.
- Pesos, umbrales y banderas en `rules/config.json`; el puntaje se normaliza a 100.
- Nuevo chequeo `lesiones` (inactivo por defecto) y bandera `JUGADOR_DUDOSO`.
- Conectores: `nba_api`, `csv_cache`, `synthetic`, `odds_api`, `lines_csv` e `injuries_file`.
- Orquestador de 7 agentes con telemetría y respaldo automático de fuentes.
- Panel de monitoreo desplegado en Vercel; GitHub Actions actualiza los datos con un commit.

## 0.1.0 — 2026-11-29
- Motor de reglas con 5 chequeos, 4 veredictos y 5 banderas.
- Ventaja medida contra la probabilidad de equilibrio (con margen incluido).
- Proyección por reglas y por ML; σ calibrada fuera de muestra.
- Backtest walk-forward mensual: MAE, Brier, log-loss, calibración, ROI por veredicto y CLV.
- Bot de Telegram con librería estándar.
- Prueba automática de fuga de información.
