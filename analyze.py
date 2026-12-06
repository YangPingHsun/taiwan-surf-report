"""台灣浪報：實測比對分析（12/6 加）
把「實際浪況」（審過採用的回報、站長的現場影片、網路上找到的現場照片影片）配上當時的預報與潮汐，
算出每個浪點：實際浪高比預報大或小多少、什麼風、什麼潮汐、什麼浪向時浪況比較好。

用法：python3 analyze.py obs.json [archive資料夾] [spots.json]
obs.json：[{ "ts": 毫秒, "spot": 浪點代號, "src": "report|video|web", "size": 0-6, "shape": 0-3 或 null, "overall": 0-3 或 null }, ...]
size：0沒浪 1膝 2腰 3胸 4肩 5過頭 6兩人高；shape：0玻璃鏡面 1有點亂 2很亂 3整排崩
輸出：每個浪點幾行中文；同一個條件少於 10 筆就標「樣本太少，只是推測」。
"""
import gzip, json, sys, statistics as stt, datetime as dt
from pathlib import Path

SIZE_M = [0, 0.4, 0.7, 1.0, 1.3, 1.8, 3.0]
D8 = {'北': 0, '東北': 45, '東': 90, '東南': 135, '南': 180, '西南': 225, '西': 270, '西北': 315,
      '偏北': 0, '偏東': 90, '偏南': 180, '偏西': 270, '北北東': 22.5, '東北東': 67.5, '東南東': 112.5, '南南東': 157.5,
      '南南西': 202.5, '西南西': 247.5, '西北西': 292.5, '北北西': 337.5}
MIN_N = 10
TZ = dt.timezone(dt.timedelta(hours=8))


def ang(a, b):
    return abs(((a - b + 540) % 360) - 180)


def wind_rel(sp, wd, ws):
    if ws is not None and ws < 2: return '微風'
    if sp.get('face') is None or wd not in D8: return None
    d = ang(D8[wd], sp['face'])
    k = '海風' if d < 45 else '陸風' if d >= 135 else '側風'
    if any(ang(D8[wd], x) <= 11.25 for l in sp.get('lee', []) for x in l['d']): k += '（地形擋）'
    return k


def load_archive(folder):
    out = []
    for f in sorted(Path(folder).glob('*.json.gz')):
        try:
            d = json.load(gzip.open(f, 'rt', encoding='utf-8'))
            out.append((dt.datetime.fromisoformat(d['issued']), d['data']))
        except Exception as e:
            print('略過壞檔', f.name, e, file=sys.stderr)
    return out


def rows_dt(issued, rows):
    """預報列的日期只有月/日，用發布時間補年份（跨年要進位）。"""
    res = []
    for r in rows:
        m, d = map(int, r[0].split('/'))
        y = issued.year + (1 if issued.month == 12 and m == 1 else 0)
        hh, mm = map(int, r[1].split(':'))
        res.append((dt.datetime(y, m, d, hh, mm, tzinfo=TZ), r))
    return res


def tide_stage(issued, area, t):
    rows = rows_dt(issued, area['r'])
    if not rows or not area.get('tide'): return None
    first = rows[0][0].date()
    ev = []
    for off, hl, hm, cm in area['tide']:
        day = first + dt.timedelta(days=off - 1)
        hh, mm = map(int, hm.split(':'))
        ev.append((dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=TZ), hl, cm))
    ev.sort()
    prev = [e for e in ev if e[0] <= t]; nxt = [e for e in ev if e[0] > t]
    if not prev or not nxt: return None
    p, n = prev[-1], nxt[0]
    if (t - p[0]).total_seconds() <= 3600: return '乾潮前後' if p[1] == 'L' else '滿潮前後'
    if (n[0] - t).total_seconds() <= 3600: return '乾潮前後' if n[1] == 'L' else '滿潮前後'
    return '漲潮中' if p[1] == 'L' else '退潮中'


def match(obs, arch, spots):
    sp = spots.get(obs['spot'])
    if not sp: return None
    t = dt.datetime.fromtimestamp(obs['ts'] / 1000, TZ)
    cands = [(iss, data) for iss, data in arch if iss <= t and sp['pid'] in data]
    if not cands: return None
    iss, data = cands[-1]
    area = data[sp['pid']]
    best = min(rows_dt(iss, area['r']), key=lambda x: abs((x[0] - t).total_seconds()))
    if abs((best[0] - t).total_seconds()) > 2 * 3600: return None
    ws, wd, H, hd, Tp, wx = best[1][2], best[1][3], best[1][4], best[1][5], best[1][6], best[1][7]
    return {'sp': sp, 't': t, 'H': H, 'T': Tp, 'ws': ws, 'wd': wd, 'hd': hd, 'wx': wx,
            'rel': wind_rel(sp, wd, ws), 'tide': tide_stage(iss, area, t), **obs}


def clean(m):
    if m.get('shape') is not None: return m['shape'] == 0
    if m.get('overall') is not None: return m['overall'] <= 1
    return None


def summarize(ms):
    lines = []
    by = {}
    for m in ms: by.setdefault(m['spot'], []).append(m)
    for spot, g in sorted(by.items(), key=lambda x: -len(x[1])):
        name = g[0]['sp']['n']
        n = len(g)
        tag = '' if n >= MIN_N else f'（樣本太少，只有 {n} 筆，只是推測）'
        diffs = [SIZE_M[m['size']] - m['H'] for m in g if m['H'] is not None and m.get('size') is not None]
        if diffs:
            md = stt.median(diffs)
            word = '小' if md < 0 else '大'
            lines.append(f'{name}：實際浪高比預報{word} {abs(md):.1f} 公尺（中位數，{len(diffs)} 筆）{tag}')
        for key, label in (('rel', '風'), ('tide', '潮汐'), ('hd', '浪向')):
            grp = {}
            for m in g:
                c = clean(m)
                if m.get(key) and c is not None: grp.setdefault(m[key], []).append(c)
            parts = [f'{k} {sum(v)}/{len(v)} 筆乾淨' for k, v in sorted(grp.items(), key=lambda x: -len(x[1]))]
            if parts:
                few = '' if sum(len(v) for v in grp.values()) >= MIN_N else '（樣本太少）'
                lines.append(f'  {label}：' + '、'.join(parts) + few)
    return lines


def main():
    obs = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    arch = load_archive(sys.argv[2] if len(sys.argv) > 2 else 'archive')
    spots = {s['id']: s for s in json.loads(Path(sys.argv[3] if len(sys.argv) > 3 else 'spots.json').read_text(encoding='utf-8'))}
    ms, miss = [], []
    for o in obs:
        if o.get('src') == 'local':   # 在地知識不是一次觀察，不進統計（分析時另外對照）
            continue
        m = match(o, arch, spots)
        (ms if m else miss).append(m or o)
    print(f'共 {len(obs)} 筆實測，配到預報 {len(ms)} 筆，配不到 {len(miss)} 筆（太舊沒存預報或浪點不明）')
    for l in summarize(ms): print(l)


if __name__ == '__main__':
    main()
