# Changelog

## 0.7.1 — 2026-12-25
Correcciones de la auditoría de accesibilidad y seguridad.
- Contraste AA en encabezados de tabla, pies de tarjeta y etiquetas (gris #5d5d60, 5,9:1).
- Fechas del calendario como grupo de botones (`aria-pressed`), sin roles de pestaña incompletos.
- Selección de partido y desglose de props con `<button>` dentro de la fila; tablas desplazables accesibles con teclado.
- La recarga automática solo redibuja con datos nuevos y conserva el foco; sin anuncios repetidos de la caja en vivo.
- Leyenda visible de los votos, enlace «Saltar al contenido» y subtítulos como `h3`.
- Cabeceras de seguridad en Vercel (CSP estricta, nosniff, X-Frame-Options, Referrer-Policy, Permissions-Policy, HSTS); el JS pasa a `app.js`.
- `ODDS_API_KEY` solo en el paso que la usa; dependencias de Python con versión fija; acciones de GitHub fijadas por hash; `contents: read` en CI.

## 0.7.0 — 2026-11-30
- Rediseño del panel con el sistema visual del CIIAA (Industry, acento #093ad8, Barlow / Barlow Condensed, marcos blueprint).
- Sidebar con estado en vivo y navegación numerada; resumen con radar de props y conteo por veredicto; pipeline de 6 etapas.
- Calendario con votos por modelo (B/M/Á/T/C) y selección de partido que actualiza la vista Victoria.
- Victoria: probabilidad final, barras por modelo con peso, reglas FOL disparadas y su efecto.
- Equipos con los últimos 10 partidos; Backtest con acierto mensual del ensamble frente a la casa.
- Se retiró la versión anterior del panel (`/v1.html`).

## 0.6.0 — 2026-11-30
- Vista Calendario: partidos de ayer, hoy y los próximos 14 días por fecha, hora de Bogotá, estado, marcador (en vivo desde ESPN si el navegador lo permite), predicción, votos, cuota y veredicto.
- Vista Histórico: todos los partidos terminados con filtros (temporada, equipo, fase, fechas), récord del equipo, acierto de la casa y del sistema.
- `site/data/schedule.json` y `site/data/games_history.json`.

## 0.5.0 — 2026-11-30
- Job diario `retrain.yml` a las 4:07 a. m. (Bogotá): resultados del día anterior, evaluación y reentrenamiento.
- Agente `evaluacion`: compara la última predicción previa de cada partido con el resultado real (día anterior y acumulado, frente al mercado).
- `data/predictions_log.csv`: registro de predicciones previas al partido.
- Panel: bloque "Evaluación" con los aciertos de ayer y el acumulado.

## 0.4.0 — 2026-11-29
- Cuotas de casas de apuestas: historial de apertura/cierre (DraftKings / ESPN BET vía ESPN), Kalshi y The Odds API.
- La probabilidad sin margen entra como feature (Bayes, Árboles, Transformer) y como quinto votante `mercado`, ponderado por su acierto.
- Métricas solo en partidos con cuota; funciones FOL `Mercado`, `DifMercado`, `ConCuota` y regla `diferencia_con_mercado`.

## 0.3.0 — 2026-11-29
- Probabilidad de victoria por equipo: Bayes, Markov, Árboles y Transformer entrenados en paralelo.
- Ensamble con voto suave ponderado y voto duro; comparación contra Elo.
- Capa lógica `logic/` con reglas en lógica de primer orden editables (`rules.fol`) y modelos entrenados.
- Historial de 3 temporadas desde ESPN con caché incremental.
- Panel: vistas Victoria, Equipos (30) y Jugadores (todos); props para todos los jugadores de la jornada.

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
