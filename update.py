"""Update the forecast: download the latest CWA open data, keep only what the site uses, write index.html.
資料：交通部中央氣象署 F-D0047-095（鄉鎮沿海未來3天天氣預報）、F-A0021-001（潮汐預報）；
      Open-Meteo 海況預報（每個浪點外海一點：浪高、週期、湧浪、海溫；抓不到就只用氣象署，不讓網站停）；
      calib.json（現場影片／照片／回報算出的校正係數）。
用法：python3 update.py            （下載最新資料）
      python3 update.py F095.json TIDE.json   （用已下載的檔）
抓不到或資料不完整就停下，不覆蓋網站（上一版照常可用）。
"""
import json, sys, urllib.request, datetime as dt
from pathlib import Path
ROOT = Path(__file__).resolve().parent
URL = 'https://opendata.cwa.gov.tw/fileapi/v1/opendataapi/{}?Authorization=rdec-key-123-45678-011121314&downloadType=WEB&format=JSON'

def load(arg, code):
    if arg: return json.loads(Path(arg).read_text(encoding='utf-8-sig'))
    for i in range(3):   # 12/6 稽核：下載失敗重試 3 次（間隔 20、40 秒），都失敗才讓這次更新停下、網站維持上一版
        try:
            with urllib.request.urlopen(urllib.request.Request(URL.format(code), headers={'User-Agent': 'taiwan-surf-report'}), timeout=180) as r:
                return json.loads(r.read().decode('utf-8-sig'))
        except Exception as e:
            if i == 2: raise
            print('download failed, retrying:', e); __import__('time').sleep(20 * (i + 1))

def num(x):
    try: return float(x)
    except (TypeError, ValueError): return None

args = sys.argv[1:] + [None, None]
F = load(args[0], 'F-D0047-095')['cwaopendata']['Dataset']
T = load(args[1], 'F-A0021-001')['cwaopendata']['Resources']['Resource']['Data']['TideForecasts']
fc = F['Locations']['Location']
assert len(fc) >= 30 and len(T) >= 100, 'downloaded data looks incomplete'
tide_by_id = {t['Location']['LocationId']: t['Location'] for t in T}

spots = json.loads((ROOT/'spots.json').read_text(encoding='utf-8'))
used = {s['pid'] for s in spots}
data = {}
for L in fc:
    name = L['LocationName']
    if name not in used: continue
    el = {e['ElementName']: {t['DataTime']: t['ElementValue'] for t in e['Time']} for e in L['WeatherElement']}
    rows = []
    for tstr in sorted(el['浪高']):
        d = dt.datetime.fromisoformat(tstr)
        ws = num(el['風速'].get(tstr, {}).get('WindSpeed'))
        wd = (el['風向'].get(tstr, {}).get('WindDirection') or '').replace('風', '')
        H = num(el['浪高'][tstr].get('WaveHeight'))
        hd = el['浪向'].get(tstr, {}).get('WaveDirection') or ''
        Tp = num(el['浪週期'].get(tstr, {}).get('WavePeriod'))
        wx = el['天氣現象'].get(tstr, {}).get('Weather') or ''
        bf = (el['風速'].get(tstr, {}).get('BeaufortScale') or '').strip()
        if None in (ws, H, Tp): continue
        rows.append([d.strftime('%m/%d'), d.strftime('%H:%M'), ws, wd, H, hd, Tp, wx, bf])
    if not rows: continue
    first = dt.datetime.fromisoformat(sorted(el['浪高'])[0]).date()
    tr = []
    tl = tide_by_id.get(L['Geocode'])
    if tl:
        for day in tl['TimePeriods']['Daily']:
            off = (dt.date.fromisoformat(day['Date']) - first).days + 1
            if off < 0 or off > 5: continue
            for t in day['Time']:
                cm = num(t['TideHeights'].get('AboveLocalMSL'))
                if cm is None: cm = num(t['TideHeights'].get('AboveTWVD'))   # 12/6 稽核：0 cm 不能被當成沒值
                if cm is None: continue
                tr.append([off, 'H' if t['Tide'] == '滿潮' else 'L', t['DateTime'][11:16], cm])
    data[name] = {'n': name.replace('沿海', ''), 'g': L['Geocode'], 'll': [num(L['Latitude']), num(L['Longitude'])], 'r': rows, 'tide': tr}

