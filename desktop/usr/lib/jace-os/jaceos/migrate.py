"""Changes after updating Jace OS (run at sign-in as jace-migrate).

Jace Browser is the default browser again (it replaced Zen Browser; LibreWolf was the default
for a while): the first time you sign in with Jace Browser installed after that, it becomes your
default browser (once; if you pick another browser after that, it stays yours). Your Jace
Browser and its data (bookmarks, passwords, history) are never touched. Then, every time you sign in
while apps Jace OS replaced (Zen Browser, Thunar, foot, mpv, LibreWolf once you have Jace
Browser, and OneClient once you have Jace Launcher) are still installed, you're asked whether to remove them, until they're gone or you
click "Don't ask again" (which covers the apps asked about then; a newly replaced app is
still asked about once). Apps another installed package still needs are kept and not asked about.
"""
import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk  # noqa: E402

from jaceos import background, config_dir, load_css, which  # noqa: E402

FLAG = "migrated-jace-browser"
AGAIN_FLAG = "jace-browser-again"
HIDE = "hide-replaced-apps"
BROWSER = "jace-browser.desktop"
WEB_TYPES = ["x-scheme-handler/http", "x-scheme-handler/https", "text/html", "application/xhtml+xml"]

# (title, what it was replaced by, packages)
OLD_APPS = [
    ("Zen Browser", "Jace Browser", ["zen-browser-bin"]),
    ("Thunar", "Files", ["thunar", "thunar-volman", "thunar-archive-plugin", "tumbler"]),
    ("foot", "Ptyxis", ["foot"]),
    ("mpv", "Video Player and Audio Player", ["mpv"]),
    ("OneClient", "Jace Launcher", ["oneclient-bin"]),
    ("LibreWolf", "Jace Browser", ["librewolf-bin"]),
]
# Before per-app "Don't ask again", the file was empty and meant these.
FIRST_ASKED = ["Zen Browser", "Thunar", "foot", "mpv"]


def jace_launcher_installed() -> bool:
    """Jace Launcher is here, as Jace OS's package or your own copy (an AppImage, say)."""
    return any(a.get_name() == "Jace Launcher" for a in Gio.AppInfo.get_all())


def not_asking() -> set[str]:
    """The apps you clicked "Don't ask again" for."""
    f = config_dir() / HIDE
    if not f.exists():
        return set()
    names = {line.strip() for line in f.read_text().splitlines() if line.strip()}
    return names or set(FIRST_ASKED)


def installed(pkg: str) -> bool:
    return subprocess.run(["pacman", "-Q", pkg], capture_output=True).returncode == 0


def needed_by(pkgs: list[str]) -> list[str]:
    """Other installed packages that need these (e.g. an app that uses mpv's libmpv), so they stay."""
    ours = {p for _t, _b, ps in OLD_APPS for p in ps}
    out = subprocess.run(["pacman", "-Qi", *pkgs], capture_output=True, text=True,
                         env={**os.environ, "LC_ALL": "C"}).stdout
    users = set()
    for line in out.splitlines():
        if line.startswith("Required By"):
            users.update(n for n in line.split(":", 1)[1].split() if n != "None")
    return sorted(users - ours)


def jace_browser_installed() -> bool:
    return Gio.DesktopAppInfo.new(BROWSER) is not None


def make_default_browser(desktop_id: str = BROWSER):
    app = Gio.DesktopAppInfo.new(desktop_id)
    if app is None:
        return
    for t in WEB_TYPES:
        try:
            app.set_as_default_for_type(t)
        except Exception:  # noqa: BLE001 - a type it can't take is fine
            pass
    subprocess.run(["xdg-settings", "set", "default-web-browser", desktop_id], capture_output=True)


