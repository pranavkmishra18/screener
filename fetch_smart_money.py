import json
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from collections import defaultdict
import requests
import yfinance as yf

# REQUIRED BY SEC EDGAR: Replace with your own email
import os
SEC_HEADERS = {
    "User-Agent": f"GlobalScreenerBot {os.environ.get('SEC_EMAIL', 'contact@pranavkmishra.com')}",
    "Accept-Encoding": "gzip, deflate",
}

# Top 10 US Funds & Billionaires (Name, Type, SEC CIK)
US_GIANTS = [
    ("Warren Buffett (Berkshire)", "Billionaire", "0001067983"),
    ("BlackRock", "Top Fund", "0001364742"),
    ("Vanguard Group", "Top Fund", "0000102909"),
    ("State Street", "Top Fund", "0000093751"),
    ("Ray Dalio (Bridgewater)", "Hedge Fund", "0001350694"),
    ("Ken Griffin (Citadel)", "Hedge Fund", "0001423053"),
    ("Bill Ackman (Pershing Sq)", "Billionaire", "0001336528"),
    ("Stanley Druckenmiller", "Billionaire", "0001536411"),
    ("Michael Burry (Scion)", "Billionaire", "0001649339"),
    ("David Tepper (Appaloosa)", "Billionaire", "0001656456"),
]

US_SECTORS = {
    "XLK": "Technology", "XLF": "Financials", "XLV": "Healthcare",
    "XLE": "Energy", "XLI": "Industrials", "XLY": "Consumer Disc.",
    "XLP": "Consumer Staples", "XLU": "Utilities", "XLRE": "Real Estate",
    "XLB": "Materials", "XLC": "Comm. Services",
}

INDIA_SECTORS = {
    "^NSEBANK": "Banking", "^CNXIT": "IT", "^CNXPHARMA": "Pharma",
    "^CNXAUTO": "Auto", "^CNXFMCG": "FMCG", "^CNXMETAL": "Metals",
    "^CNXENERGY": "Energy", "^CNXREALTY": "Realty", "^CNXINFRA": "Infra",
}

INDIA_WATCHLIST_KEYWORDS = [
    "SBI", "HDFC", "ICICI", "NIPPON", "KOTAK", "AXIS", "UTI", "ADITYA BIRLA",
    "MIRAE", "QUANT", "DSP", "TATA MUTUAL", "GOLDMAN", "MORGAN STANLEY",
    "BLACKROCK", "VANGUARD", "CITIGROUP", "BOFA", "SOCIETE GENERALE",
    "JHUNJHUNWALA", "KACHOLIA", "VIJAY KEDIA", "MUKUL AGRAWAL",
    "DOLLY KHANNA", "RADHAKISHAN DAMANI", "SUNIL SINGHANIA", "ABAKKUS"
]


def get_sector_wind(sector_map, benchmark_ticker):
    results = []
    try:
        bench_hist = yf.Ticker(benchmark_ticker).history(period="4mo", interval="1d", auto_adjust=True)
        bench = bench_hist["Close"].dropna() if not bench_hist.empty else []
        bench_1m = ((float(bench.iloc[-1]) / float(bench.iloc[-22])) - 1) * 100 if len(bench) >= 22 else 0.0

        for sym, name in sector_map.items():
            try:
                hist = yf.Ticker(sym).history(period="4mo", interval="1d", auto_adjust=True)
                if hist.empty or "Close" not in hist:
                    continue
                s = hist["Close"].dropna()
                if len(s) < 22:
                    continue
                latest = float(s.iloc[-1])
                ret_1m = ((latest / float(s.iloc[-22])) - 1) * 100
                ret_3m = ((latest / float(s.iloc[-64])) - 1) * 100 if len(s) >= 64 else ret_1m
                rel_1m = ret_1m - bench_1m

                if ret_1m > 2 and rel_1m > 0.5:
                    stance = "BULLISH"
                elif ret_1m < -2 and rel_1m < -0.5:
                    stance = "BEARISH"
                else:
                    stance = "NEUTRAL"

                results.append({
                    "symbol": sym,
                    "sector": name,
                    "ret_1m": round(ret_1m, 2),
                    "ret_3m": round(ret_3m, 2),
                    "rel_vs_bench": round(rel_1m, 2),
                    "stance": stance,
                })
            except Exception as e:
                print(f"Sector ticker error ({sym}): {e}")
        results.sort(key=lambda x: x["rel_vs_bench"], reverse=True)
    except Exception as e:
        print(f"Sector fetch error ({benchmark_ticker}): {e}")
    return results


