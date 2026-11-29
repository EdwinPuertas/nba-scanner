"""CLI del motor de reglas.

Uso:
    python -m rules.cli examples/over-claro.json
    python -m rules.cli examples/over-claro.json --json
"""
from __future__ import annotations

import argparse
import json
import sys

from rules.scoring import score_prop


def format_report(r: dict) -> str:
    lines = [
        f"{r['player']} — {r['stat']} {r['side']} {r['line']}",
        f"Veredicto: {r['verdict']}  (score {r['score']}/100)",
        f"Modelo {r['p_model']:.1%} · mercado sin margen {r['p_market_novig']:.1%} · equilibrio {r['p_breakeven']:.1%}  →  ventaja {r['edge_pp']:+.1f} pp",
        "",
    ]
    for c in r["checks"]:
        lines.append(f"  {c['check']:<12} {c['points']:>5.1f}/{c['max']:<3}  {c['detail']}")
    if r["flags"]:
        lines.append("")
        lines.append("Banderas: " + ", ".join(r["flags"]))
    if r["kelly_quarter_pct"]:
        lines.append(f"Kelly 1/4 (referencia académica): {r['kelly_quarter_pct']}% del bankroll")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Evalúa un prop de NBA con reglas fijas")
    ap.add_argument("file", help="JSON con el prop")
    ap.add_argument("--json", action="store_true", help="salida en JSON")
    args = ap.parse_args(argv)
    with open(args.file, encoding="utf-8") as f:
        prop = json.load(f)
    r = score_prop(prop)
    print(json.dumps(r, ensure_ascii=False, indent=2) if args.json else format_report(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