# 12/6：Open-Meteo（每個浪點往外海約 3 公里取一點；一次請求全部浪點）
import math
def fetch_om():
    if '--no-om' in sys.argv: return {}
    la, lo = [], []
    for sp in spots:
        f = math.radians(sp.get('face') or 90)
        la.append(f"{sp['ll'][0] + 0.027*math.cos(f):.4f}"); lo.append(f"{sp['ll'][1] + 0.03*math.sin(f):.4f}")
    url = ('https://marine-api.open-meteo.com/v1/marine?latitude=' + ','.join(la) + '&longitude=' + ','.join(lo) +
           '&hourly=wave_height,wave_period,swell_wave_height,swell_wave_period,swell_wave_direction,sea_surface_temperature'
           '&timezone=Asia%2FTaipei&forecast_days=4&cell_selection=sea')
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'taiwan-surf-report'}), timeout=120) as r:
                js = json.loads(r.read().decode('utf-8'))
            break
        except Exception as e:
            print('open-meteo failed:', e)
            if i == 2: return {}
            __import__('time').sleep(15 * (i + 1))
    if isinstance(js, dict): js = [js]
    out = {}
    for sp, loc in zip(spots, js):
        h = loc.get('hourly') or {}
        keys = ('wave_height','wave_period','swell_wave_height','swell_wave_period','swell_wave_direction','sea_surface_temperature')
        m = {}
        for i, t in enumerate(h.get('time', [])):
            if t[11:13] not in ('00','03','06','09','12','15','18','21'): continue
            v = [h.get(k, [None]*99)[i] for k in keys]
            if v[0] is None: continue
            m[f"{t[5:7]}/{t[8:10]} {t[11:16]}"] = [round(x, 2) if isinstance(x, float) else x for x in v]
        if m: out[sp['id']] = m
    print('open-meteo spots', len(out))
    return out
om = fetch_om()
cal_path = ROOT/'calib.json'
cal = json.loads(cal_path.read_text(encoding='utf-8')) if cal_path.exists() else {}

missing = used - set(data)
assert len(missing) <= 2, f'forecast missing for {sorted(missing)}'
it = F['DatasetInfo'].get('IssueTime') or ''
issued = f"氣象署 {int(it[5:7])}/{int(it[8:10])} {it[11:16]} 發布" if it else ''
html = (ROOT/'template.html').read_text(encoding='utf-8')
html = html.replace('"@@DATA@@"', json.dumps(data, ensure_ascii=False, separators=(',', ':'))) \
           .replace('"@@SPOTS@@"', json.dumps(spots, ensure_ascii=False, separators=(',', ':'))) \
           .replace('"@@OM@@"', json.dumps(om, ensure_ascii=False, separators=(',', ':'))) \
           .replace('"@@CAL@@"', json.dumps(cal, ensure_ascii=False, separators=(',', ':'))) \
           .replace('@@ISSUED@@', issued)
import hashlib
build = hashlib.sha1(html.encode('utf-8')).hexdigest()[:12]   # 12/6：每一版一個編號，開著的網頁會比對 v.txt，不同就自己換新版
html = html.replace('@@BUILD@@', build)
assert '@@' not in html, 'template placeholder left'
(ROOT/'site').mkdir(exist_ok=True)
(ROOT/'site/index.html').write_text(html, encoding='utf-8')
(ROOT/'site/v.txt').write_text(build, encoding='utf-8')
import shutil
for f in (ROOT/'assets').iterdir(): shutil.copy(f, ROOT/'site'/f.name)   # 主畫面圖示
(ROOT/'issued.txt').write_text(it + '\n', encoding='utf-8')
# 12/6：每次預報都存下來，之後拿實際浪況比對（什麼風向、浪向、潮汐、天氣會影響浪況）
import gzip
arch = ROOT/'archive'; arch.mkdir(exist_ok=True)
stamp = (it[:13].replace('T', '_') if it else dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d_%H'))
with gzip.open(arch/f'{stamp}.json.gz', 'wt', encoding='utf-8') as fz:
    json.dump({'issued': it, 'data': data, 'om': om, 'cal': cal}, fz, ensure_ascii=False, separators=(',', ':'))
print('ok', issued, len(data), 'areas', len(html), 'bytes')
