#!/usr/bin/env python3
"""Builds daily.json for Hindsight Daily: 4 of the last session's biggest US stock movers
that had real headlines, with 5-minute candles (pre-market to after-hours) and redacted headlines.
Runs on GitHub Actions every weekday morning. Needs env FINNHUB_KEY. Standard library only."""
import json, os, re, sys, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
KEY = os.environ.get('FINNHUB_KEY', '')
NQ = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36', 'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'en-US,en;q=0.9', 'Origin': 'https://www.nasdaq.com', 'Referer': 'https://www.nasdaq.com/'}
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'}
ROUNDS, MIN_CAP, MIN_PX = 4, 2e9, 5
OUT = os.path.dirname(os.path.abspath(__file__))

def get(url, tries=2, hdr=None):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr or UA), timeout=12) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            err = e; time.sleep(2)
    raise err

def movers():
    out = {}
    for scr in ('day_gainers', 'day_losers', 'most_actives'):
        for host in ('query1', 'query2'):
            try:
                d = get(f'https://{host}.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds={scr}&count=100')
                for q in d['finance']['result'][0]['quotes']:
                    out[q['symbol']] = q
                break
            except Exception as e:
                print('screener', scr, host, 'failed:', e, file=sys.stderr)
    if not out:
        try:
            rows = get('https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=10000&download=true', hdr=NQ)['data']['rows']
            num = lambda v: float(re.sub(r'[^0-9.\-]', '', v or '') or 0)
            for r in rows:
                out[r['symbol'].strip()] = {'symbol': r['symbol'].strip(), 'shortName': r.get('name', ''), 'quoteType': 'EQUITY', 'src': 'nq',
                    'marketCap': num(r.get('marketCap')), 'regularMarketPrice': num(r.get('lastsale')), 'regularMarketChangePercent': num(r.get('pctchange'))}
        except Exception as e:
            print('nasdaq screener failed:', e, file=sys.stderr)
    print('screener quotes:', len(out), file=sys.stderr)
    qs = [q for q in out.values()
          if q.get('quoteType') == 'EQUITY' and (q.get('marketCap') or 0) >= MIN_CAP
          and (q.get('regularMarketPrice') or 0) >= MIN_PX and '.' not in q['symbol'] and '-' not in q['symbol']]
    qs.sort(key=lambda q: -abs(q.get('regularMarketChangePercent') or 0))
    return qs

def clean_name(q):
    n = q.get('shortName') or q.get('longName') or q['symbol']
    n = re.sub(r',?\s*(?<![A-Za-z])(Inc\.?|Corporation|Corp\.?|Holdings?|Ltd\.?|plc|PLC|Co\.|Co|Company|Group|N\.V\.|S\.A\.|Class [A-C]|Common Stock|\(The\))(?![A-Za-z])\s*', ' ', n)
    return re.sub(r'\s+', ' ', n).strip(' .,') or q['symbol']

def hide_terms(q, name):
    t = {q['symbol'], name}
    for n in (q.get('shortName'), q.get('longName'), name):
        if n:
            w = re.split(r'[\s,]+', n)[0].strip('.')
            if len(w) >= 3 and w.lower() not in {'the', 'american', 'united', 'first', 'general', 'national', 'global', 'international'}:
                t.add(w)
            t.add(clean_name({'shortName': n, 'symbol': q['symbol']}))
    return sorted((x for x in t if x and len(x) >= 2), key=len, reverse=True)

def redact(text, terms):
    for w in terms:
        text = re.sub(r'(?<![A-Za-z0-9])' + re.escape(w) + r"(?:'s|’s)?(?![A-Za-z0-9])", '█████', text, flags=re.I)
    text = re.sub(r'\$█████', '█████', text)
    return re.sub(r'(█████\s*){2,}', '█████ ', text).strip()

def nasdaq_bars(sym):
    d = get(f'https://api.nasdaq.com/api/quote/{urllib.parse.quote(sym)}/chart?assetclass=stocks', hdr=NQ)['data']['chart']
    pts = [(datetime.fromtimestamp(p['x'] / 1000, timezone.utc).replace(tzinfo=None), float(p['y'])) for p in d if p.get('y') is not None]
    if not pts: return None, [], {}
    last = pts[-1][0].date(); buckets = {}
    for t, y in pts:
        if t.date() != last: continue
        k = t.replace(minute=t.minute - t.minute % 5, second=0, microsecond=0); buckets.setdefault(k, []).append(y)
    bars = []
    for k in sorted(buckets):
        v = buckets[k]; c = v[-1]; dec = 4 if c < 20 else 2
        o = bars[-1][4] if bars else v[0]
        bars.append([k.strftime('%Y-%m-%d %H:%M'), round(o, dec), round(max(v + [o]), dec), round(min(v + [o]), dec), round(c, dec), 0])
    return last, bars, {}

