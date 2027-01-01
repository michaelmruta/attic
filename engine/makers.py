"""Who makes an app and what kind of app it is, from its signature and Info.plist."""
import re
from util import run

# Vendors whose apps sign or credit inconsistently. Matched on the start of the bundle identifier.
VENDORS = {"com.google.": "Google", "com.microsoft.": "Microsoft", "com.apple.": "Apple", "developer.apple.": "Apple", "com.adobe.": "Adobe",
           "com.macpaw.": "MacPaw", "com.mojang.": "Mojang", "com.izotope.": "iZotope", "com.ikmultimedia.": "IK Multimedia",
           "com.neuraldsp.": "Neural DSP", "com.toontrack.": "Toontrack", "com.celemony.": "Celemony", "com.line6.": "Line 6",
           "com.rogueamoeba.": "Rogue Amoeba", "com.bjango.": "Bjango", "org.python.": "Python Software Foundation", "com.obsproject.": "OBS Project",
           "org.videolan.": "VideoLAN", "com.araxis.": "Araxis", "com.surteesstudios.": "Surtees Studios", "com.objective-see.": "Objective-See",
           "com.openai.": "OpenAI", "cx.c3.": "MacPaw", "net.telestream.": "Telestream", "fr.handbrake.": "HandBrake", "com.sequelpro.": "Sequel Pro",
           "com.trae.": "ByteDance"}

# Used only when the app does not state a category itself.
GENRES = {
    "Music": "com.ikmultimedia. com.izotope. com.neuraldsp. com.toontrack. com.celemony. com.line6. com.rogueamoeba. com.focusrite. com.arobas-music. "
             "com.draudio. roomeqwizard. com.native-instruments. com.ableton. com.spotify. com.mediahuman.",
    "Video": "com.adobe.premierepro com.adobe.aftereffects com.obsproject. org.videolan.",
    "Graphics and design": "com.adobe. org.blenderfoundation. com.figma.",
    "Web browsers": "com.google.chrome org.mozilla. com.brave. company.thebrowser.",
    "Productivity": "com.google.drivefs net.galliumdigital.",
    "Developer tools": "com.google.android org.python. com.postgresapp. com.sublimetext. dev.zed. ai.opencode. com.anthropic. com.trycua. com.idmcomp. com.googlecode.",
    "Security and privacy": "com.objective-see. com.radiosilenceapp. com.privateinternetaccess.",
    "Utilities": "com.google.chromeremotedesktop com.epson. com.raspberrypi. com.tuxera. com.yourcompany.mini-keyboard",
    "Games": "com.mojang. com.valvesoftware. com.kristianduske.",
    "File sharing": "com.yourcompany.soulseekqt",
    "AI": "sh.voicebox.",
}
PREFIX = sorted(((p, g) for g, ps in GENRES.items() for p in ps.split()), key=lambda x: -len(x[0]))
APPLE = {"graphics-design": "Graphics and design", "social-networking": "Social", "healthcare-fitness": "Health and fitness"}

SUFFIX = re.compile(r"(?i)[\s,]+(inc|incorporated|llc|l\.l\.c|ltd|limited|gmbh|corp|corporation|ag|b\.?v|oy|ab|pbc|sarl|s\.?à\.? ?r\.?l|pty|pte|private limited|co|plc|s\.a\.s|srl)\.?$")


def tidy_name(s):
    s = re.sub(r"\s+", " ", s).strip(" .,-")
    while SUFFIX.search(s):
        s = SUFFIX.sub("", s).strip(" .,")
    return s.title() if s.isupper() and len(s) > 5 or s.islower() and " " in s else s


def from_copyright(text):
    line = next((l for l in text.splitlines() if l.strip()), "")
    marked = re.split(r"(?i)©|\(c\)|copyright", line)
    s = marked[-1] if len(marked) > 1 else line
    if len(marked) == 1 and (re.search(r"\d|(?i:licen[sc]e|gpl|created by)", s)):
        return ""
    s = re.sub(r"(?i)all rights? reserved.*|,? a .* company.*|MIT OR.*", "", s)
    s = re.sub(r"\b(19|20)\d\d年?\b|-present|\bpresent\b", "", s)
    s = re.sub(r"^[\s\-–,.]+|[\s\-–,.]+$", "", s)
    s = re.sub(r"(?i)^the (.*) authors$", r"\1", s)
    return "" if len(s) > 60 or "://" in s or len(s) < 2 else s


def describe(app, info, name):
    """(company, category). Either is empty when nothing trustworthy is known."""
    bid = str(info.get("CFBundleIdentifier") or "")
    low = bid.lower()
    raw = str(info.get("LSApplicationCategoryType") or "").replace("public.app-category.", "").strip()
    genre = APPLE.get(raw) or raw.replace("-", " ").capitalize() or next((g for p, g in PREFIX if low.startswith(p)), "")
    genre = {"Utility": "Utilities"}.get(genre, genre)
    maker = next((v for p, v in VENDORS.items() if low.startswith(p)), "")
    if not maker:
        m = re.search(r"^Authority=Developer ID Application: (.*?)(?: \(\w{10}\))?$", run(["/usr/bin/codesign", "-dvv", app], 20)[2], re.M)
        signer = m[1].strip() if m else ""
        credit = tidy_name(from_copyright(str(info.get("NSHumanReadableCopyright") or info.get("CFBundleGetInfoString") or "")))
        if credit.lower() == name.lower():
            credit = ""
        # Small teams often sign with one person's certificate, so a registered company wins, then the credit line, then the person.
        maker = tidy_name(signer) if SUFFIX.search(signer) or not credit else credit
        parts = [p for p in bid.split(".") if p]
        if not maker and len(parts) > 2 and parts[1] not in ("yourcompany", "electron", "todesktop"):
            maker = parts[1].replace("-", " ").title()
    return maker, genre
