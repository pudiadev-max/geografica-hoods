"""
37 - Impronte delle citta': tutto il territorio dentro il confine ufficiale (decisione 59).

Una definizione sola: **l'impronta e' il territorio dentro il confine della citta'** scelto nel registro `content/city_boundaries.json`
(`36_city_boundaries.py`), fatto di unita' ufficiali intere. Nessuna soglia nella forma. L'unica scelta per ogni citta' e' quale confine; chi
lo approva e' l'utente.

  1. dal confine si toglie il mare (i confini amministrativi si spingono spesso in acqua): le coste di OpenStreetMap, o l'oceano di Natural
     Earth per le inquadrature piu' larghe. Laghi e fiumi restano nella forma: li disegna lo strato dell'acqua, **sopra**;
  2. restano tutte le parti di almeno 0,5 km2 (sotto sono briciole di costa); i comuni circondati dalla citta' (Beverly Hills, il Vaticano)
     sono buchi del confine e **restano buchi**: anello nel verso opposto, che l'app (riempimento "non zero") lascia vuoto;
  3. acqua: da OpenStreetMap (coste, specchi d'acqua, fiumi) nella finestra che si vede; per le inquadrature piu' larghe, laghi e fiumi di
     Natural Earth 10m (le coste restano quelle di OpenStreetMap).

Il costruito (GHSL 2020) non entra nella forma: si misura solo la **quota di terra costruita**, un campanello d'allarme per i confini che sono
una provincia piu' che una citta' (non una soglia: la decisione resta a chi approva).

Le impronte nuove vanno nell'**anteprima** `cache/city_footprints_preview.json`: `assets/cities.json` cambia solo con `--applica`, e solo per
le citta' con `status: approvata` o `autonoma` nel registro (non le `attuale` ne' le `proposta`), la cui anteprima viene dallo stesso confine.
Dal 2026-12-06 l'app disegna l'acqua sopra la forma (`InteractiveMap`, scena `AtlasMaps.city`): le forme di prima (le `attuale` e le citta' fuori dal
registro) hanno l'acqua ritagliata fuori dalla terra, perche' non copra la citta'.

Dati: confini e acqua (c) contributori di OpenStreetMap, ODbL 1.0 (i distretti del Cairo: geoBoundaries, CC BY 3.0 IGO); GHSL (CC BY 4.0, `35_ghsl_download.py`) solo per il controllo. Sulle
licenze: `docs/LICENZE.md`.

    python -I pipeline/37_footprints.py              # anteprima di tutte le citta' del registro
    python -I pipeline/37_footprints.py Rome Milan   # solo alcune (le altre restano nell'anteprima)
    python -I pipeline/37_footprints.py --mancanti   # solo quelle senza anteprima o con il confine cambiato (riprende un giro interrotto)
    python -I pipeline/37_footprints.py --applica    # scrive in cities.json le approvate e le autonome, aggiunge le citta' nuove, sposta i punti di POINT_FIX
    python -I pipeline/37_footprints.py --scarica-ghsl ...   # per il controllo, scarica i riquadri GHSL che mancano
"""
import collections, importlib.util, json, math, os, site, sys, time, urllib.parse, urllib.request

sys.path.append(site.getusersitepackages())          # -I toglie i pacchetti dell'utente: si rimettono (mai la cartella dei dati)

import numpy as np
from PIL import Image
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.geometry.polygon import orient
from shapely.ops import linemerge, polygonize, transform, unary_union
from shapely.strtree import STRtree

Image.MAX_IMAGE_PIXELS = None
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(ROOT, "app", "src", "main", "assets")
CACHE = os.path.join(HERE, "cache")
TIFS = os.path.join(CACHE, "ghsl", "tif")
NE = os.path.join(CACHE, "natural_earth")
OSM_WATER = os.path.join(CACHE, "osm_water")
PREVIEW = os.path.join(CACHE, "city_footprints_preview.json")
STEM = "GHS_BUILT_S_E2020_GLOBE_R2023A_54009_100_V1_0_R{}_C{}.tif"
OVERPASS = "https://overpass-api.de/api/interpreter"
UA = "pipeline-script"

