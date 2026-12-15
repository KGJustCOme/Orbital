"""Initial ORBITAL strategy library.

Event-driven strategies (crossovers) emit BUY/SELL only on the bar where the
trigger occurs and NEUTRAL otherwise. All of them read only the latest closed
bar and earlier bars of the indicator frame.
"""
from __future__ import annotations

from ..indicators import technical as ta
from ..indicators.analysis import IndicatorFrame
from .base import Evaluation, SignalType, Strategy, classify, cond, register, score_conditions


def _cross_up(a_now, a_prev, b_now, b_prev) -> bool:
    return None not in (a_now, a_prev, b_now, b_prev) and a_prev <= b_prev and a_now > b_now


def _cross_down(a_now, a_prev, b_now, b_prev) -> bool:
    return None not in (a_now, a_prev, b_now, b_prev) and a_prev >= b_prev and a_now < b_now


def _fmt(x, d=2) -> str:
    return "n/a" if x is None else f"{x:.{d}f}"


def _neutral(indicators: dict, why: str) -> Evaluation:
    return Evaluation(SignalType.NEUTRAL, 0.0, [], indicators, why)


@register
class MovingAverageCrossover(Strategy):
    id = "ma_crossover"
    name = "Moving Average Crossover"
    description = ("Fast EMA crossing the slow EMA. Confirmed by long-term trend filter, "
                   "ADX trend strength, MACD histogram and relative volume.")
    default_params = {"fast": 9, "slow": 21, "trend": 200, "adx_min": 20.0, "volume_min": 1.0}

    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        p = self.params
        fast, slow = ta.ema(f.close, int(p["fast"])), ta.ema(f.close, int(p["slow"]))
        trend = ta.ema(f.close, int(p["trend"]))
        price = f.close[-1]
        ind = {"ema_fast": fast[-1], "ema_slow": slow[-1], "ema_trend": trend[-1], "adx": f.v("adx"),
               "macd_hist": f.v("macd_hist"), "volume_ratio": f.v("volume_ratio"), "price": price}
        up = _cross_up(fast[-1], fast[-2], slow[-1], slow[-2])
        down = _cross_down(fast[-1], fast[-2], slow[-1], slow[-2])
        if not (up or down):
            rel = "above" if (fast[-1] or 0) > (slow[-1] or 0) else "below"
            return _neutral(ind, f"No crossover on this bar; fast EMA is {rel} slow EMA.")
        d = 1 if up else -1
        adx, mh, vr = f.v("adx"), f.v("macd_hist"), f.v("volume_ratio")
        conds = [
            cond("EMA crossover", True, 3, f"EMA{p['fast']} crossed {'above' if up else 'below'} EMA{p['slow']}"),
            cond("Long-term trend aligned", trend[-1] is not None and (price > trend[-1]) == up, 1.5,
                 f"price {_fmt(price, 6)} vs EMA{p['trend']} {_fmt(trend[-1], 6)}"),
            cond("Trend strength", adx is not None and adx >= p["adx_min"], 1, f"ADX {_fmt(adx)} (min {p['adx_min']})"),
            cond("MACD histogram agrees", mh is not None and (mh > 0) == up, 1, f"MACD hist {_fmt(mh, 6)}"),
            cond("Volume participation", vr is not None and vr >= p["volume_min"], 1, f"volume {_fmt(vr)}x avg"),
        ]
        s = score_conditions(conds)
        met = ", ".join(c["name"].lower() for c in conds[1:] if c["met"]) or "no confirmations"
        return Evaluation(classify(d, s), s, conds, ind,
                          f"{'Bullish' if up else 'Bearish'} EMA{p['fast']}/EMA{p['slow']} crossover; confirmed by: {met}.")


@register
class RsiMomentum(Strategy):
    id = "rsi_momentum"
    name = "RSI Momentum"
    description = ("RSI crossing its midline signals a momentum shift; exits when RSI loses the midline or "
                   "falls back from overbought. Confirmed by rate-of-change and the medium trend.")
    default_params = {"period": 14, "midline": 50.0, "overbought": 70.0, "oversold": 30.0}

    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        p = self.params
        r = ta.rsi(f.close, int(p["period"]))
        now, prev = r[-1], r[-2]
        roc, ema_slow, price = f.v("roc"), f.v("ema_slow"), f.close[-1]
        ind = {"rsi": now, "rsi_prev": prev, "roc": roc, "ema_slow": ema_slow, "price": price,
               "volume_ratio": f.v("volume_ratio")}
        if now is None or prev is None:
            return _neutral(ind, "RSI not yet defined.")
        mid, ob = p["midline"], p["overbought"]
        up = prev <= mid < now
        down = prev >= mid > now
        ob_exit = prev >= ob > now
        if not (up or down or ob_exit):
            return _neutral(ind, f"RSI {now:.1f}: no midline or overbought cross on this bar.")
        if up:
            conds = [cond("RSI crossed above midline", True, 3, f"RSI {prev:.1f} -> {now:.1f}"),
                     cond("Positive momentum", roc is not None and roc > 0, 1.5, f"ROC {_fmt(roc)}%"),
                     cond("Above medium trend", ema_slow is not None and price > ema_slow, 1, f"EMA50 {_fmt(ema_slow, 6)}"),
                     cond("Not overbought", now < ob, 1, f"RSI below {ob}"),
                     cond("Volume participation", (f.v("volume_ratio") or 0) >= 1.0, 0.5,
                          f"volume {_fmt(f.v('volume_ratio'))}x avg")]
            s = score_conditions(conds)
            return Evaluation(classify(1, s), s, conds, ind, f"RSI momentum turned bullish ({prev:.1f} -> {now:.1f}).")
        why = "lost the midline" if down else f"fell back below overbought {ob}"
        conds = [cond("RSI bearish cross", True, 3, f"RSI {prev:.1f} -> {now:.1f} ({why})"),
                 cond("Negative momentum", roc is not None and roc < 0, 1.5, f"ROC {_fmt(roc)}%"),
                 cond("Below medium trend", ema_slow is not None and price < ema_slow, 1, f"EMA50 {_fmt(ema_slow, 6)}")]
        s = score_conditions(conds)
        return Evaluation(classify(-1, s), s, conds, ind, f"RSI momentum turned bearish: RSI {why}.")


