"""
64 - Quartieri delle citta' del mondo, dal registro dei confini (decisione 61).

Le zone sono le unita' ufficiali **dentro la forma verificata della citta'** (`city_footprints_preview.json`, decisione 59): per le citta'
composte da unita' (Istanbul, Tokyo, Sydney...) sono le unita' stesse; per le altre, il livello amministrativo interno di OpenStreetMap che
piastrella meglio la forma. Ogni zona e' ritagliata sulla forma, quindi il mare non entra nei quartieri.

Regole piu' severe di `61_osm_hoods.py`: copertura della forma almeno 85%, da 5 a 120 zone, nomi leggibili in alfabeto latino (nome proprio,
altrimenti `name:en`) per almeno il 90% delle zone, nessuna zona senza nome. Una citta' che non le rispetta resta fuori e finisce nel
rapporto. Non scrive in `assets/hoods.json` finche' non si lancia `--applica`: le citta' che hanno gia' i quartieri non si toccano.

    python pipeline/64_world_hoods.py [Nome ...]     # anteprima -> cache/world_hoods.json e cache/world_hoods_report.json
    python pipeline/64_world_hoods.py --rilassato    # le citta' escluse dal primo passo, con regole piu' morbide (sotto)
    python pipeline/64_world_hoods.py --applica      # aggiunge le citta' nuove a assets/hoods.json (e scrive cache/world_hoods_wd.json)

Passo rilassato (scelta dell'utente, 2026-12-02: "fermarsi al livello concesso dai dati"): copertura della forma almeno 25% oppure un nucleo
di almeno 8 zone e 3 km2 (la regola di `61`) ma mai sotto il 10%, fino a 200 zone, e per i nomi non latini l'etichetta inglese di Wikidata. Restano i minimi:
5 zone e nomi leggibili per il 90%.

Dati: (c) contributori di OpenStreetMap, ODbL 1.0; per Il Cairo e Alessandria geoBoundaries (CC BY 3.0 IGO). Come i quartieri esistenti, il
risultato e' un database derivato: se cambia, va aggiornato anche il repository pubblico dei quartieri (docs/LICENZE.md).
"""
import importlib.util, json, math, os, re, site, sys, unicodedata

sys.path.append(site.getusersitepackages())
from shapely.geometry import Polygon, shape
from shapely.ops import transform, unary_union

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(ROOT, "app", "src", "main", "assets")
CACHE = os.path.join(HERE, "cache")
PREVIEW = os.path.join(CACHE, "city_footprints_preview.json")
OUT = os.path.join(CACHE, "world_hoods.json")
REPORT = os.path.join(CACHE, "world_hoods_report.json")
WD = os.path.join(CACHE, "world_hoods_wd.json")
MIN_ZONES, MAX_ZONES, MIN_COVERAGE, MIN_READABLE = 5, 120, 0.85, 0.9
MIN_ZONE_KM2 = 0.05
CITY_QID = os.path.join(CACHE, "world_hoods_city.json")
QID_OVERRIDE = {"Brussels@BE": "Q239"}      # l'entita' di facts.json e' l'area metropolitana
HOLD = set()   # (Il Cairo e Alessandria: geoBoundaries CC BY 3.0 IGO, entrate con il credito nell'app il 2026-12-02)
DROP_ZONES = {"bogota": ["Localidad Sumapaz"]}        # la forma della citta' non la comprende (decisione 60): neppure i quartieri
SUFFIX = re.compile(r"\s+(City |Municipal |Regional |Metropolitan )?(Council|District|Ward|City|Borough|Municipality|Locality|Commune|Subdistrict|Taluka|Tehsil|Neighborhood|Neighbourhood|Okrug|Raion|Rayon)$", re.I)
PREFIX = re.compile(r"^(The )?(Council|City|Municipality|Shire|Town|Borough|Region) of (the )?((City|Municipality|Shire|Town|Borough) of )?", re.I)


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


