"""Configurable 100-point trade-quality score. Every component is explained; missing evidence scores zero.

The weights are initial hypotheses, not validated predictive factors.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .models import MarketSnapshot, NewsEvent, NewsSource


def stop_distance_pct(cfg: Dict[str, Any], snap: Optional[MarketSnapshot]) -> float:
    base = float(cfg["default_stop_pct"])
    if snap and snap.volatility_20d:
        base = max(base, 1.5 * snap.volatility_20d)
    return min(base, 10.0)


def score_trade(ev: NewsEvent, src: NewsSource, analysis: Optional[Dict[str, Any]], snap: Optional[MarketSnapshot],
                cfg: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    w = cfg["score_weights"]
    comp: Dict[str, Dict[str, Any]] = {}

    # 1. Source credibility (learned, versioned), small bonus for independent corroboration
    cred = src.credibility or 0.0
    corroborated = ev.verification_status == "corroborated"
    v = min(1.0, cred + (0.05 if corroborated else 0.0))
    comp["source_credibility"] = {"value": v, "evidence": f"{src.name} learned credibility {cred:.2f}"
                                  + ("; corroborated by an independent source" if corroborated else "; single source")}

    # 2. Materiality (Gemini, bounded 0-1)
    if analysis and analysis.get("materiality") is not None:
        comp["materiality"] = {"value": float(analysis["materiality"]),
                               "evidence": f"analysis materiality {analysis['materiality']:.2f}: {analysis.get('expected_financial_impact', '')[:160]}"}
    else:
        comp["materiality"] = {"value": 0.0, "evidence": "no analysis available"}

    # 3. Novelty (Gemini), zero if this is a duplicate report
    if ev.duplicate_status == "duplicate":
        comp["novelty"] = {"value": 0.0, "evidence": "duplicate of an earlier report"}
    elif analysis and analysis.get("novelty") is not None:
        comp["novelty"] = {"value": float(analysis["novelty"]), "evidence": f"analysis novelty {analysis['novelty']:.2f}"}
    else:
        comp["novelty"] = {"value": 0.0, "evidence": "no analysis available"}

    # 4. Market confirmation (deterministic, from Alpaca data)
    if snap and snap.change_pct is not None:
        parts, val = [], 0.0
        ch = snap.change_pct
        if 0 < ch <= 5:
            val += 0.4; parts.append(f"price up {ch:.2f}% (confirming, not extended)")
        elif 5 < ch <= 8:
            val += 0.2; parts.append(f"price up {ch:.2f}% (partly extended)")
        elif ch > 8:
            val += 0.05; parts.append(f"price up {ch:.2f}% (extended; chase risk)")
        else:
            parts.append(f"price change {ch:.2f}% does not confirm")
        rv = snap.relative_volume
        if rv is not None:
            if rv >= 1.5:
                val += 0.4; parts.append(f"relative volume {rv:.2f}x")
            elif rv >= 1.0:
                val += 0.2; parts.append(f"relative volume {rv:.2f}x")
            else:
                parts.append(f"relative volume {rv:.2f}x (weak)")
        else:
            parts.append("relative volume unavailable")
        if snap.trend_5d_pct is not None and snap.trend_5d_pct > 0:
            val += 0.2; parts.append(f"5-day trend +{snap.trend_5d_pct:.2f}%")
        pil = float(analysis.get("priced_in_likelihood", 0)) if analysis else 0.0
        if pil > 0:
            val *= (1 - 0.5 * pil); parts.append(f"discounted for priced-in likelihood {pil:.2f}")
        comp["market_confirmation"] = {"value": round(min(val, 1.0), 4), "evidence": "; ".join(parts)}
    else:
        comp["market_confirmation"] = {"value": 0.0, "evidence": "market data unavailable"}

    # 5. Risk/reward
    stop = stop_distance_pct(cfg, snap)
    if analysis and analysis.get("expected_direction") == "up" and float(analysis.get("expected_move_pct") or 0) > 0:
        rr = float(analysis["expected_move_pct"]) / stop
        comp["risk_reward"] = {"value": round(min(rr / 2.0, 1.0), 4),
                               "evidence": f"expected move {analysis['expected_move_pct']:.2f}% vs stop {stop:.2f}% => R/R {rr:.2f}"}
    else:
        comp["risk_reward"] = {"value": 0.0, "evidence": "no positive expected move from analysis"}

    # 6. Freshness
    if ev.published_at:
        pub = ev.published_at if ev.published_at.tzinfo else ev.published_at.replace(tzinfo=timezone.utc)
        age_h = (now - pub).total_seconds() / 3600
        f = 1.0 if age_h <= 1 else 0.8 if age_h <= 4 else 0.6 if age_h <= 8 else 0.3 if age_h <= float(cfg["max_news_age_hours"]) else 0.0
        comp["freshness"] = {"value": f, "evidence": f"published {age_h:.1f}h before scoring"}
    else:
        comp["freshness"] = {"value": 0.0, "evidence": "publication time unknown"}

    total = 0.0
    for k, c in comp.items():
        c["weight"] = float(w.get(k, 0))
        c["points"] = round(c["value"] * c["weight"], 2)
        total += c["points"]
    return {"total": round(total, 2), "components": comp, "weights": dict(w), "stop_pct": stop}