@register
class MacdTrend(Strategy):
    id = "macd_trend"
    name = "MACD Trend Analysis"
    description = ("MACD line crossing its signal line, qualified by the zero line, the 200 EMA trend filter, "
                   "histogram expansion and ADX.")
    default_params = {"fast": 12, "slow": 26, "signal": 9, "adx_min": 18.0}

    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        p = self.params
        line, sig, hist = ta.macd(f.close, int(p["fast"]), int(p["slow"]), int(p["signal"]))
        price, trend, adx = f.close[-1], f.v("ema_trend"), f.v("adx")
        ind = {"macd": line[-1], "macd_signal": sig[-1], "macd_hist": hist[-1], "ema_trend": trend,
               "adx": adx, "price": price}
        up = _cross_up(line[-1], line[-2], sig[-1], sig[-2])
        down = _cross_down(line[-1], line[-2], sig[-1], sig[-2])
        if not (up or down):
            return _neutral(ind, f"No MACD/signal cross; histogram {_fmt(hist[-1], 6)}.")
        d = 1 if up else -1
        expanding = hist[-1] is not None and hist[-3] is not None and abs(hist[-1]) > abs(hist[-3])
        conds = [cond("MACD signal cross", True, 3, f"MACD {_fmt(line[-1], 6)} vs signal {_fmt(sig[-1], 6)}"),
                 cond("Zero-line context", (line[-1] > 0) == up, 1,
                      "MACD on the trend side of zero" if (line[-1] > 0) == up else "counter-trend cross"),
                 cond("Long-term trend aligned", trend is not None and (price > trend) == up, 1.5,
                      f"EMA200 {_fmt(trend, 6)}"),
                 cond("Histogram expanding", expanding, 1, "momentum accelerating" if expanding else "not expanding"),
                 cond("Trend strength", adx is not None and adx >= p["adx_min"], 1, f"ADX {_fmt(adx)}")]
        s = score_conditions(conds)
        return Evaluation(classify(d, s), s, conds, ind,
                          f"MACD crossed {'above' if up else 'below'} its signal line.")


@register
class BollingerBands(Strategy):
    id = "bollinger"
    name = "Bollinger Band Analysis"
    description = ("Mean-reversion: buy when price closes back inside the lower band with RSI weakness; "
                   "sell when it closes back inside from above the upper band. Avoids strong opposing trends.")
    default_params = {"period": 20, "mult": 2.0, "rsi_buy_max": 40.0, "rsi_sell_min": 60.0, "adx_max": 30.0}

    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        p = self.params
        bb = ta.bollinger(f.close, int(p["period"]), float(p["mult"]))
        lo, up = bb["lower"], bb["upper"]
        c, rsi, adx = f.close, f.v("rsi"), f.v("adx")
        ind = {"bb_upper": up[-1], "bb_middle": bb["middle"][-1], "bb_lower": lo[-1],
               "percent_b": bb["percent_b"][-1], "bandwidth": bb["bandwidth"][-1], "rsi": rsi, "adx": adx,
               "price": c[-1]}
        if None in (lo[-1], lo[-2], up[-1], up[-2]):
            return _neutral(ind, "Bands not yet defined.")
        re_entry_low = c[-2] < lo[-2] and c[-1] > lo[-1]
        re_entry_high = c[-2] > up[-2] and c[-1] < up[-1]
        if not (re_entry_low or re_entry_high):
            return _neutral(ind, f"Price inside bands (%B {_fmt(bb['percent_b'][-1])}); no re-entry event.")
        pdi, mdi = f.v("plus_di"), f.v("minus_di")
        if re_entry_low:
            conds = [cond("Close back above lower band", True, 3, f"{c[-2]:.6g} -> {c[-1]:.6g}, band {lo[-1]:.6g}"),
                     cond("RSI weakness", rsi is not None and rsi <= p["rsi_buy_max"], 1.5, f"RSI {_fmt(rsi)}"),
                     cond("No strong downtrend", adx is None or adx < p["adx_max"] or (pdi or 0) > (mdi or 0), 1.5,
                          f"ADX {_fmt(adx)}"),
                     cond("Bullish bar", c[-1] > f.candles[-1].open, 1, "close above open")]
            s = score_conditions(conds)
            return Evaluation(classify(1, s), s, conds, ind, "Price re-entered the bands from below (mean-reversion buy).")
        conds = [cond("Close back below upper band", True, 3, f"{c[-2]:.6g} -> {c[-1]:.6g}, band {up[-1]:.6g}"),
                 cond("RSI strength", rsi is not None and rsi >= p["rsi_sell_min"], 1.5, f"RSI {_fmt(rsi)}"),
                 cond("No strong uptrend", adx is None or adx < p["adx_max"] or (mdi or 0) > (pdi or 0), 1.5,
                      f"ADX {_fmt(adx)}"),
                 cond("Bearish bar", c[-1] < f.candles[-1].open, 1, "close below open")]
        s = score_conditions(conds)
        return Evaluation(classify(-1, s), s, conds, ind, "Price re-entered the bands from above (mean-reversion sell).")


