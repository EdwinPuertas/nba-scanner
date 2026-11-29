# Arquitectura

```
nba_api ──► data/ ──► model/features ──► model/projection ──► rules/scoring ──► veredicto
 (stats)    caché CSV   (sin fuga)        (reglas | ml)          (5 chequeos)      │
                                                                     ▲             ├─► rules/cli
líneas CSV ──────────────────────────────► market/odds ─────────────┘             ├─► backtest/
(opcional)                                  (no-vig, equilibrio, Kelly)            └─► bot/ (Telegram)
```

| Carpeta | Rol | Dependencias |
|---|---|---|
| `rules/` | Puntaje, veredicto, banderas y CLI | ninguna |
| `market/` | Cuotas, margen, equilibrio, Kelly | ninguna |
| `bot/` | Bot de Telegram (long polling) | ninguna |
| `data/` | Lector nba_api + generador sintético | pandas, nba_api |
| `model/` | Features sin fuga y proyección | pandas, numpy, scikit-learn |
| `backtest/` | Walk-forward mensual y métricas | pandas, numpy |
| `examples/` | Entradas con el veredicto esperado | — |
| `tests/` | Ejemplos, mercado, bot y prueba de fuga | — |

## Validación

- **Walk-forward mensual**: para predecir el mes M se entrena solo con partidos anteriores al día 1 de M.
- **Prueba de fuga** (`tests/test_leakage.py`): se alteran todos los resultados futuros y se verifica que las features pasadas no cambien.
- **Métricas**: MAE frente a dos líneas base (promedio de 10 y de temporada), Brier y log-loss de P(OVER), tabla de calibración y ROI por veredicto.
- **CLV**: si el CSV de líneas trae `close_line`, se mide el % de picks que le ganan a la línea de cierre. Es la mejor señal de ventaja real.

## Líneas reales (`--lines`)

No hay una fuente gratuita de líneas históricas de props. El CSV debe tener:

```
date,player_name,stat,line,over_odds,under_odds,open_line,close_line
2025-01-15,LeBron James,PTS,25.5,-115,-105,24.5,25.5
```

`open_line` y `close_line` son opcionales. Ver `examples/lines_template.csv`.

Sin líneas reales se usa una **línea proxy** (`floor(prom_10) + 0.5` a −110). Sirve para medir calibración, **no** rentabilidad: la casa fija líneas mucho mejores que esa.

## Siguientes pasos de investigación

1. **Lesiones y rotación**: un agente LLM que lea reportes de lesiones y noticias y produzca features (titular fuera, restricción de minutos). Es donde suele estar la ventaja real.
2. **Distribución**: binomial negativa en lugar de la normal, para stats de conteo bajo (rebotes, triples).
3. **Más mercados**: REB, AST, PRA y FG3M. El código ya acepta `--stat`.
4. **Pesos aprendidos**: estimar los pesos de las reglas por validación cruzada temporal y compararlos con los fijos.
