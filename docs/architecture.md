# Architecture

How Birdlist works, for developers. For running it, see the [runbook](runbook.md); for using it, the
[user guide](usage.md).

## Overview

```
static/index.html  ── fetch/JSON ──►  server.py (FastAPI, 127.0.0.1:8765)  ──►  pipeline.py (models, species lists)
 single-page UI                        routes, background threads,                YOLO11 + BioCLIP 2 (OpenCLIP)
 review, counting, export choices      state.json persistence, CSV/zip export     iNaturalist + eBird taxonomy
                                              │
                                              ▼
                                  outings/<id>/state.json, preview/, thumb/      data/ caches
```

Three files hold all the code:

| File | Lines | Role |
|---|---|---|
| `pipeline.py` | ~260 | EXIF reading, eBird taxonomy and iNaturalist species list (cached), model wrapper (`Models`): tiled detection, bird check, reflection check, species classification, frame embeddings; stop grouping (`stop_breaks`). |
| `server.py` | ~540 | FastAPI app: outing creation (upload, path, Google Photos album), background processing and re-identification, state persistence, species search, CSV and zip export. Species count classes (`ONCE_FAMILIES`, `TERRITORY_FAMILIES`). |
| `static/index.html` | ~1170 | Vanilla JS and CSS, no build step. All review logic: box kinds, counting (`photoCounts`, `tally`, `countRule`, `rows`), stops, flock estimates, photo picks, required-field checks, keyboard handling. |

Design choices that shape the code:

- **The client owns counting.** The server stores the raw material (boxes, flocks, stops, overrides) and the client
  derives counts. At download time the client writes its final numbers and photo picks into `state.final`, and the
  server exports those. A simpler server-side count (`checklist()`) exists only as a fallback when `final` is absent.
- **One JSON file per outing.** `state.json` is rewritten whole on every change (atomic rename under a process-wide
  lock). The client saves with a 500 ms debounce and sends all user-editable fields.
- **Background threads, not a job queue.** Processing and re-identification run in daemon threads that merge their
  results into the latest `state.json` after each photo. The client polls every 2 seconds while either is running.
- **Models load once, in the background.** `server.py` starts a thread at import that builds `pipeline.Models()` and
  sets `models_ready`; any work needing the models waits on that event.

## Pipeline

### 1. Import (`new_outing`)

For each file (sorted by name): read EXIF `DateTimeOriginal` (or `DateTime`), GPS, and camera model (tag 272). Photo
ids are `p0000`, `p0001`, …. The outing's place comes from `guess_place(name)`:

1. Strip dates matching `\d{1,2}[-_./]\d{1,2}[-_./]\d{2,4}` from the name. If what's left is empty or generic
   (`GENERIC`: "Outing", "Photos", "IMG", "Downloads", "Google Photos album" and similar), stop: no place.
2. `past_place`: newest earlier outing whose name's or location's first word equals the query's first word
   (case-insensitive) and that has coordinates; reuse its location, coordinates, state and country.
3. Else Nominatim search (limit 1, 15 s timeout). State is the suffix of `ISO3166-2-lvl4` (e.g. `US-CA` → `CA`),
   country is `country_code` upper-cased. On any failure the coordinates are `None`.
4. The first photo with GPS overrides latitude and longitude.

Files Pillow can't open (`UnidentifiedImageError`, `OSError`) are skipped into `state.skipped`; if none open, the
import fails with 400. HEIC opens through `pillow-heif`, registered in `pipeline.py`. Uploaded, zipped and album files
are written through `unique()`, so repeated names become `name-2.ext`, `name-3.ext`.

The clock correction comes from `camera_clock.py`: the location's time zone less the one the camera saved in its photos
(EXIF `OffsetTimeOriginal`), else the camera's stored offset in `data/cameras.json`. Defaults: protocol Traveling, 1 observer,
complete false. If the outing has coordinates, processing starts in a thread; otherwise `needs_place` is set and it
waits for `POST /process`.

### 2. Species list (`regional_species`)

- iNaturalist `observations/species_counts`: `iconic_taxa=Aves`, `quality_grade=research`, `radius=30` km,
  `per_page=500`, and, if any photo has a time, `month` set to the first timed photo's month and its two neighbours
  (raw camera time, before clock correction).
