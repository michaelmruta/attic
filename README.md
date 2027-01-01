# Attic

Move apps, AI models, projects and files from this Mac to a backup drive, and back again.

It is not Time Machine. You choose what goes, each item is stored once, and every item can be put back with one click.

## Use it

Run `./build.sh`, then drag `dist/Attic.app` to Applications. On first launch macOS asks for access to Desktop, Documents and Downloads. For a complete scan, turn on Attic in System Settings, Privacy & Security, Full Disk Access. If you have an Apple Development certificate, `build.sh` signs with it so that permission survives rebuilds.

Attic scans once, on first launch, and remembers the result, your drive, tidy folders and archive options. Archiving and restoring update the list. Press Scan again to look for new items. Everything it remembers is in `~/Library/Application Support/Attic`.

To work on the interface in a browser: `python3 engine/server.py` and open the address it prints.

## What happens when you archive

1. The original is read and hashed (SHA-256).
2. A copy is written to the drive under a temporary name.
3. The copy is read back and every file is compared with the original.
4. The copy gets its real name and is added to the catalog.
5. If you chose to move it, Attic checks the original has not changed since step 1, then moves it to the Trash.

If any step fails, the original stays where it was. Attic never deletes your files permanently and never empties the Trash. Restoring checks every file again and never overwrites: if something is already there, the restored copy is named "Restored ...".

## Uninstalling apps

In **My stuff > Apps**, press **Uninstall** on an app. Attic shows the settings, caches and data it keeps in your Library, and you choose what goes with it. Everything moves to the Trash and can be undone. Files that another installed app also uses are left out, anything holding your own documents starts unticked, and parts that need an administrator are listed but left alone.

## Deleted files

**Home > Deleted files** lists everything Attic took off your Mac or a drive: when, where it was, its size, and where it is now (in the Trash, on a drive, or gone for good). You can search it, put things back, and save it as CSV. Files you delete in Finder are not listed.

## On the drive

Attic keeps everything in one hidden folder, so your drive looks the way you left it. To open it, use "Show in Finder" in Attic. Older versions called it `Attic`; that folder is renamed the next time the drive is connected.

    .attic/              one hidden folder; Command-Shift-. shows it in Finder
      Apps/  AI Models/  Projects/  Files/
      Synced/            folders kept the same as on the Mac
      .attic.json        hidden, one line, so Attic knows the drive even under another name

Folders are stored as `.aar` files, which Finder opens without Attic, or as ordinary copies.

Nothing else is added. The catalog is kept beside the app:

    Attic Catalog/
      Inventory.csv      what was moved, where it came from and which drive it is on
      records/           what Attic uses to put things back

If you move the app later, the catalog stays where it is. There is a second copy in `~/Library/Application Support/Attic/catalog`. To use your drives with Attic on another Mac, copy the `Attic Catalog` folder there, next to the app. Older versions kept a catalog on each drive; Attic brings it over and removes it from the drive.

## Good to know

- **Apps:** some large apps (Adobe, Docker, audio plug-ins) install parts outside the app itself. After restoring one of those you may need to run its installer again. App settings are copied but left on the Mac.
- **AI models:** Ollama and Hugging Face let models share files. Shared files are copied into the archive but stay on the Mac while another model needs them. "Last used" comes from file access dates, so treat it as a strong hint.
- **Projects:** folders of projects are opened up so you can pick single ones. Small loose files sitting between projects are not listed.
- **Tidy:** uses a local Ollama model, Claude if you choose it in Settings, or file types. Only loose files move. Folders, unfinished downloads and code projects are left alone.
- **Not covered:** Docker's data. Use `docker system prune`.

## The four places

- **Home:** how full the Mac is, what is safe to remove, where the space goes, and what you have done so far.
- **My stuff:** every app, model, project and file in one list, wherever it is now.
- **Clean up:** one list and one button. Ask for everything safe, or for an amount such as 100 GB.
- **Organise:** let Claude sort a folder, photos, messy folders, merging two folders, and packing.