R, SPHERE = 6371.0088, 6378137.0
THRESHOLD = 0.10             # per il solo controllo: la quota di superficie costruita da cui un punto conta come citta'
MIN_PART_KM2 = 0.5           # sotto, un pezzo staccato di terra e' una briciola di costa
OSM_WATER_UP_TO_KM = 300.0   # oltre, la finestra dell'acqua e' cosi' larga che bastano le forme di Natural Earth
SMALL_WATER_UP_TO_KM = 90.0  # oltre, da OSM si chiedono coste, fiumi e i grandi specchi d'acqua (relazioni), non ogni stagno


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BOUNDS = module("boundaries", "36_city_boundaries.py")
GHSL = module("ghsl", "35_ghsl_download.py")


def km_projector(lon0, lat0):
    k = math.cos(math.radians(lat0))

    def fwd(x, y, z=None):
        dx = (np.asarray(x) - lon0 + 180) % 360 - 180
        return R * np.radians(dx) * k, R * np.radians(np.asarray(y) - lat0)

    return fwd


def polys(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]


# ------------------------------------------------------------------ la griglia GHSL
_tiles = collections.OrderedDict()
FETCH = "--scarica-ghsl" in sys.argv      # servono solo al controllo: non si scaricano riquadri nuovi se non si chiede


class MissingTile(Exception):
    pass


def tile(rc):
    if rc in _tiles:
        _tiles.move_to_end(rc)
        return _tiles[rc]
    path = os.path.join(TIFS, STEM.format(*rc))
    if not os.path.exists(path):
        if not FETCH:
            raise MissingTile(rc)
        os.makedirs(GHSL.ZIPS, exist_ok=True)
        GHSL.fetch(rc)                                  # un confine largo puo' uscire dai riquadri gia' scaricati; un riquadro di solo mare non esiste
    got = None
    if os.path.exists(path):
        im = Image.open(path)
        tie, scale = im.tag_v2[33922], im.tag_v2[33550]
        got = (tie[3], tie[4], scale[0], np.asarray(im).astype(np.uint16))
    _tiles[rc] = got
    while len(_tiles) > 5:
        _tiles.popitem(last=False)
    return got


def mollweide(lon, lat):
    phi = np.radians(lat)
    th = phi.copy()
    for _ in range(10):
        th -= (2 * th + np.sin(2 * th) - math.pi * np.sin(phi)) / (2 + 2 * np.cos(2 * th))
    return SPHERE * 2 * math.sqrt(2) / math.pi * np.radians(lon) * np.cos(th), SPHERE * math.sqrt(2) * np.sin(th)


def blur(a, r):
    pad = np.pad(a, r, mode="edge").astype(np.float64)
    s = np.zeros((pad.shape[0] + 1, pad.shape[1] + 1))
    s[1:, 1:] = pad.cumsum(0).cumsum(1)
    k = 2 * r + 1
    return ((s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k]) / (k * k)).astype(np.float32)


