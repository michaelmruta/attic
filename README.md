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

## On the drive

    Attic/
      Apps/  AI Models/  Projects/  Files/
      Synced/            folders kept the same as on the Mac
      Inventory.csv      what is stored and where it came from
      _catalog/          lets Attic restore, also on another Mac

Folders are stored as `.aar` files, which Finder opens without Attic, or as ordinary copies.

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
- **Organise:** photos, messy folders and packing.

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

Targets are named by disk and path: `/Volumes/Meku/Music` is "Meku / Music". Each type or folder can have its own. If a drive is not connected, its items wait, and Attic offers to move them when it is back.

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
              scan.py, models.py (keep or go), tidy.py, media.py and clues.py (photos), sync.py, easy.py (clean up), remote.py, sims.py, home.py, history.py, llm.py, server.py
    web/      the interface, no build step
    app/      Swift window that starts the engine
    app/vision.swift   reads pictures: metadata, faces, scenes, NSFW
    tests/    python3 tests/test_attic.py, test_photos.py and test_sync.py, use throwaway folders