class MigrateWindow(Adw.ApplicationWindow):
    def __init__(self, app, old):
        super().__init__(application=app, title="Replaced apps", default_width=520, default_height=520)
        self.old = old
        browser = any(t in ("Zen Browser", "LibreWolf") for t, _b, _p in old)
        self.set_icon_name("jace-browser" if browser else "jace-os")
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=24, margin_end=24,
                      margin_bottom=24)
        if browser and len(old) == 1:
            icon, title, about = ("jace-browser", "Jace Browser is your browser again",
                                  f"It opens your links from now on. Do you want to remove {old[0][0]}? "
                                  "Jace Browser and its bookmarks, passwords and history aren't touched.")
        elif browser:
            icon, title, about = ("jace-browser", "Jace Browser is your browser again",
                                  "It opens your links from now on. Do you want to remove the apps it and "
                                  "the other new apps replaced?")
        elif [t for t, _b, _p in old] == ["OneClient"]:
            icon, title, about = ("jace-launcher", "Jace Launcher is your Minecraft launcher again",
                                  "It's back in Jace OS, with your instances and worlds from before. Do you want "
                                  "to remove OneClient? Your Minecraft worlds and Jace Launcher aren't touched.")
        else:
            icon, title, about = ("jace-os", "Remove the apps Jace OS replaced?",
                                  "Jace OS has new apps for these now.")
        image = Gtk.Image(icon_name=icon, pixel_size=88)
        if icon == "jace-launcher":     # Jace Launcher's own icon, however you installed it
            name = "Jace Launcher"
            app_info = next((a for a in Gio.AppInfo.get_all() if a.get_name() == name and a.get_icon()), None)
            if app_info:
                image.set_from_gicon(app_info.get_icon())
        box.append(image)
        box.append(Gtk.Label(label=title, css_classes=["title-1"], wrap=True, justify=Gtk.Justification.CENTER))
        box.append(Gtk.Label(label=about, css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER))
        lb = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.choices = []
        for title, by, pkgs in old:
            users = needed_by(pkgs)
            if users:
                row = Adw.SwitchRow(title=f"Remove {title}", active=False, sensitive=False,
                                    subtitle=f"Kept, because {', '.join(users)} needs it")
            else:
                row = Adw.SwitchRow(title=f"Remove {title}", subtitle=f"Replaced by {by}", active=True)
            self.choices.append((row, pkgs))
            lb.append(row)
        box.append(lb)
        self.status = Gtk.Label(css_classes=["dim-label"], wrap=True, visible=False)
        box.append(self.status)
        buttons = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=6)
        self.hide = Gtk.Button(label="Don't ask again", css_classes=["pill", "flat"])
        self.hide.connect("clicked", self.do_hide)
        self.keep = Gtk.Button(label="Not now", css_classes=["pill"])
        self.keep.connect("clicked", lambda *_: self.close())
        buttons.append(self.hide)
        self.remove = Gtk.Button(label="Remove", css_classes=["pill", "destructive-action"])
        self.remove.connect("clicked", self.do_remove)
        buttons.append(self.keep)
        buttons.append(self.remove)
        box.append(buttons)
        view.set_content(box)
        self.set_content(view)

    def do_hide(self, *_):
        names = not_asking() | {t for t, _b, _p in self.old}
        (config_dir() / HIDE).write_text("\n".join(sorted(names)) + "\n")
        self.close()

    def do_remove(self, *_):
        pkgs = [p for row, ps in self.choices if row.get_active() for p in ps if installed(p)]
        if not pkgs:
            self.close()
            return
        self.remove.set_sensitive(False)
        self.keep.set_sensitive(False)
        self.hide.set_visible(False)
        self.status.set_visible(True)
        self.status.set_label("Removing…")
        cmd = ["pkexec", "/usr/bin/jace-update", "--remove", *pkgs]

        def done(result):
            ok = result is True
            self.status.set_label("Done. They're removed." if ok else "They weren't removed. You can remove them "
                                  "later from a terminal with: sudo pacman -Rns " + " ".join(pkgs))
            self.keep.set_label("Close")
            self.keep.set_sensitive(True)

        background(lambda: subprocess.run(cmd, capture_output=True).returncode == 0, done)


class MigrateApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.jaceos.Migrate", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.old = []

    def do_startup(self):
        Adw.Application.do_startup(self)
        load_css()

    def do_activate(self):
        MigrateWindow(self, self.old).present()


def main():
    skip = not_asking()                 # you clicked "Don't ask again" for these
    jace = jace_browser_installed() or bool(which("jace-browser"))
    if not jace:
        skip.update(FIRST_ASKED)        # no Jace Browser yet: keep Zen and the rest for now
    (config_dir() / FLAG).touch()
    if jace and not (config_dir() / AGAIN_FLAG).exists():
        make_default_browser(BROWSER)   # once; Jace Browser's own data is left as it is
        (config_dir() / AGAIN_FLAG).touch()
    if not jace_launcher_installed():
        skip.add("OneClient")           # not until Jace Launcher is here, so you keep a launcher
    if not jace:
        skip.add("LibreWolf")           # not until Jace Browser is here, so you keep a browser
    old = [(t, by, [p for p in pkgs if installed(p)]) for t, by, pkgs in OLD_APPS
           if t not in skip and any(installed(p) for p in pkgs)]
    if not any(not needed_by(pkgs) for _t, _b, pkgs in old):
        return      # nothing left that can be removed
    app = MigrateApp()
    app.old = old
    sys.exit(app.run([sys.argv[0]]))