- Each taxon is matched to the eBird taxonomy by scientific name; unmatched taxa are dropped. The iNat observation
  count is kept as `count` and used as a prior.
- Cached as `data/inat_{lat:.2f}_{lng:.2f}_{radius}_{month}.json`.
- Processing never runs without coordinates (see Import). A failed request raises, which stops processing with
  `state.error` set (below).

The eBird taxonomy is `api.ebird.org/v2/ref/taxonomy/ebird?fmt=csv&cat=species` (species category only), cached at
`data/ebird_taxonomy.csv` and loaded at server start into `TAX` (by scientific name) and `TAX_BY_CODE`.

### 3. Per-photo processing (`process`)

`process` wraps `_process` so that it always ends with `processing = false`, storing any exception in
`state.error`. For each photo in order (photos already `done` from an earlier run are skipped, apart from computing
their stop embedding from the preview):

1. Load with EXIF orientation applied, convert to RGB.
2. Save `preview/<id>.jpg` (2400 px, quality 85) and `thumb/<id>.jpg` (320 px, quality 75).
3. Compute a whole-frame BioCLIP 2 embedding from the 2400 px preview (for stops).
4. Detect, then classify (below), on the full-resolution image.
5. Assign box ids `<photo id>-<k>`, `user: false`; mark `done`. On an exception, store `error` and mark `done`
   with no boxes.
6. Merge `dets`, `done`, `error` into the current `state.json` (so user edits to other photos survive).

After the loop: `auto_breaks = stop_breaks(times, embeddings)` and `processing = false`.

At server start, `resume_stuck()` restarts processing for any outing still marked `processing`, and re-identification
for any with a non-null `relabel`, since those were cut off by a stop.

### Detection (`Models.detect`)

YOLO11-L (`yolo11l.pt`), COCO class 14 (bird), on MPS if available else CPU.

| Parameter | Value |
|---|---|
| Confidence threshold | 0.15 |
| Working size | Photo scaled so its long side is at most 3840 px |
| Passes | Whole frame resized to 1280 px long side, plus 1280 × 1280 tiles |
| Tile overlap | 0.25 (stride 960 px) |
| Tile-edge fragments | A box within 3 px of a tile edge that is not a photo edge is discarded; a neighbouring tile has it whole |
| NMS | IoU 0.4 over all passes |
| Containment | A box with more than 40% of its area inside a larger kept box is dropped |

Each box is stored normalised (`x`, `y`, `w`, `h` in 0..1), with `det` (detector confidence) and `px` (longest side in
original-image pixels).

### Bird check, reflections, species (`Models.classify`)

- **Crops**: square, centred on the box, side 1.25 × the box's longest side, preprocessed by OpenCLIP; batches of 32.
- **Species**: text prompt per regional species, `"a photo of {scientific} with common name {common}."`, encoded in
  batches of 128 and cached per species list. Score = `logit_scale.exp() * cos_sim + 0.3 * log(count / total)`;
  softmax; top 3 kept as `guesses` (`code`, `common`, `p`). `code` is the top guess.
- **Bird check (`bird`)**: softmax over 2 bird prompts and 11 not-bird prompts (plant, grass seed heads, leaf, tree
  branch, reeds, rock, mud, water ripples, sky, building, Plantae); `bird` is the summed probability of the bird
  prompts.
- **Reflections (`reflection: true`)**: for each pair where box B sits below box A with horizontal overlap above 60%
  of the narrower width, width ratio 0.6 to 1.6, height ratio 0.4 to 1.6, and vertical gap between −0.5 and 0.6 of
  A's height: compare 48 × 48 grayscale, standardised patches. B is a reflection if the flipped correlation is above
  0.3 and at least 0.05 above the unflipped correlation.

### Stops (`stop_breaks`)

For consecutive photos (in file-name order), a new stop starts unless the time gap is 0 to 5 s (a burst), or 0 to
120 s with frame-embedding cosine similarity at least 0.82. A missing time starts a new stop. The result is
`auto_breaks`, a boolean per photo.

### Re-identification (`relabel`)

`POST /relabel` rebuilds the species list for the current `meta.lat/lng` and re-runs `classify` on every photo with
boxes, from the original file or the 2400 px preview (`load_photo`). Boxes are kept. For each box, `guesses` are
replaced; `code` is replaced unless `user` is true. Progress is in `state.relabel` (`{done, total}`), set to null
when finished.

