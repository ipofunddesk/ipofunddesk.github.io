#!/usr/bin/env python3
"""Fetch live IPO data for IPO Fund Desk.
Sources:
  - Chittorgarh report API (webnodejs.chittorgarh.com): live category-wise subscription
    (QIB/sNII/bNII/Retail/Total, BSE+NSE combined, covers mainboard AND SME) - primary subscription source
  - InvestorGain GMP report: GMP, price, lot, dates (his trusted GMP source; also fixed details + fallback)
Writes data/ipos.json. Stdlib only.
"""
import json, re, sys, time, os, html as htmlmod
from datetime import datetime, date
import urllib.request, urllib.error

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'
# Repo root = parent dir when this script lives in scripts/, else the script's own dir.
_here = os.path.dirname(os.path.abspath(__file__))
_root = os.path.dirname(_here) if os.path.basename(_here) == 'scripts' else _here
OUT = os.path.join(_root, 'data', 'ipos.json')
CHITTO_BASE = 'https://webnodejs.chittorgarh.com/cloud/report/data-read/21/1/{m}/{y}/{fy}/0/{seg}/0?search=0'

def get(url, accept='application/json', referer='https://www.google.com/'):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': accept,
                                               'Accept-Language': 'en-US,en;q=0.9', 'Referer': referer})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode('utf-8', 'replace')

def _fy(d):
    y = d.year
    return f'{y}-{str(y + 1)[2:]}' if d.month >= 4 else f'{y - 1}-{str(y)[2:]}'

def fetch_chittorgarh():
    """Live subscription for mainboard + SME from Chittorgarh.
    Returns {normalized_key: {qib,snii,bnii,retail,total,as_on,segment}}."""
    today = date.today()
    subs = {}
    for seg in ('mainboard', 'sme'):
        url = CHITTO_BASE.format(m=today.month, y=today.year, fy=_fy(today), seg=seg)
        try:
            d = json.loads(get(url, referer='https://www.chittorgarh.com/'))
        except Exception as e:
            print(f'Chittorgarh {seg} failed: {e}', file=sys.stderr)
            continue
        for r in d.get('reportTableData') or []:
            m = re.search(r'<a href="[^"]*"[^>]*>([^<]+)</a>', r.get('Company', ''))
            name = m.group(1).strip() if m else re.sub(r'<[^>]+>', ' ', r.get('Company', '')).strip()
            key = norm_key(name)
            if not key or key in subs:
                continue
            def f(k):
                v = r.get(k)
                try:
                    return float(v) if v not in (None, '') else None
                except (ValueError, TypeError):
                    return None
            subs[key] = {'qib': f('QIB (x)'), 'snii': f('sNII (x)'), 'bnii': f('bNII (x)'),
                         'retail': f('Retail (x)'), 'total': f('Total (x)'),
                         'employee': f('Employee (x)'),
                         'as_on': r.get('Subscription as on', ''), 'segment': seg}
        time.sleep(0.5)
    return subs

def norm_key(name):
    n = htmlmod.unescape(name).lower()
    n = re.sub(r'[^a-z0-9 ]', ' ', n)
    n = re.sub(r'\s+(ipo|ltd|limited|nse|bse|sme|india|and|the)\b', ' ', n).strip()
    return re.sub(r'\s+', ' ', n)

MONTHS = {m.lower(): i for i, m in enumerate(['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'], 1)}

def parse_ig_date(s, ref):
    """'11-Dec' or '8-Dec 12:02' -> ISO date (year inferred near ref)."""
    m = re.match(r'(\d{1,2})-([A-Za-z]{3})', s.strip())
    if not m: return None
    d, mon = int(m.group(1)), MONTHS[m.group(2).lower()]
    y = ref.year
    cand = date(y, mon, d)
    if (cand - ref).days > 300: cand = date(y - 1, mon, d)
    if (ref - cand).days > 300: cand = date(y + 1, mon, d)
    return cand.isoformat()