@register
class MultiIndicatorConfirmation(Strategy):
    id = "multi_confirmation"
    name = "Multi-indicator Confirmation"
    description = ("Weighted vote across trend (EMA alignment, ADX/DI), momentum (RSI, MACD, ROC), "
                   "Bollinger position and volume. Signals only when one side clearly dominates.")
    default_params = {"threshold": 70.0, "min_margin": 30.0}

    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        p = self.params
        price = f.close[-1]
        v = f.v
        ind = {k: v(k) for k in ("ema_mid", "ema_slow", "ema_trend", "rsi", "macd_hist", "roc", "bb_percent_b",
                                 "adx", "plus_di", "minus_di", "volume_ratio")}
        ind["price"] = price
        checks = [  # (name, bullish?, bearish?, weight, detail)
            ("EMA alignment", _gt(price, v("ema_mid")) and _gt(v("ema_mid"), v("ema_slow")),
             _lt(price, v("ema_mid")) and _lt(v("ema_mid"), v("ema_slow")), 2, "price / EMA21 / EMA50"),
            ("Long-term trend", _gt(price, v("ema_trend")), _lt(price, v("ema_trend")), 1.5, "price vs EMA200"),
            ("Directional index", _gt(v("plus_di"), v("minus_di")), _gt(v("minus_di"), v("plus_di")), 1, "+DI vs -DI"),
            ("RSI regime", v("rsi") is not None and 50 < v("rsi") < 72, v("rsi") is not None and 28 < v("rsi") < 50,
             1.5, f"RSI {_fmt(v('rsi'))}"),
            ("MACD histogram", _gt(v("macd_hist"), 0), _lt(v("macd_hist"), 0), 1.5, f"{_fmt(v('macd_hist'), 6)}"),
            ("MACD rising", _gt(v("macd_hist"), v("macd_hist", 1)), _lt(v("macd_hist"), v("macd_hist", 1)), 1,
             "histogram slope"),
            ("Momentum (ROC)", _gt(v("roc"), 0), _lt(v("roc"), 0), 1, f"ROC {_fmt(v('roc'))}%"),
            ("Bollinger position", v("bb_percent_b") is not None and 0.5 < v("bb_percent_b") < 1.0,
             v("bb_percent_b") is not None and 0.0 < v("bb_percent_b") < 0.5, 0.5, f"%B {_fmt(v('bb_percent_b'))}"),
        ]
        total = sum(w for *_, w, _ in checks)
        bull = 100 * sum(w for _, b, _, w, _ in checks if b) / total
        bear = 100 * sum(w for _, _, s, w, _ in checks if s) / total
        vol_ok = (v("volume_ratio") or 0) >= 0.8
        ind.update({"bull_score": round(bull, 1), "bear_score": round(bear, 1)})
        if bull >= p["threshold"] and bull - bear >= p["min_margin"] and vol_ok:
            d, s = 1, bull
        elif bear >= p["threshold"] and bear - bull >= p["min_margin"] and vol_ok:
            d, s = -1, bear
        else:
            return _neutral(ind, f"No dominant consensus: bullish {bull:.0f} / bearish {bear:.0f}"
                                 f"{'' if vol_ok else ', volume too low'}.")
        conds = [cond(n, b if d > 0 else s_, w, det) for n, b, s_, w, det in checks]
        conds.append(cond("Volume adequate", vol_ok, 0, f"volume {_fmt(v('volume_ratio'))}x avg"))
        return Evaluation(classify(d, s, strong_at=85), round(s, 1), conds, ind,
                          f"{'Bullish' if d > 0 else 'Bearish'} consensus: bullish {bull:.0f} vs bearish {bear:.0f}.")


def _gt(a, b) -> bool:
    return a is not None and b is not None and a > b


def _lt(a, b) -> bool:
    return a is not None and b is not None and a < b
