# User guide

This guide walks through one outing from photos to a submitted eBird checklist. It assumes Birdlist is already
running and open at <http://localhost:8765>; if not, see the [runbook](runbook.md).

The app has four screens. The tabs at the top (Details, Review birds, Send to eBird) appear once an outing is open.
Click **Birdlist** at the top left to return to the home page and the list of recent outings. Everything you change is
saved automatically within about half a second.

- [1. Add the photos](#1-add-the-photos)
- [2. Check the outing details](#2-check-the-outing-details)
- [3. Review the birds](#3-review-the-birds)
- [4. Settle the counts](#4-settle-the-counts)
- [5. Choose photos to attach](#5-choose-photos-to-attach)
- [6. Send to eBird](#6-send-to-ebird)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [FAQ and troubleshooting](#faq-and-troubleshooting)

## 1. Add the photos

Use one outing at one place per import. On the home page, do any one of these:

| Method | How | Outing name |
|---|---|---|
| Drag and drop | Drop a folder, a set of photos, or a `.zip` onto the dashed area. Folders are searched, including subfolders. | The folder's name, or the zip's name |
| Choose folder | Click **Choose folder** and pick the folder. | The folder's name |
| Choose files | Click **Choose photos or .zip**. | The zip's name, or "Outing" plus today's date |
| Folder path | Paste a path such as `~/Pictures/Baylands 11-13-2025` into the box and click **Open**. Only photos directly in that folder are used, not subfolders. | The folder's name |
| Google Photos | In Google Photos, open the album, choose **Share**, then **Create link**. Paste the link (`https://photos.app.goo.gl/…`) and click **Open**. | The album's title |

Accepted files are JPEG, PNG, TIFF and HEIC (iPhone). Hidden files and videos are skipped. A file that can't be
opened is left out, and Details lists it. Two files with the same name (for example in different subfolders of a
zip) are both kept.

Drag and drop, the pickers and zips copy the photos into the app's own folder. A pasted folder path does not copy
anything: the app reads the photos where they are. A Google Photos album is downloaded in full, with a progress line
("Downloading … 12 of 85 photos").

**Name the folder or album after the place.** The outing name is used to look up the location (dates in the name, such
as `11-13-2025`, are ignored). "Baylands Nature Preserve 11-13-2025" works better than "DCIM".

As soon as the outing opens, the app starts finding and identifying birds, one photo at a time. Progress shows at the
top right ("Identifying 12 of 85"). You can start working while it runs; photos not yet done show "identifying…" in
the filmstrip.

The home page lists recent outings. Click one to reopen it on the Review screen. Outings stay until someone deletes
them from disk.

## 2. Check the outing details

The Details screen opens first. Check it before reviewing, because the location decides which species the app
considers.

### Where

- **Location name, latitude, longitude, state/province code, country code.** These come from, in order:
  1. An earlier outing whose name or location starts with the same first word. Name your outings consistently
     ("Bedwell …") and a place you've corrected before is reused.
  2. Otherwise, an OpenStreetMap lookup of the outing name.
  3. If any photo has GPS, its coordinates replace the looked-up latitude and longitude. The name and codes still come
     from the lookup.
- **Check it on a map** opens the coordinates on OpenStreetMap. Fix the latitude and longitude if they are wrong.
- If nothing is found, or the name says nothing about the place (such as "Outing" plus a date, or "Photos"), the
  location is left empty and identifying waits. Details says so: enter the latitude and longitude, then click
  **Start identifying birds**. Detection needs the location first, because it decides which species are likely.
- State and country use short codes, for example `CA` and `US`. eBird needs a **two-letter** country code; common
  three-letter codes such as `USA`, `GBR` or `CAN` are converted for you.

**Re-identify birds for this location.** Species IDs choose among birds recorded near the outing's location. When you
move the location, a warning appears and this button is highlighted. Click it to run identification again on every
bird for the new area. It keeps every box, and any bird you have confirmed or corrected keeps your species; its list
of guesses is refreshed. Progress shows at the top right. The button is unavailable until the first identification
pass has finished.

### When

- **Camera says first photo at** shows the time from the first photo's metadata, struck through if you corrected it.
- **Actual time of first photo** and **Date**: if your camera's clock is wrong (a common case after a time zone change
  or daylight saving), enter the true time and date of the first photo. Every photo shifts by the same amount. If
  your camera saves its time zone in its photos, Birdlist compares it with the location and fills in the right time by
  itself, so a camera left on another zone needs nothing. A time you type wins, and is remembered for that camera model.
- **Duration (minutes)** starts as the time between the first and last photo. Extend it if you birded before or after
  photographing.
- **Protocol**: Traveling (the default), Stationary or Incidental.
- **Distance walked (miles)**: required by eBird for Traveling.
- **Number of observers**: defaults to 1.

### Completeness

- **This checklist includes every species I identified** is off by default. A photo list usually misses birds you
  heard or saw without photographing. Turn it on only if you have added those birds (see
  [Adding birds you didn't photograph](#adding-birds-you-didnt-photograph)). A complete list tells eBird that missing
  species were absent.
- **Checklist comments** go into the eBird checklist comments.

Click **Review birds** when done.

## 3. Review the birds

![Review screen](review.jpg)

The Review screen has the photo in the middle, the filmstrip along the bottom, and on the right the inspector (top)
and the checklist (below it).

### What the boxes mean

| Box | Meaning | Counted? |
|---|---|---|
| Blue | A confident ID: the model is at least 60% sure, the detection is solid, and the bird is at least 120 pixels across in the original photo | Yes |
| Orange | Unsure: a lower-confidence ID, a weaker detection, or a bird under 120 pixels across | No, until you confirm it |
| Green | Confirmed or corrected by you | Yes |
| Grey, dashed | Weak: a faint detection, probably not a bird, a reflection, or under 80 pixels across. Hidden unless **Show weak** is on | No, unless you confirm it |
| Yellow, dashed | A flock estimate you drew (see [Flock estimates](#flock-estimates)) | Yes, replaces the boxes inside |

Each label is the species' four-letter banding code (AMAV for American Avocet). A selected box shows the full name.

In the filmstrip, each thumbnail shows the number of visible boxes, an orange dot if any are unsure, and a star if the
photo is chosen for upload. Thin bars between thumbnails mark where a new stop begins
(see [Stops](#stops-and-separate-groups)).

### Moving around

- **←** and **→** step through photos. You can also click a thumbnail, or swipe sideways on a trackpad.
- **U** jumps to the next unsure bird anywhere in the outing and zooms to it. Working through U until "No unsure birds
  left" is the quickest way to finish a review.
- **Zoom**: pinch on a trackpad (or Ctrl/Cmd plus scroll wheel), up to 40×. When zoomed, scrolling pans. Hold Space or
  Alt and drag to pan. Double-click a bird to zoom to it; double-click elsewhere, press **0**, or click **Fit** to
  see the whole photo.
- The top-left label shows the photo number, file name, and time (with your clock correction applied).

### Checking a bird

Click a box to select it. The inspector shows:

- a close-up of the bird (up to nine close-ups when several are selected);
- its name and status: "Model is 87% sure", "Unsure, 41% at best", or "Confirmed by you";
- the top three guesses with their likelihood. Click one, or press **1**, **2** or **3**;
- a search box. Press **/**, type a name, scientific name, or banding code, and pick with the arrow keys and Enter.
  Species not recorded near the outing are marked "rare here" and listed after local ones;
- actions: **Confirm** (Enter), **Select all like this** (A), **Use photo for eBird** (S), **Zoom to bird** (Z),
  **Not a bird** (Delete).

Choosing a guess or a search result sets the species and marks the bird as confirmed (green). **Confirm** marks the
current ID as right without changing it.

With nothing selected, the inspector lists the species in the current photo with how many of each. Click a row to
select all of them.

### Working on many birds at once

- **Drag** across empty space to select every visible box in the rectangle. Hold Shift or Cmd to add to the selection.
- **Shift-click** or **Cmd-click** adds or removes a single box.
- **A** expands the selection to every visible box in the photo with the same ID.

Every action then applies to the whole selection: a guess, a search result, Confirm, or Delete. The guesses shown are
averaged across the selection. A typical flock workflow is: click one bird, **A**, check the close-ups, **Enter**.

### Missed birds and false boxes

- **Draw box** (D): drag around a bird the detector missed. The app identifies it and selects it so you can confirm or
  correct it.
- **Not a bird** (Delete or Backspace) removes the selected boxes.
- **Show weak** (F) reveals the hidden weak boxes, in case a real bird was hidden. Confirm one to make it count.

### Ignoring a photo

**Ignore photo** (I) leaves the current photo out of every count, the Possible list, and photo uploads. Use it for
duplicates, blurred frames or a photo of the same flock you don't want to count. The photo is greyed out and marked
"ignored" in the filmstrip. Press I again, or click **Use photo again**, to restore it.

### Flock estimates

When a flock is too dense or distant for boxes, estimate it:

1. Press **E** (or click **Estimate flock**) and drag around the flock.
2. The app picks the most common species among the boxes inside and starts the estimate at the number of those
   boxes. Change the species with the search box (/) if needed.
3. Type your estimate, or use the −50, −10, +10, +50 buttons. Count a block of ten birds, then see how many blocks
   fit across the flock.

The estimate replaces the boxes of that species inside the area for this photo; boxes of other species inside still
count. Click the yellow outline to select it again; **Remove estimate** or Delete removes it.

### Possible species

Species that appear only in unsure boxes are listed under **Possible** below the checklist, with how many times they
appear. They are not counted. Click one to jump to an example, then confirm it or change it.

### Adding birds you didn't photograph

At the bottom of the checklist, type in **+ Add a bird you didn't photograph** and pick a species. It is added with a
count of 1, marked "not photographed". Change the count in its box.

## 4. Settle the counts

The checklist on the right updates as you review. Each row shows the banding code, the species, a star with the
number of photos chosen for upload, and the count. Click a species name to jump to its first chosen photo, with its birds selected.

### The default count

A species' count is **the most of it in any one photo**: only blue and green boxes, plus your flock estimates, in
photos that are not ignored. This never counts the same bird twice, but it can undercount when you photographed
different groups separately.

### Why this number

Click **▶** beside a row to open its panel. It shows:

- where the number comes from: the photo with the most (click to open it), its time, and how many photos the species
  is in;
- the rule for that species, if it is counted only once (see below);
- the species' **stops**: thumbnails of every photo it appears in, grouped by stop, with the most seen at each stop.
  The photo the count comes from is outlined in green. Click a thumbnail to open it.

### Stops and separate groups

The app groups photos into stops: photos taken within 5 seconds of each other always belong together, and a photo
taken within 2 minutes of the previous one that shows a similar view continues the same stop. Anything else starts a
new stop.

When a species was seen at more than one stop, and adding up the most seen at each stop gives a larger number, a
suggestion appears under its row, for example **"2 separate groups? Use 102"** ("separate stops" for small
territorial birds such as sparrows, wrens and warblers). Click it (or open the row's panel and
press **C**) to use the sum. Only accept it if the groups really were different birds.

Stops are not always right. In a row's panel:

- **join** between two stops merges them (they showed the same birds);
- the thin gap between two thumbnails inside a stop splits it there (you turned to different birds).

Clicking a stop divider in the filmstrip also joins it with the stop before. Joins and splits apply to every species.

### Species that are never added up for you

No suggestion is offered for:

- **Large, mobile birds** that patrol a site, where a second photo is usually the same bird: hawks, eagles and kites,
  falcons, Osprey, vultures, herons and egrets, gulls and terns, pelicans, cormorants, ibises and spoonbills,
  boobies and gannets, loons, crows and jays, swallows, swifts, owls, storks and cranes.
- **Species rare for the area**: fewer than three iNaturalist records near the location, or not on the local list at
  all. eBird reviewers check high counts of these.

The row's panel explains this. If you know the birds were different, click **Count each stop separately** in the
panel to allow the suggestion; **Count once for the outing** undoes it.

### Typing your own number

Type any number in a row's count box. Your number always wins, and the box is outlined in green. The panel then says
"is your number. The photos show at least N" with a link to go back to the photo count. Set a count to 0 to leave the
species off the checklist.

## 5. Choose photos to attach

For each species, the app picks photos to attach automatically: the photo the count comes from (to document the
number) plus the best close-up (the largest confident box). You can override this in two places.

- **On the Review screen**: select birds of one species and press **S** (or **Use photo for eBird**). The button says
  "Picked automatically · choose it" if the photo is already an automatic pick. Starring any photo of a species
  replaces the automatic picks for that species with your choices. Unstar them all to go back to automatic.
- **On the Send to eBird screen**: each species lists every photo it is counted in, most birds first, with the number
  of birds in the corner. Chosen photos are bright with a green tick. Click the tick to include or leave out a photo.
  Click a thumbnail to open it full screen, with that species' birds outlined; use **←**/**→** to step through,
  **Space** or **Enter** to attach or leave out, **Esc** to close. **Pick automatically** discards your choices for
  that species.

Ignored photos are never uploaded.

## 6. Send to eBird

Open **Send to eBird**. The top line summarises the outing: location, date and start time (corrected), duration,
protocol, and whether the list is complete.

### Required fields

eBird's importer rejects a file without certain fields. If any are missing, a highlighted box lists them, and the
download button stays disabled until they are filled in:

- distance walked, for a Traveling checklist (or click **switch to Stationary** if you mostly stood in one place);
- duration, unless the protocol is Incidental;
- number of observers;
- date and start time, which come from the photos' timestamps (corrected in Details if the camera clock was off). If
  none of the photos has a timestamp, enter the date and start time in Details yourself, and set the duration;
- state and country codes, with a two-letter country code.

Warnings also appear if birds are still marked unsure (they are not counted until confirmed) or if photos are still
being identified.

Check the **Completeness** box here as well; it is the same setting as on Details.

### Download and import

1. Click **Download checklist (.csv)**.
2. Click **Download photos (.zip)**. It contains a `media` folder with one folder per species, named by common name.
3. Open [eBird's Import data page](https://ebird.org/import/upload.form), choose **eBird Record Format (Extended)**, and
   upload the `.csv`. Upload only the CSV; eBird's importer does not take photos.
4. When eBird asks, match the location to a hotspot or one of your personal locations, then submit.
5. Unzip the photos.
6. Open the new checklist in eBird, click **Edit species**, and drag each species' photos from its folder onto that
   species.

You can download again at any time; each download uses the current counts and picks.

## Keyboard shortcuts

Shortcuts are ignored while you are typing in a text box. Press **?** on the Review screen for a reminder.

### Review screen

| Key | Action |
|---|---|
| ← / → | Previous / next photo |
| U | Select and zoom to the next unsure bird |
| 1, 2, 3 | Choose the first, second or third guess for the selection |
| / | Search for a species (for the selected flock estimate, if one is selected) |
| Enter | Confirm the selected birds |
| A | Select all visible birds in the photo with the same ID |
| S | Choose (or un-choose) this photo for eBird for the selected species |
| D | Draw a box around a missed bird |
| E | Estimate a flock |
| I | Ignore this photo, or use it again |
| F | Show or hide weak boxes |
| Z | Zoom to the (first) selected bird |
| 0 | Fit the photo to the screen |
| Delete or Backspace | Remove the selected boxes, or the selected flock estimate |
| C | Accept the "separate groups" suggestion for the species whose ▶ panel is open |
| Esc | Clear the selection and leave draw or flock mode |
| ? | Show the shortcut list |
| Space + drag, Alt + drag | Pan |
| Pinch, or Ctrl/Cmd + scroll | Zoom |
| Click / Shift-click / Cmd-click | Select a box / add or remove it from the selection |
| Drag on empty space | Select every box in the rectangle (Shift or Cmd adds) |
| Double-click | Zoom to a bird, or fit the photo |

The letter shortcuts other than U work in lower case only; turn off Caps Lock if they stop responding.

### Species search box

| Key | Action |
|---|---|
| ↑ / ↓ | Move through the results |
| Enter | Choose the highlighted species |
| Esc | Clear and close the search |

### Full-screen photo viewer (Send to eBird)

| Key | Action |
|---|---|
| ← / → | Previous / next candidate photo |
| Space or Enter | Attach or leave out this photo |
| Esc | Close the viewer |

## FAQ and troubleshooting

**The download button is greyed out.**
eBird would reject the file. Fill in the fields in the highlighted box at the top of Send to eBird. The most common
one is distance walked for a Traveling checklist.

**Lots of birds have the wrong species, all in the same direction.**
The location is probably wrong, so the app is choosing among the wrong region's birds. Fix the latitude and longitude
in Details (use **Check it on a map**), then click **Re-identify birds for this location**. Your confirmed birds keep
their species.

**A distant flock counts far too low.**
Small birds are marked unsure and don't count. Click one, press **A** to select all like it, check the close-ups, then
**Enter** to confirm them. For a flock too dense for boxes, press **E** and estimate it.

**A species shows 1 although I photographed it at several places.**
It is probably a species counted once for the outing (a large mobile bird, or one rare in the area). Open its ▶ panel
and click **Count each stop separately** if the birds were different, or type the number.

**The times are off by hours.**
The camera clock is wrong. On Details, enter the true time and date of the first photo. The correction applies to the
whole outing and is remembered for that camera. A camera merely left on another time zone is corrected automatically
once the location is right, if it saves its zone in the photos.

**The checklist has a species I didn't see.**
Click its name to jump to the photo, then correct or remove the boxes. If it is only in one photo you don't trust,
ignore that photo (I), or set the count to 0.

**A photo has no boxes even though it shows birds.**
The detector missed them, or the photo couldn't be processed. Press **F** to see weak boxes, or draw boxes (D)
around the birds by hand. If the photo itself doesn't display, it couldn't be read; ignore it (I).

**The outing seems stuck on "Identifying 0 of N".**
The models may still be loading after the app was started, which can take a minute or two (much longer on the very
first run). If identifying stops instead, the top bar says "Stopped at X of N" and Details shows why (often no
internet connection for the species list) with a **Resume identifying birds** button. It carries on from the first
unfinished photo. If the app was shut down mid-run, it resumes by itself when started again.

**eBird says the file has an error.**
See [eBird import errors](runbook.md#ebird-import-errors) in the runbook.
