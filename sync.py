#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub Actions 定时同步 Kraken 公共盘口 -> data.json（只读、低流量、无密钥）"""

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HTTP_TIMEOUT = 9
MAX_BYTES = 200_000
PAIRS_URL = "https://api.kraken.com/0/public/AssetPairs?pair=USDTEUR,USDTGBP"
DEPTH_URL = "https://api.kraken.com/0/public/Depth?pair={pair}&count=10"
FX_PRIMARY = "https://api.frankfurter.dev/v1/latest?from=EUR&to=GBP"
FX_FALLBACK = "https://open.er-api.com/v6/latest/EUR"


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; kraken-sync/1.0)"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        raw = r.read(MAX_BYTES + 1)
    return json.loads(raw.decode("utf-8"))


def normal_quote(q):
    return q[1:] if q.startswith("Z") else q


def map_pairs(ap):
    found, meta = {}, {}
    for key, info in ap.items():
        if isinstance(info, dict) and info.get("base") == "USDT" and normal_quote(info.get("quote", "")) in ("EUR", "GBP"):
            q = normal_quote(info["quote"])
            found[q], meta[q] = key, info
    return found, meta


def parse_depth(result, key):
    book = result[key] if key in result else next(iter(result.values()))
    return {
        "asks": [[float(a[0]), float(a[1])] for a in book.get("asks", [])[:10]],
        "bids": [[float(b[0]), float(b[1])] for b in book.get("bids", [])[:10]],
    }


def fetch_fx():
    try:
        d = fetch_json(FX_PRIMARY)
        return {"eur_gbp": float(d["rates"]["GBP"]), "source": "frankfurter.dev", "date": d.get("date")}
    except Exception:
        d = fetch_json(FX_FALLBACK)
        return {"eur_gbp": float(d["rates"]["GBP"]), "source": "open.er-api.com", "date": d.get("time_last_update_utc")}


def main():
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_ap = pool.submit(fetch_json, PAIRS_URL)
        f_de = pool.submit(fetch_json, DEPTH_URL.format(pair="USDTEUR"))
        f_dg = pool.submit(fetch_json, DEPTH_URL.format(pair="USDTGBP"))
        f_fx = pool.submit(fetch_fx)
        ap, de, dg, fx = f_ap.result(), f_de.result(), f_dg.result(), f_fx.result()

    if ap.get("error") or de.get("error") or dg.get("error"):
        raise RuntimeError("Kraken API error")
    found, meta = map_pairs(ap.get("result", {}))
    keys = {"EUR": found["EUR"], "GBP": found["GBP"]}

    def info(cur):
        m = meta[cur]
        tick = float(m["tick_size"]) if m.get("tick_size") else 10 ** (-int(m.get("pair_decimals", 4)))
        return {"key": keys[cur], "wsname": m.get("wsname", f"USDT/{cur}"),
                "tick_size": tick,
                "ordermin": float(m.get("ordermin", 0)) if m.get("ordermin") else None,
                "pair_decimals": int(m.get("pair_decimals", 4))}

    out = {
        "fetched_at": time.time(),
        "elapsed_ms": 0, "bytes": 0, "cached": False, "cache_age_s": 0,
        "pairs": {"EUR": info("EUR"), "GBP": info("GBP")},
        "depth": {
            "EUR": parse_depth(de.get("result", {}), keys["EUR"]),
            "GBP": parse_depth(dg.get("result", {}), keys["GBP"]),
        },
        "fx": fx,
        "notes": [],
        "source": "github-actions",
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("synced", out["fetched_at"], "E", out["depth"]["EUR"]["asks"][0], "G", out["depth"]["GBP"]["asks"][0])


if __name__ == "__main__":
    main()