def fetch_13f_holdings(cik, accession):
    acc_no_dash = accession.replace("-", "")
    cik_int = str(int(cik))
    idx_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_no_dash}/index.json"
    time.sleep(0.15)
    r = requests.get(idx_url, headers=SEC_HEADERS, timeout=20)
    if r.status_code != 200:
        return {}

    items = r.json().get("directory", {}).get("item", [])
    xml_file = None
    for it in items:
        name = it.get("name", "").lower()
        if name.endswith(".xml") and "primary" not in name and "xsl" not in name:
            xml_file = it["name"]
            break
    if not xml_file:
        return {}

    xml_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_no_dash}/{xml_file}"
    time.sleep(0.15)
    xr = requests.get(xml_url, headers=SEC_HEADERS, timeout=30)
    if xr.status_code != 200:
        return {}

    holdings = defaultdict(lambda: {"name": "", "value_k": 0.0, "shares": 0})
    try:
        root = ET.fromstring(xr.content)
        for elem in root.iter():
            if elem.tag.endswith("infoTable"):
                issuer, cusip, val, shrs, put_call = "", "", 0.0, 0, ""
                for child in elem:
                    tag = child.tag.split("}")[-1]
                    if tag == "nameOfIssuer":
                        issuer = (child.text or "").strip().upper()
                    elif tag == "cusip":
                        cusip = (child.text or "").strip().upper()
                    elif tag == "value":
                        val = float(child.text or 0)
                    elif tag == "putCall":
                        put_call = (child.text or "").strip().upper()
                    elif tag == "shrsOrPrnAmt":
                        for sub in child:
                            if sub.tag.endswith("sshPrnamt"):
                                shrs = int(float(sub.text or 0))
                if put_call or not cusip:
                    continue
                holdings[cusip]["name"] = issuer
                holdings[cusip]["value_k"] += val
                holdings[cusip]["shares"] += shrs
    except Exception as e:
        print(f"XML parse error for CIK {cik}: {e}")
    return holdings


def get_us_smart_money():
    funds_output = []
    consensus_buy = defaultdict(lambda: {"name": "", "count": 0, "funds": [], "net_val_m": 0.0})
    consensus_sell = defaultdict(lambda: {"name": "", "count": 0, "funds": [], "net_val_m": 0.0})

    for fund_name, category, cik in US_GIANTS:
        try:
            sub_url = f"https://data.sec.gov/submissions/CIK{cik}.json"
            time.sleep(0.15)
            res = requests.get(sub_url, headers=SEC_HEADERS, timeout=20)
            if res.status_code != 200:
                continue
            recent = res.json()["filings"]["recent"]
            filings = [
                (recent["accessionNumber"][i], recent["filingDate"][i])
                for i, f in enumerate(recent["form"])
                if f == "13F-HR"
            ]
            if len(filings) < 2:
                continue

            curr_acc, curr_date = filings[0]
            prev_acc, _ = filings[1]

            curr = fetch_13f_holdings(cik, curr_acc)
            prev = fetch_13f_holdings(cik, prev_acc)
            if not curr or not prev:
                continue

            sample_vals = [v["value_k"] for v in curr.values() if v["value_k"] > 0]
            is_dollars = (sum(sample_vals) / max(len(sample_vals), 1)) > 5_000_000
            divisor = 1_000_000.0 if is_dollars else 1_000.0

            buys, sells = [], []
            all_cusips = set(curr.keys()) | set(prev.keys())

            for c in all_cusips:
                c_sh = curr[c]["shares"] if c in curr else 0
                p_sh = prev[c]["shares"] if c in prev else 0
                c_val_m = (curr[c]["value_k"] / divisor) if c in curr else 0.0
                p_val_m = (prev[c]["value_k"] / divisor) if c in prev else 0.0
                issuer = curr[c]["name"] if c in curr else prev[c]["name"]

                diff_sh = c_sh - p_sh
                diff_val_m = c_val_m - p_val_m

                if p_sh == 0 and c_sh > 0 and c_val_m >= 5:
                    action = "NEW BUY"
                    pct_chg = 100.0
                elif c_sh == 0 and p_sh > 0 and p_val_m >= 5:
                    action = "EXITED"
                    pct_chg = -100.0
                elif p_sh > 0:
                    pct_chg = ((c_sh - p_sh) / p_sh) * 100
                    if pct_chg >= 10 and diff_val_m >= 5:
                        action = "ADDED"
                    elif pct_chg <= -10 and diff_val_m <= -5:
                        action = "REDUCED"
                    else:
                        continue
                else:
                    continue

                entry = {
                    "issuer": issuer,
                    "action": action,
                    "pct_change": round(pct_chg, 1),
                    "val_change_m": round(diff_val_m, 1),
                    "curr_val_m": round(c_val_m, 1),
                }

                if diff_sh > 0:
                    buys.append(entry)
                    consensus_buy[c]["name"] = issuer
                    consensus_buy[c]["count"] += 1
                    consensus_buy[c]["funds"].append(fund_name.split(" (")[0])
                    consensus_buy[c]["net_val_m"] += diff_val_m
                else:
                    sells.append(entry)
                    consensus_sell[c]["name"] = issuer
                    consensus_sell[c]["count"] += 1
                    consensus_sell[c]["funds"].append(fund_name.split(" (")[0])
                    consensus_sell[c]["net_val_m"] += abs(diff_val_m)

            buys.sort(key=lambda x: x["val_change_m"], reverse=True)
            sells.sort(key=lambda x: x["val_change_m"])

            funds_output.append({
                "fund": fund_name,
                "category": category,
                "filing_date": curr_date,
                "top_buys": buys[:5],
                "top_sells": sells[:5],
            })
        except Exception as e:
            print(f"Error processing {fund_name}: {e}")

    top_consensus_buys = sorted(
        [
            {
                "issuer": v["name"],
                "fund_count": v["count"],
                "funds": v["funds"],
                "total_added_m": round(v["net_val_m"], 1),
            }
            for v in consensus_buy.values() if v["count"] >= 2
        ],
        key=lambda x: (x["fund_count"], x["total_added_m"]),
        reverse=True,
    )[:15]

    top_consensus_sells = sorted(
        [
            {
                "issuer": v["name"],
                "fund_count": v["count"],
                "funds": v["funds"],
                "total_sold_m": round(v["net_val_m"], 1),
            }
            for v in consensus_sell.values() if v["count"] >= 2
        ],
        key=lambda x: (x["fund_count"], x["total_sold_m"]),
        reverse=True,
    )[:15]

    return {
        "funds": funds_output,
        "consensus_buys": top_consensus_buys,
        "consensus_sells": top_consensus_sells,
    }