The switcher at the top left changes what you are looking at: this Mac, or any drive or folder you added. Each drive has the same four places.

Command-K finds anything and runs commands. In lists, use the arrow keys and Space, Shift-click for a range, and right-click or the three dots for more.

## Local, Both and External

- **External** packs the item on the drive, checks the copy, then moves the original to the Trash.
- **Local** brings it back and keeps the drive's copy.
- **Both**, for projects, folders and files, keeps an ordinary folder on the drive in step with the one on the Mac, in both directions. Attic checks about once a minute while it is open and the drive is connected.
- **Both**, for apps and models, means a copy is on the drive. Those do not change, so there is nothing to sync.

How syncing decides:

- Changed on one side: that change is copied. Changed on both: the Mac wins, and the drive's version is kept in `Synced/_replaced` and goes to the drive's Trash after 30 days.
- Files replaced or removed on the Mac go to the Trash.
- If a folder is missing or cannot be read, syncing stops. It is never taken to mean "remove everything". If more than half of the files vanish, Attic asks first.
- Syncing is not a backup: a file you remove on one side is removed on the other.

Targets are named by disk and path: `/Volumes/Backup/Music` is "Backup / Music". Each type or folder can have its own. If a drive is not connected, its items wait, and Attic offers to move them when it is back.

## Looking after a drive

Pick the drive at the top left.

- **Home** shows what uses the space, whether the copies are still good, and what exists only there. *Check every copy* reads each one back and compares fingerprints. Attic reminds you after 90 days.
- **On this drive** lists every copy. Look inside one and take out a single file, copy or move it to another drive, or choose *Keep two copies* and be warned when only one is left.
- **Clean up** finds older copies, duplicates and files set aside by sync. Everything goes to the drive's Trash.
- **Organise** adds things that were already on the drive to the list, without moving them.
- Drive settings: name, space to keep free, what may go there, and *Move everything to another drive* for when it is full or old.

## Merge folders

Moves everything from one folder into another. Folders with the same name are combined. Identical files go to the Trash, after a byte for byte comparison. A different file with the same name moves over under a new name. You see the plan first and can undo it.

Files count as identical only within the same folder, unless you tick *Also look for identical files in other folders*.

## Auto

Claude Sonnet plans folders for a whole messy folder, through the Claude Code sign-in on your Mac. It gets names, sizes and dates, never what is inside the files. Attic checks the plan and does the moving. Projects, apps and synced folders stay where they are. You can undo it.

## Undo

The Undo button, and the one next to each entry under What you have done, moves things from the Trash back to where they were. It never overwrites, and it works until the Trash is emptied. Without Full Disk Access macOS may not let Attic take things out of the Trash. Removed simulators cannot be undone this way.

## Use it from an iPad

Settings, Use it from an iPad, Turn on, Add a device. Scan the code with the iPad on the same network. It is off until you turn it on.

- The connection is encrypted with a certificate made on your Mac, so Safari warns once. Settings shows the fingerprint to compare.
- A code works once, for 10 minutes, and is gone after five wrong tries. Attic stores only a hash of each device's key.
- Only private network addresses are answered. Devices can be limited to looking, or removed at once.
- The Mac has to be awake with Attic running. Closing the window leaves it in the menu bar.

## Photos

Choose a folder or drive. Attic works in three passes and you decide how far to go:

1. **Read the clues.** Folder names, file names, dates, camera data, tags, Google Takeout and Picasa files. Collections with the same dates share an event name.
2. **Look at pictures.** A few samples from each collection, with Apple Vision and two models that run on this Mac: faces, scenes, NSFW. A face that fills the folders named after someone gets that name.
3. **Ask AI about the rest.** Only what is still unclear.

