"""Traffic deaths by state from NHTSA FARS (latest published year vs prior year). Writes data/crash_deaths.json.
Usage: python pipeline/data_fars.py [latest_zip prior_zip]"""
import csv, io, json, sys, urllib.request, zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36', 'Accept': '*/*'}
URL = 'https://static.nhtsa.gov/nhtsa/downloads/FARS/{y}/National/FARS{y}NationalCSV.zip'
POP = 'https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/state/totals/NST-EST2025-ALLDATA.csv'


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600).read()


def latest_two():
    found = []
    for y in range(date.today().year - 1, date.today().year - 5, -1):
        try:
            found.append((y, get(URL.format(y=y))))
        except Exception:
            continue
        if len(found) == 2:
            return found
    raise RuntimeError('FARS years not found')


def table(z, name):
    n = [x for x in z.namelist() if x.lower().endswith('/' + name)][0]
    return csv.DictReader(io.TextIOWrapper(z.open(n), encoding='latin-1', newline=''))


def summarize(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    s = defaultdict(lambda: {'deaths': 0, 'rural': 0, 'speed': 0, 'drink': 0, 'ped': 0, 'bike': 0, 'moto': 0})
    crash = {}
    for r in table(z, 'accident.csv'):
        f = int(r['FATALS'])
        st = r['STATENAME']
        s[st]['deaths'] += f
        s[st]['rural'] += f if r['RUR_URBNAME'].strip().lower() == 'rural' else 0
        crash[r['ST_CASE']] = (st, f)
    speed, drink = set(), set()
    for r in table(z, 'vehicle.csv'):
        if r['SPEEDRELNAME'].strip().lower().startswith('yes'):
            speed.add(r['ST_CASE'])
        if r['DR_DRINKNAME'].strip().lower() == 'yes':
            drink.add(r['ST_CASE'])
    for c in speed:
        if c in crash:
            s[crash[c][0]]['speed'] += crash[c][1]
    for c in drink:
        if c in crash:
            s[crash[c][0]]['drink'] += crash[c][1]
    for r in table(z, 'person.csv'):
        if not r['INJ_SEVNAME'].lower().startswith('fatal'):
            continue
        st, pt = r['STATENAME'], r['PER_TYPNAME'].lower()
        if pt.startswith('pedestrian'):
            s[st]['ped'] += 1
        elif pt.startswith('bicyclist'):
            s[st]['bike'] += 1
        elif pt.startswith(('driver', 'passenger')) and r['BODY_TYP'].isdigit() and 80 <= int(r['BODY_TYP']) <= 89:
            s[st]['moto'] += 1
    return s


if len(sys.argv) > 2:
    years = [(int(Path(p).stem[-4:]) if Path(p).stem[-4:].isdigit() else 0, Path(p).read_bytes()) for p in sys.argv[1:3]]
else:
    years = latest_two()
(Y, cur_blob), (P, prev_blob) = years
cur, prev = summarize(cur_blob), summarize(prev_blob)
pop = {}
for r in csv.DictReader(io.StringIO(get(POP).decode('latin-1'))):
    if r['SUMLEV'] == '040':
        pop[r['NAME']] = int(r.get(f'POPESTIMATE{Y}') or r[[k for k in r if k.startswith('POPESTIMATE')][-1]])
rows = []
for st, d in cur.items():
    if st not in pop:
        continue
    t = d['deaths']
    rows.append(dict(state=st, deaths=t, rate=t / pop[st] * 1e5, chg=(t - prev[st]['deaths']) / prev[st]['deaths'] if prev[st]['deaths'] else None,
                     speed=d['speed'] / t, drink=d['drink'] / t, ped=(d['ped'] + d['bike']) / t, moto=d['moto'] / t, rural=d['rural'] / t))
rows.sort(key=lambda r: -r['rate'])
T = sum(d['deaths'] for d in cur.values()); TP = sum(d['deaths'] for d in prev.values())
agg = lambda k: sum(d[k] for d in cur.values()) / T
pct = lambda x: f'{x * 100:.0f}%'
lst = lambda rs: ', '.join(r['state'] + ' (' + f"{r['rate']:.1f}" + ')' for r in rs)
upop = sum(pop[r['state']] for r in rows)
findings = [
    f"{T:,} people died in U.S. traffic crashes in {Y}, {'down' if T < TP else 'up'} {abs(T - TP) / TP * 100:.1f}% from {TP:,} in {P}. That is {T / upop * 1e5:.1f} deaths per 100,000 residents.",
    f"Highest death rates per 100,000 residents: {lst(rows[:3])}. Lowest: {lst(rows[-3:][::-1])}.",
    f"{pct(agg('speed'))} of deaths happened in crashes where police reported a speeding driver, and {pct(agg('drink'))} in crashes where police reported a driver had been drinking.",
    f"Pedestrians and cyclists made up {pct(agg('ped') + agg('bike'))} of deaths, and motorcycle riders {pct(agg('moto'))}.",
    f"{pct(agg('rural'))} of traffic deaths happened on rural roads.",
]
out = {
    'title': f'Traffic Deaths by State, {Y}',
    'as_of': f'NHTSA FARS {Y} and {P} data files, retrieved {date.today().isoformat()}',
    'source': 'NHTSA Fatality Analysis Reporting System (FARS)',
    'source_url': 'https://www.nhtsa.gov/research-data/fatality-analysis-reporting-system-fars',
    'findings': findings,
    'bars': {'title': f'Highest traffic death rates per 100,000 residents, {Y}', 'items': [{'label': r['state'], 'value': round(r['rate'], 1), 'display': f"{r['rate']:.1f}"} for r in rows[:12]]},
    'note': ('Deaths = fatalities in crashes on public roads recorded in FARS. Rate uses Census Bureau population estimates for the same year. Speeding and drinking columns are the share of deaths in crashes '
             'where police reported at least one speeding driver or a driver who had been drinking; they are not NHTSA\'s blood-alcohol-based impaired-driving estimates. '
             'Pedestrians and cyclists, motorcyclists and rural shares are shares of all traffic deaths in the state. The latest FARS year can be revised by NHTSA.'),
    'search_placeholder': 'Search your state…',
    'columns': [{'key': 'state', 'label': 'State', 'primary': True}, {'key': 'deaths', 'label': f'Deaths {Y}'}, {'key': 'chg', 'label': f'vs {P}'},
                {'key': 'rate', 'label': 'Per 100k residents'}, {'key': 'speed', 'label': 'Speeding'}, {'key': 'drink', 'label': 'Drinking driver'},
                {'key': 'ped', 'label': 'Pedestrians & cyclists'}, {'key': 'moto', 'label': 'Motorcyclists'}, {'key': 'rural', 'label': 'Rural roads'}],
    'rows': [{'state': r['state'], 'deaths': f"{r['deaths']:,}", 'chg': f"{r['chg'] * 100:+.0f}%" if r['chg'] is not None else '', 'rate': f"{r['rate']:.1f}",
              'speed': pct(r['speed']), 'drink': pct(r['drink']), 'ped': pct(r['ped']), 'moto': pct(r['moto']), 'rural': pct(r['rural'])} for r in rows],
}
Path('data/crash_deaths.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
print('\n'.join(findings)); print(len(rows), 'states')
