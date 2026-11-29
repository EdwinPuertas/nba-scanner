# Capa de lógica y reglas enchufable

Hay tres tipos de plugins, cada uno con su registro en `core/registry.py`:

| Tipo | Carpeta | Registro | Se activa en |
|---|---|---|---|
| Chequeo (suma puntos) | `rules/checks/` | `@CHECKS.register("nombre")` | `rules/config.json → checks` |
| Bandera (fuerza o limita el veredicto) | `rules/flags/` | `@FLAGS.register("NOMBRE")` | `rules/config.json → flags` |
| Conector (fuente de datos) | `connectors/` | `@CONNECTORS.register("nombre", kind=...)` | variables de entorno / el agente que lo usa |

Cualquier archivo nuevo en esas carpetas se carga solo (`autodiscover`). No hay que tocar el motor.

## Agregar un chequeo

`rules/checks/tendencia.py`:

```python
from core.registry import CHECKS


@CHECKS.register("tendencia", description="Racha reciente frente al promedio de temporada")
def tendencia(ctx, params):
    r = ctx["prop"].get("recent", {})
    l5 = r.get("stat_mean_l5")
    season = r.get("stat_mean_season")
    if not l5 or not season:
        return 0.5, "sin datos de tendencia"
    delta = ctx["sign"] * (l5 - season) / season        # a favor del lado elegido
    frac = max(0.0, min(1.0, 0.5 + delta / (2 * params["range"])))
    return frac, f"prom. 5 vs temporada {delta:+.0%}"
```

`rules/config.json`:

```json
"tendencia": {"enabled": true, "weight": 10, "params": {"range": 0.15}}
```

El puntaje se normaliza solo: `100 × Σ(fracción × peso) / Σ(pesos activos)`.

### Qué trae `ctx`

| Clave | Contenido |
|---|---|
| `prop` | El prop completo (`projection`, `recent`, `context`, `market`, `injury`…) |
| `side`, `sign` | `OVER`/`UNDER` y `+1`/`-1` |
| `mu`, `sd`, `line` | Proyección y línea |
| `p_side`, `p_breakeven`, `p_market_novig`, `edge` | Probabilidades y ventaja en pp |
| `odds`, `margin` | Cuota del lado elegido y margen de la casa |

## Agregar una bandera

`rules/flags/minutos_bajos.py`:

```python
from core.registry import FLAGS


@FLAGS.register("MINUTOS_BAJOS", description="Juega muy pocos minutos")
def minutos_bajos(ctx, params):
    return float(ctx["prop"].get("recent", {}).get("min_mean_l10", 99)) < params["min"]
```

```json
"MINUTOS_BAJOS": {"enabled": true, "action": "force", "verdict": "EVITAR", "params": {"min": 18}}
```

`action`: `force` fija el veredicto; `cap` lo limita como máximo. Un `force` a EVITAR siempre gana.

## Agregar un conector

`connectors/espn_injuries.py`:

```python
from connectors.base import Connector
from core.registry import CONNECTORS


@CONNECTORS.register("espn_injuries", kind="injuries", description="Lesiones desde ...")
class EspnInjuries(Connector):
    requires_env = []              # p. ej. ["MI_API_KEY"]

    def fetch(self, **kw):
        # devolver [{player_name, team, status, note}, ...]
        ...
```

Aparece solo en el panel de monitoreo (tabla de conectores) con su `health()`. Para que un agente lo use, cámbialo en `agents/runner.py` (por ejemplo, en `agent_lesiones`).

## Conectores incluidos

| Nombre | Tipo | Requiere |
|---|---|---|
| `espn` | stats | nada: API pública de ESPN; caché incremental en `data/espn_gamelog.csv` (fuente por defecto, funciona desde GitHub Actions) |
| `nba_cdn` | stats | nada, pero cdn.nba.com responde 403 desde GitHub Actions |
| `nba_api` | stats | `pip install nba_api`; stats.nba.com suele bloquear IPs de la nube |
| `csv_cache` | stats | `data/gamelog.csv` versionado (`python pipeline.py export-cache --seasons ...`) |
| `synthetic` | stats | nada |
| `odds_api` | odds | secreto `ODDS_API_KEY` (The Odds API; cada evento gasta créditos) |
| `lines_csv` | odds | `LINES_CSV` con la ruta del archivo |
| `injuries_file` | injuries | `data/injuries.json` (o `INJURIES_FILE`) |

## Validar

```bash
python -c "from rules.engine import load_config, validate_config; print(validate_config(load_config()) or 'ok')"
python -m unittest tests.test_plugins -v
```