A folder is one collection. It is never split or rearranged inside, and it moves whole. Only files lying loose in storage folders such as DCIM, Downloads or Photos are grouped by date. Sorting renames within the same drive, is previewed first and can be undone. Duplicates are compared byte for byte right before the extra one goes to the Trash. Names and recognition results can be wrong; anything you correct stays corrected.

Photo models: `build.sh` bundles `models/Face.mlmodelc` and `models/NSFW.mlmodelc`, which are not in git. To make them again, run `tools/convert_models.py face DIR` and `tools/convert_models.py nsfw DIR`, then `xcrun coremlcompiler compile`. The face model (InsightFace buffalo_l) is licensed for non-commercial use only.

### Folders, the way Finder shows them

The four buttons next to the size slider switch between collections and the folders themselves: icons, a list with details (click a heading to sort), or columns. Click picks, Command and Shift pick more, double-click opens. Arrow keys move around, Space shows a picture large, and Command-Up goes up a folder.

Keys, dragging and undo work here as well. You can also drag onto a folder, a column or the path at the bottom, and press a key while looking at a picture large to move it and see the next one. Files that are not photos or videos are shown but not moved.

### Labels on keys

Point at a name in the sidebar and press a letter or digit to give it that key, such as S for Rosa. Press another key to change it, or Backspace to remove it. Under *Labels* in the sidebar, *Edit* makes new ones and *Autobind* gives every free letter and digit to the people, categories, events and apps found in your photos, without touching keys you already chose. Click a collection to pick it, double-click to open it. Then point at a collection, or open one and point at a picture, and press the key. It moves to that folder at once. Or drag pictures onto a name in the sidebar, which works without a key too. Pick several first (Shift-click for a range) to move them together. Keys only work while the mouse is over the pictures.

Nothing is overwritten: a taken name gets a number. Command-Z takes back the last move, again for the one before, and Shift-Command-Z redoes it. *Full view* hides the menus, and the slider changes the picture size.

## AI and privacy

Ollama models run on this Mac. Claude is used only if you pick it in Settings: it runs through the Claude Code command line with your sign-in. Tidy then sends file names, dates, sizes and download sites. Photos sends up to 4 small pictures per unclear collection with its folder name and date, never from collections marked private, NSFW or possibly NSFW.

## Home folder

Lists hidden folders, caches and leftovers in `~`. Keys, sign-ins, shell settings and history files are locked. Only caches, empty hidden folders and support files of programs that are not installed are suggested. Anything Attic does not recognise is never suggested. Items go to the Trash or to the archive.

## History

Every archive, restore and removal is written to `history.jsonl` with its date and size. Overview shows the running total by day or by session (one run of the app, split after three quiet hours).

## Simulators

Keeps one iPhone and one iPad on the newest iOS unless you tick more. Simulator data goes to the Trash. A removed iOS system cannot go to the Trash; Xcode can download it again.

## Pack a folder

Makes a `.zip` or `.tar.gz` next to the folder or in the target folder, checks it, and can then move the original to the Trash. It can leave out rebuildable folders such as `node_modules`, or only remove those. A `venv` needs its `pyvenv.cfg` and `Pods` its Podfile to count, and if anything else in the folder shares a name, that name is kept. Zip files do not keep Finder tags; tar files do.

The gear at the top right holds the target folder and all defaults.

## Code

    engine/   Python, standard library only: aar.py (packing and checking), store.py (catalog, archive, restore),
              scan.py, models.py (keep or go), tidy.py, auto.py (Claude), merge.py, drive.py (looking after drives), media.py and clues.py (photos), sync.py, easy.py (clean up), remote.py, sims.py, home.py, history.py, llm.py, server.py
    web/      the interface, no build step
    app/      Swift window that starts the engine
    app/vision.swift   reads pictures: metadata, faces, scenes, NSFW
    tests/    python3 tests/test_attic.py, test_photos.py, test_sync.py, test_drive.py, test_merge.py and test_auto.py, use throwaway folders
