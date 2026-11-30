# NBA Scanner

Proyecto académico que evalúa props de jugadores de la NBA (puntos, rebotes, asistencias…). Siete agentes descargan los datos, calculan features sin fuga de información, proyectan a cada jugador y pasan cada línea por reglas transparentes. El resultado es un **puntaje de 0 a 100** y un **veredicto**: FUERTE, VALOR, NEUTRO o EVITAR. Todo se ve en un **panel de monitoreo de agentes** desplegado en Vercel.

> ⚠️ Es un proyecto de investigación y docencia. El puntaje es automático y tiene error. **No es consejo de apuestas.**

## Arquitectura

```
          ┌──────────── conectores (connectors/) ────────────┐
          │ espn · nba_cdn · nba_api · csv_cache · synthetic │
          │ odds_api · lines_csv              (odds)         │
          │ injuries_file                     (lesiones)     │
          └──────────────────────┬───────────────────────────┘
                                 ▼
 agents/runner.py:  ingesta → lesiones → features → proyección → mercado → reglas → backtest
                                                                    │
                       rules/engine.py  ◄── rules/config.json  ◄────┘
                       ├─ rules/checks/*  (chequeos: suman puntos)
                       └─ rules/flags/*   (banderas: fuerzan o limitan el veredicto)
                                 │
                                 ▼
               site/data/*.json  ──►  site/index.html  (panel en Vercel)
```

- **Capa de reglas enchufable**: agregar un chequeo, una bandera o una fuente de datos = un archivo nuevo más una línea en `rules/config.json`. Ver [docs/plugins.md](docs/plugins.md).
- **Reglas transparentes**: pesos, umbrales y banderas en [docs/scoring.md](docs/scoring.md).
- **Validación**: walk-forward mensual y prueba automática de fuga. Ver [docs/arquitectura.md](docs/arquitectura.md).

## Probabilidad de victoria por equipo

- **Historial**: `connectors/espn_games.py` descarga en paralelo los resultados de 3 temporadas (`NBA_HISTORY_SEASONS`) del scoreboard de ESPN, con caché incremental.
- **Features sin fuga** (`model/winprob/features.py`): Elo previo al partido con ventaja de local y regresión entre temporadas, forma en los últimos 10, margen, racha, descanso, back-to-back y la secuencia de los últimos 10 partidos de cada equipo.
- **Cuatro modelos entrenados en paralelo** (`model/winprob/train.py`, un proceso por modelo):
  Bayes (Naive Bayes calibrado), Markov (cadena de orden 3 sobre la forma W/L), Árboles (gradient boosting) y Transformer (PyTorch, 2 capas × 4 cabezas).
- **Ensamble con votación**: voto suave ponderado por log-loss de validación y voto duro (cuántos modelos eligen a cada equipo). Se compara siempre contra la línea base de Elo.
- **Capa lógica** (`logic/`): modelos entrenados + reglas en **lógica de primer orden** que puedes leer y editar en `logic/rules.fol`. Guía y vocabulario en [logic/README.md](logic/README.md).

## Cuotas de casas de apuestas

Las cuotas entran al sistema de dos formas:

1. **Como feature**: Bayes, Árboles y Transformer reciben la probabilidad sin margen de la cuota de cierre (o la actual, en partidos por jugar).
2. **Como votante**: el modelo `mercado` vota en el ensamble y pesa según su log-loss de validación. Si las casas aciertan más, pesan más.

| Fuente | Clave | Uso | Estado |
|---|---|---|---|
| ESPN (DraftKings / ESPN BET) | no | historial de apertura y cierre + próximos partidos | conectado |
| Kalshi (mercado de predicción, CFTC) | no | precio en vivo de la jornada | conectado (próximos partidos) |
| The Odds API | `ODDS_API_KEY` | moneyline en vivo de varias casas; historial de pago | conectado si hay clave |
| OddsPapi | clave gratis | historial de cuotas gratis en su plan libre | candidato (no conectado) |
| SportsGameOdds | clave | apertura/cierre por casa; historial desde el plan Pro | candidato (no conectado) |