### Drawn boxes (`POST /classify`)

A box drawn by the user is classified against the outing's stored species list, from the original or preview. Only the
guesses are returned; the client creates the box (`id` `<photo>-u<n>`, `det: 1`, no `px`, `user: false`).

## state.json

One file per outing, `outings/<id>/state.json`.

### Top level

| Field | Type | Set by | Meaning |
|---|---|---|---|
| `id` | string | server | `YYYYMMDD-HHMMSS-xxxx` |
| `name` | string | server | Folder, zip or album name |
| `created` | number | server | Unix time |
| `meta` | object | both | Checklist details (below) |
| `photos` | array | both | One per photo (below) |
| `species` | object | server | Regional list, `code → {sci, common, code, order, count}` |
| `species_at` | [lat, lng] | server | Location the species list was built for; the client compares it with `meta` to offer re-identification |
| `processing` | bool | server | First pass running |
| `relabel` | object or null | server | `{done, total}` while re-identifying |
| `error` | string or null | server | Why processing last stopped; cleared by `POST /process` |
| `needs_place` | bool | server | No coordinates at import, so processing waits for them |
| `skipped` | array | server | `{name, reason}` for files that couldn't be opened at import |
| `auto_breaks` | bool[] or null | server | Per photo, whether it starts a new stop |
| `breaks` | object | client | `photo id → bool`, user override of `auto_breaks` (true = split before this photo, false = join) |
| `counts` | object | client | `code → number`, counts typed by the user or accepted from a suggestion |
| `via` | object | client | `code → "stops"` when `counts[code]` came from accepting the summed-stops suggestion |
| `summable` | object | client | `code → true` when the user allowed a once/rare species to be summed across stops |
| `extra` | string[] | client | Species added without photos |
| `stars` | object | client | `code → [photo id]`, photos chosen for upload; absent means automatic |
| `final` | object | client | Written at download: `code → {n, comment, photos}`, the counts and photos the export uses |

`GET /api/outings/{id}` also returns `names`: `code → {common, sci, band, order, family, cls}` for every code
referenced, where `band` is the banding code and `cls` is `once`, `territory` or `flock`. It is not stored.

### meta

| Field | Meaning |
|---|---|
| `location`, `lat`, `lng`, `state`, `country` | Place; codes as eBird expects (`CA`, `US`) |
| `camera` | EXIF model, or `unknown` |
| `clock_offset_min` | Minutes added to every photo time. Recomputed on save from `camera_tz` and the location until the owner types a time |
| `camera_tz` | Minutes east of UTC the camera's clock was set to, if most photos say so |
| `clock_typed` | True once the owner typed the start time: `clock_offset_min` then stands, and is remembered in `data/cameras.json` |
| `first`, `last` | Earliest and latest raw EXIF times (ISO, no time zone). If the photos have none, the start time typed in Details is stored in both, less `clock_offset_min` |
| `time_manual` | True when `first` was typed in rather than read from photos |
| `duration` | Minutes; set by the client (defaults to `last − first`, minimum 1) |
| `protocol` | `Traveling`, `Stationary` or `Incidental` |
| `observers` | Number |
| `distance_mi` | Miles (string or number) |
| `complete` | All species reported |
| `comments` | Checklist comments |

### photos[]

| Field | Meaning |
|---|---|
| `id` | `pNNNN` |
| `name`, `src` | File name; absolute path of the original |
| `time` | EXIF time, ISO, raw (no clock offset) |
| `gps` | `[lat, lng]` or null |
| `done` | Processed |
| `error` | Exception text if processing failed |
| `dets` | Boxes (below) |
| `flocks` | Flock estimates: `{id, x, y, w, h, code, n}`, normalised coordinates |
| `ignored` | Left out of all counts, lists and uploads |

### dets[] (boxes)

| Field | Meaning |
|---|---|
| `id` | `<photo>-<k>` from detection, `<photo>-u<n>` when drawn |
| `x`, `y`, `w`, `h` | Normalised box |
| `det` | Detector confidence (1 for drawn boxes) |
| `px` | Longest side in original pixels (absent for drawn boxes) |
| `bird` | Probability the crop is a bird |
| `reflection` | Present and true if judged a reflection |
| `guesses` | Top 3 `{code, common, p}` |
| `code` | Current species |
| `user` | Confirmed or corrected by the user |

