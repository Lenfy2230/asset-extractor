"""City Asset Extractor — desktop window."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QRect, QThread, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QTextBrowser, QVBoxLayout, QWidget)

from . import drive as D
from . import pipeline as P
from . import updater as U
from .version import VERSION
from .inspect import find_data_dir, inspect_game

APP = "City Asset Extractor"
ACCENT = "#e0912f"
HOME = Path.home()


def app_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or HOME / ".config") if sys.platform == "win32" else HOME / ".config"
    d = Path(os.environ.get("CAX_HOME") or base / "CityAssetExtractor")
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS = {"game_dir": "", "dest": "drive", "drive_folder": "CityAssetDataset",
            "folder": str(HOME / "Documents" / "CityAssetDataset"), "staging": "", "blender": "",
            "meshes": True, "layout": True, "separate_static": True, "copy_definitions": True, "raw_textures": False,
            "keep_raw": False, "origin": "bottom", "auto_cm": True, "last_update_check": 0, "client_id": "", "client_secret": ""}


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.loads((app_dir() / "settings.json").read_text(encoding="utf-8")))
    except Exception:
        pass
    if not s["staging"]:
        s["staging"] = str(Path(os.environ.get("LOCALAPPDATA") or HOME / ".cache") / "CityAssetExtractor" / "staging")
    if not s["blender"]:
        s["blender"] = P.find_blender() or ""
    return s


def save_settings(s):
    p = app_dir() / "settings.json"
    p.with_suffix(".tmp").write_text(json.dumps(s, indent=1), encoding="utf-8")
    os.replace(p.with_suffix(".tmp"), p)


# ------------------------------------------------------------------ look
def render_icon(s):
    img = QImage(s, s, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0.5, 0.5, s - 1, s - 1, s * 0.22, s * 0.22)
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor("#f2b14c"))
    g.setColorAt(1, QColor("#c0582b"))
    p.fillPath(path, g)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))
    for x, w, h in ((0.16, 0.18, 0.42), (0.38, 0.22, 0.62), (0.64, 0.2, 0.32)):    # skyline
        p.drawRect(QRect(int(s * x), int(s * (0.82 - h)), int(s * w), int(s * h)))
    p.setBrush(QColor(255, 255, 255, 120))
    p.drawRect(QRect(int(s * 0.1), int(s * 0.82), int(s * 0.8), max(1, int(s * 0.05))))
    p.end()
    return img


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(QPixmap.fromImage(render_icon(s)))
    return ic


QSS = f"""
QWidget {{ font-size: 10pt; }}
QMainWindow, QDialog {{ background: #1e2027; }}
QLabel#muted {{ color: #9aa3b2; }} QLabel#ok {{ color: #7fd8a8; }} QLabel#warn {{ color: #ff9f80; }}
QLabel#h1 {{ font-size: 15pt; font-weight: 700; }} QLabel#section {{ font-size: 11pt; font-weight: 700; }}
QLabel#status {{ font-weight: 600; }}
QFrame#card {{ background: #23262e; border: 1px solid #30343f; border-radius: 10px; }}
QLineEdit, QComboBox, QPlainTextEdit, QTextBrowser {{ background: #2a2d36; border: 1px solid #3a3e4a; border-radius: 6px;
    padding: 4px 6px; color: #e8eaf0; selection-background-color: {ACCENT}; }}
QPlainTextEdit#log {{ background: #16181d; font-family: Consolas, monospace; font-size: 9pt; }}
QLineEdit:disabled {{ color: #6b7180; background: #24262d; }}
QPushButton {{ background: #2f333e; border: 1px solid #3f4452; border-radius: 6px; padding: 6px 12px; color: #e8eaf0; }}
QPushButton:hover {{ background: #383d4a; }}
QPushButton:disabled {{ color: #6b7180; background: #262830; border-color: #30333c; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: #1b1208; font-weight: 700; padding: 9px 22px; font-size: 11pt; }}
QPushButton#primary:hover {{ background: #f0a443; }}
QPushButton#primary:disabled {{ background: #4a3a26; color: #9a8b78; }}
QPushButton#danger {{ background: #5a2a2e; border-color: #7a3439; }}
QPushButton#google {{ background: #2b4a7a; border-color: #3d65a3; font-weight: 600; }}
QProgressBar {{ background: #2a2d36; border: 1px solid #3a3e4a; border-radius: 5px; height: 12px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; border: 1px solid #6b7180; background: #2a2d36; }}
QCheckBox::indicator {{ border-radius: 4px; }} QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QToolTip {{ background: #2a2d36; color: #e8eaf0; border: 1px solid #3a3e4a; padding: 4px; }}
"""


def apply_theme(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in {QPalette.Window: "#1e2027", QPalette.WindowText: "#e8eaf0", QPalette.Base: "#2a2d36",
                      QPalette.Text: "#e8eaf0", QPalette.Button: "#2f333e", QPalette.ButtonText: "#e8eaf0",
                      QPalette.Highlight: ACCENT, QPalette.HighlightedText: "#1b1208",
                      QPalette.ToolTipBase: "#2a2d36", QPalette.ToolTipText: "#e8eaf0", QPalette.Link: "#f0b866"}.items():
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(QSS)


GUIDE = """
<h2>City Asset Extractor</h2>
<p>Turns a Unity game's 3D content into a clean dataset: every mesh as a textured <b>.glb</b>, plus JSON describing
how things are put together (prefab hierarchies, sub-prop positions, lot footprints, scene layouts). It works in
small batches and uploads each batch to Google Drive before starting the next, so your laptop only ever holds one
batch.</p>
<h3>1 · Game folder</h3><p>Pick the game's main folder — the one containing <code>…_Data</code>, <code>Content</code>
and <code>Modding</code>. <b>Inspect only</b> lists anything already exposed as loose files (models, textures,
JSON/XML definitions) without extracting anything.</p>
<h3>2 · Save to</h3><ul>
<li><b>Google Drive</b> — click <b>Connect Google Drive</b> and sign in in your browser. The app gets the
<i>drive.file</i> permission: it can only see files it creates, never the rest of your Drive. Files go into the
folder name you type (default <i>CityAssetDataset</i>).</li>
<li><b>"Rate limit" error from Google?</b> rclone's built-in sign-in is shared by all its users and Google sometimes
caps it. Wait a few hours, or click <b>Own client ID…</b> and follow the 5-minute steps to use your own free one.</li>
<li><b>Folder on this PC</b> — any folder, e.g. <code>G:\\My Drive\\…</code> if you use Google Drive for Desktop.</li></ul>
<h3>3 · What to extract</h3><ul>
<li><b>Meshes → GLB</b> needs <b>Blender</b> (free, blender.org). The app finds it automatically; otherwise pick blender.exe.</li>
<li><b>Layout &amp; prefab data</b> — hierarchy, local transforms, mesh/material links, colliders, script names,
world bounds and footprints (JSON). Scenes become one line per placed object (JSONL).</li>
<li><b>Separate combined meshes</b> — Unity merges static scene objects into one big "Combined Mesh" at build time.
This cuts each object back out as its own model (the feature AssetRipper keeps behind Premium).</li>
<li><b>Copy Content/Modding files</b> — loose definitions/models the game already exposes are copied as-is.</li>
<li><b>Origin</b> — <i>bottom centre</i> puts each model's origin on the ground in the middle (best for placing
buildings). The original pivot is kept in the manifest (<code>origin_shift</code>), so layouts stay exact.</li></ul>
<h3>What you get</h3><pre>
CityAssetDataset/&lt;game&gt;/
  glb/            one .glb per mesh (textures embedded)
  manifest.jsonl  per model: bbox x/y/z (metres, Y-up), triangles, textures, origin_shift, source
  prefabs/        one JSON per prefab: hierarchy, props + local positions, footprint
  scenes/         one JSONL per scene: every placed object with transform + bounds
  exposed/        files copied from Content/ and Modding/
  report/         inspect report + inventory
  dataset_index.json</pre>
<h3>Good to know</h3><ul>
<li><b>Stop</b> any time. <b>Start</b> again continues with the next unfinished file. <b>Start over</b> redoes everything.</li>
<li>Coordinates: GLB is glTF (right-handed, Y-up). Unity is left-handed: Unity = glTF with x mirrored.
To place a model from layout data: <code>world · translate(origin_shift)</code>.</li>
<li>Google Drive's free plan has 15 GB. Big games can be larger — check the inspect report's size first.</li>
<li>Game assets belong to their creators. Check the game's licence / modding terms before training on or sharing them.</li></ul>
"""


# ------------------------------------------------------------------ workers
class Worker(QThread):
    log = Signal(str)
    prog = Signal(str, float, float)
    done = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.stop_event = threading.Event()

    def run(self):
        res = None
        try:
            res = self.fn(self)
        except Exception as e:
            self.log.emit(f"Error: {e}")
        self.done.emit(res)


def card(title):
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(12, 10, 12, 12)
    lay.setSpacing(8)
    t = QLabel(title)
    t.setObjectName("section")
    lay.addWidget(t)
    return f, lay


def tip(w, text):
    w.setToolTip(text)
    return w


class MainWindow(QMainWindow):
    def __init__(self, s):
        super().__init__()
        self.s = s
        self.worker = None
        self.rclone = D.Rclone(app_dir())
        self.setWindowTitle(f"{APP} v{VERSION}")
        self.update_worker = None
        self.latest = None
        self.setWindowIcon(app_icon())
        self.resize(1000, 920)
        self._build()
        self._load()
        QTimer.singleShot(200, self.refresh_drive_status)
        if time.time() - float(self.s.get("last_update_check") or 0) > 20 * 3600:
            QTimer.singleShot(1500, lambda: self.check_updates(quiet=True))

    # ---------------- layout
    def _build(self):
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        head = QHBoxLayout()
        h1 = QLabel(APP)
        h1.setObjectName("h1")
        sub = QLabel("Unity game → GLB models + layout data, straight to Google Drive")
        sub.setObjectName("muted")
        head.addWidget(h1)
        head.addWidget(sub)
        head.addStretch(1)
        self.update_btn = tip(QPushButton("⟳ Update"), f"You have v{VERSION}. Check GitHub for a newer version.")
        self.update_btn.clicked.connect(lambda: self.check_updates(quiet=False))
        head.addWidget(self.update_btn)
        gb = tip(QPushButton("?  Guide"), "What everything does and what you get.")
        gb.clicked.connect(self.show_guide)
        head.addWidget(gb)
        outer.addLayout(head)

        c1, l1 = card("1 · Game folder")
        r = QHBoxLayout()
        self.game = tip(QLineEdit(), "The game's main folder — the one with …_Data, Content and Modding in it.")
        self.game.setPlaceholderText(r"e.g. C:\Program Files (x86)\Steam\steamapps\common\Citystate Metropolis")
        self.game.textChanged.connect(self._game_changed)
        b = QPushButton("Browse…")
        b.clicked.connect(lambda: self._browse(self.game, "Pick the game's main folder"))
        self.inspect_btn = tip(QPushButton("Inspect only"), "List exposed models / textures / definition files "
                                                          "in Content and Modding, without extracting anything.")
        self.inspect_btn.clicked.connect(self.inspect_only)
        r.addWidget(self.game, 1)
        r.addWidget(b)
        r.addWidget(self.inspect_btn)
        l1.addLayout(r)
        self.game_info = QLabel()
        self.game_info.setObjectName("muted")
        l1.addWidget(self.game_info)
        outer.addWidget(c1)

        c2, l2 = card("2 · Save to")
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        self.rb_drive = QRadioButton("Google Drive")
        self.rb_folder = QRadioButton("Folder on this PC")
        grp = QButtonGroup(self)
        grp.addButton(self.rb_drive)
        grp.addButton(self.rb_folder)
        self.rb_drive.toggled.connect(self._dest_changed)
        self.connect_btn = tip(QPushButton("Connect Google Drive"),
                               "Opens your browser to sign in. The app can only see files it creates itself.")
        self.connect_btn.setObjectName("google")
        self.connect_btn.clicked.connect(self.connect_drive)
        self.drive_status = QLabel()
        self.drive_folder = tip(QLineEdit(), "Folder in your Google Drive (created if missing).")
        g.addWidget(self.rb_drive, 0, 0)
        g.addWidget(self.connect_btn, 0, 1)
        self.own_btn = tip(QPushButton("Own client ID…"), "Use your own free Google client ID — fixes "
                           "\"rate limit\" sign-in errors from rclone's shared one.")
        self.own_btn.clicked.connect(self.edit_client_id)
        dbox = QHBoxLayout()
        dbox.addWidget(self.drive_status)
        dbox.addWidget(self.own_btn)
        g.addLayout(dbox, 0, 2)
        g.addWidget(QLabel("Drive folder:"), 0, 3)
        g.addWidget(self.drive_folder, 0, 4)
        self.folder = tip(QLineEdit(), r"Any folder — e.g. G:\My Drive\CityAssetDataset with Google Drive for Desktop.")
        fb = QPushButton("Browse…")
        fb.clicked.connect(lambda: self._browse(self.folder, "Pick the output folder"))
        self.folder_browse = fb
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(fb)
        g.addWidget(self.rb_folder, 1, 0)
        g.addLayout(frow, 1, 1, 1, 4)
        g.setColumnStretch(4, 1)
        l2.addLayout(g)
        outer.addWidget(c2)

        c3, l3 = card("3 · What to extract")
        g3 = QGridLayout()
        g3.setHorizontalSpacing(16)
        self.cb_meshes = tip(QCheckBox("Meshes → GLB (with textures)"), "Every mesh as a .glb with its textures embedded.")
        self.cb_layout = tip(QCheckBox("Layout && prefab data (JSON)"),
                             "Hierarchies, local transforms, sub-prop positions, colliders, footprints, scene layouts.")
        self.cb_sep = tip(QCheckBox("Separate combined meshes"),
                          "Cut static-batched scene objects back out of Unity's 'Combined Mesh' as separate models.")
        self.cb_copy = tip(QCheckBox("Copy Content/Modding files"), "Loose definitions and models the game already exposes.")
        self.cb_tex = tip(QCheckBox("All textures as PNG"), "Every texture, not just the ones used by meshes (bigger).")
        self.cb_raw = tip(QCheckBox("Keep raw OBJ files"), "Also keep the intermediate .obj meshes (bigger).")
        for i, w in enumerate((self.cb_meshes, self.cb_layout, self.cb_sep, self.cb_copy, self.cb_tex, self.cb_raw)):
            g3.addWidget(w, i // 3, i % 3)
        g3.addWidget(QLabel("Origin:"), 2, 0)
        self.origin = QComboBox()
        for label, v in (("Bottom centre (ground)", "bottom"), ("Centre", "center"), ("Keep original pivot", "keep")):
            self.origin.addItem(label, v)
        tip(self.origin, "Where each model's origin goes. The original pivot is always recorded in the manifest.")
        g3.addWidget(self.origin, 2, 1)
        self.cb_cm = tip(QCheckBox("Fix centimetre models"), "Models over 2 km across are assumed to be in cm and scaled ×0.01.")
        g3.addWidget(self.cb_cm, 2, 2)
        bl = QHBoxLayout()
        bl.addWidget(QLabel("Blender:"))
        self.blender = tip(QLineEdit(), "blender.exe — free from blender.org. Found automatically if installed.")
        bb = QPushButton("Browse…")
        bb.clicked.connect(self._browse_blender)
        get = tip(QPushButton("Get Blender"), "Opens blender.org/download (free).")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.blender.org/download/")))
        self.blender_status = QLabel()
        bl.addWidget(self.blender, 1)
        bl.addWidget(bb)
        bl.addWidget(get)
        bl.addWidget(self.blender_status)
        l3.addLayout(g3)
        l3.addLayout(bl)
        self.blender.textChanged.connect(self._blender_changed)
        outer.addWidget(c3)

        act = QHBoxLayout()
        self.start_btn = tip(QPushButton("▶  Start"), "Runs everything. If a previous run stopped, it continues from there.")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(lambda: self.start(False))
        self.restart_btn = tip(QPushButton("Start over"), "Forget progress and redo every file.")
        self.restart_btn.clicked.connect(lambda: self.start(True))
        self.stop_btn = tip(QPushButton("■ Stop"), "Stops after the current step. Run Start again to continue.")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.clicked.connect(self.stop)
        self.open_btn = tip(QPushButton("Open destination"), "Opens the Drive folder in your browser, or the local folder.")
        self.open_btn.clicked.connect(self.open_dest)
        for w in (self.start_btn, self.restart_btn, self.stop_btn):
            act.addWidget(w)
        act.addStretch(1)
        act.addWidget(self.open_btn)
        outer.addLayout(act)

        c4 = QFrame()
        c4.setObjectName("card")
        l4 = QVBoxLayout(c4)
        self.status = QLabel("Ready.")
        self.status.setObjectName("status")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.log_box = QPlainTextEdit()
        self.log_box.setObjectName("log")
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(20000)
        l4.addWidget(self.status)
        l4.addWidget(self.bar)
        l4.addWidget(self.log_box, 1)
        outer.addWidget(c4, 1)
        self.setCentralWidget(root)

    # ---------------- settings <-> ui
    def _load(self):
        s = self.s
        self.game.setText(s["game_dir"])
        (self.rb_drive if s["dest"] == "drive" else self.rb_folder).setChecked(True)
        self.drive_folder.setText(s["drive_folder"])
        self.folder.setText(s["folder"])
        for cb, k in ((self.cb_meshes, "meshes"), (self.cb_layout, "layout"), (self.cb_sep, "separate_static"),
                      (self.cb_copy, "copy_definitions"), (self.cb_tex, "raw_textures"), (self.cb_raw, "keep_raw"),
                      (self.cb_cm, "auto_cm")):
            cb.setChecked(bool(s[k]))
        self.origin.setCurrentIndex(max(0, self.origin.findData(s["origin"])))
        self.blender.setText(s["blender"])
        self._dest_changed()
        self._blender_changed()
        self._game_changed()
        self._buttons()

    def _collect(self):
        s = self.s
        s.update({"game_dir": self.game.text().strip(), "dest": "drive" if self.rb_drive.isChecked() else "folder",
                  "drive_folder": self.drive_folder.text().strip() or "CityAssetDataset",
                  "folder": self.folder.text().strip(), "blender": self.blender.text().strip(),
                  "meshes": self.cb_meshes.isChecked(), "layout": self.cb_layout.isChecked(),
                  "separate_static": self.cb_sep.isChecked(), "copy_definitions": self.cb_copy.isChecked(),
                  "raw_textures": self.cb_tex.isChecked(), "keep_raw": self.cb_raw.isChecked(),
                  "origin": self.origin.currentData(), "auto_cm": self.cb_cm.isChecked()})
        try:
            save_settings(s)
        except OSError:
            pass
        return s

    def _browse(self, edit, title):
        d = QFileDialog.getExistingDirectory(self, title, edit.text() or str(HOME))
        if d:
            edit.setText(str(Path(d)))

    def _browse_blender(self):
        f, _ = QFileDialog.getOpenFileName(self, "Find blender.exe", r"C:\Program Files\Blender Foundation",
                                           "Blender (blender.exe);;All files (*.*)")
        if f:
            self.blender.setText(str(Path(f)))

    def _game_changed(self):
        g = Path(self.game.text().strip()) if self.game.text().strip() else None
        if not g or not g.is_dir():
            self.game_info.setText("Pick the game's main folder.")
            return
        d = find_data_dir(g)
        bits = [f"Unity data: {d.name}" if d else "⚠ no …_Data folder here"]
        for f in ("Content", "Modding"):
            if (g / f).is_dir():
                bits.append(f"{f}/ ✓")
        self.game_info.setText("   ·   ".join(bits))
        self._buttons()

    def _blender_changed(self):
        p = self.blender.text().strip()
        ok = bool(p) and Path(p).exists()
        self.blender_status.setText("✓ found" if ok else "not found")
        self.blender_status.setObjectName("ok" if ok else "warn")
        self.blender_status.style().unpolish(self.blender_status)
        self.blender_status.style().polish(self.blender_status)

    def _dest_changed(self, *_):
        d = self.rb_drive.isChecked()
        for w in (self.connect_btn, self.drive_folder):
            w.setEnabled(d)
        for w in (self.folder, self.folder_browse):
            w.setEnabled(not d)
        self._buttons()

    def _buttons(self):
        busy = self.worker is not None
        g = self.game.text().strip()
        ready = bool(g) and Path(g).is_dir() and (self.rb_folder.isChecked() or self.rclone.connected())
        self.start_btn.setEnabled(not busy and ready)
        self.restart_btn.setEnabled(not busy and ready)
        self.inspect_btn.setEnabled(not busy and bool(g) and Path(g).is_dir())
        self.stop_btn.setEnabled(busy)
        self.connect_btn.setEnabled(not busy and self.rb_drive.isChecked())
        self.own_btn.setEnabled(not busy and self.rb_drive.isChecked())

    # ---------------- drive
    def refresh_drive_status(self):
        if self.rclone.connected():
            self.drive_status.setText("✓ Connected")
            self.drive_status.setObjectName("ok")
            self.connect_btn.setText("Reconnect")
        else:
            self.drive_status.setText("Not connected")
            self.drive_status.setObjectName("warn")
            self.connect_btn.setText("Connect Google Drive")
        self.drive_status.style().unpolish(self.drive_status)
        self.drive_status.style().polish(self.drive_status)
        self._buttons()

    def connect_drive(self):
        if self.worker is not None:
            return
        self.status.setText("Connecting to Google Drive — finish signing in in your browser…")
        cid, sec = self.s.get("client_id", ""), self.s.get("client_secret", "")
        self._run(lambda w: self.rclone.connect(w.log.emit, cid, sec, w.stop_event), on_done=lambda r: (self.refresh_drive_status(),
                  self.status.setText("Google Drive connected." if r else "Google Drive not connected — see the log.")))

    def edit_client_id(self):
        d = QDialog(self)
        d.setWindowTitle("Your own Google client ID")
        d.resize(620, 0)
        lay = QVBoxLayout(d)
        info = QLabel(
            "Optional. rclone's built-in Google sign-in is shared by everyone and sometimes hits Google's "
            "rate limit. Your own client ID is free and only used by you.<br><br>"
            "<b>One-time setup (≈5 min)</b> at <a href='https://console.cloud.google.com/'>console.cloud.google.com</a>:"
            "<ol><li>Create a project (any name).</li>"
            "<li>APIs &amp; Services → Library → enable <b>Google Drive API</b>.</li>"
            "<li>Google Auth Platform (OAuth consent screen) → <b>External</b>, fill in app name + your email; "
            "under <b>Audience</b> add yourself as a <b>test user</b>.</li>"
            "<li>Clients → Create client → <b>Desktop app</b> → copy the Client ID and Client secret here.</li></ol>"
            "Then click <b>Reconnect</b>. Leave both empty to use rclone's shared sign-in.")
        info.setWordWrap(True)
        info.setOpenExternalLinks(True)
        info.setTextFormat(Qt.RichText)
        lay.addWidget(info)
        cid = QLineEdit(self.s.get("client_id", ""))
        cid.setPlaceholderText("…apps.googleusercontent.com")
        sec = QLineEdit(self.s.get("client_secret", ""))
        sec.setEchoMode(QLineEdit.Password)
        sec.setPlaceholderText("GOCSPX-…")
        grid = QGridLayout()
        grid.addWidget(QLabel("Client ID:"), 0, 0)
        grid.addWidget(cid, 0, 1)
        grid.addWidget(QLabel("Client secret:"), 1, 0)
        grid.addWidget(sec, 1, 1)
        lay.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        if d.exec() == QDialog.Accepted:
            self.s["client_id"], self.s["client_secret"] = cid.text().strip(), sec.text().strip()
            self._collect()
            self.append("Own client ID saved — click Connect / Reconnect." if self.s["client_id"]
                        else "Using rclone's shared Google sign-in.")

    # ---------------- run
    def _run(self, fn, on_done=None):
        self.worker = Worker(fn)
        self.worker.log.connect(self.append)
        self.worker.prog.connect(self.on_prog)
        self.worker.done.connect(lambda r: self._finished(r, on_done))
        self.worker.start()
        self._buttons()

    def _finished(self, res, on_done):
        w, self.worker = self.worker, None
        if w is not None:
            w.wait(3000)
        if on_done:
            on_done(res)
        self._buttons()

    def append(self, text):
        self.log_box.appendPlainText(text)

    def on_prog(self, text, a, b):
        self.status.setText(text)
        self.bar.setValue(int(1000 * min(1.0, a / b)) if b else 0)

    def inspect_only(self):
        s = self._collect()
        self.log_box.clear()
        out = Path(s["staging"]) / "_inspect"
        self._run(lambda w: inspect_game(s["game_dir"], out, log=w.log.emit),
                  on_done=lambda r: (self.status.setText(f"Inspect report saved in {out}"),
                                     self.append(f"Full report: {out / 'inspect_report.json'}")))

    def start(self, restart):
        s = self._collect()
        if s["meshes"] and not (s["blender"] and Path(s["blender"]).exists()):
            QMessageBox.warning(self, APP, "Blender wasn't found. Install it free from blender.org (or untick "
                                           "'Meshes → GLB'), then pick blender.exe.")
            return
        if restart and QMessageBox.question(self, APP, "Start over and redo every file?") != QMessageBox.Yes:
            return
        dest = (D.DriveDestination(self.rclone, s["drive_folder"]) if s["dest"] == "drive"
                else D.FolderDestination(s["folder"]))
        cfg = SimpleNamespace(game_dir=s["game_dir"], data_dir="", destination=dest, staging_dir=s["staging"],
                              restart=restart, copy_definitions=s["copy_definitions"], meshes=s["meshes"],
                              layout=s["layout"], raw_textures=s["raw_textures"], keep_raw=s["keep_raw"],
                              separate_static=s["separate_static"], origin=s["origin"], auto_cm=s["auto_cm"],
                              blender_path=s["blender"])
        self.log_box.clear()
        self.append(f"Saving to {dest.describe()}")
        self._run(lambda w: P.Job(cfg, w.log.emit, w.prog.emit, w.stop_event, app_dir()).run(),
                  on_done=lambda r: self.status.setText("Finished." if r else "Stopped — see the log."))

    def stop(self):
        if self.worker is not None:
            self.worker.stop_event.set()
            self.status.setText("Stopping after the current step…")

    def open_dest(self):
        s = self._collect()
        if s["dest"] == "drive":
            QDesktopServices.openUrl(QUrl("https://drive.google.com/drive/search?q=" + s["drive_folder"]))
        else:
            p = Path(s["folder"])
            p.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    # ---------------- updates
    def check_updates(self, quiet):
        if self.update_worker is not None:
            return
        if self.latest and U.is_newer(self.latest[0]) and not quiet:
            return self.install_update()
        self.update_btn.setText("⟳ Checking…")

        def done(res):
            w, self.update_worker = self.update_worker, None
            if w is not None:
                w.wait(3000)
            self.s["last_update_check"] = time.time()
            self._collect()
            if not res:
                self.update_btn.setText("⟳ Update")
                if not quiet:
                    QMessageBox.information(self, APP, "Couldn't reach GitHub to check for updates.")
                return
            self.latest = res
            if U.is_newer(res[0]):
                self.update_btn.setText(f"⟳ Update to v{res[0]}")
                self.update_btn.setObjectName("primary")
                self.update_btn.style().unpolish(self.update_btn)
                self.update_btn.style().polish(self.update_btn)
                if not quiet:
                    self.install_update()
            else:
                self.update_btn.setText("⟳ Update")
                if not quiet:
                    QMessageBox.information(self, APP, f"You're on the latest version (v{VERSION}).")

        self.update_worker = Worker(lambda w: U.check())
        self.update_worker.done.connect(done)
        self.update_worker.start()

    def install_update(self):
        v, notes = self.latest
        if self.worker is not None:
            QMessageBox.information(self, APP, "Stop the running job first, then update.")
            return
        if QMessageBox.question(self, APP, f"Update to v{v}?\n\n{notes}".strip()) != QMessageBox.Yes:
            return
        self.log_box.clear()
        self.status.setText(f"Updating to v{v}…")

        def done(res):
            if res:
                U.restart()
                self._collect()
                QApplication.quit()
            else:
                self.status.setText("Update failed — see the log.")
        self._run(lambda w: U.apply_update(w.log.emit), on_done=done)

    def show_guide(self):
        d = QDialog(self)
        d.setWindowTitle(f"{APP} — Guide")
        d.resize(760, 760)
        lay = QVBoxLayout(d)
        tb = QTextBrowser()
        tb.document().setDefaultStyleSheet("h2,h3{color:#f0b866} code,pre{color:#ffd28a}")
        tb.setHtml(GUIDE)
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

    def closeEvent(self, e):
        if self.worker is not None:
            if QMessageBox.question(self, APP, "A job is running. Stop it and close?") != QMessageBox.Yes:
                e.ignore()
                return
            self.worker.stop_event.set()
            self.worker.wait(20000)
        if self.update_worker is not None:
            self.update_worker.wait(25000)
        self._collect()
        e.accept()


def main():
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CityAssetExtractor.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    apply_theme(app)
    app.setWindowIcon(app_icon())
    w = MainWindow(load_settings())
    w.show()
    return app.exec()
