# Places seed

`places.json`: a starter set of Almaty places for development servers (BRQ-04 4.7, places.md §2):
mountains, trails and lakes of the Ile-Alatau foothills, city parks and squares, libraries and a
coworking space, cafes, museums, shopping centres and sports venues.

It is **not** loaded by a migration. Places are curated by staff, so the file goes through the
admin API with `python3 -m tool.local.seed_places` (see `docs/deploy-vm.md`, "Places"); the
script only accepts `localhost` and `dev-*` hosts. Validate the file offline with
`make seed-check`.

## Format

A list of objects. Every key is required:

| key | content |
|---|---|
| `slug` | stable id of the item inside this file (`^[a-z0-9]+(-[a-z0-9]+)*$`); not stored |
| `kind`, `subtype` | `nature` with `mountain`, `trail`, `park`, `lake` or `other`; `venue` with `cafe`, `anticafe`, `sports_hall`, `studio` or `other` |
| `names` | exactly `ru`, `kk`, `en`; the English name is how the loader finds an existing place |
| `short_description`, `how_to_get` | exactly `ru`, `kk`, `en`; `how_to_get` may be null |
| `address` | free text, 3-300 characters |
| `lat`, `lng` | WGS 84; the district is derived from the point by the API |
| `categories` | category slugs of `seed/catalogs/categories.json` |
| `opening_hours` | venues: the seven weekdays, each a list of `{opens, closes}` (`HH:MM`, `00:00`-`00:00` is 24 hours, an empty list is closed); nature places: null |
| `hours_source` | venues: `osm` (the OSM `opening_hours` tag) or `estimate`; nature places: null |
| `access` | nature places: `{season_text, entry_text, pass_required}`, the two texts null or `ru`, `kk`, `en`; venues: null |

## Sources and accuracy

- Coordinates and the `osm` opening hours come from OpenStreetMap (Nominatim search, retrieved
  2026-12-09), © OpenStreetMap contributors, ODbL: https://www.openstreetmap.org/copyright.
- Opening hours marked `estimate` have no source: they are typical hours for that kind of place
  and must be confirmed (and `hours_source` changed) before the place is shown to real users.
- Names, descriptions, access notes and directions were written for this file and have not been
  confirmed on site. `pass_required` marks places inside the Ile-Alatau National Park, where an
  ecological fee is charged at the eco-post.

The API stamps `checked_at` with the day of the load, so on a server the admin's "not checked for
90 days" filter does not find these places; use `hours_source` in this file to see what still
needs a look.

## Adding places

Add an item, run `make seed-check`, then rerun the loader: it creates only the places whose
English name is not on the server yet and never changes an existing one.

## Changing texts

Edit the texts in the file and rerun the loader with `--update-texts`: for every place already on
the server it rewrites the short description, the directions and the access notes from the file
and keeps the other fields (hours, photos, address, categories) as the server has them.