YH = {'ok': True}
def session_bars(sym):
    if YH['ok']:
        try:
            return yahoo_bars(sym)
        except Exception as e:
            print('yahoo chart failed, using nasdaq:', e, file=sys.stderr); YH['ok'] = False
    return nasdaq_bars(sym)

def yahoo_bars(sym):
    d = get(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?interval=5m&range=5d&includePrePost=true')
    r = d['chart']['result'][0]; ts = r.get('timestamp') or []; q = r['indicators']['quote'][0]
    meta = r['meta']; last = datetime.fromtimestamp(meta['regularMarketTime'], ET).date()
    bars = []
    for i, t in enumerate(ts):
        dt = datetime.fromtimestamp(t, ET)
        if dt.date() != last: continue
        o, h, l, c, v = (q[k][i] for k in ('open', 'high', 'low', 'close', 'volume'))
        if None in (o, h, l, c): continue
        dec = 4 if c < 20 else 2
        bars.append([dt.strftime('%Y-%m-%d %H:%M'), round(o, dec), round(h, dec), round(l, dec), round(c, dec), int(v or 0)])
    return last, bars, meta

def headlines(sym, day, terms):
    if not KEY: raise SystemExit('FINNHUB_KEY missing')
    frm = (day - timedelta(days=1)).isoformat()
    d = get(f'https://finnhub.io/api/v1/company-news?symbol={sym}&from={frm}&to={day.isoformat()}&token={KEY}')
    lo = datetime.combine(day - timedelta(days=1), datetime.min.time(), ET).replace(hour=16)
    hi = datetime.combine(day, datetime.min.time(), ET).replace(hour=20)
    seen, out = set(), []
    for a in sorted(d, key=lambda a: a.get('datetime', 0)):
        h = (a.get('headline') or '').strip(); dt = datetime.fromtimestamp(a.get('datetime', 0), ET)
        if not h or not (lo <= dt <= hi) or len(h) > 160: continue
        key = re.sub(r'\W+', '', h.lower())[:60]
        if key in seen: continue
        if not any(re.search(r'(?<![A-Za-z0-9])' + re.escape(w) + r'(?![A-Za-z0-9])', h, re.I) for w in terms): continue
        seen.add(key)
        out.append([max(dt, lo + timedelta(hours=12)).strftime('%Y-%m-%d %H:%M'), redact(h, terms), (a.get('source') or '')[:30], a.get('url') or '', h])
    return out[:5]

def main():
    hist_p = os.path.join(OUT, 'history.json')
    hist = json.load(open(hist_p)) if os.path.exists(hist_p) else {}
    rounds, day, ups, downs = [], None, 0, 0
    t0 = time.time()
    for q in movers()[:30]:
        if time.time() - t0 > 600: break
        if len(rounds) >= ROUNDS: break
        sym = q['symbol']; chg = (q.get('regularMarketChangePercent') or 0) / 100
        if abs(chg) < 0.03: break
        # keep a mix: no more than 3 of one direction
        if (chg > 0 and ups >= 3) or (chg < 0 and downs >= 3): continue
        try:
            last, bars, meta = session_bars(sym)
            if day and last != day: continue
            if len(bars) < 40: continue
            name = clean_name(q); terms = hide_terms(q, name)
            news = headlines(sym, last, terms)
            time.sleep(1.1)
            if not news: print('skip (no headlines):', sym, file=sys.stderr); continue
        except Exception as e:
            print('skip', sym, e, file=sys.stderr); continue
        day = last
        rounds.append({'sym': sym, 'name': name, 'cat': 'Stock', 'chg': round(chg, 4), 'bar': 5, 'b': bars, 'news': news})
        ups += chg > 0; downs += chg < 0
        print(f'picked {sym} {chg:+.1%} {len(bars)} bars {len(news)} headlines', file=sys.stderr)
    if len(rounds) < 3: raise SystemExit(f'only {len(rounds)} usable movers; keeping yesterday\'s Daily')
    ds = day.isoformat()
    if ds not in hist: hist[ds] = max(hist.values(), default=0) + 1
    out = {'n': hist[ds], 'date': ds, 'made': datetime.now(timezone.utc).isoformat(timespec='minutes'), 'rounds': rounds}
    json.dump(out, open(os.path.join(OUT, 'daily.json'), 'w'), separators=(',', ':'))
    json.dump(hist, open(hist_p, 'w'), indent=0)
    print('wrote Daily #', hist[ds], ds, [r['sym'] for r in rounds])

if __name__ == '__main__':
    main()