B = module("b36", "36_city_boundaries.py")
H = module("h61", "61_osm_hoods.py")
W = module("wiki", "wiki.py")
F = module("f37", "37_footprints.py")


def latin(s):
    letters = [ch for ch in s if ch.isalpha()]
    return bool(letters) and all("LATIN" in unicodedata.name(ch, "") for ch in letters)


def clean(name):
    """Nome da mostrare: tolte le parole burocratiche ("Chiyoda City" -> "Chiyoda", "Council of the City of Ryde" -> "Ryde")."""
    name = name.strip()
    short = name
    for _ in range(4):
        short = SUFFIX.sub("", PREFIX.sub("", short)).strip()
    return short if len(short) >= 3 else name


def footprint(row):
    """La forma della citta' (km locali) dalle righe di anteprima: anelli orientati, buchi in verso opposto."""
    return F.geometry(row["city"])


def names_and_qids(iris):
    got = {}
    for i in range(0, len(iris), 100):
        chunk = iris[i:i + 100]
        for r in H.qosm("SELECT ?r ?n ?en ?it ?wd WHERE { VALUES ?r { " + " ".join(f"<{x}>" for x in chunk) + " } OPTIONAL { ?r osmkey:name ?n } "
                        "OPTIONAL { ?r osmkey:name:en ?en } OPTIONAL { ?r osmkey:name:it ?it } OPTIONAL { ?r osmkey:wikidata ?wd } }"):
            got[r["r"]] = (r.get("n"), r.get("en"), r.get("it"), r.get("wd"))
    return got


def zones_of(entry, c, fwd, land):
    """[(iri, nome del file o None, geometria in km)] e la copertura: unita' del confine, o livello interno di OSM."""
    if entry.get("units"):
        spec = entry["units"]
        raw = json.loads(open(os.path.join(B.FILES, *spec["file"].split("/")), "rb").read().decode("utf-8"))["features"]
        by_id = {f["properties"]["shapeID"]: f for f in raw}
        return [(None, name, transform(fwd, shape(by_id[uid]["geometry"]).buffer(0))) for uid, name in spec["ids"].items()], 1.0
    if len(entry["relations"]) > 1:
        return [(f"https://www.openstreetmap.org/relation/{r}", None, transform(fwd, B.geometry(r))) for r in entry["relations"]], 1.0
    proj = lambda lat, lon: tuple(float(v) for v in fwd(lon, lat))
    data = H.fetch(entry["relations"][0], "6|7|8|9|10|11")
    picked, why = H.choose(land, data["subs"], proj)
    if not picked:
        raise ValueError("nessun livello interno adatto: " + why[:100])
    level, zones, coverage = picked
    return [(z[2]["id"], None, z[1]) for z in zones], coverage


