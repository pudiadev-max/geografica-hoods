# GeoGrafica — quartieri e impronte delle città (da OpenStreetMap)

Due database usati dall'app Android **GeoGrafica**: `hoods.json`, i confini dei quartieri di 177 città (35 italiane), per il livello *Quartieri*; e
`cities.json`, le **impronte di 226 città** (forma, acqua e fiumi), per il gioco *Impronta della città* e per la carta di ogni città nella Mappa.
Sono **database derivati da OpenStreetMap** e, come tali, sono offerti con la stessa licenza.

## Licenza e attribuzione

- Dati: **© contributori di OpenStreetMap**, licenza [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/)
  (testo in `LICENSE`, vale per `hoods.json` e per `cities.json`, con le eccezioni sotto). Informazioni sul copyright di OSM: <https://www.openstreetmap.org/copyright>.
- Chi riutilizza `hoods.json` deve citare OpenStreetMap, mantenere la stessa licenza per i database derivati e rendere
  disponibili le modifiche (share-alike), secondo i termini dell'ODbL.
- **Eccezione: Il Cairo e Alessandria d'Egitto** non vengono da OpenStreetMap ma da [geoBoundaries](https://www.geoboundaries.org)
  (gbOpen EGY ADM2, dati CAPMAS 2020 via OCHA/HDX), licenza **[CC BY 3.0 IGO](https://creativecommons.org/licenses/by/3.0/igo/)**:
  per quelle due città vale quella licenza, sia per i quartieri sia per la forma in `cities.json`. I contorni sono stati semplificati e riproiettati;
  nessun avallo dell'ente.
- **Eccezione: diciotto città di `cities.json`** (La Paz, Guayaquil, Kumasi, Rangoon, Maracaibo, Khartoum, Pune, Faisalabad, Rawalpindi, Abuja, più
  Riyadh, Aleppo, Jeddah, Luanda, Durban, Tripoli, Antananarivo, Ad Damman, che non hanno una voce nel registro) hanno ancora la forma di
  [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) (dominio pubblico), ritagliata dall'acqua di OpenStreetMap. Il registro dice quali (`status: attuale`).
- Estrazione: le prime 46 città il 2026-09-30, con i nomi `sub` aggiunti il 2026-10-01 (attraverso l'endpoint SPARQL di
  [QLever](https://qlever.cs.uni-freiburg.de/osm-planet) su OpenStreetMap); le città del mondo il 2026-12-01 e 02.
- **Script** in `pipeline/`: licenza **MIT** (`pipeline/LICENSE`). La licenza ODbL (`LICENSE`) riguarda i dati, la MIT il codice.

## Contenuto

`hoods.json`: lista di città. Per ciascuna:

| campo | significato |
|---|---|
| `slug`, `city`, `iso` | identificativo, nome (italiano), codice paese a due lettere |
| `lat`, `lon` | centro della città (gradi) |
| `extent` | riquadro `[x0, y0, x1, y1]` in km, nel sistema locale sotto |
| `zones[]` | quartieri: `name`, `r` (anelli: il primo è il contorno, gli altri i buchi), `cx`/`cy` (centroide, km), `a` (area, km²), `sub` (solo zone numerate: i quartieri che contiene, es. «Niguarda · Affori · Bruzzano», da luoghi OSM `place=suburb/quarter/neighbourhood`) |

Le coordinate sono in **km** in una proiezione equirettangolare locale centrata su (`lat`, `lon`), con y verso nord. I contorni
sono semplificati (tolleranza proporzionale alla dimensione della città): servono a un gioco, non alla cartografia di precisione.

## Impronte delle città (`cities.json`)

Lista di 226 città. Per ciascuna: `id`, `name`, `iso`, `lat`, `lon` (il punto della città), `pop`, `area_km2`, `extent` (riquadro `[x0, y0, x1, y1]` della forma, km), e tre
insiemi di coordinate nello stesso sistema locale dei quartieri (km, equirettangolare centrato su `lat`, `lon`, y verso nord):

| campo | significato |
|---|---|
| `city` | la **forma**: il confine ufficiale della città (OpenStreetMap, o geoBoundaries per Il Cairo e Alessandria) **meno il mare**; l'anello esterno in un verso, i buchi (enclave, isole) nel verso opposto |
| `water` | l'acqua da disegnare **sopra** la forma: mare, laghi, specchi d'acqua (OpenStreetMap; per le inquadrature oltre 300 km i laghi sono di Natural Earth 10m e le coste di OpenStreetMap) |
| `rivers` | i fiumi come polilinee |

Gli altri campi (`cont`, `sub`, `region`, `fame`) servono all'app. Il registro dei confini scelti, con il livello e la nota di revisione di ogni città, è in
`pipeline/content/city_boundaries.json` (`status`: `approvata` e `autonoma` hanno la forma nuova, `attuale` quella di Natural Earth); le 33 città aggiunte
(30 italiane, Praga, Amsterdam, Zurigo) sono in `pipeline/content/city_additions.json`. `pipeline/36_city_boundaries.py` scarica i confini, `pipeline/37_footprints.py`
calcola le forme e l'acqua (anteprima) e le applica; `35_ghsl_download.py` serve solo a un controllo interno (la quota di terra costruita) e nessun dato GHSL è nel
database. Gli script vanno lanciati dentro il progetto dell'app (usano le sue cartelle `app/src/main/assets` e `pipeline/cache`).

## Come sono scelte le zone

Per ogni città si prendono i confini che intersecano il comune (amministrativi `admin_level` 9–11, 6–11 per le città
estere, e aree `place=suburb|quarter|neighbourhood|borough`), si ritagliano sul comune e si raggruppano per livello. Si sceglie
il livello che copre meglio il comune senza sovrapposizioni (5–120 zone); le città senza un livello adatto sono escluse. In circa
95 comuni italiani sopra i 30.000 abitanti OSM ha i quartieri solo come punti e non come poligoni: sono fuori.

Per le città aggiunte dopo (`64_world_hoods.py`) le zone sono le unità amministrative **dentro il confine della città** (le unità stesse per le
città composte, altrimenti il livello interno di OpenStreetMap che copre meglio la forma), ritagliate sul confine: il mare non entra.
Dove il livello disponibile copre solo una parte della città, i quartieri coprono quella parte.

## Rigenerare

```
pip install shapely
python pipeline/60_italy_cities.py   # elenco dei comuni italiani da Wikidata (QLever)
python pipeline/61_osm_hoods.py      # scrive app/src/main/assets/hoods.json (copia pubblicata qui in hoods.json)
python pipeline/62_hood_names.py     # aggiunge `sub` alle zone numerate (Municipio 9 → Niguarda · Affori · ...)
python pipeline/64_world_hoods.py    # città del mondo; usa il registro dei confini (pipeline/content/city_boundaries.json)
python pipeline/36_city_boundaries.py  # confini delle città del registro (OpenStreetMap)
python pipeline/37_footprints.py       # forme e acqua (anteprima); con --applica le scrive in cities.json
```

## Città incluse (177, 4612 zone, 121 con `sub`)

| Città | Paese | Zone | Fonte |
|---|---|---|---|
| Bari | IT | 5 | OpenStreetMap |
| Bergamo | IT | 8 | OpenStreetMap |
| Bologna | IT | 6 | OpenStreetMap |
| Bolzano | IT | 5 | OpenStreetMap |
| Brescia | IT | 33 | OpenStreetMap |
| Brindisi | IT | 10 | OpenStreetMap |
| Cagliari | IT | 31 | OpenStreetMap |
| Campobasso | IT | 9 | OpenStreetMap |
| Catania | IT | 6 | OpenStreetMap |
| Cesena | IT | 12 | OpenStreetMap |
| Faenza | IT | 5 | OpenStreetMap |
| Firenze | IT | 5 | OpenStreetMap |
| Genova | IT | 9 | OpenStreetMap |
| Grosseto | IT | 8 | OpenStreetMap |
| Imola | IT | 12 | OpenStreetMap |
| Livorno | IT | 7 | OpenStreetMap |
| Merano | IT | 14 | OpenStreetMap |
| Messina | IT | 6 | OpenStreetMap |
| Milano | IT | 9 | OpenStreetMap |
| Modena | IT | 21 | OpenStreetMap |
| Napoli | IT | 10 | OpenStreetMap |
| Palermo | IT | 8 | OpenStreetMap |
| Parma | IT | 13 | OpenStreetMap |
| Prato | IT | 9 | OpenStreetMap |
| Reggio Emilia | IT | 67 | OpenStreetMap |
| Roma | IT | 15 | OpenStreetMap |
| San Benedetto del Tronto | IT | 16 | OpenStreetMap |
| Sassuolo | IT | 11 | OpenStreetMap |
| Siena | IT | 32 | OpenStreetMap |
| Torino | IT | 9 | OpenStreetMap |
| Trento | IT | 12 | OpenStreetMap |
| Trieste | IT | 7 | OpenStreetMap |
| Venezia | IT | 6 | OpenStreetMap |
| Verona | IT | 8 | OpenStreetMap |
| Viterbo | IT | 15 | OpenStreetMap |
| Kabul | AF | 14 | OpenStreetMap |
| Buenos Aires | AR | 48 | OpenStreetMap |
| Vienna | AT | 23 | OpenStreetMap |
| Brisbane | AU | 193 | OpenStreetMap |
| Melbourne | AU | 21 | OpenStreetMap |
| Perth | AU | 22 | OpenStreetMap |
| Sydney | AU | 22 | OpenStreetMap |
| Baku | AZ | 12 | OpenStreetMap |
| Bruxelles | BE | 19 | OpenStreetMap |
| Belo Horizonte | BR | 9 | OpenStreetMap |
| Campinas | BR | 7 | OpenStreetMap |
| Curitiba | BR | 65 | OpenStreetMap |
| Fortaleza | BR | 120 | OpenStreetMap |
| Porto Alegre | BR | 94 | OpenStreetMap |
| Recife | BR | 92 | OpenStreetMap |
| Rio de Janeiro | BR | 165 | OpenStreetMap |
| Salvador | BR | 84 | OpenStreetMap |
| San Paolo | BR | 96 | OpenStreetMap |
| Minsk | BY | 8 | OpenStreetMap |
| Montréal | CA | 19 | OpenStreetMap |
| Toronto | CA | 25 | OpenStreetMap |
| Vancouver | CA | 22 | OpenStreetMap |
| Kinshasa | CD | 21 | OpenStreetMap |
| Zurigo | CH | 34 | OpenStreetMap |
| Abidjan | CI | 10 | OpenStreetMap |
| Santiago del Cile | CL | 34 | OpenStreetMap |
| Douala | CM | 6 | OpenStreetMap |
| Yaoundé | CM | 7 | OpenStreetMap |
| Canton | CN | 11 | OpenStreetMap |
| Chengdu | CN | 12 | OpenStreetMap |
| Chongqing | CN | 25 | OpenStreetMap |
| Pechino | CN | 16 | OpenStreetMap |
| Shanghai | CN | 16 | OpenStreetMap |
| Shenyang | CN | 10 | OpenStreetMap |
| Tientsin | CN | 16 | OpenStreetMap |
| Wuhan | CN | 13 | OpenStreetMap |
| Xi'an | CN | 11 | OpenStreetMap |
| Barranquilla | CO | 5 | OpenStreetMap |
| Bogotà | CO | 19 | OpenStreetMap |
| Cali | CO | 16 | OpenStreetMap |
| Medellín | CO | 6 | OpenStreetMap |
| L'Avana | CU | 15 | OpenStreetMap |
| Praga | CZ | 22 | OpenStreetMap |
| Amburgo | DE | 103 | OpenStreetMap |
| Berlino | DE | 12 | OpenStreetMap |
| Essen | DE | 50 | OpenStreetMap |
| Francoforte sul Meno | DE | 16 | OpenStreetMap |
| Stoccarda | DE | 23 | OpenStreetMap |
| Algeri | DZ | 46 | OpenStreetMap |
| Quito | EC | 32 | OpenStreetMap |
| Alessandria d'Egitto | EG | 14 | geoBoundaries |
| Il Cairo | EG | 41 | geoBoundaries |
| Barcellona | ES | 10 | OpenStreetMap |
| Madrid | ES | 21 | OpenStreetMap |
| Addis Abeba | ET | 10 | OpenStreetMap |
| Parigi | FR | 20 | OpenStreetMap |
| Leeds | GB | 38 | OpenStreetMap |
| Londra | GB | 32 | OpenStreetMap |
| Accra | GH | 13 | OpenStreetMap |
| Conakry | GN | 5 | OpenStreetMap |
| Atene | GR | 7 | OpenStreetMap |
| Hong Kong | HK | 18 | OpenStreetMap |
| Budapest | HU | 23 | OpenStreetMap |
| Bandung | ID | 30 | OpenStreetMap |
| Giacarta | ID | 5 | OpenStreetMap |
| Medan | ID | 21 | OpenStreetMap |
| Palembang | ID | 16 | OpenStreetMap |
| Surabaya | ID | 31 | OpenStreetMap |
| Tel Aviv | IL | 65 | OpenStreetMap |
| Ahmedabad | IN | 6 | OpenStreetMap |
| Bangalore | IN | 5 | OpenStreetMap |
| Chennai | IN | 15 | OpenStreetMap |
| Haidrābād | IN | 26 | OpenStreetMap |
| Surat | IN | 5 | OpenStreetMap |
| Baghdad | IQ | 17 | OpenStreetMap |
| Esfahan | IR | 15 | OpenStreetMap |
| Mashhad | IR | 13 | OpenStreetMap |
| Teheran | IR | 22 | OpenStreetMap |
| Fukuoka | JP | 5 | OpenStreetMap |
| Hiroshima | JP | 7 | OpenStreetMap |
| Nagoya | JP | 16 | OpenStreetMap |
| Osaka | JP | 23 | OpenStreetMap |
| Sapporo | JP | 10 | OpenStreetMap |
| Tokyo | JP | 23 | OpenStreetMap |
| Nairobi | KE | 11 | OpenStreetMap |
| Phnom Penh | KH | 14 | OpenStreetMap |
| Pyongyang | KP | 19 | OpenStreetMap |
| Busan | KR | 11 | OpenStreetMap |
| Daegu | KR | 8 | OpenStreetMap |
| Daejeon | KR | 76 | OpenStreetMap |
| Seul | KR | 25 | OpenStreetMap |
| Al Kuwait | KW | 37 | OpenStreetMap |
| Beirut | LB | 12 | OpenStreetMap |
| Casablanca | MA | 8 | OpenStreetMap |
| Rabat | MA | 5 | OpenStreetMap |
| Città del Messico | MX | 16 | OpenStreetMap |
| George Town | MY | 12 | OpenStreetMap |
| Kuala Lumpur | MY | 115 | OpenStreetMap |
| Maputo | MZ | 63 | OpenStreetMap |
| Ibadan | NG | 11 | OpenStreetMap |
| Kano | NG | 8 | OpenStreetMap |
| Lagos | NG | 16 | OpenStreetMap |
| Amsterdam | NL | 8 | OpenStreetMap |
| Lima | PE | 43 | OpenStreetMap |
| Manila | PH | 16 | OpenStreetMap |
| Karachi | PK | 19 | OpenStreetMap |
| Lahore | PK | 5 | OpenStreetMap |
| Katowice | PL | 22 | OpenStreetMap |
| Varsavia | PL | 18 | OpenStreetMap |
| San Juan | PR | 18 | OpenStreetMap |
| Lisbona | PT | 24 | OpenStreetMap |
| Asunción | PY | 57 | OpenStreetMap |
| Doha | QA | 44 | OpenStreetMap |
| Bucarest | RO | 6 | OpenStreetMap |
| Mosca | RU | 128 | OpenStreetMap |
| San Pietroburgo | RU | 111 | OpenStreetMap |
| Singapore | SG | 55 | OpenStreetMap |
| Dakar | SN | 16 | OpenStreetMap |
| Damasco | SY | 16 | OpenStreetMap |
| Lomé | TG | 5 | OpenStreetMap |
| Bangkok | TH | 50 | OpenStreetMap |
| Ankara | TR | 9 | OpenStreetMap |
| Istanbul | TR | 25 | OpenStreetMap |
| Smirne | TR | 11 | OpenStreetMap |
| Kaohsiung | TW | 37 | OpenStreetMap |
| Taipei | TW | 12 | OpenStreetMap |
| Dar es Salaam | TZ | 67 | OpenStreetMap |
| Kharkiv | UA | 9 | OpenStreetMap |
| Kiev | UA | 10 | OpenStreetMap |
| Boston | US | 30 | OpenStreetMap |
| Chicago | US | 8 | OpenStreetMap |
| Los Angeles | US | 31 | OpenStreetMap |
| New York | US | 5 | OpenStreetMap |
| Washington D.C. | US | 8 | OpenStreetMap |
| Tashkent | UZ | 13 | OpenStreetMap |
| Caracas | VE | 32 | OpenStreetMap |
| Valencia | VE | 9 | OpenStreetMap |
| Haiphong | VN | 15 | OpenStreetMap |
| Hanoi | VN | 52 | OpenStreetMap |
| Ho Chi Minh | VN | 102 | OpenStreetMap |
| Sana'a | YE | 10 | OpenStreetMap |
| Città del Capo | ZA | 115 | OpenStreetMap |
