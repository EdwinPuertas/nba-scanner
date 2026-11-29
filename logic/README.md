# Capa lógica: modelos entrenados + reglas en FOL

Esta carpeta es la "capa lógica" del sistema de probabilidad de victoria:

```
logic/
├── rules.fol                    ← reglas en lógica de primer orden (edítalas aquí)
├── fol.py                       ← parser y evaluador de las reglas
└── models/                      ← modelos entrenados (los actualiza GitHub Actions)
    ├── bayes.pkl                  Naive Bayes calibrado
    ├── markov.pkl                 cadena de Markov de orden 3
    ├── markov_transitions.json    tabla P(ganar | forma, localía), legible
    ├── arboles.pkl                gradient boosting de árboles
    ├── transformer.pt             pesos del Transformer (PyTorch)
    └── model_card.json            métricas de validación, pesos del ensamble, fecha
```

## Cómo se decide la probabilidad de un partido

1. **Cuatro modelos** dan P(gana el local), entrenados **en paralelo** con el historial de ESPN (3 temporadas):
   Bayes, Markov, Árboles y Transformer. Bayes, Árboles y Transformer reciben además la **cuota de cierre** de la casa de apuestas como feature.
   Un quinto votante, **mercado**, es la probabilidad sin margen de esa cuota; pesa según qué tanto acertó en la validación.
2. **Ensamble con votación**:
   - *Voto suave*: promedio ponderado; cada modelo pesa según su log-loss en validación (el mejor pesa más).
   - *Voto duro*: cuántos modelos eligen a cada equipo (por ejemplo, 3 de 4 por el local).
3. **Reglas FOL** (este archivo `rules.fol`) ajustan la probabilidad con contexto, agregan banderas y fijan el veredicto.

## Sintaxis de las reglas

```
regla <nombre>:
  ∀ p, e: <fórmula> → <acción>, <acción>
```

- `p` recorre los partidos de la jornada; `e` recorre los dos equipos de `p`.
- Si solo escribes `∀ p:`, la regla se evalúa una vez por partido.
- Las reglas se aplican **en orden**; cada una ve lo que dejaron las anteriores.
- Comentarios con `#`. Para desactivar una regla, comenta todas sus líneas.

| Símbolo | Alternativas ASCII / español |
|---|---|
| `∀` | `forall`, `para_todo` |
| `∧` | `&`, `y`, `and` |
| `∨` | `\|`, `o`, `or` |
| `¬` | `!`, `no`, `not` |
| `→` | `->`, `=>` |
| `≥ ≤ ≠` | `>= <= !=` |

### Predicados (verdadero o falso)

| Predicado | Significado |
|---|---|
| `Local(e, p)` | e es el local de p |
| `Visitante(e, p)` | e es el visitante de p |
| `BackToBack(e, p)` | e jugó ayer |
| `Favorito(e, p)` | el ensamble le da más de 50 % a e |
| `EnRacha(e, p)` | e lleva 3 o más victorias seguidas |
| `EnCaida(e, p)` | e lleva 3 o más derrotas seguidas |
| `Lesionado(e, p)` | e tiene una baja importante en el reporte de lesiones |
| `ConCuota(p)` | p tiene cuota de una casa de apuestas |

### Funciones (devuelven un valor)

| Función | Valor |
|---|---|
| `Prob(e, p)` | probabilidad (ya ajustada) de que gane e |
| `ProbModelo(e, p, m)` | probabilidad que da el modelo m (`bayes`, `markov`, `arboles`, `transformer`, `mercado`) |
| `Mercado(e, p)` | probabilidad sin margen de la casa de apuestas para e |
| `DifMercado(e, p)` | Prob(e, p) menos la del mercado (positivo = el sistema ve más que la casa) |
| `Votos(e, p)` | cuántos modelos eligen a e |
| `Modelos(p)` | cuántos modelos votaron |
| `Desacuerdo(p)` | máximo − mínimo de P(local) entre modelos |
| `Elo(e, p)`, `DifElo(e, p)` | Elo previo al partido y diferencia con el rival |
| `Descanso(e, p)` | días desde su último partido |
| `Racha(e, p)` | racha actual (+ victorias / − derrotas) |
| `Forma(e, p)` | % de victorias en los últimos 10 |
| `Rival(e, p)` | el otro equipo de p (se puede anidar: `Forma(Rival(e, p), p)`) |

### Acciones

| Acción | Efecto |
|---|---|
| `ajustar(e, p, x)` | suma x a la probabilidad de e y la resta al rival (recorta a 2–98 %) |
| `bandera(p, "TEXTO")` | agrega un aviso visible en el panel |
| `veredicto(p, "TEXTO")` | fija la etiqueta del partido; si varias disparan, gana la última |

## Ejemplos

```
# El local que viene de 3 derrotas pierde 2 puntos porcentuales
regla local_en_caida:
  ∀ p, e: Local(e, p) ∧ EnCaida(e, p) → ajustar(e, p, -0.02)

# Si el Transformer contradice al resto, avisar
regla transformer_disiente:
  ∀ p, e: Favorito(e, p) ∧ ProbModelo(e, p, transformer) < 0.5 → bandera(p, "TRANSFORMER DISIENTE")

# Mucho mejor Elo y mejor forma: favorito claro
regla dominante:
  ∀ p, e: DifElo(e, p) > 120 ∧ Forma(e, p) > Forma(Rival(e, p), p) → veredicto(p, "FAVORITO CLARO")
```

## Validar antes de subir

```bash
python -c "from logic.fol import load; print([r.name for r in load('logic/rules.fol')])"
python -m unittest tests.test_fol -v
```

Si una regla tiene un error, el mensaje indica la línea y qué se esperaba. En GitHub Actions, una regla inválida no detiene la corrida: el agente "logica" queda en error y el panel lo muestra.

## Advertencia metodológica

Los ajustes de las reglas son decisiones humanas: no se validan solos. Si agregas un ajuste, compara el log-loss del ensamble con y sin la regla en el backtest antes de dejarlo.