def fetch_investorgain():
    """Parse the GMP report table. Returns list of dicts:
    name, gmp, gmp_pct, price, size, lot, open, close, boa, listing, status(U/O/CT/C), updated"""
    raw = get('https://www.investorgain.com/report/ipo-gmp-live/331/', accept='text/html')
    today = date.today()
    out = []
    for tr in re.findall(r'<tr>(.*?)</tr>', raw, re.S):
        tds = re.findall(r'data-label="([^"]+)"[^>]*>(.*?)</td>', tr, re.S)
        if not tds: continue
        row = {}
        for label, cell in tds:
            txt = re.sub(r'<[^>]+>', ' ', cell)
            txt = htmlmod.unescape(re.sub(r'\s+', ' ', txt)).strip()
            row[label] = txt
            if label == 'Name':
                m = re.search(r'<a href="[^"]*"[^>]*>([^<]+)</a>', cell)
                row['_linkname'] = m.group(1).strip() if m else None
                badges = re.findall(r'<span class="badge[^"]*"[^>]*>([^<]+)</span>', cell)
                row['_segment'] = badges[0].strip() if badges else ''
                row['_status'] = badges[1].strip() if len(badges) > 1 else ''
        name = row.get('_linkname') or row.get('Name', '').strip()
        if not name or 'GMP' not in row: continue
        def num(s):
            m = re.search(r'-?\d+(?:\.\d+)?', s.replace(',', ''))
            return float(m.group(0)) if m else None
        gmp_m = re.search(r'₹\s*(-?[\d.]+|--)\s*\((-?[\d.]+)%\)', row.get('GMP', ''))
        st = row.get('_status') or 'U'
        out.append({
            'name': name, 'status': st, 'segment': row.get('_segment', ''),
            'gmp': (None if not gmp_m or gmp_m.group(1) == '--' else float(gmp_m.group(1))),
            'gmp_pct': (float(gmp_m.group(2)) if gmp_m else None),
            'price': num(row.get('Price (₹)', '')), 'lot': num(row.get('Lot', '')),
            'size': row.get('IPO Size', ''),
            'open': parse_ig_date(row.get('Open', ''), today),
            'close': parse_ig_date(row.get('Close', ''), today),
            'allotment': parse_ig_date(row.get('BoA Dt', ''), today),
            'listing': parse_ig_date(row.get('Listing', ''), today),
            'sub_ig': num(row.get('Sub', '').replace('x', '')),
            'updated': row.get('Updated-On', ''),
        })
    return out

def main():
    result = {'fetched_at': datetime.utcnow().isoformat(timespec='seconds') + 'Z',
              'sources': {'subscription': 'Chittorgarh (BSE+NSE live, category-wise, incl. SME)',
                          'gmp': 'InvestorGain', 'fallback': 'InvestorGain subscription (slower)'},
              'ipos': [], 'errors': []}
    ig, subs = [], {}
    try:
        ig = fetch_investorgain()
    except Exception as e:
        result['errors'].append(f'investorgain: {e}')
    try:
        subs = fetch_chittorgarh()
    except Exception as e:
        result['errors'].append(f'chittorgarh: {e}')
    for g in ig:
        e = {'name': g['name'], 'status': g['status'], 'segment': g.get('segment', ''),
             'price': g['price'], 'lot': g['lot'],
             'gmp': g['gmp'], 'gmp_pct': g['gmp_pct'], 'gmp_source': 'InvestorGain ' + (g['updated'] or ''),
             'open': g['open'], 'close': g['close'], 'allotment': g['allotment'], 'listing': g['listing'],
             'subscription': None}
        key = norm_key(g['name'])
        c = subs.get(key)
        if c is None:
            for ck, cv in subs.items():
                if key and (key in ck or ck in key):
                    c = cv
                    break
        if c:
            e['subscription'] = {'qib': c['qib'], 'shni': c['snii'], 'bhni': c['bnii'],
                                 'retail': c['retail'], 'employee': c['employee'],
                                 'total_nse_bse': c['total'], 'as_on': c['as_on'],
                                 'source': 'Chittorgarh BSE+NSE live' + (f" (as on {c['as_on']})" if c['as_on'] else '')}
        elif g.get('sub_ig'):
            e['subscription'] = {'total_nse_bse': g['sub_ig'], 'source': 'InvestorGain (slower fallback)'}
        result['ipos'].append(e)
    result['ipos'].sort(key=lambda e: (e['open'] or '9999'))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w') as f:
        json.dump(result, f, indent=1)
    matched = sum(1 for e in result['ipos'] if e['subscription'] and 'Chittorgarh' in e['subscription']['source'])
    print(f"wrote {OUT}: {len(result['ipos'])} IPOs, {matched} with Chittorgarh subscription, errors: {result['errors']}")

if __name__ == '__main__':
    main()
