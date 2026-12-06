"""
35 - Scarica i riquadri GHSL che servono alle impronte delle citta' (`36_footprints.py`).

Fonte: GHSL "built-up surface" GHS-BUILT-S R2023A, epoca 2020, 100 m, proiezione Mollweide (Centro comune di ricerca della
Commissione europea). Licenza CC BY 4.0: vedi `docs/LICENZE.md`. Sono riquadri di 1000 km di lato (~1,2 GB in tutto per le nostre citta').

Gli zip vanno in `pipeline/cache/ghsl/zip/` e le griglie in `pipeline/cache/ghsl/tif/` (cartelle di soli dati, ignorate da git).
Riprendibile: cio' che c'e' gia' non si riscarica.

    python pipeline/35_ghsl_download.py
"""
import json, math, os, sys, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIES = os.path.join(ROOT, "app", "src", "main", "assets", "cities.json")
GHSL = os.path.join(ROOT, "pipeline", "cache", "ghsl")
ZIPS, TIFS = os.path.join(GHSL, "zip"), os.path.join(GHSL, "tif")
BASE = ("https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_S_GLOBE_R2023A/"
        "GHS_BUILT_S_E2020_GLOBE_R2023A_54009_100/V1-0/tiles/")
STEM = "GHS_BUILT_S_E2020_GLOBE_R2023A_54009_100_V1_0_R{}_C{}"
HALF_KM = 80.0          # la finestra attorno al centro in cui si cerca l'impronta (come in 36_footprints.py)
SPHERE = 6378137.0


def mollweide(lon, lat):
    phi = math.radians(lat)
    th = phi
    for _ in range(50):
        d = (2 * th + math.sin(2 * th) - math.pi * math.sin(phi)) / (2 + 2 * math.cos(2 * th))
        th -= d
        if abs(d) < 1e-12:
            break
    return SPHERE * 2 * math.sqrt(2) / math.pi * math.radians(lon) * math.cos(th), SPHERE * math.sqrt(2) * math.sin(th)


def tile_of(lon, lat):
    x, y = mollweide(lon, lat)
    return int((9_000_000 - y) // 1_000_000) + 1, int((x + 18_041_000) // 1_000_000) + 1


def tiles_of(city):
    """I riquadri toccati dalla finestra della citta' (si campionano angoli, lati e centro)."""
    dlat = HALF_KM / 111.2
    dlon = dlat / max(math.cos(math.radians(city["lat"])), 0.2)
    return {tile_of(city["lon"] + a / 4 * dlon, city["lat"] + b / 4 * dlat) for a in range(-4, 5) for b in range(-4, 5)}


def fetch(rc):
    stem = STEM.format(*rc)
    tif = os.path.join(TIFS, stem + ".tif")
    if os.path.exists(tif):
        return 0
    path = os.path.join(ZIPS, stem + ".zip")
    if not os.path.exists(path):
        req = urllib.request.Request(BASE + stem + ".zip", headers={"User-Agent": "pipeline-script"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=120) as r, open(path + ".part", "wb") as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                os.replace(path + ".part", path)
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:                  # solo mare: il riquadro non esiste
                    print("  assente (mare):", stem, flush=True)
                    return 0
                if attempt == 3:
                    raise
            except Exception:
                if attempt == 3:
                    raise
    with zipfile.ZipFile(path) as z:
        # solo la griglia attesa, con il suo nome: niente percorsi presi dall'archivio
        with z.open(stem + ".tif") as src, open(tif + ".part", "wb") as dst:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                dst.write(chunk)
    os.replace(tif + ".part", tif)
    print("  ", stem, os.path.getsize(path) // 1_000_000, "MB", flush=True)
    return os.path.getsize(path)


def main():
    os.makedirs(ZIPS, exist_ok=True)
    os.makedirs(TIFS, exist_ok=True)
    cities = json.load(open(CITIES, encoding="utf-8"))
    need = sorted(set().union(*(tiles_of(c) for c in cities)))
    print(len(need), "riquadri", flush=True)
    with ThreadPoolExecutor(3) as ex:
        total = sum(ex.map(fetch, need))
    print(f"fatto: scaricati {total / 1e6:.0f} MB; griglie presenti: {len([f for f in os.listdir(TIFS) if f.endswith('.tif')])}")


if __name__ == "__main__":
    main()