def density(c, window):
    """La quota costruita media sul riquadro `window` (km locali): (x, y dall'alto, matrice). Passo 100 m, 200 m sui confini larghi."""
    x0, y0, x1, y1 = window
    step = 0.1 if max(x1 - x0, y1 - y0) <= 90 else 0.2
    xs = np.arange(x0, x1 + step, step)
    ys = np.arange(y1, y0 - step, -step)
    gx, gy = np.meshgrid(xs, ys)
    lat = c["lat"] + np.degrees(gy / R)
    lon = c["lon"] + np.degrees(gx / (R * math.cos(math.radians(c["lat"]))))
    lon = (lon + 180) % 360 - 180
    X, Y = mollweide(lon, lat)
    rows = ((9_000_000 - Y) // 1_000_000).astype(int) + 1
    cols = ((X + 18_041_000) // 1_000_000).astype(int) + 1
    val = np.zeros(gx.shape, np.float32)
    for code in np.unique(rows * 100 + cols):
        rc = (int(code) // 100, int(code) % 100)
        got = tile(rc)
        if got is None:
            continue
        tx, ty, s, a = got
        here = (rows == rc[0]) & (cols == rc[1])
        col = np.clip(((X[here] - tx) / s).astype(int), 0, a.shape[1] - 1)
        row = np.clip(((ty - Y[here]) / s).astype(int), 0, a.shape[0] - 1)
        v = a[row, col].astype(np.float32)
        v[v > 10000] = 0                              # 65535 = senza dati
        val[here] = v / 10000.0
    return xs, ys, blur(val, 3 if step == 0.1 else 2)


def outline(xs, ys, mask):
    half = (xs[1] - xs[0]) / 2
    boxes = []
    for i in np.flatnonzero(mask.any(axis=1)):
        row = np.concatenate(([False], mask[i], [False]))
        edges = np.flatnonzero(row[1:] != row[:-1])
        for a, b in zip(edges[::2], edges[1::2]):
            boxes.append(box(xs[a] - half, ys[i] - half, xs[b - 1] + half, ys[i] + half))
    return unary_union(boxes).buffer(half * 0.8).buffer(-half * 0.8)


# ------------------------------------------------------------------ l'impronta
def footprint(border, sea):
    """La terra dentro il confine (km locali), la parte maggiore per prima."""
    land = border if sea is None else border.difference(sea)
    return sorted((p for p in polys(land) if p.area >= MIN_PART_KM2), key=lambda p: -p.area)


def built_share(c, land):
    """La quota di terra costruita: il campanello d'allarme sui confini troppo grandi. None se mancano riquadri GHSL."""
    bx0, by0, bx1, by1 = land.bounds
    try:
        xs, ys, d = density(c, (bx0 - 1.5, by0 - 1.5, bx1 + 1.5, by1 + 1.5))
    except MissingTile:
        return None
    built = unary_union([Polygon(p.exterior) for p in polys(outline(xs, ys, d >= THRESHOLD)) if p.area >= 0.1])
    return built.intersection(land).area / max(land.area, 0.01)


# ------------------------------------------------------------------ acqua da OpenStreetMap
def covers(have, want):
    """
    Se il riquadro [sud, ovest, nord, est] in cache copre **tutto** quello richiesto (a meno di ~10 m). Con una tolleranza piu' larga la
    striscia scoperta perdeva tratti di costa (a Tokyo la citta' diventava mare).
    """
    t = 0.0001
    return have[0] <= want[0] + t and have[1] <= want[1] + t and have[2] >= want[2] - t and have[3] >= want[3] - t


def overpass(query, path, bbox):
    if os.path.exists(path):
        d = json.load(open(path, encoding="utf-8"))
        if covers(d["bbox"], bbox):
            return d
    last = None
    for n in range(12):
        try:
            req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": query}).encode(), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=150) as r:
                d = json.load(r)
            if "remark" in d and "error" in d["remark"].lower():
                raise RuntimeError(d["remark"])
            d["bbox"] = bbox
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(path + ".tmp", path)
            time.sleep(2)
            return d
        except Exception as e:
            last = e
            print(f"    Overpass: {type(e).__name__} {getattr(e, 'code', '')}; riprovo", flush=True)
            time.sleep(min(20 * (n + 1), 90))
    raise RuntimeError(f"Overpass non risponde: {last}")


def coords(geometry):
    return [(p["lon"], p["lat"]) for p in geometry if p]


def areas_from(elements):
    out = []
    for e in elements:
        tags = e.get("tags", {})
        if tags.get("natural") != "water":
            continue
        if e["type"] == "way":
            pts = coords(e.get("geometry", []))
            if len(pts) >= 4 and pts[0] == pts[-1]:
                out.append(Polygon(pts).buffer(0))
        elif e["type"] == "relation":
            rings = {"outer": [], "inner": []}
            for m in e.get("members", []):
                if m.get("type") == "way" and m.get("geometry"):
                    pts = coords(m["geometry"])
                    if len(pts) >= 2:
                        rings["inner" if m.get("role") == "inner" else "outer"].append(LineString(pts))
            outer = unary_union(list(polygonize(unary_union(rings["outer"])))) if rings["outer"] else None
            if outer is None or outer.is_empty:
                continue
            if rings["inner"]:
                outer = outer.difference(unary_union(list(polygonize(unary_union(rings["inner"])))))
            out.append(outer.buffer(0))
    return out


def sea_from(coast, frame):
    """
    Il mare dalle linee di costa di OSM, che hanno la terra a sinistra e l'acqua a destra del verso di percorrenza: la finestra si taglia
    lungo le coste e ogni pezzo prende il voto dei tratti che lo toccano.
    """
    if not coast:
        return None
    # una costa che si interrompe dentro la finestra non la divide: terra e mare restano una faccia sola, tutta mare (Tokyo: 9 km2) o tutta
    # terra. Meglio fermarsi che disegnarla
    ends = collections.Counter(p for w in coast if len(w) >= 2 for p in (w[0], w[-1]))
    inner = frame.buffer(-0.0001)
    loose = [p for p, n in ends.items() if n == 1 and inner.contains(Point(p))]
    if loose:
        raise RuntimeError(f"la costa si interrompe dentro la finestra in {len(loose)} punti (il primo: {loose[0][0]:.4f}, {loose[0][1]:.4f})")
    lines = unary_union([LineString(w) for w in coast]).intersection(frame)
    faces = list(polygonize(unary_union([lines, frame.exterior])))
    if not faces:
        return None
    tree = STRtree(faces)
    votes = [0.0] * len(faces)
    eps = 0.00002                                      # ~2 m
    for w in coast:
        for (ax, ay), (bx, by) in zip(w, w[1:]):
            length = math.hypot(bx - ax, by - ay)
            if length == 0:
                continue
            mx, my = (ax + bx) / 2, (ay + by) / 2
            rx, ry = (by - ay) / length, -(bx - ax) / length      # la destra del tratto
            for side, sign in ((1, 1.0), (-1, -1.0)):
                p = Point(mx + side * rx * eps, my + side * ry * eps)
                for i in tree.query(p):
                    if faces[int(i)].contains(p):
                        votes[int(i)] += sign * length
                        break
    sea = [f for f, v in zip(faces, votes) if v > 0]
    return unary_union(sea) if sea else None


def osm_water(c, frame_km):
    """(specchi d'acqua e mare, fiumi, il solo mare) in km locali dentro `frame_km` (box), da OpenStreetMap."""
    k = math.cos(math.radians(c["lat"]))
    x0, y0, x1, y1 = frame_km.bounds
    w, e = c["lon"] + math.degrees(x0 / (R * k)), c["lon"] + math.degrees(x1 / (R * k))
    s, n = c["lat"] + math.degrees(y0 / R), c["lat"] + math.degrees(y1 / R)
    bbox = f"{s:.4f},{w:.4f},{n:.4f},{e:.4f}"
    # il server scarta gli specchi col perimetro troppo corto per vedersi (in metri: quattro lati del piu' piccolo che si disegna), e una
    # richiesta con poche risorse dichiarate entra in coda prima
    ponds = f'way["natural"="water"]({bbox})(if: length() > {int((x1 - x0) * 28)});' if x1 - x0 <= SMALL_WATER_UP_TO_KM else ""
    query = (f'[out:json][timeout:90][maxsize:268435456];(way["natural"="coastline"]({bbox});{ponds}'
             f'relation["natural"="water"]({bbox});way["waterway"="river"]({bbox}););out geom;')
    slug = "".join(ch if ch.isalnum() else "_" for ch in c["id"])
    elements = overpass(query, os.path.join(OSM_WATER, f"{slug}.json"), [s, w, n, e])["elements"]
    fwd = km_projector(c["lon"], c["lat"])
    span = x1 - x0
    window = box(w, s, e, n)
    areas = [a for a in areas_from(elements) if not a.is_empty]
    coast = [coords(el["geometry"]) for el in elements if el.get("tags", {}).get("natural") == "coastline" and el.get("geometry")]
    # nell'entroterra una "costa" isolata (un'isola di lago etichettata male) farebbe diventare mare tutta la finestra: se li' non c'e' oceano
    # e nessuna costa arriva al bordo, non e' mare (a Chengdu bastava un tratto solo)
    if coast and ne_water(c, frame_km)[2] is None and not any(LineString(w).intersects(window.exterior) for w in coast if len(w) >= 2):
        coast = []
    sea = sea_from(coast, window)
    smallest = (span / 130) ** 2                       # sotto, uno specchio d'acqua e' un puntino
    local = []
    for a in areas:
        g = transform(fwd, a.intersection(window))
        local += [p for p in polys(g) if p.area >= smallest]
    sea_km = None
    if sea is not None:
        sea_km = transform(fwd, sea).buffer(0)
        local += polys(sea_km)
    # i fiumi: si tengono quelli che nella finestra fanno strada (per nome), non ogni ramo
    by_name = collections.defaultdict(list)
    for el in elements:
        tags = el.get("tags", {})
        if tags.get("waterway") == "river" and el.get("geometry") and len(el["geometry"]) >= 2:
            by_name[tags.get("name") or f"?{el['id']}"].append(LineString(coords(el["geometry"])))
    rivers = []
    for parts in by_name.values():
        g = transform(fwd, unary_union(parts)).intersection(frame_km)
        if g.length >= span * 0.2:
            rivers.append(linemerge(g) if g.geom_type == "MultiLineString" else g)
    water = unary_union(local).intersection(frame_km) if local else None
    return water, unary_union(rivers) if rivers else None, sea_km


def osm_sea(c, frame_km):
    """Il solo mare (km locali) dalle coste di OpenStreetMap: per le finestre larghe, dove il resto dell'acqua viene da Natural Earth."""
    k = math.cos(math.radians(c["lat"]))
    x0, y0, x1, y1 = frame_km.bounds
    w, e = c["lon"] + math.degrees(x0 / (R * k)), c["lon"] + math.degrees(x1 / (R * k))
    s, n = c["lat"] + math.degrees(y0 / R), c["lat"] + math.degrees(y1 / R)
    query = f'[out:json][timeout:90][maxsize:268435456];way["natural"="coastline"]({s:.4f},{w:.4f},{n:.4f},{e:.4f});out geom;'
    slug = "".join(ch if ch.isalnum() else "_" for ch in c["id"])
    elements = overpass(query, os.path.join(OSM_WATER, f"{slug}_coast.json"), [s, w, n, e])["elements"]
    sea = sea_from([coords(el["geometry"]) for el in elements if el.get("geometry")], box(w, s, e, n))
    return None if sea is None else transform(km_projector(c["lon"], c["lat"]), sea).buffer(0).intersection(frame_km)


_ne = None


def ne_water(c, frame_km):
    global _ne
    if _ne is None:
        def load(name):
            return [shape(f["geometry"]) for f in json.load(open(os.path.join(NE, name + ".geojson"), encoding="utf8"))["features"] if f["geometry"]]
        ocean = [g.buffer(0) for g in load("ne_10m_ocean")]
        areas = ocean + [g.buffer(0) for name in ("ne_10m_lakes", "ne_10m_lakes_europe") for g in load(name)]
        lines = load("ne_10m_rivers_lake_centerlines")
        _ne = (areas, STRtree(areas), lines, STRtree(lines), ocean, STRtree(ocean))
    areas, at, lines, lt, ocean, ot = _ne
    k = math.cos(math.radians(c["lat"]))
    x0, y0, x1, y1 = frame_km.bounds
    qb = box(c["lon"] + math.degrees(x0 / (R * k)), c["lat"] + math.degrees(y0 / R), c["lon"] + math.degrees(x1 / (R * k)), c["lat"] + math.degrees(y1 / R))
    fwd = km_projector(c["lon"], c["lat"])

    def local(geoms, tree):
        got = [geoms[int(i)].intersection(qb) for i in tree.query(qb)]
        got = [transform(fwd, g).intersection(frame_km) for g in got if not g.is_empty]
        got = [g for g in got if not g.is_empty]
        return unary_union(got) if got else None

    return local(areas, at), local(lines, lt), local(ocean, ot)


def water_rings(g, tol):
    """
    Gli anelli dell'acqua: l'esterno in un verso e le isole nel verso opposto, cosi' chi riempie con la regola "non zero" (l'app) lascia
    le isole asciutte.
    """
    out = []
    if g is None:
        return out
    for p in polys(g.simplify(tol, preserve_topology=True)):
        p = orient(p, 1.0)
        for ring in [p.exterior] + [i for i in p.interiors if Polygon(i).area >= tol * tol * 6]:
            pts = [[round(x, 2), round(y, 2)] for x, y in ring.coords]
            if len(pts) >= 4:
                out.append(pts)
    return out


def line_parts(g, tol):
    if g is None:
        return []
    g = g.simplify(tol, preserve_topology=False)
    return [[[round(x, 2), round(y, 2)] for x, y in part.coords] for part in getattr(g, "geoms", [g])
            if part.geom_type == "LineString" and len(part.coords) >= 2]


def geometry(rings):
    """La geometria di anelli orientati: quelli in senso antiorario aggiungono, quelli in senso orario tolgono (dal piu' grande)."""
    def signed(r):
        return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:])) / 2

    got = Polygon()
    for r in sorted((r for r in rings if len(r) >= 4), key=lambda r: -abs(signed(r))):
        p = Polygon(r).buffer(0)
        got = got.union(p) if signed(r) > 0 else got.difference(p)
    return got


