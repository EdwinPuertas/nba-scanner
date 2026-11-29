# Cómo se calcula el puntaje

El puntaje no es una caja negra. Son reglas fijas, versionadas en `rules/scoring.py`.

## 1. Proyección (`model/`)

Motor **reglas** (transparente):

```
base = 0.40·prom_5 + 0.35·prom_10 + 0.25·prom_temporada
μ    = base × (0.96 si back-to-back) × (1.01 local | 0.99 visitante) × factor_rival
σ    = a + b·√μ      (a, b se ajustan con residuos fuera de muestra)
```

`factor_rival` = lo que concedió el rival en esa estadística en sus últimos 10 partidos ÷ media de la liga hasta esa fecha (acotado a 0,8–1,2).

Motor **ml**: `HistGradientBoostingRegressor` con las mismas features (`model/features.py`), y la σ se calibra igual.

P(OVER) = P(X > línea) con X ~ Normal(μ, σ).

## 2. Cinco chequeos (100 puntos)

| Chequeo | Máx. | Regla |
|---|---|---|
| Ventaja | 40 | Modelo − probabilidad de equilibrio de la cuota. 0 pp → 0 pts; ≥ 8 pp → 40 pts (lineal) |
| Estabilidad | 20 | CV del stat en los últimos 10 partidos. ≤ 0,20 → 20; ≥ 0,60 → 0 |
| Minutos | 15 | Desviación de minutos en los últimos 10. ≤ 3 → 15; ≥ 8 → 0 |
| Rival | 15 | Factor rival a favor del lado. ±0,08 → 0 o 15 |
| Contexto | 10 | Base 5; back-to-back −3 para OVER (+3 para UNDER); descanso ≥ 3 días ±1; local/visitante ±1 |

La **probabilidad de equilibrio** incluye el margen de la casa (a −110 es 52,38 %). Por eso solo hay valor esperado positivo si el modelo la supera. La probabilidad sin margen se reporta como referencia.

## 3. Veredicto

| Score | Veredicto |
|---|---|
| ≥ 75 | FUERTE |
| 60–74 | VALOR |
| 45–59 | NEUTRO |
| < 45 | EVITAR |

## 4. Banderas que fuerzan el veredicto

| Bandera | Condición | Efecto |
|---|---|---|
| `MUESTRA_INSUFICIENTE` | < 5 partidos previos en la temporada | EVITAR |
| `SIN_VENTAJA` | ventaja ≤ 0 pp | EVITAR |
| `ROL_CAMBIANTE` | minutos prom. 5 < 80 % de prom. 10 | EVITAR |
| `EDGE_SOSPECHOSO` | ventaja > 15 pp | máximo NEUTRO |
| `LINEA_EN_CONTRA` | la línea se movió ≥ 1 punto en contra (apertura → actual) | máximo NEUTRO |

`LINEA_EN_CONTRA` es solo para uso en vivo (línea de apertura → línea actual). El backtest no la usa, porque la línea de cierre no se conoce al momento de apostar y usarla sería fuga.

`EDGE_SOSPECHOSO` existe porque en datos reales una ventaja enorme casi siempre significa que el modelo no sabe algo que el mercado sí sabe (lesión, descanso programado, cambio de rol).

## 5. Tamaño (referencia académica)

Kelly 1/4 con tope del 5 %, solo para FUERTE y VALOR.