`PUT /api/outings/{id}` accepts `meta`, `counts`, `extra`, `stars`, `breaks`, `summable`, `via`, `final`, and from
`photos` only `dets`, `flocks` and `ignored`, and only for photos already `done`.

## Box kinds and counting rules

All in `static/index.html`.

### Box kinds (`weak`, `kind`, `counted`)

| Kind | Rule | Counted |
|---|---|---|
| `mine` (green) | `user` | Yes |
| `faint` (grey, hidden by default) | `det < 0.3` or `bird < 0.5` or `px < 80` or `reflection` | No |
| `unsure` (orange) | top guess `p < 0.6` or `det < 0.4` or `px < 120` | No |
| `model` (blue) | otherwise | Yes |

A box counts only if it also has a `code`. Photos that are not `done` or are `ignored` contribute nothing.

### Counts

- **`photoCounts(photo)`**: counted boxes per species, except boxes whose centre lies inside a flock estimate of the same
  species; plus each flock's `n`.
- **`stopOf()`**: stop index per photo, from `breaks[id]`, else `auto_breaks[i]`, else no break.
- **`tally()`**: per species, `auto` = max over photos (and `src`, the photo it comes from), number of photos, and per
  stop the max; `likely` = sum of the per-stop maxima.
- **`countRule(code)`**: `flock` if `summable[code]`; `rare` if the species is not in the regional list or has
  `count < 3`; otherwise the server's `cls`: `once` for families in `ONCE_FAMILIES`, `territory` for
  `TERRITORY_FAMILIES`, else `flock`.
- **`rows()`**: every species in the tally, in `extra`, or in `counts`. Count `n = counts[code] ?? auto` (`auto` is 1
  for an unphotographed `extra` species). A suggestion `likely` is offered when `likely > auto` and the rule is not
  `once` or `rare`. Rows with `n = 0` are kept only if the user typed 0. Sorted by eBird taxonomic order.

`territory` and `flock` behave the same; they differ only in the suggestion's wording ("separate stops" versus
"separate groups").

`ONCE_FAMILIES` (`server.py`): Accipitridae, Falconidae, Pandionidae, Cathartidae, Ardeidae, Laridae, Pelecanidae,
Phalacrocoracidae, Threskiornithidae, Sulidae, Gaviidae, Corvidae, Hirundinidae, Apodidae, Tytonidae, Strigidae,
Ciconiidae, Gruidae.

`TERRITORY_FAMILIES`: Passerellidae, Troglodytidae, Parulidae, Tyrannidae, Mimidae, Regulidae, Cisticolidae, Paridae,
Aegithalidae, Sittidae, Certhiidae, Polioptilidae, Picidae, Trochilidae, Paradoxornithidae, Cardinalidae,
Vireonidae, Turdidae.

### Photo picks

`stars[code]` if set, else `autoPhotos(code)`: the photo the count comes from plus `bestPhoto(code)`, the photo with the
largest `w × h × confidence` counted box. At download, `final[code].photos` is the pick list minus ignored photos, and
`final[code].comment` is a sentence describing how the count was reached (`methodNote`).

## HTTP API