def framing(g):
    """La finestra dell'acqua attorno a una forma: lo zoom "allarga il mare" arriva a 2,2."""
    x0, y0, x1, y1 = g.bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    half = max(x1 - x0, y1 - y0) / 2 * 2.35
    return box(cx - half, cy - half, cx + half, cy + half), half


def source_of(entry):
    """Da quale confine viene un'anteprima: se il registro cambia, l'anteprima non vale piu'."""
    got = dict(relations=entry["relations"], exclude_parts=entry.get("exclude_parts", []), form="confine")
    if entry.get("fill_holes"):
        got["fill_holes"] = entry["fill_holes"]
    if entry.get("units"):
        got["units"] = dict(sha256=entry["units"]["sha256"], ids=sorted(entry["units"]["ids"]))
    return got


# punti di citta' che cadevano fuori dal comune (decisione 60): il centro vero; la forma si sposta con il punto (l'origine dei km)
POINT_FIX = {
    "Santa Cruz@BO": (-17.7834, -63.1822),     # piazza 24 de Septiembre
    "San Juan@PR": (18.4655, -66.1057),        # Plaza de Armas
    "Valencia@VE": (10.1620, -68.0075),        # plaza Bolivar
    "Surat@IN": (21.1702, 72.8311),
}


def filled(rings):
    """La terra o l'acqua di una riga: con anelli di segno diverso i negativi sono buchi, con un segno solo (le forme di prima) sono tutti pieni."""
    def signed(r):
        return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:])) / 2
    rs = [r for r in rings if len(r) >= 4]
    if all(signed(r) >= 0 for r in rs) or all(signed(r) <= 0 for r in rs):
        return unary_union([Polygon(r).buffer(0) for r in rs]) if rs else Polygon()
    got = Polygon()
    for r in sorted(rs, key=lambda r: -abs(signed(r))):
        p = Polygon(r).buffer(0)
        got = got.union(p) if signed(r) > 0 else got.difference(p)
    return got


