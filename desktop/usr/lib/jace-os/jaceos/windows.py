"""Windows apps and games on Jace OS (jace-windows).

Double-click a .exe or .msi, or use Settings → Apps → Windows apps. It runs with Proton (Valve's
Wine for games, through umu-launcher), so Direct3D 8-11 games draw with DXVK and Direct3D 12
games with VKD3D-Proton, both on Vulkan. WineD3D (Direct3D on OpenGL, which is slow and makes
demanding games crash) is never used. Games also get GameMode when it's installed.

Everything lives in one Windows "drive": ~/.local/share/jace-os/windows (drive_c is its C:).
After an installer finishes, the shortcuts it made in the Windows Start menu become start menu
entries here, with their icons.

    jace-windows <file.exe|.msi|.lnk> [args]   run it (installers add their apps to the menu)
    jace-windows --drive                       open the Windows drive (C:) in Files
    jace-windows --winetricks <verbs>          winetricks in the Windows drive (e.g. vcrun2022)
    jace-windows --forget-menu                 remove the start menu entries it made
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from jaceos import data_dir

PREFIX = data_dir() / "windows"
MENU = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "applications"
ICONS = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "icons" / "jace-windows"
START_MENUS = ["drive_c/ProgramData/Microsoft/Windows/Start Menu",
               "drive_c/users/steamuser/AppData/Roaming/Microsoft/Windows/Start Menu",
               "drive_c/users/steamuser/Desktop", "drive_c/users/Public/Desktop"]
SKIP = re.compile(r"(uninstall|unins\d*|readme|help|manual|website|license|setup|update)", re.I)


def notify(text: str):
    subprocess.Popen(["notify-send", "-a", "Windows apps", "-i", "wine", "Windows apps", text],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def env() -> dict:
    e = dict(os.environ)
    e.update(WINEPREFIX=str(PREFIX), GAMEID="umu-default", STORE="none",
             PROTONPATH="GE-Proton",          # the newest GE-Proton (umu downloads it the first time)
             PROTON_USE_WINED3D="0")          # never: DXVK and VKD3D-Proton draw everything
    return e


def run_windows(args: list[str]) -> int:
    """Runs a Windows program with Proton in the Windows drive; waits for it to finish."""
    if not shutil.which("umu-run"):
        notify("Windows app support is still being installed. Install updates in Settings → Updates.")
        return 1
    first = not (PREFIX / "drive_c").exists()
    PREFIX.mkdir(parents=True, exist_ok=True)
    if first:
        notify("Getting Windows apps ready. The first time takes a few minutes (it downloads Proton).")
    cmd = ["umu-run", *args]
    if shutil.which("gamemoderun"):
        cmd = ["gamemoderun", *cmd]
    return subprocess.run(cmd, env=env()).returncode


def windows_path(unix: Path) -> str:
    """/…/drive_c/Program Files/x.exe -> C:\\Program Files\\x.exe (other files: Z:\\…)."""
    try:
        return "C:\\" + str(unix.resolve().relative_to(PREFIX / "drive_c")).replace("/", "\\")
    except ValueError:
        return "Z:" + str(unix.resolve()).replace("/", "\\")


def unix_path(win: str) -> Path | None:
    win = win.strip().strip('"')
    if len(win) > 2 and win[1] == ":":
        drive, rest = win[0].lower(), win[3:].replace("\\", "/")
        if drive == "c":
            return PREFIX / "drive_c" / rest
        if drive == "z":
            return Path("/") / rest
    return None


# --- Windows shortcuts (.lnk) -------------------------------------------------------------------

def lnk_target(lnk: Path) -> str | None:
    """The program a Windows shortcut points to (its LocalBasePath), or None."""
    try:
        d = lnk.read_bytes()
    except OSError:
        return None
    if len(d) < 0x4C or d[:4] != b"\x4c\x00\x00\x00":
        return None
    flags = int.from_bytes(d[0x14:0x18], "little")
    pos = 0x4C
    if flags & 0x01:                                   # HasLinkTargetIDList
        pos += 2 + int.from_bytes(d[pos:pos + 2], "little")
    if not flags & 0x02:                               # HasLinkInfo
        return None
    info = d[pos:]
    if len(info) < 0x1C:
        return None
    local_offset = int.from_bytes(info[0x10:0x14], "little")
    header = int.from_bytes(info[0x04:0x08], "little")
    if header >= 0x24 and len(info) >= 0x20:           # a Unicode path is there too
        uoff = int.from_bytes(info[0x1C:0x20], "little")
        if uoff:
            end = uoff
            while end + 1 < len(info) and info[end:end + 2] != b"\0\0":
                end += 2
            return info[uoff:end].decode("utf-16-le", "replace")
    end = info.find(b"\0", local_offset)
    return info[local_offset:end].decode("cp1252", "replace") if end > local_offset else None


def shortcuts() -> dict[Path, Path]:
    """{shortcut: the .exe it starts} for every Start menu and desktop shortcut in the drive."""
    found = {}
    for base in START_MENUS:
        for lnk in (PREFIX / base).rglob("*.lnk") if (PREFIX / base).exists() else []:
            target = lnk_target(lnk)
            exe = unix_path(target) if target else None
            if exe and exe.suffix.lower() == ".exe" and exe.exists() and not SKIP.search(lnk.stem):
                found[lnk] = exe
    return found


def _slug(exe: Path) -> str:
    return hashlib.sha1(str(exe).encode()).hexdigest()[:10]


def _icon(exe: Path, slug: str) -> str:
    """The program's own icon (the biggest one in the .exe), or the Wine icon."""
    out = ICONS / f"{slug}.png"
    if out.exists():
        return str(out)
    if not (shutil.which("wrestool") and shutil.which("icotool")):
        return "wine"
    ICONS.mkdir(parents=True, exist_ok=True)
    tmp = ICONS / f"{slug}.ico"
    try:
        ico = subprocess.run(["wrestool", "-x", "-t", "14", str(exe)], capture_output=True, timeout=30).stdout
        if not ico:
            return "wine"
        tmp.write_bytes(ico)
        listing = subprocess.run(["icotool", "-l", str(tmp)], capture_output=True, text=True, timeout=30).stdout
        best = max(((int(m.group(2)), int(m.group(1))) for m in
                    re.finditer(r"--index=(\d+) --width=(\d+)", listing)), default=None)
        if best:
            subprocess.run(["icotool", "-x", f"--index={best[1]}", "-o", str(out), str(tmp)],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        tmp.unlink(missing_ok=True)
    return str(out) if out.exists() else "wine"


def add_to_menu(name: str, exe: Path) -> Path:
    slug = _slug(exe)
    MENU.mkdir(parents=True, exist_ok=True)
    entry = MENU / f"jace-windows-{slug}.desktop"
    name = name.replace("\n", " ").strip()
    entry.write_text("[Desktop Entry]\nType=Application\n"
                     f"Name={name}\nComment=Windows app\n"
                     f"Exec=jace-windows \"{exe}\"\n"
                     f"Path={exe.parent}\n"
                     f"Icon={_icon(exe, slug)}\n"
                     "Categories=Game;\nTerminal=false\nX-JaceOS-Windows=true\n"
                     f"StartupWMClass={exe.name.lower()}\n")
    return entry


def update_menu(before: set[Path]) -> list[str]:
    """Start menu entries for the shortcuts an installer just made."""
    added = []
    for lnk, exe in shortcuts().items():
        if lnk in before:
            continue
        if not (MENU / f"jace-windows-{_slug(exe)}.desktop").exists():
            add_to_menu(lnk.stem, exe)
            added.append(lnk.stem)
    if added:
        subprocess.run(["update-desktop-database", str(MENU)], capture_output=True)
    return added


def menu_entries() -> list[Path]:
    return sorted(MENU.glob("jace-windows-*.desktop")) if MENU.exists() else []


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if args[0] == "--drive":
        (PREFIX / "drive_c").mkdir(parents=True, exist_ok=True)
        os.execvp("xdg-open", ["xdg-open", str(PREFIX / "drive_c")])
    if args[0] == "--winetricks":
        e = env()
        os.execvpe("umu-run", ["umu-run", "winetricks", *args[1:]], e)
    if args[0] == "--forget-menu":
        for f in menu_entries():
            f.unlink()
        shutil.rmtree(ICONS, ignore_errors=True)
        return
    target = Path(args[0]).expanduser()
    before = set(shortcuts())
    if target.suffix.lower() == ".msi":
        code = run_windows(["msiexec", "/i", str(target), *args[1:]])
    elif target.suffix.lower() == ".lnk":
        exe = unix_path(lnk_target(target) or "")
        code = run_windows([str(exe), *args[1:]]) if exe else 1
    else:
        code = run_windows([str(target), *args[1:]])
    added = update_menu(before)
    if added:
        notify("Added to the start menu: " + ", ".join(added))
    sys.exit(code)
