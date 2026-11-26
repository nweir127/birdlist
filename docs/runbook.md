# Runbook

How to install, run, maintain and troubleshoot Birdlist. For using the app, see the [user guide](usage.md); for how it
works inside, see [architecture](architecture.md).

## Requirements

| | |
|---|---|
| OS | macOS on Apple Silicon is the tested setup. Linux and Intel Macs should work, on the CPU only. |
| Accelerator | Apple GPU via PyTorch MPS if available, else CPU (`pipeline.py`: `DEVICE`). CUDA is not used even if present. |
| Python | 3.12 (the existing `.venv` uses 3.12.11). |
| Disk | About 2 GB for model weights, plus several GB for PyTorch and other packages. Outings need about 0.4 to 0.6 MB per photo for previews, plus the copied originals (see
[Where data lives](#where-data-lives)). |
| Memory | Both models stay loaded for the life of the server. Allow several GB of RAM (rough estimate, not measured). |
| Network | Needed on first run, for each new location or month, for place lookups, and for Google Photos imports. See [External services](#external-services). |
| Browser | Tested in Chrome. Drag-and-drop of folders uses `webkitGetAsEntry`. |

## Install

```sh
git clone https://github.com/nweir127/birdlist.git
cd birdlist
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

With [uv](https://docs.astral.sh/uv/) instead: `uv venv --python 3.12 && uv pip install -r requirements.txt`.

The virtual environment must be at `.venv/` in the project folder; `run.sh` runs `.venv/bin/python` directly.

`requirements.txt` pins exact versions of FastAPI, Uvicorn, python-multipart, httpx, Pillow, NumPy, PyTorch,
torchvision, open_clip_torch and Ultralytics.

## First run

```sh
./run.sh
```

`run.sh` changes into the project folder, opens <http://localhost:8765> in the default browser (macOS `open`), then
starts the server with `.venv/bin/python server.py`. The browser may open before the server is listening; reload the
page after a few seconds.

On the first start, three downloads happen:

| What | When | Where it goes | Size (approximate) |
|---|---|---|---|
| eBird taxonomy (species only, CSV) | At server import, before it starts listening | `data/ebird_taxonomy.csv` | 1.5 MB |
| YOLO11-L weights (`yolo11l.pt`) | In a background thread after startup, by Ultralytics if the file is missing | Project folder | 50 MB |
| BioCLIP 2 (`hf-hub:imageomics/bioclip-2`) | Same background thread, via OpenCLIP and the Hugging Face hub | `~/.cache/huggingface/hub/models--imageomics--bioclip-2/` (or `$HF_HOME`) | 1.7 GB |

The server answers requests while the models load. Outings can be created, but identification waits until the models
are ready. Check with:

```sh
curl -s http://127.0.0.1:8765/api/status      # {"models": false} while loading, {"models": true} when ready
```

On later starts nothing is downloaded; loading the models from disk still takes a little while.

### Running without run.sh

On Linux, or to avoid opening a browser, start the server directly:

```sh
cd /path/to/birdlist && .venv/bin/python server.py
```

(`run.sh` chains `open … && exec …`, so on a system without the macOS `open` command it stops before starting the
server.)

## Starting and stopping

- **Start**: `./run.sh`, or `.venv/bin/python server.py`. The server binds to `127.0.0.1:8765` only; the host and
  port are hard-coded at the bottom of `server.py`.
- **Logs**: Uvicorn access logs and Python tracebacks go to the terminal. To keep them, redirect output, for example
  `.venv/bin/python server.py >> server.log 2>&1`.
- **Stop**: Ctrl-C in the terminal, or `kill` the Python process (`lsof -ti :8765` finds it).
- **Restart effects**: processing and re-identification run in background threads. Stopping the server mid-run
  leaves that outing marked as busy (`processing: true` or a non-null `relabel` in its `state.json`), and nothing
  resumes it on restart. See [Outing stuck after a restart](#outing-stuck-after-a-restart). Google Photos import
  progress is held in memory and is lost on restart.

There is no authentication. Do not expose the port beyond localhost.

## Where data lives

All paths are relative to the project folder. Everything under `outings/` and `data/`, the weights and logs are
listed in `.gitignore`.

| Path | What it is | Safe to delete? |
|---|---|---|
| `outings/<id>/` | One outing. `<id>` is `YYYYMMDD-HHMMSS-xxxx` (creation time plus 4 random hex digits). | Deletes the outing. |
| `outings/<id>/state.json` | The whole outing: details, photos, boxes, IDs, counts, choices. See [architecture](architecture.md#statejson). | No. This is the outing. |
| `outings/<id>/state.json.tmp` | Written then renamed over `state.json` on every save. Normally absent. | Yes, if the server is stopped. |
| `outings/<id>/preview/pNNNN.jpg` | 2400 px (longest side) JPEG copy of each photo, quality 85. Shown in review; used for re-identification and export if the original is gone. | Not recommended: the review screen needs them, and nothing regenerates them. |
| `outings/<id>/thumb/pNNNN.jpg` | 320 px thumbnails, quality 75, for the filmstrip and pickers. | Not recommended, same reason. |
| `outings/<id>/photos.zip` | The last photos export. Rebuilt on each download. | Yes. |
| `outings/<id>/frames.npy` | Left over from an earlier version; the current code neither writes nor reads it. | Yes. |
| `outings/_uploads/<8 hex>/` | Original photos copied in by drag-and-drop, the file pickers, zips (extracted), and Google Photos imports. `state.json` points at these files. | Only if you accept that re-identification and photo export fall back to the 2400 px previews. |
| `data/ebird_taxonomy.csv` | eBird species taxonomy, downloaded once. | Yes; re-downloaded on next start. |
| `data/inat_<lat>_<lng>_<radius>_<month>.json` | Cached iNaturalist species list for a location (rounded to 0.01°), radius (30 km) and month (`None` if photos had no time). | Yes; re-fetched when next needed. |
| `data/cameras.json` | Clock offset in minutes per camera model, e.g. `{"X-T50": 480}`. | Yes; corrections are forgotten. |
| `yolo11l.pt` | YOLO11-L weights. | Yes; re-downloaded on next start. |
| `~/.cache/huggingface/hub/models--imageomics--bioclip-2/` | BioCLIP 2 weights (outside the project). | Yes; re-downloaded on next start. |

Outings created from a pasted folder path do not copy anything: `state.json` stores the absolute path of each
original. Moving or deleting those originals has the same effect as deleting `_uploads` (see
[Originals moved after import](#originals-moved-after-import)).

Disk use: previews and thumbnails took 0.4 to 0.6 MB per photo in the outings so far. Copied originals are whatever
the camera wrote (about 18 MB per photo for the 40 MP Fujifilm JPEGs used so far); `_uploads` is usually the largest
folder by far.

## Backing up and deleting outings

There is no delete or export-outing function in the app.

- **Back up** an outing: copy `outings/<id>/`. To keep full-resolution photos, also copy the originals it points to
  (`grep -o '"src": "[^"]*"' outings/<id>/state.json` lists them; uploaded ones are under `outings/_uploads/`).
- **Restore**: put the folder back under `outings/`. It reappears on the home page; the list is read from disk on
  each request.
- **Delete** an outing: stop editing it, then `rm -r outings/<id>`. To reclaim the space of its originals, delete the
  `_uploads/<dir>` named in its `src` paths; check no other outing points to the same folder first (each upload or
  album import gets its own folder, so normally none does).
- **Move the app**: copy the whole project folder. `src` paths in `state.json` are absolute, so after a move the
  outings fall back to previews for re-identification and export unless you rewrite the paths.

## Resetting caches

| To reset | Delete | Effect |
|---|---|---|
| Species lists | `data/inat_*.json` | Each outing's next processing or re-identification re-fetches the list from iNaturalist. Existing IDs don't change until you re-identify. |
| One location's list | the matching `data/inat_<lat>_<lng>_30_<month>.json` | As above, for that place and month. |
| Camera clock corrections | `data/cameras.json`, or edit the JSON | New outings start with no correction. Existing outings keep their own `clock_offset_min`. Note that saving any outing's details writes its offset back to this file. |
| eBird taxonomy | `data/ebird_taxonomy.csv` (with the server stopped) | Re-downloaded on next start. Do this after eBird's annual taxonomy update. |
| Models | `yolo11l.pt`, the BioCLIP 2 folder in the Hugging Face cache | Re-downloaded on next start. |

Restart the server after deleting the taxonomy; it is loaded once at startup.

## External services

| Service | Endpoint | When | Sent |
|---|---|---|---|
| eBird | `api.ebird.org/v2/ref/taxonomy/ebird?fmt=csv&cat=species` | Server start, only if `data/ebird_taxonomy.csv` is missing | Nothing identifying |
| iNaturalist | `api.inaturalist.org/v1/observations/species_counts` | Processing a new outing, or re-identifying, when no cached list exists for that location and month | Latitude, longitude, 30 km radius, three-month window, `iconic_taxa=Aves`, research grade |
| OpenStreetMap Nominatim | `nominatim.openstreetmap.org/search` | Creating an outing, unless an earlier outing's name matches | The outing name with dates stripped (User-Agent `birdlist-poc`) |
| Google Photos | The pasted share link, then each photo's original (`=d`) | Only when you paste an album link | The link |
| Hugging Face, Ultralytics (GitHub) | Model downloads | First start, or after deleting the weights | Nothing identifying |
| Google Fonts | `fonts.googleapis.com` | Loading the page (two web fonts) | Standard browser request |

Photos themselves are never sent anywhere. The eBird upload is done by you, in eBird's website.

## Performance

- **Identification**: about 2 seconds per photo for 40 MP (7728 × 5152) JPEGs on an Apple M4 Pro, measured from the
  file timestamps of four earlier outings (37 to 88 photos each). Expect a 75-photo outing to take 2 to 3 minutes
  there. Detection cost grows with the number of tiles; photos are first scaled to 3840 px on the long side, so
  larger photos cost about the same.
- **CPU-only machines**: much slower; no measurements yet.
- **Re-identification** skips detection and re-runs only species ID, so it is faster than the first pass (not
  measured). It reloads each original from disk.
- **Drawing a box** identifies it on the spot; this also reloads the full original photo, so it takes a moment on
  large files.
- **Photos zip**: originals are stored uncompressed; the zip can be hundreds of MB.
- Each outing is processed in its own background thread. Two outings imported at once run in parallel and share the
  models, so each is slower.

## Common problems

### Port 8765 already in use

`ERROR: [Errno 48] error while attempting to bind on address ('127.0.0.1', 8765): address already in use`.
Another copy is probably running. Use it, or find and stop it:

```sh
lsof -i :8765          # shows the PID
kill <PID>
```

To use another port, change `port=8765` at the bottom of `server.py` (and the URL in `run.sh`).

### Models still loading

Photos stay at "identifying…" and `GET /api/status` returns `{"models": false}`. Wait. On the first run this includes
the 1.7 GB BioCLIP 2 download. If it never becomes `true`, the loading thread failed; the traceback is in the
terminal. Typical causes: no network on first run, a partial download in the Hugging Face cache (delete the
`models--imageomics--bioclip-2` folder and restart), or a corrupt `yolo11l.pt` (delete it and restart).

### Server fails to start on first run

The eBird taxonomy is downloaded at import time with no error handling. If the download fails or returns an error
page, the server exits with a traceback, or (worse) caches a bad `data/ebird_taxonomy.csv` that then fails to parse.
Delete `data/ebird_taxonomy.csv` and start again with a working connection.

### Outing stuck on "Identifying 0 of N"

If the models are ready and the count never moves, the processing thread died before the first photo. The most likely
cause is the iNaturalist request failing (network error or rate limit), which is not caught. Check the terminal for a
traceback. To retry, stop the server, then either create the outing again or set `"processing": false` in that
outing's `state.json` and use **Re-identify** (it only re-identifies photos that already have boxes, so photos never
processed stay empty). Recreating the outing is simpler.

### Outing stuck after a restart

If the server stopped during processing, `state.json` still has `"processing": true` (or a `"relabel"` object), the
progress bar never finishes, and **Re-identify** reports "This outing is still being processed". Photos with
`"done": false` were never processed. Stop the server, set `"processing": false` and `"relabel": null` in
`state.json`, and restart. Unprocessed photos remain without boxes; recreate the outing from the same photos if you
need them.

### Originals moved after import

The review screen only uses the app's own 2400 px previews and thumbnails, so it keeps working. Two things read the
original file and fall back to the preview when it is missing (`load_photo` and `export_photos` in `server.py`):

- **Re-identify** and **Draw box** identify from the 2400 px preview. That is fine for species ID; tiny birds become
  smaller in pixels, but boxes keep their original size measurements.
- **Download photos** puts the 2400 px preview in the zip instead of the original, under the original file name.

Nothing warns you when this happens. To get originals back, restore them to the path in `state.json`.

### Google Photos link errors

| Message | Cause |
|---|---|
| "Paste a Google Photos shared album link (photos.app.goo.gl/…)" | The link doesn't start with `https://photos.app.goo.gl/` or `https://photos.google.com/share/`. Links to a single photo or to your own library won't work. |
| "That link didn't open a shared album. In Google Photos, use Share → Create link." | The page didn't contain the album data the app looks for: the link is private, expired, not an album, or Google changed its page format. |
| "That album has no photos." | The album is empty. |
| "No photos in that album (videos are skipped)." | Only videos, or files in unsupported formats. |
| An HTTP error or timeout | A download failed (each has a 120-second timeout; six run at once). Try again. |

Downloads land in `outings/_uploads/<job>/`; a failed import may leave a partial folder there, which can be deleted.

### Upload fails

- **HEIC photos**: the file pickers accept `.heic`, but Pillow cannot open HEIC without the `pillow-heif` plugin, which
  is not installed or registered, so the upload fails with a server error. Convert to JPEG first.
- **One unreadable file** in a folder or zip fails the whole import, because every file's metadata is read when the
  outing is created.
- **Duplicate file names**: uploads and zips are flattened into one folder, so two files with the same name in
  different subfolders overwrite each other.

### eBird import errors

| eBird complaint | Fix |
|---|---|
| Missing effort distance | Traveling checklists need a distance. Add it on Send to eBird, or switch to Stationary. The server also refuses to export a Traveling checklist without one (HTTP 400). |
| Invalid country | eBird wants a two-letter ISO code (`US`, not `USA`). The app converts common three-letter codes and blocks the download otherwise. Fix it in Details. |
| Invalid state/province | Use eBird's subnational code without the country prefix (`CA` for California). It comes from the OpenStreetMap lookup and may need correcting outside the US. |
| Missing date or time | The photos had no EXIF timestamps. See the note in the [user guide](usage.md#required-fields). |
| Species not recognised | The taxonomy file is older than eBird's current one. Delete `data/ebird_taxonomy.csv` and restart. |
| Wrong file format | Choose **eBird Record Format (Extended)** on the import page. The file has no header row, by design. |

## Updating dependencies

Versions are pinned in `requirements.txt`. To update:

```sh
.venv/bin/pip install -U fastapi uvicorn python-multipart httpx pillow numpy torch torchvision open_clip_torch ultralytics
.venv/bin/pip freeze | grep -iE '^(fastapi|uvicorn|python-multipart|httpx|pillow|numpy|torch|torchvision|open.clip.torch|ultralytics)=='
```

Copy the new versions into `requirements.txt`, then check:

1. The server starts and `/api/status` turns `true`.
2. A small outing (a handful of photos) processes, with boxes and plausible IDs.
3. Re-identify, Draw box, both downloads work.

Things most likely to break:

- **Ultralytics**: the `results.boxes.xyxy` / `.conf` API and the COCO class index 14 for "bird".
- **open_clip_torch**: loading `hf-hub:imageomics/bioclip-2` and `logit_scale`.
- **PyTorch**: MPS support on macOS.
- **Pillow**: EXIF access (`getexif().get_ifd(...)`).

The model weights are not pinned: BioCLIP 2 is fetched from the head of its Hugging Face repo on first download.

Also refresh the eBird taxonomy once a year (delete `data/ebird_taxonomy.csv`), after eBird publishes its update.
