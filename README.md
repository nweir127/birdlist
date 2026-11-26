# Birdlist

Turn the photos from one birding outing into an eBird checklist, with photos sorted by species ready to attach.

![The review screen: a mixed flock of American Avocets and Long-billed Dowitchers, each bird boxed and labelled with its
banding code, beside the checklist with "separate groups?" suggestions and the filmstrip of the outing's photos](docs/review.jpg)

Birdlist is a local web app. You give it the photos from one outing (a folder, a zip, or a shared Google Photos
album). It finds every bird in every photo, suggests a species for each one, and builds a checklist where each count
is the most birds of that species seen in any one photo. You check the IDs on a keyboard-driven review screen, then
download a CSV for eBird's importer and a zip of chosen photos, one folder per species. Detection and identification
run on your own computer.

## Features

**Import**

- Drag and drop a folder, loose photos, or a `.zip`; or choose a folder or files from a picker.
- Paste a folder path on the same machine (photos are read in place, not copied).
- Paste a Google Photos shared album link; the original files are downloaded with their EXIF timestamps.
- JPEG, PNG, TIFF and HEIC photos. Time, GPS and camera model are read from EXIF. Files that can't be opened are
  skipped and listed, not fatal.

**Detection and identification**

- Finds birds with YOLO11 run over the whole frame and over overlapping tiles, so small, distant birds in large
  photos are still found.
- A second check with BioCLIP 2 hides boxes that look like plants, rocks, water or sky, and a mirror test hides
  reflections in water.
- Identifies each bird with BioCLIP 2, choosing only among species with research-grade iNaturalist records within
  30 km of the outing in the surrounding three months. Each bird gets its top three guesses.
- Location is looked up from the folder or album name (OpenStreetMap), reused from an earlier outing whose name
  starts with the same word, or taken from photo GPS. If you change it, one click re-identifies every bird for the new location.

**Review**

- Every bird boxed and labelled with its four-letter banding code; colours show confident, unsure, weak and
  confirmed boxes.
- Inspector with a close-up, the top three guesses (keys 1 to 3), and search by name or banding code.
- Bulk select (drag a box, Shift-click, or "all like this"), draw a box around a missed bird, remove false boxes.
- Jump straight to the next unsure bird (U). Zoom and pan large photos.
- Ignore a photo entirely (I), for example a duplicate or a blurred frame.
- Species seen only in unsure boxes are listed under Possible, not counted.

**Counting**

- Default count: the most of a species in any one photo, so the same bird photographed twice is not counted twice.
- Flock estimates: drag around a dense flock and enter your own number.
- Photos are grouped into stops (bursts and similar views close in time). When a species turns up at several stops,
  the app suggests adding them up; you decide. You can join and split stops.
- Large, mobile birds (hawks, herons, gulls, swallows and similar) and species rare for the area are never offered a
  summed count, unless you ask for it.
- Every count has a "why this number" panel, and a number you type always wins.

**Export**

- Checklist as a CSV in eBird Record Format (Extended), with the camera's clock error corrected.
- Required eBird fields (distance, duration, observers, codes) are checked before the download is enabled.
- Choose which photos to attach per species, with a full-screen viewer; or take the automatic picks.
- Photos zip with one folder per species, for dragging onto the checklist in eBird.

**Privacy**

- Photos stay on your machine. The app calls iNaturalist (species list), OpenStreetMap Nominatim (place lookup),
  eBird (taxonomy, once), Hugging Face and Ultralytics (model weights, once), and Google Photos (only for an album
  link you paste). See [runbook: external services](docs/runbook.md#external-services).
- The server listens only on `127.0.0.1`.

## Quickstart

Needs Python 3.12. Tested on macOS with Apple Silicon, where the models run on the GPU. An NVIDIA GPU is used via
CUDA if present; otherwise they run on the CPU.

```sh
git clone https://github.com/nweir127/birdlist.git && cd birdlist
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
./run.sh        # starts the server and opens http://localhost:8765
```

The first start downloads the eBird taxonomy and the models (roughly 1.8 GB in total). Leave it a few minutes. See
the [runbook](docs/runbook.md) for details, including running on Linux.

## Using it

1. **Add photos** of one outing on the home page.
2. **Details**: check the location, start time (fix the camera clock once per camera), protocol and distance.
3. **Review birds**: confirm or fix IDs, estimate big flocks, settle each species' count.
4. **Send to eBird**: pick photos, download the CSV and the photos zip, import the CSV in eBird, then attach photos.

The full walkthrough, with every keyboard shortcut, is in the [user guide](docs/usage.md).

## Documentation

| Document | For | Contents |
|---|---|---|
| [User guide](docs/usage.md) | Birders | Step-by-step walkthrough, counting, eBird import, shortcuts, FAQ |
| [Runbook](docs/runbook.md) | Whoever runs it | Install, first run, data locations, backups, troubleshooting, updates |
| [Architecture](docs/architecture.md) | Developers | Pipeline parameters, `state.json` schema, counting rules, HTTP API, CSV layout |

## Limitations

- **IDs are suggestions.** BioCLIP 2 can be confidently wrong on distant, backlit or look-alike birds (peeps,
  dowitchers, immature gulls). Review every species before you submit.
- **One location per outing.** The species list comes from a single point. A long trip across habitats or regions
  should be split into several outings.
- **Species only.** The app uses eBird's species-level taxonomy, so it cannot record a "sp.", slash or hybrid entry;
  add those in eBird after importing.
- **Small birds need confirming.** Birds under 120 pixels across are marked unsure and do not count until you confirm
  them or estimate the flock.
- **Google Photos import** reads the public album page, not an official API, and may break if Google changes it.
- **Single user, local only.** No accounts, no delete button for outings (see the
  [runbook](docs/runbook.md#backing-up-and-deleting-outings)). Tested in Chrome on macOS.

## Acknowledgements and licenses

Built with [BioCLIP 2](https://huggingface.co/imageomics/bioclip-2) (Imageomics Institute),
[Ultralytics YOLO11](https://github.com/ultralytics/ultralytics),
[OpenCLIP](https://github.com/mlfoundations/open_clip), [PyTorch](https://pytorch.org),
[FastAPI](https://fastapi.tiangolo.com), the [iNaturalist API](https://api.inaturalist.org/v1/docs/),
the [eBird taxonomy](https://science.ebird.org/en/use-ebird-data/the-ebird-taxonomy) and
[OpenStreetMap Nominatim](https://nominatim.org).

Ultralytics YOLO is licensed under AGPL-3.0. Check its terms before redistributing Birdlist or building a service on
it. Each other dependency and model has its own license.
