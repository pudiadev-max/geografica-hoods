"""
36 - I confini ufficiali delle citta', da OpenStreetMap (decisioni 58 e 59).

Il registro `content/city_boundaries.json` dice, citta' per citta', **quale** confine e' la citta': le relazioni OSM (piu' d'una se la citta'
e' ufficialmente fatta di piu' parti), il motivo, e se l'utente l'ha approvato. Qui si scaricano le geometrie e si controlla che siano
quelle attese; l'impronta la fa `37_footprints.py`: tutto il territorio dentro il confine.

Dati: (c) contributori di OpenStreetMap, licenza ODbL 1.0 (vedi `docs/LICENZE.md`). Fonte: l'endpoint SPARQL di QLever su OpenStreetMap
(lo stesso di `61_osm_hoods.py`). Cache in `cache/osm_cities/<relazione>.wkt`: riprendibile.

Dove OpenStreetMap non ha le suddivisioni (il Cairo), una voce puo' prendere unita' intere da un **file GeoJSON** della cache (`units`: file,
SHA-256, e le unita' per `shapeID` con il loro nome). Il file non si scarica da solo: indirizzo e licenza stanno in `docs/LICENZE.md`.

Un buco che e' solo una mancanza di OpenStreetMap si chiude **uno per uno** (`fill_holes`: un punto [lon, lat] dentro ciascuno), come
eccezione dichiarata e approvata; le enclave vere restano buchi.

    python pipeline/36_city_boundaries.py            # scarica cio' che manca e stampa il controllo
"""
import hashlib, json, math, os, sys, time, urllib.parse, urllib.request

import shapely.ops, shapely.wkt
from shapely.geometry import Point, Polygon, shape
from shapely.ops import unary_union

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REGISTRY = os.path.join(HERE, "content", "city_boundaries.json")
CACHE = os.path.join(HERE, "cache", "osm_cities")
ADDITIONS = os.path.join(HERE, "content", "city_additions.json")   # citta' che si aggiungono a cities.json (decisione 62)
FILES = os.path.join(HERE, "cache")                  # i percorsi di `units.file` partono da qui
GAP_DEG = 0.0004                                     # ~40 m: le fessure di digitalizzazione tra un'unita' e l'altra di un file
QLEVER = "https://qlever.cs.uni-freiburg.de/api/osm-planet"
UA = "pipeline-script"
PREFIX = """PREFIX osmrel: <https://www.openstreetmap.org/relation/>
PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
"""
R = 6371.0088


def sparql(query, tries=5):
    url = QLEVER + "?query=" + urllib.parse.quote(PREFIX + query)
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
            with urllib.request.urlopen(req, timeout=240) as r:
                d = json.load(r)
            return [{k: v["value"] for k, v in b.items()} for b in d["results"]["bindings"]]
        except Exception as e:
            last = e
            time.sleep(4 * (n + 1))
    raise RuntimeError(f"QLever non risponde: {last}")


def geometry(rel):
    """La geometria (lon/lat) di una relazione, in cache."""
    path = os.path.join(CACHE, f"{rel}.wkt")
    if not os.path.exists(path):
        rows = sparql(f"SELECT ?wkt WHERE {{ osmrel:{rel} geo:hasGeometry/geo:asWKT ?wkt }}")
        if not rows:
            raise RuntimeError(f"la relazione {rel} non ha geometria")
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(rows[0]["wkt"])
        time.sleep(0.5)
    g = shapely.wkt.loads(open(path, encoding="utf-8").read())
    if g.geom_type not in ("Polygon", "MultiPolygon"):
        # alcune relazioni arrivano come raccolta di linee o di aree: si tengono le aree
        g = unary_union([p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")])
    return g.buffer(0)


def file_units(spec):
    """Le unita' scelte da un file GeoJSON: stesso file (SHA-256) e stessi nomi di quando sono state approvate."""
    path = os.path.join(FILES, *spec["file"].split("/"))
    if not os.path.exists(path):
        raise FileNotFoundError(f"manca cache/{spec['file']}: va scaricato (indirizzo in docs/LICENZE.md)")
    raw = open(path, "rb").read()
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError(f"cache/{spec['file']} non e' il file su cui e' stato scelto l'elenco (SHA-256 diverso)")
    by_id = {f["properties"]["shapeID"]: f for f in json.loads(raw.decode("utf-8"))["features"]}
    got = []
    for unit, name in spec["ids"].items():
        f = by_id.get(unit)
        if f is None or f["properties"]["shapeName"] != name:
            raise ValueError(f"cache/{spec['file']}: l'unita' {unit} non c'e' o non si chiama {name}")
        got.append(shape(f["geometry"]).buffer(0))
    return unary_union(got).buffer(GAP_DEG).buffer(-GAP_DEG)


def boundary(entry):
    """
    Il confine di una citta' del registro: l'unione di tutte le sue relazioni (e delle unita' prese da file), meno le parti tolte una per
    una (`exclude_parts`: un punto [lon, lat] dentro ciascuna; sono exclave amministrative lontane, dichiarate nel registro e approvate come
    il resto), con chiusi i soli buchi indicati da `fill_holes`.
    """
    pieces = [geometry(r) for r in entry["relations"]]
    if entry.get("units"):
        pieces.append(file_units(entry["units"]))
    g = unary_union(pieces)
    drop = [Point(p) for p in entry.get("exclude_parts", [])]
    if drop:
        parts = list(getattr(g, "geoms", [g]))
        for pt in drop:
            if not any(p.contains(pt) for p in parts):
                raise ValueError(f"{entry['id']}: nessuna parte del confine contiene {pt.x}, {pt.y}")
            parts = [p for p in parts if not p.contains(pt)]
        g = unary_union(parts)
    for lon, lat in entry.get("fill_holes", []):
        pt, found, parts = Point(lon, lat), False, []
        for p in getattr(g, "geoms", [g]):
            keep = [h for h in p.interiors if not Polygon(h).contains(pt)]
            found = found or len(keep) < len(p.interiors)
            parts.append(Polygon(p.exterior, keep))
        if not found:
            raise ValueError(f"{entry['id']}: nessun buco del confine contiene {lon}, {lat}")
        g = unary_union(parts)
    return g


def km2(g):
    """Superficie approssimata (piano tangente nel centro della geometria)."""
    c = g.centroid
    k = math.cos(math.radians(c.y))
    return shapely.ops.transform(lambda x, y, z=None: (R * math.radians(1) * x * k, R * math.radians(1) * y), g).area


def registry():
    return json.load(open(REGISTRY, encoding="utf-8"))


def additions():
    """Le righe (senza forma) delle citta' nuove: nome, coordinate, regione...; la forma la da' `37_footprints.py`."""
    return json.load(open(ADDITIONS, encoding="utf-8")) if os.path.exists(ADDITIONS) else []


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for e in registry():
        try:
            g = boundary(e)
        except Exception as ex:
            print(f"{e['id']:28} ERRORE {ex}")
            continue
        parts = len(getattr(g, "geoms", [g]))
        x0, y0, x1, y1 = g.bounds
        print(f"{e['id']:28} {km2(g):8.0f} km2  parti {parts:4}  riquadro lon {x0:.2f}..{x1:.2f} lat {y0:.2f}..{y1:.2f}  ({e['label']})")


if __name__ == "__main__":
    main()