La cuota de cierre incorpora información hasta el inicio del partido; para los próximos partidos se usa la cuota actual. El panel compara el ensamble contra el mercado solo en los partidos que tienen cuota.

## Despliegue (Vercel + GitHub Actions)

- **Vercel** sirve el panel (`site/`) según `vercel.json`, sin build.
- **GitHub Actions** corre los agentes, actualiza `site/data/*.json` y hace commit. Cada commit en `main` redespliega Vercel.
  - `retrain.yml` — **todos los días a las 4:07 a. m. (Bogotá)**: trae los resultados, box scores y cuotas de cierre del día anterior, compara las predicciones previas con lo que pasó (`site/data/track_record.json`) y reentrena los modelos en paralelo con todo el historial.
  - `agents.yml` — 5:17 p. m. (Bogotá): refresca cuotas y predicciones antes de los partidos.
  - Respaldo manual: modifica `.github/run-now` y haz push, o usa **Actions → Reentrenar → Run workflow**.

Configuración (una vez):

1. En Vercel: **Add New → Project → Import `EdwinPuertas/nba-scanner`**. Framework Preset: **Other**. No hay que cambiar nada más: `vercel.json` ya fija el directorio de salida.
2. (Opcional) En GitHub, **Settings → Secrets and variables → Actions**:
   - Secreto `ODDS_API_KEY`: líneas reales de props de [The Odds API](https://the-odds-api.com).
   - Variables `NBA_SEASONS` (`2024-25 2025-26`), `PROP_STAT` (`PTS`), `STATS_SOURCE` (`nba_api`) y `ODDS_MAX_EVENTS` (`5`).
3. **Actions → Reentrenar (diario 4 a. m.) → Run workflow** para la primera corrida. Después corre solo.

**Sobre los datos de la NBA:** la fuente por defecto es `espn`: el calendario y los box scores de la API pública de ESPN, sin API key (probado desde GitHub Actions; cdn.nba.com responde 403 y stats.nba.com no responde). Cada corrida descarga solo los partidos nuevos y guarda el caché en `data/espn_gamelog.csv`. También trae el próximo rival, la localía y los días de descanso de cada equipo. Si falla, el runner prueba `nba_cdn`, `csv_cache` y `synthetic`, y el panel avisa cuál se usó.

## Uso local

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -t .          # 61 tests
python -m agents.runner --source synthetic         # corre los agentes y escribe site/data/
cd site && python -m http.server 8000              # abre http://localhost:8000
python -m rules.cli examples/over-claro.json       # evalúa un prop desde JSON
python pipeline.py backtest --engine ml            # backtest con el motor ML
```

Bot de Telegram (solo librería estándar):

```bash
python pipeline.py snapshot --stat PTS
export TELEGRAM_BOT_TOKEN=...                      # créalo con @BotFather
python -m bot.telegram_bot --snapshot out/snapshot_PTS.json
# /prop LeBron James 25.5 -115 -105 @ BOS b2b
```

## Estructura

```
agents/      orquestador con telemetría (11 agentes)
connectors/  fuentes de datos enchufables
core/        registro de plugins
logic/       reglas FOL editables + modelos entrenados
rules/       motor, config.json, checks/, flags/, CLI
market/      cuotas, margen, equilibrio, Kelly
model/       features sin fuga, proyección de props y winprob/ (4 modelos + ensamble)
backtest/    walk-forward y métricas
bot/         bot de Telegram (stdlib)
data/        lector nba_api, generador sintético
site/        panel de monitoreo (index.html + data/)
examples/    props con el veredicto esperado
tests/       61 tests (fuga, plugins, FOL, modelos, cuotas, corrida completa)
docs/        arquitectura, puntaje, plugins
```

## Cómo leer los resultados

- **Primero el MAE**: si el modelo no le gana al promedio de 10 partidos, no sirve.
- **Luego la calibración**: cuando el modelo dice 60 %, ¿ocurre ~60 % de las veces?
- **El ROI con línea proxy no significa nada**: la casa fija líneas mucho mejores. La rentabilidad solo se mide con líneas reales y, sobre todo, con el **CLV**.

## Licencia

MIT (ver `LICENSE`).