All routes are in `server.py`. Bodies are JSON unless marked form.

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | The single-page UI (`static/index.html`) |
| GET | `/api/status` | `{models: bool}`: whether models have loaded |
| GET | `/api/outings` | Outings, newest first: `{id, name, photos, done}` |
| POST | `/api/outings/upload` | Form `name`, `files[]` (photos and/or zips). Copies to `outings/_uploads/<hex>/`, creates the outing. Returns `{id}` |
| POST | `/api/outings/from-path` | Form `path`: a folder on the server's disk (top level only, read in place). Returns `{id}` |
| POST | `/api/outings/from-album` | Form `url`: Google Photos share link. Starts a download job. Returns `{job}` |
| GET | `/api/imports/{job}` | Album job progress: `{done, total, name, id, error}`; `id` is set when the outing exists |
| GET | `/api/outings/{oid}` | Full state plus `names` |
| PUT | `/api/outings/{oid}` | Save user-editable fields (see above); returns `{ok, clock_offset_min}`. A newly typed clock correction is remembered in `data/cameras.json` |
| GET | `/api/outings/{oid}/img/{kind}/{pid}.jpg` | `kind` is `preview` or `thumb`; cached for a day |
| POST | `/api/outings/{oid}/process` | Start or resume processing (photos not yet `done`). 409 if busy, 400 if no coordinates |
| POST | `/api/outings/{oid}/relabel` | Start re-identification. 409 if busy, 400 if no coordinates |
| POST | `/api/outings/{oid}/classify` | `{pid, box: {x, y, w, h}}` → `{guesses, names}` for a drawn box. Blocks until models load |
| GET | `/api/species?q=&oid=&limit=12` | Taxonomy search: substring of common or scientific name, exact banding code or species code. Regional species first, then prefix matches. Each result has `local` |
| POST | `/api/outings/{oid}/export.json?min_det=0.3` | "Add to Birdbook": re-reads the Google Photos album (new crops and links; `album_gone` on photos taken out of it), then rewrites `export.json`. Returns `{ok, album: {recropped, gone, new} or {error} or null}`. 400 without a checklist |
| GET | `/api/outings/{oid}/export.csv?min_det=0.3` | eBird CSV (below). 400 for Traveling without distance |
| GET | `/api/outings/{oid}/photos.zip?min_det=0.3` | Picked photos as `media/<Common Name>/<file>`, stored uncompressed; written to `outings/<oid>/photos.zip` then sent |

`min_det` is only used by the server-side fallback count; the client always sends 0.3.

The Google Photos import (`album_items`) fetches the share page, extracts the `AF_initDataCallback` block with key
`ds:1` (the first 300 items), fetches the pages after it with the page's own `snAcKc` request, and fails if it ends up
with fewer items than Google's count for the album. It takes each item's base URL plus `=d` (the original file with EXIF), and the album title from the same data.
`import_album` downloads with six parallel workers, keeps the server's file name from `Content-Disposition`
(de-duplicating clashes with part of the item key), skips non-photo files, then calls `new_outing`.

## eBird CSV

eBird Record Format (Extended): no header row, one row per species with `n > 0`, in taxonomic order. Every row repeats
the checklist fields.

| # | Column | Source |
|---|---|---|
| 1 | Common name | eBird taxonomy |
| 2 | Genus | First word of scientific name |
| 3 | Species | Rest of scientific name |
| 4 | Number | `final[code].n` |
| 5 | Species comments | Empty |
| 6 | Location name | `meta.location` |
| 7 | Latitude | `meta.lat` |
| 8 | Longitude | `meta.lng` |
| 9 | Date | `MM/DD/YYYY` of `first + clock_offset_min` |
| 10 | Start time | `HH:MM` of the same |
| 11 | State/province | `meta.state` |
| 12 | Country | `meta.country` |
| 13 | Protocol | `meta.protocol` |
| 14 | Number of observers | `meta.observers` |
| 15 | Duration (min) | `meta.duration`, else `last − first` |
| 16 | All observations reported | `Y` / `N` from `meta.complete` |
| 17 | Distance (miles) | `meta.distance_mi` for Traveling, else empty |
| 18 | Area | Empty |
| 19 | Checklist comments | `meta.comments` |

The client enforces the other required fields before enabling the download (`renderExport`): distance for Traveling,
duration unless Incidental, observers, a start time, state and country, and a two-letter country (it maps common ISO
3166 alpha-3 codes to alpha-2).

## Known limitations and ideas

Grounded in the current code:

- **No per-species comments in the CSV.** `final[code].comment` is computed (how the count was reached) but column 5
  is written empty. Exporting it would document counts for eBird reviewers.
- **Species-level taxonomy only** (`cat=species`): no "sp.", slash, hybrid or subspecies entries.
- **One location per outing**, one species list for all photos. Per-photo GPS is read but only the first is used.
- **`from-path` doesn't recurse** into subfolders.
- **Failed photos aren't retried**: a photo whose processing raised is `done` with an `error`; resume skips it.
- **Concurrency**: `write_state` is locked, but read-modify-write sequences are not, so a save that lands while a
  background thread is merging a photo can be lost (small window).
- **No outing management**: no delete, rename or move in the UI or API.
- **Google Photos** depends on the page's embedded data format and its undocumented request for
  the pages after the first 300 items; either may change.
- Ideas: export species comments; a time-entry field for photos without EXIF; a "retry failed photos" action; per-stop
  locations from GPS for traveling outings; a delete button.