def get_india_smart_money():
    output = {"fii_dii": [], "large_deals": [], "status": "ok"}
    session = requests.Session()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.nseindia.com/",
    }
    try:
        session.get("https://www.nseindia.com", headers=headers, timeout=15)
        time.sleep(1)

        r_fii = session.get("https://www.nseindia.com/api/fiidiiTradeReact", headers=headers, timeout=15)
        if r_fii.status_code == 200:
            for row in r_fii.json():
                output["fii_dii"].append({
                    "category": row.get("category", ""),
                    "date": row.get("date", ""),
                    "buy_cr": float(row.get("buyValue", 0)),
                    "sell_cr": float(row.get("sellValue", 0)),
                    "net_cr": float(row.get("netValue", 0)),
                })

        r_deals = session.get("https://www.nseindia.com/api/snapshot-capital-market-largedeal", headers=headers, timeout=15)
        if r_deals.status_code == 200:
            data = r_deals.json()
            raw_deals = data.get("BULK_DEALS_DATA", []) + data.get("BLOCK_DEALS_DATA", [])
            parsed = []
            for d in raw_deals:
                client = str(d.get("clientName", "")).upper()
                qty = float(d.get("qty", 0) or 0)
                price = float(d.get("watp", 0) or 0)
                val_cr = (qty * price) / 1e7
                is_whale = any(k in client for k in INDIA_WATCHLIST_KEYWORDS)
                parsed.append({
                    "date": d.get("date", ""),
                    "symbol": d.get("symbol", ""),
                    "client": client.title(),
                    "action": str(d.get("buySell", "")).upper(),
                    "price": round(price, 2),
                    "val_cr": round(val_cr, 2),
                    "is_whale": is_whale,
                })
            parsed.sort(key=lambda x: (x["is_whale"], x["val_cr"]), reverse=True)
            output["large_deals"] = parsed[:30]
        else:
            output["status"] = f"NSE HTTP {r_deals.status_code} (cloud IP throttled)"
    except Exception as e:
        output["status"] = f"NSE unavailable from runner ({type(e).__name__})"
    return output


def main():
    print("Fetching Sector Wind (US & India)...")
    us_sectors = get_sector_wind(US_SECTORS, "SPY")
    in_sectors = get_sector_wind(INDIA_SECTORS, "^NSEI")

    print("Fetching US Top 10 Funds & Billionaires (SEC 13F)...")
    us_smart = get_us_smart_money()

    print("Fetching India FII/DII & Bulk/Block Deals...")
    in_smart = get_india_smart_money()

    payload = {
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "us_sector_wind": us_sectors,
        "india_sector_wind": in_sectors,
        "us_smart_money": us_smart,
        "india_smart_money": in_smart,
    }

    with open("smart_money.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print("Saved smart_money.json successfully.")


if __name__ == "__main__":
    main()