def water_below(c):
    """Le righe di prima disegnavano l'acqua sotto la terra: ora sta sopra, quindi si toglie quella che copre la citta' (idempotente)."""
    if not c["water"]:
        return c
    dry = filled(c["water"]).difference(filled(c["city"]))
    return dict(c, water=water_rings(dry, 0.02))


def recentre(c, lat, lon):
    """Sposta il punto della citta' (l'origine dei km): tutte le coordinate della riga si spostano dell'opposto."""
    dx = R * math.radians(lon - c["lon"]) * math.cos(math.radians(c["lat"]))
    dy = R * math.radians(lat - c["lat"])
    move = lambda pts: [[round(x - dx, 2), round(y - dy, 2)] for x, y in pts]
    e = c["extent"]
    return dict(c, lat=lat, lon=lon, city=[move(r) for r in c["city"]], water=[move(r) for r in c["water"]], rivers=[move(r) for r in c["rivers"]],
                extent=[round(e[0] - dx, 2), round(e[1] - dy, 2), round(e[2] - dx, 2), round(e[3] - dy, 2)])


def make(c, entry):
    """La riga di cities.json di una citta' del registro, con impronta e acqua nuove."""
    fwd = km_projector(c["lon"], c["lat"])
    border = transform(fwd, BOUNDS.boundary(entry)).buffer(0)
    # l'inquadratura si prende dalla terra, non dal confine (che puo' spingersi lontano in mare): prima con l'oceano grossolano
    wide, _ = framing(border)
    rough = footprint(border, ne_water(c, wide)[2])
    if not rough:
        raise RuntimeError("niente terra dentro il confine")
    frame, half = framing(unary_union(rough))
    if 2 * half <= OSM_WATER_UP_TO_KM:
        areas, rivers, sea, source = (*osm_water(c, frame), "OpenStreetMap")
    else:
        areas, rivers, sea, source = (*ne_water(c, frame), "Natural Earth")
        if sea is not None:
            # il mare disegna il contorno della citta': anche qui le coste sono quelle di OpenStreetMap
            lakes = areas.difference(sea)
            sea = osm_sea(c, frame)
            areas = lakes if sea is None else unary_union([lakes, sea])
            source = "Natural Earth, coste di OpenStreetMap"
    # fuori dalla finestra il mare non c'e': il confine si ferma li' (la terra ci sta tutta, la finestra e' 2,35 volte la sua misura)
    parts = footprint(border.intersection(frame), sea)
    land = unary_union(parts)
    # l'oceano grossolano di prima e le coste vere differiscono poco: se manca gran parte della terra, e' il calcolo del mare a essere rotto
    if land.area < 0.6 * sum(p.area for p in rough):
        raise RuntimeError(f"col mare di OpenStreetMap restano {land.area:.0f} km2 di terra, con l'oceano di Natural Earth "
                           f"{sum(p.area for p in rough):.0f}: coste da controllare")
    side = max(land.bounds[2] - land.bounds[0], land.bounds[3] - land.bounds[1])
    tol = max(0.03, side / 600)
    rings = []
    for p in parts:
        for piece in polys(p.simplify(tol, preserve_topology=True)):
            piece = orient(piece, 1.0)                  # esterno in un verso, buchi nell'altro
            for ring in [piece.exterior] + [i for i in piece.interiors if Polygon(i).area >= 0.2]:
                rings.append([[round(x, 2), round(y, 2)] for x, y in ring.coords])
    shape_ = geometry(rings)
    x0, y0, x1, y1 = shape_.bounds
    row = dict(c, city=rings, extent=[round(v, 2) for v in (x0, y0, x1, y1)], area_km2=max(1, round(shape_.area)),
               water=water_rings(areas, max(0.04, half / 700)), rivers=line_parts(rivers, max(0.04, half / 700)))
    dry = shape_ if areas is None else shape_.difference(areas)
    if dry.area < 0.25 * shape_.area:
        raise RuntimeError(f"l'acqua copre {100 - dry.area / shape_.area * 100:.0f}% della citta': dato d'acqua da controllare")
    # per i controlli: il confine in km locali, da dove viene l'acqua, quanta terra e' costruita
    info = dict(border=[[[round(x, 3), round(y, 3)] for x, y in ring.coords] for p in (orient(q, 1.0) for q in polys(border.simplify(tol / 2)))
                        for ring in [p.exterior] + [i for i in p.interiors if Polygon(i).area >= 0.2]],
                border_km2=round(border.area), outside_km2=round(shape_.difference(border.buffer(tol * 1.5)).area, 3),
                water_source=source, label=entry["label"], pieces=len(polys(shape_)), holes=sum(len(p.interiors) for p in polys(shape_)),
                land_km2=round(dry.area), built_share=None, source=source_of(entry))
    share = built_share(c, dry)
    if share is not None:
        info["built_share"] = round(float(share), 3)
    return row, info


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    registry = BOUNDS.registry()
    cities = json.load(open(os.path.join(ASSETS, "cities.json"), encoding="utf-8"))
    added = {c["id"]: c for c in BOUNDS.additions()}
    by_id = {**added, **{c["id"]: c for c in cities}}
    preview = json.load(open(PREVIEW, encoding="utf-8")) if os.path.exists(PREVIEW) else {}
    if "--applica" in sys.argv:
        chosen = [e for e in registry if e["status"] in ("approvata", "autonoma")]
        stale = [e["id"] for e in chosen if preview.get(e["id"], {}).get("info", {}).get("source") != source_of(e)]
        if stale:
            sys.exit("anteprima mancante o di un altro confine, rifarla prima: " + ", ".join(stale))
        approved = [e["id"] for e in chosen]
        for i, c in enumerate(cities):
            cities[i] = preview[c["id"]]["row"] if c["id"] in approved else water_below(c)
        have = {c["id"] for c in cities}
        new = [preview[i]["row"] for i in approved if i in added and i not in have]
        cities.extend(new)                                    # le citta' nuove vanno in coda; `32_fame.py` le ordina e scrive la notorieta'
        for i, c in enumerate(cities):
            if c["id"] in POINT_FIX:
                cities[i] = recentre(c, *POINT_FIX[c["id"]])
        with open(os.path.join(ASSETS, "cities.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(cities, f, ensure_ascii=False, separators=(",", ":"))
        print(f"applicate {len(approved) - len(new)} citta' approvate e aggiunte {len(new)}")
        return
    only = {a for a in sys.argv[1:] if not a.startswith("--")}
    missing = "--mancanti" in sys.argv          # solo quelle senza anteprima, o con l'anteprima di un altro confine: si puo' riprendere
    for n, entry in enumerate(registry, 1):
        c = by_id[entry["id"]]
        if only and c["ascii"] not in only:
            continue
        if missing and preview.get(c["id"], {}).get("info", {}).get("source") == source_of(entry):
            continue
        t0 = time.time()
        try:
            row, info = make(c, entry)
        except Exception as e:
            print(f"{n:3} {c['ascii']:16} ERRORE {type(e).__name__}: {e}", flush=True)
            continue
        preview[c["id"]] = dict(row=row, info=info)
        with open(PREVIEW + ".tmp", "w", encoding="utf-8") as f:          # un'interruzione non deve rovinare il file di tutte le citta'
            json.dump(preview, f, ensure_ascii=False)
        os.replace(PREVIEW + ".tmp", PREVIEW)
        built = "non misurata" if info["built_share"] is None else f"{info['built_share'] * 100:.0f}%"
        print(f"{n:3} {c['ascii']:16} impronta {row['area_km2']:5} km2 (terra asciutta {info['land_km2']}, costruita {built}) "
              f"in {info['pieces']:2} pezzi ({info['holes']} buchi), confine {info['border_km2']:6} km2, "
              f"fuori dal confine {info['outside_km2']} km2, acqua {info['water_source']} ({len(row['water'])} aree, {len(row['rivers'])} fiumi), "
              f"{len(json.dumps(row, separators=(',', ':'))) // 1024} KB, {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
