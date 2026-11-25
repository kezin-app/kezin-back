# Sources

Boundaries, centers and the city bounding box in this folder are derived from
**OpenStreetMap** data.

**© OpenStreetMap contributors.** The data is available under the Open Database License
(ODbL) 1.0: https://www.openstreetmap.org/copyright — this derived dataset is distributed under
the same licence and must keep this attribution.

- Origin: OpenStreetMap administrative boundary relations (city: `admin_level=4`;
  districts: `admin_level=6`), retrieved through the Nominatim `/lookup` API
  (`https://nominatim.openstreetmap.org/lookup`, `format=jsonv2`, `polygon_geojson=1`).
- Retrieval date: 2026-11-25 (UTC).
- OSM data timestamp: not recorded (the saved Nominatim response has no status).
- Processing: `backend/tool/seed/build_catalog_seed.py` — shared-border Douglas-Peucker
  simplification with tolerance 0.0001° (6 decimals),
  RFC 7946 ring orientation, centers from the OSM label point when inside the boundary.
- Names: official RU/KK/EN names curated in the build script, not taken from OSM tags.
- Languages and categories: not derived from OSM.

## Geometry figures

The OSM district boundaries themselves leave some city area in no district; the dataset keeps
them faithful to OSM rather than closing those gaps.

| measure | raw OSM | committed (simplified) |
|---|---|---|
| district vertices | 7254 | 2100 |
| largest overlap of two districts | 0 m² | 0 m² |
| city area in no district | 1208005 m² | 1300134 m² |
| gap between districts (validator measure) | 728397 m² | 780637 m² |

## Relations

| item | OSM relation |
|---|---|
| almaty | [2465058](https://www.openstreetmap.org/relation/2465058) |
| alatau | [3072216](https://www.openstreetmap.org/relation/3072216) |
| almaly | [3072807](https://www.openstreetmap.org/relation/3072807) |
| auezov | [3072808](https://www.openstreetmap.org/relation/3072808) |
| bostandyk | [3390291](https://www.openstreetmap.org/relation/3390291) |
| zhetysu | [3072130](https://www.openstreetmap.org/relation/3072130) |
| medeu | [3072217](https://www.openstreetmap.org/relation/3072217) |
| nauryzbay | [5460063](https://www.openstreetmap.org/relation/5460063) |
| turksib | [3072001](https://www.openstreetmap.org/relation/3072001) |