def build(entry, c, row, it_label, relaxed=False):
    fwd = F.km_projector(c["lon"], c["lat"])
    land = footprint(row)
    zones, coverage = zones_of(entry, c, fwd, land)
    if not MIN_ZONES <= len(zones) <= (200 if relaxed else MAX_ZONES):
        raise ValueError(f"{len(zones)} zone")
    iris = [z[0] for z in zones if z[0]]
    meta = names_and_qids(iris) if iris else {}
    labels = {}
    if relaxed:                                       # nomi non latini: l'etichetta inglese dell'elemento Wikidata della zona
        need = [m[3] for m in meta.values() if m[3] and not ((m[0] and latin(m[0])) or (m[1] and latin(m[1])))]
        labels = W.wb_entities(need, props="labels", langs="en") if need else {}
    out, wd, unreadable = [], {}, 0
    for iri, file_name, g in zones:
        n, en, it, qid = meta.get(iri, (file_name, None, None, None))
        pick = (it or n) if c["iso"].lower() == "it" else (n if n and latin(n) else en)
        if relaxed and (not pick or not latin(pick)) and qid:
            pick = (labels.get(qid) or {}).get("labels", {}).get("en", {}).get("value")
        if not pick or not latin(pick):
            unreadable += 1
            continue
        clipped = g.intersection(land).buffer(0)
        if clipped.is_empty or clipped.area < MIN_ZONE_KM2:
            continue
        out.append((clean(pick), clipped, qid))
    if sum(1 for n, _, _ in out if n.split()[-1].isdigit()) > 0.3 * len(out):
        raise ValueError("nomi numerati")
    if len(out) < MIN_ZONES or unreadable > (1 - MIN_READABLE) * len(zones):
        raise ValueError(f"nomi leggibili {len(out)} su {len(zones)}")
    # nomi unici dentro la citta': si tiene la zona piu' grande (come lo script 61)
    uniq = {}
    for n, g, q in out:
        if n not in uniq or g.area > uniq[n][0].area:
            uniq[n] = (g, q)
    union = unary_union([g for g, _ in uniq.values()])
    cover = union.area / land.area
    core = len(uniq) >= 8 and union.area >= 3.0
    if cover < (0.25 if relaxed else MIN_COVERAGE) and not (relaxed and core):
        raise ValueError(f"copertura {cover:.0%}")
    if relaxed and cover < 0.10:                      # un nucleo minuscolo di una metropoli non e' una mappa della citta'
        raise ValueError(f"copertura {cover:.0%} (sotto il 10%)")
    minx, miny, maxx, maxy = union.bounds
    tol = max(0.01, max(maxx - minx, maxy - miny) * 0.0025)
    zs = []
    for n, (g, q) in sorted(uniq.items()):
        g = g.simplify(tol, preserve_topology=True)
        rings = H.rings_of(g)
        if not rings:
            continue
        p = g.centroid if g.centroid.within(g) else g.representative_point()
        zs.append(dict(name=n, r=rings, cx=round(p.x, 2), cy=round(p.y, 2), a=round(g.area, 1)))
        wd[n] = q
    xs = [p[0] for z in zs for ring in z["r"] for p in ring]
    ys = [p[1] for z in zs for ring in z["r"] for p in ring]
    hood = dict(slug=H.norm(it_label).replace(" ", "-").replace("'", "").replace(".", "").replace(",", ""), city=it_label, iso=c["iso"].lower(), lat=c["lat"], lon=c["lon"],
                extent=[round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)], zones=zs)
    return hood, wd, f"{len(zs)} zone, copertura {cover:.0%}, " + ("unita' del confine" if len(entry["relations"]) > 1 or entry.get("units") else "livello interno")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cities = {**{c["id"]: c for c in B.additions()}, **{c["id"]: c for c in json.load(open(os.path.join(ASSETS, "cities.json"), encoding="utf-8"))}}
    preview = json.load(open(PREVIEW, encoding="utf-8"))
    existing = json.load(open(os.path.join(ASSETS, "hoods.json"), encoding="utf-8"))
    mine_before = set(json.load(open(os.path.join(CACHE, "world_hoods_applied.json"), encoding="utf-8"))) if os.path.exists(os.path.join(CACHE, "world_hoods_applied.json")) else set()
    have = [(h["lat"], h["lon"]) for h in existing if h["slug"] not in mine_before]       # i quartieri di prima, non quelli che questa pipeline ha gia' scritto
    facts = json.load(open(os.path.join(CACHE, "facts.json"), encoding="utf-8"))
    if "--applica" in sys.argv:
        new = json.load(open(OUT, encoding="utf-8"))
        slugs = {h["slug"] for h in existing}
        applied = os.path.join(CACHE, "world_hoods_applied.json")      # le citta' che 64 ha scritto l'ultima volta
        before = set(json.load(open(applied, encoding="utf-8"))) if os.path.exists(applied) else set()
        mine = {h["slug"]: h for h in new if h["slug"] not in HOLD}
        existing = [mine.get(h["slug"], h) for h in existing if h["slug"] not in HOLD and not (h["slug"] in before and h["slug"] not in mine)]
        slugs = {h["slug"] for h in existing}
        add = [h for h in mine.values() if h["slug"] not in slugs]
        json.dump(sorted(mine), open(applied, "w", encoding="utf-8"))
        for h in existing:                        # le zone che la forma della citta' non comprende
            drop = DROP_ZONES.get(h["slug"], [])
            if drop and any(z["name"] in drop for z in h["zones"]):
                h["zones"] = [z for z in h["zones"] if z["name"] not in drop]
                xs = [p[0] for z in h["zones"] for r in z["r"] for p in r]
                ys = [p[1] for z in h["zones"] for r in z["r"] for p in r]
                h["extent"] = [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]
        with open(os.path.join(ASSETS, "hoods.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(existing + add, f, ensure_ascii=False, separators=(",", ":"))
        print(f"aggiunte {len(add)} citta' a hoods.json ({len(existing)} -> {len(existing) + len(add)})")
        return
    wanted = {H.norm(a) for a in sys.argv[1:] if not a.startswith("--")}
    relaxed = "--rilassato" in sys.argv
    if relaxed:
        H.MAX_ZONES = 200                             # `choose` di 61 scarta i livelli con piu' zone
    registry = [e for e in B.registry() if e["status"] in ("approvata", "autonoma")]
    result = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else []
    report = json.load(open(REPORT, encoding="utf-8")) if os.path.exists(REPORT) else {}
    wds = json.load(open(WD, encoding="utf-8")) if os.path.exists(WD) else {}
    qids = {e["id"]: QID_OVERRIDE.get(e["id"]) or (facts.get("city:" + e["id"]) or {}).get("qid") for e in registry}
    city_qid = json.load(open(CITY_QID, encoding="utf-8")) if os.path.exists(CITY_QID) else {}
    labels = W.wb_entities([q for q in qids.values() if q], props="labels", langs="it")
    for n, e in enumerate(registry, 1):
        c = cities[e["id"]]
        if wanted and H.norm(c["ascii"]) not in wanted:
            continue
        done = report.get(e["id"], {})
        if relaxed and not wanted and (done.get("ok") or "gia' i quartieri" in done.get("note", "") or not done):
            continue
        if not relaxed and not wanted and e["id"] in report:
            continue
        if any(math.hypot((c["lat"] - la) * 111, (c["lon"] - lo) * 111 * math.cos(math.radians(la))) < 15 for la, lo in have):
            report[e["id"]] = dict(ok=False, note="ha gia' i quartieri")
            continue
        label = labels.get(qids.get(e["id"]), {}).get("labels", {}).get("it", {}).get("value") or c["name"]
        try:
            hood, wd, note = build(e, c, preview[e["id"]]["row"], label, relaxed)
            result = [h for h in result if h["slug"] != hood["slug"]] + [hood]
            wds[hood["slug"]] = wd
            city_qid[hood["slug"]] = qids.get(e["id"])
            report[e["id"]] = dict(ok=True, note=note)
        except Exception as ex:
            report[e["id"]] = dict(ok=False, note=f"{type(ex).__name__}: {str(ex)[:130]}")
            result = [h for h in result if (h["lat"], h["lon"]) != (c["lat"], c["lon"])]      # una citta' che ora non passa piu' esce anche dall'anteprima
        print(f"[{n}/{len(registry)}] {e['id']:22} {'OK ' if report[e['id']]['ok'] else 'no '} {report[e['id']]['note']}", flush=True)
        json.dump(result, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        json.dump(report, open(REPORT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        json.dump(wds, open(WD, "w", encoding="utf-8"), ensure_ascii=False)
        json.dump(city_qid, open(CITY_QID, "w", encoding="utf-8"), ensure_ascii=False)


if __name__ == "__main__":
    main()
