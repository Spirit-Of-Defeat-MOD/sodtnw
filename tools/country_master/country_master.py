#!/usr/bin/env python3
#################################################
#				Country Master
#
#	The country side of Revolution Realized: every tag, what it starts with (names, colour, flag,
#	capital, politics, popularities, leaders, national ideas, OOB) and how it can appear (on the map at
#	start, debug collapses, time / reality / myth bombs, script or cores, or not at all yet).
#	Collapses and bombs can be switched on to see the countries they make on the map.
#
#	Edits are written straight into the mod files when you press a Save button (old files are copied to
#	tools/country_master/backups/<time>/ first). The data side is in cm_data.py.
#
#	Run from source: python country_master.py [mod folder]. Build the exe with build.bat.
#################################################
import os
import re
import sys
if __name__ == "__main__" and getattr(sys, "frozen", False):  # (the exe runs from a copy so a git pull can replace it: Scripts/run_copy.py)
	import run_copy
	run_copy.start("CountryMaster")
import time
import shutil
import subprocess
import colorsys
import struct
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

import numpy as np
from PIL import Image, ImageTk

import cm_data as cd
from cm_data import CountryData, parse, read_text, MAIN_IDEOLOGIES  # noqa: F401
import json
from collections import defaultdict
import glob
from tkinter import filedialog
from loading_screen import LoadingCancelled, LoadingScreen
from country_controls import SafeCombobox, PageStack
from cm_laws import LawsMixin  # party values, regionalist parties and the Laws tab (Globus)
from culture_master import TextFile, MapData, strip_comment, RX_LOC_VALUE, split_desc, join_desc, fit_icon, Tooltip, use_rr_theme, ask_colour, add_guides, open_request, keep_organisation_master

APP_NAME = "Country Master"
VERSION = "1.0"
WATER = (40, 62, 92)
NO_STATE = (70, 70, 70)
UNOWNED = (120, 120, 120)
CATEGORY_ORDER = ["On the map at start", "Collapses", "Time Bombs", "Reality Bombs", "Myth Bombs", "Other Bombs",
				  "Can spawn by event", "Can spawn by script or cores", "No way to spawn yet"]
SHOW_ALL = "All countries"
SHOW_GENERICS = "Generics type"
SHOW_FORMABLES = "Formables"
SHOW_OPTIONS = [SHOW_ALL] + CATEGORY_ORDER + [SHOW_GENERICS, SHOW_FORMABLES]
GAP_ALL = "Show everything"
VANILLA_BG = "#dbe7fb"  # cosmetic tags the base game has too
GAP_OPTIONS = {  # Gap Finder: label -> key
	"No leader for every ideology": "leaders",
	"No collapse (on the map at start)": "collapse",
	"No flag": "flag",
	"Missing an ideology flag": "ideo_flag",
	"No name": "name",
	"No map colour": "colour",
	"Map colour out of range (over 255)": "badcolour",
	"Cosmetic tag at start (all of them)": "cosmetic",
	"Cosmetic tag without a name / flag / colour": "cosmetic_gap",
	"No national ideas": "ideas",
	"Parties don't add up to 100%": "party_total",
	"Sub-ideology colours too close (its leaders)": "sub_close",
	"Leader without a large portrait": "portrait",
	"Not recruited / undefined leaders": "undefined",
	"No generic portraits at all": "generics_none",
	"No generic portraits of its own (shared)": "generics_shared",
	"Generic portrait without a picture (large, or small for army / navy)": "generics_missing",
	"Portrait marked for rework (any)": "rework:",
	"Portrait marked: Needs Touchup": "rework:Needs Touchup",
	"Portrait marked: Needs Severe Recorrection": "rework:Needs Severe Recorrection",
	"Portrait marked: Something about it": "rework:Something about it",
	"Portrait marked: Needs a Remini": "rework:Needs a Remini",
}
SORT_OPTIONS = ["Name", "Tag", "States", "Est. pop", "Continent"]
SUB_SORT_OPTIONS = ["File order", "Name", "Token", "Countries", "Est. pop"]
SUB_GAP_OPTIONS = {"No icon": "icon", "No description": "desc", "No map colour": "colour", "No name": "name",
				   "Not used by any country": "unused"}
VIEW_START = "On game start"
VIEW_STRIPES = "All its sub-ideologies (stripes)"  # Sub-ideology map: every leader's sub-ideology of a country at once
STRIPE_PX = 7          # stripe width on screen
STRIPE_MAX = 8         # sub-ideologies drawn per country at most
CLOSE_COLOURS = 25     # colour distance under which two sub-ideologies of one country look alike

F_PARTIES_LOC = "localisation/english/parties_l_english.yml"
F_IDEO_GFX = "interface/rr_ideologies.gfx"
IDEO_ICON = (69, 74)
IDEOLOGY_COLORS = {"democratic": "#3a6fc4", "communism": "#b02020", "fascism": "#6e5030", "neutrality": "#707070"}


def append_line(tf, line):
	"""Adds a line at the end of a TextFile, before its final empty line (keeps the file ending as it was)."""
	if tf.lines and tf.lines[-1] == "":
		tf.lines.insert(len(tf.lines) - 1, line)
		tf.ends.insert(len(tf.ends) - 1, tf.nl)
	else:
		tf.lines.append(line)
		tf.ends[-1:] = [tf.nl, ""]


def random_hue():
	import random
	return random.random()


def tag_color(tag, rgb):
	if rgb:
		return tuple(int(c) for c in rgb)
	h = (hash(tag) % 360) / 360
	r, g, b = colorsys.hsv_to_rgb(h, 0.45, 0.8)
	return int(r * 255), int(g * 255), int(b * 255)


# A sub-ideology's _desc, as Revolution Realized writes it: §Y"quote"§! - by\n\ntext.
# Other mods (Pax Britannica) start with a banner picture and colour the quote: \n\n£GFX_..._banner\n\n\n\n§Y“quote”§!\n-§OBy§!\n\ntext
DESC_LAYOUT = dict(lead="", banner_post="", gap_banner="\\n\\n", q_open='§Y"', q_close='"§!', gap_by=" ", by_open="- ",
				   by_close="", gap_body="\\n\\n")
RX_DESC_BANNER = re.compile(r'^((?:\\n|\s)*)£([\w.\-]+)((?:\|\d+)?£?)')
RX_DESC_QUOTE2 = re.compile(r'^((?:\\n|\s)*)(§Y\s*[“"]|[“"])(.*?)([”"]\s*§!|[”"])', re.S)
RX_DESC_BY = re.compile(r'^((?:\\n|[ \t])*)(-+[ \t]*|—[ \t]*)(§\w)?(.*?)(§!)?([ \t]*)(?=\\n|$)')
RX_DESC_GAP = re.compile(r'^(?:\\n|\s)*')


def parse_desc(raw):
	"""-> (banner sprite, quote, quote by, text with real new lines, layout). The layout keeps how the mod wraps them
	(new lines, colours, curly quotes) so build_desc writes them back the same way."""
	lay = dict(DESC_LAYOUT)
	rest = raw or ""
	banner = quote = by = ""
	m = RX_DESC_BANNER.match(rest)
	if m:
		lay["lead"], banner, lay["banner_post"] = m.group(1), m.group(2), m.group(3)
		rest = rest[m.end():]
	m = RX_DESC_QUOTE2.match(rest)
	if m:
		lay["gap_banner" if banner else "lead"] = m.group(1)
		lay["q_open"], quote, lay["q_close"] = m.group(2), m.group(3), m.group(4)
		rest = rest[m.end():]
		m = RX_DESC_BY.match(rest)
		if m and m.group(4).strip():
			lay["gap_by"], lay["by_open"], by, lay["by_close"] = m.group(1), m.group(2) + (m.group(3) or ""), m.group(4), (m.group(5) or "") + m.group(6)
			rest = rest[m.end():]
	gap = RX_DESC_GAP.match(rest).group(0)
	if banner or quote:
		if gap and rest[len(gap):]:
			lay["gap_body"] = gap
	elif gap:
		lay["lead"] = gap
	body = rest[len(gap):].replace("\\n", "\n").strip()
	return banner, quote, by.strip(), body, lay


def build_desc(banner, quote, by, body, lay):
	"""The other way round (new lines written as \\n, the way localisation files have them)."""
	if not (banner or quote or body):
		return ""
	out = lay["lead"]
	if banner:
		out += "£" + banner + lay["banner_post"]
	if quote:
		out += (lay["gap_banner"] if banner else "") + lay["q_open"] + quote + lay["q_close"]
		if by:
			out += lay["gap_by"] + lay["by_open"] + by + lay["by_close"]
	if body:
		out += (lay["gap_body"] if banner or quote else "") + body.replace("\r", "").replace("\n", "\\n")
	return out


TOOL_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
REWORK_FILE = os.path.join(TOOL_DIR, "portraits_to_rework.txt")  # (RR's marks: in git, Organisation Master reads them)
HOME_MOD = os.path.basename(os.path.dirname(os.path.dirname(TOOL_DIR)))  # (the mod these tools are in: Revolution_Realized)
OTHER_REWORK_FILE = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "CountryMaster",
								 "portraits_to_rework_other_mods.txt")  # (other mods' marks: this PC only, never in RR's git)
OLD_REWORK_FILE = os.path.join(TOOL_DIR, "generics_to_rework.txt")  # before leader portraits could be marked
# 👥 Characters tab: a character is listed under its first role in this order
ROLE_GROUPS = (("country_leader", "Country leaders"), ("field_marshal", "Field marshals"), ("corps_commander", "Generals"),
			   ("navy_leader", "Admirals"), ("advisor", "Advisors"), ("scientist", "Scientists"), ("other", "No role"),
			   ("missing", "Not defined!"))
REWORK_CATS = {"Needs Touchup": "#e8890c", "Needs Severe Recorrection": "#c62828", "Something about it": "#7b52c7",
			   "Needs a Remini": "#1f8fb0"}  # (✨ Remini: Organisation Master's GFPGAN upscaler; the same reasons as GFX's for portraits)
REWORK_DEFAULT = "Needs Touchup"
REWORK_COLOUR = REWORK_CATS[REWORK_DEFAULT]


def rework_kind(used):
	"""Marks from before the kind was written down: a leader portrait's "used by" is "<character> (<type> large/small)"."""
	return "portrait" if re.search(r"\(\w+ (large|small)\)$", used or "") else "generic"


def load_rework():
	"""portraits_to_rework.txt -> {mod folder name: {sprite: (category, used by, marked on, generic / portrait, note)}}."""
	out = {}
	path = REWORK_FILE if os.path.exists(REWORK_FILE) else OLD_REWORK_FILE
	lines = []
	for p in (path, OTHER_REWORK_FILE):
		try:
			lines += open(p, encoding="utf-8").read().splitlines()
		except OSError:
			pass
	for line in lines:
		if not line.strip() or line.lstrip().startswith("#"):
			continue
		parts = [p.strip() for p in line.split(" | ")]
		if len(parts) < 2:
			continue
		if len(parts) > 2 and parts[2] in REWORK_CATS:  # mod | sprite | category | used by | date
			cat, rest = parts[2], parts[3:]
		else:  # the old generics file: mod | sprite | used by | date
			cat, rest = REWORK_DEFAULT, parts[2:]
		used = rest[0] if rest else ""
		kind = rest[2] if len(rest) > 2 and rest[2] in ("generic", "portrait") else rework_kind(used)
		out.setdefault(parts[0], {})[parts[1]] = (cat, used, rest[1] if len(rest) > 1 else "", kind, rest[3] if len(rest) > 3 else "")
	return out


def save_rework(marks):
	lines = ["# Portraits marked for rework in Country Master: generics (Generics tab) and leader portraits (Characters",
			 "# tab), right-click a portrait. Categories: " + ", ".join(REWORK_CATS) + ".",
			 "# Gap Finder > 'Portrait marked for rework...' lists the countries using them. To Do Master (Organisation",
			 "# Master) turns each into a task in Art Reviews (Generic Review / Portrait Review). One per line, any mod:",
			 "# mod folder | sprite | category | used by | marked on | generic or portrait | note (what's wrong, optional)"]
	other = list(lines)
	for mod in sorted(marks):
		for sprite in sorted(marks[mod], key=lambda k: (list(REWORK_CATS).index(marks[mod][k][0]), k.lower())):
			cat, used, when, kind, note = (tuple(marks[mod][sprite]) + ("",))[:5]
			note = " ".join(str(note or "").replace("|", "/").split())  # (one line, no column breaks)
			line = f"{mod} | {sprite} | {cat} | {used} | {when} | {kind}" + (f" | {note}" if note else "")
			(lines if mod == HOME_MOD else other).append(line)
	with open(REWORK_FILE, "w", encoding="utf-8", newline="\r\n") as f:
		f.write("\n".join(lines) + "\n")
	if any(not x.startswith("#") for x in other) or os.path.exists(OTHER_REWORK_FILE):
		os.makedirs(os.path.dirname(OTHER_REWORK_FILE), exist_ok=True)
		with open(OTHER_REWORK_FILE, "w", encoding="utf-8", newline="\r\n") as f:
			f.write("\n".join(other) + "\n")
	if os.path.exists(OLD_REWORK_FILE):
		os.remove(OLD_REWORK_FILE)  # its lines are in the new file now


def fast_dds(path):
	"""Uncompressed .dds (A8R8G8B8, R5G6B5...) read with numpy: PIL decodes those in Python, ~0.15s each.
	None for any other kind (compressed ones PIL does quickly)."""
	try:
		with open(path, "rb") as f:
			data = f.read()
	except OSError:
		return None
	if data[:4] != b"DDS " or len(data) < 128:
		return None
	h, w = struct.unpack_from("<II", data, 12)
	flags, fourcc, bits, rm, gm, bm, am = struct.unpack_from("<I4sIIIII", data, 80)
	if fourcc == b"DX10" and len(data) >= 148:
		# DX10 header: the DXGI format after it. Uncompressed 8-bit ones PIL can't read (B8G8R8A8_UNORM_SRGB = 91...).
		fmt = struct.unpack_from("<I", data, 128)[0]
		order = {87: "BGRA", 91: "BGRA", 88: "BGRX", 93: "BGRX", 28: "RGBA", 29: "RGBA"}.get(fmt)
		if not order or len(data) < 148 + w * h * 4:
			return None
		px = np.frombuffer(data, dtype=np.uint8, count=w * h * 4, offset=148).reshape(h, w, 4)
		idx = [order.index(c) for c in "RGB"]
		alpha = px[..., order.index("A")] if "A" in order else np.full((h, w), 255, np.uint8)
		return Image.fromarray(np.dstack([px[..., idx[0]], px[..., idx[1]], px[..., idx[2]], alpha]), "RGBA")
	bpp = bits // 8
	if not flags & 0x40 or bpp not in (2, 3, 4) or len(data) < 128 + w * h * bpp:  # 0x40: DDPF_RGB
		return None
	raw = np.frombuffer(data, dtype=np.uint8, count=w * h * bpp, offset=128)
	if bpp == 3:
		px = raw.reshape(-1, 3).astype(np.uint32)
		px = px[:, 0] | (px[:, 1] << 8) | (px[:, 2] << 16)
	else:
		px = raw.view("<u4" if bpp == 4 else "<u2").astype(np.uint32)

	def channel(mask, default=255):
		if not mask:
			return np.full(px.shape, default, np.uint8)
		shift = (mask & -mask).bit_length() - 1
		top = mask >> shift
		return (((px & mask) >> shift) * 255 // top).astype(np.uint8)
	a = channel(am) if flags & 0x1 else channel(0)  # 0x1: has alpha
	rgba = np.stack([channel(rm), channel(gm), channel(bm), a], axis=-1).reshape(h, w, 4)
	return Image.fromarray(rgba, "RGBA")


def load_image(path, size):
	try:
		im = (fast_dds(path) if str(path).lower().endswith(".dds") else None) or Image.open(path).convert("RGBA")
		im.thumbnail(size, Image.LANCZOS)
		return im
	except Exception:
		return None


class LayeredMap(MapData):
	"""Culture Master's state map, read like the game: the mod's map / state files, else the base game's."""

	def __init__(self, data, cache_dir, status):
		self.data = data
		has_map = os.path.exists(os.path.join(data.root, "map", "provinces.bmp"))
		self.map_root = data.root if has_map or not data.game else data.game
		super().__init__(data.root, cache_dir, status)

	def _state_files(self):
		return self.data._files(cd.D_STATES)

	def _cache_key(self, root):
		parts = [str(MapData.CACHE_VERSION), self.map_root]
		for rel in ("map/provinces.bmp", "map/definition.csv"):
			st = os.stat(os.path.join(self.map_root, rel))
			parts.append(f"{st.st_size}:{st.st_mtime_ns}")
		files = self._state_files()
		parts.append(str(max((os.stat(f).st_mtime_ns for f in files), default=0)))
		parts.append(str(len(files)))
		return "|".join(parts)

	def _read_state_history(self, root):
		cached = getattr(self.data, "_map_history_data", None)
		if cached is not None:
			provinces, land, owners, population, filenames = cached
			self.owners.update(owners)
			self.population.update(population)
			self.state_file.update(filenames)
			return dict(provinces), set(land)
		prov_state, land, seen = {}, set(), set()
		for f in self._state_files():
			try:
				text = "\n".join(strip_comment(l) for l in TextFile(f).lines)
			except OSError:
				continue
			m = re.search(r"\bid\s*=\s*(\d+)", text)
			if not m or int(m.group(1)) in seen:
				continue
			sid = int(m.group(1))
			seen.add(sid)
			pm = re.search(r"\bprovinces\s*=\s*\{([^}]*)\}", text)
			if pm:
				for p in pm.group(1).split():
					if p.isdigit():
						prov_state[int(p)] = sid
			om = re.search(r"\bowner\s*=\s*(\w+)", text)
			if om:
				self.owners[sid] = om.group(1)
			mm = re.search(r"\bmanpower\s*=\s*(\d+)", text)
			if mm:
				self.population[sid] = int(mm.group(1))
				self.state_file[sid] = self.data.rel(f)
			if not re.search(r"impassable\s*=\s*yes", text):
				land.add(sid)
		return prov_state, land

	def _build(self, root, prov_state):
		super()._build(self.map_root, prov_state)


class ScrollFrame(ttk.Frame):
	"""A frame that scrolls up / down (mouse wheel over it too). Put widgets in .inner."""

	def __init__(self, parent):
		super().__init__(parent)
		self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
		self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
		self.inner = ttk.Frame(self.canvas)
		self.inner.bind("<Configure>", lambda ev: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
		self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
		self.canvas.bind("<Configure>", lambda ev: self.canvas.itemconfig(self.win, width=ev.width))
		self.canvas.configure(yscrollcommand=self.bar.set)
		self.canvas.pack(side="left", fill="both", expand=True)
		self.bar.pack(side="left", fill="y")
		for w in (self.canvas, self.inner):
			w.bind("<Enter>", lambda ev: self.canvas.bind_all("<MouseWheel>", self._wheel))
			w.bind("<Leave>", lambda ev: self.canvas.unbind_all("<MouseWheel>"))

	def _wheel(self, ev):
		# Over a list / text box that can scroll itself (the cosmetic tags, a description...): that one scrolls, not the page.
		w = ev.widget
		if w is not self.canvas and isinstance(w, (ttk.Treeview, tk.Text, tk.Listbox)):
			top, bottom = w.yview()
			if top > 0 or bottom < 1:
				if not w.bind_class(w.winfo_class(), "<MouseWheel>"):
					w.yview_scroll(-1 if ev.delta > 0 else 1, "units")
				return
		if self.canvas.winfo_height() < self.inner.winfo_reqheight():
			self.canvas.yview_scroll(-1 if ev.delta > 0 else 1, "units")


class SubForm(ttk.Frame):
	"""The sub-ideology form: in the right panel, and in the window that double-click / right-click > Edit opens."""

	def __init__(self, parent, app, window=False):
		super().__init__(parent)
		self.app, self.window = app, window
		self.editing = None
		sc = ScrollFrame(self)
		sc.pack(fill="both", expand=True)
		f = sc.inner
		top = ttk.Frame(f)
		top.pack(fill="x")
		self.icon = tk.Label(top, text="(no icon)", width=10, height=5, relief="groove")
		self.icon.pack(side="left")
		tb = ttk.Frame(top)
		tb.pack(side="left", padx=8, fill="x", expand=True)
		if window:
			self.title = ttk.Label(tb, text="", font=("Segoe UI", 12, "bold"))
			self.title.pack(anchor="w")
		ttk.Button(tb, text=f"Browse icon... ({IDEO_ICON[0]}x{IDEO_ICON[1]})", command=self.pick_icon).pack(anchor="w")
		self.icon_src = None
		self.main_label = ttk.Label(tb, text="", foreground="#555")
		self.main_label.pack(anchor="w", pady=(4, 0))
		g = ttk.Frame(f)
		g.pack(fill="x", pady=6)
		self.vars = {k: tk.StringVar() for k in ("name", "token", "section", "info", "banner", "quote", "quote_by")}
		rows = (("name", "Name:"), ("token", "Token:"), ("section", "Section:"), ("info", "Info (# note):"),
				("quote", "Quote:"), ("quote_by", "Quote by:"), ("banner", "Banner (£):"))
		for r, (k, label) in enumerate(rows):
			ttk.Label(g, text=label).grid(row=r, column=0, sticky="w")
			if k == "section":
				self.section_box = ttk.Combobox(g, textvariable=self.vars[k], width=30)
				self.section_box.grid(row=r, column=1, sticky="we", pady=1)
			elif k == "banner":
				bf = ttk.Frame(g)
				bf.grid(row=r, column=1, sticky="we", pady=1)
				ttk.Entry(bf, textvariable=self.vars[k], width=30).pack(side="left", fill="x", expand=True)
				ttk.Button(bf, text="Browse...", command=self.pick_banner).pack(side="left", padx=(4, 0))
				self.banner_pic = tk.Label(g, text="", relief="flat")
			else:
				e = ttk.Entry(g, textvariable=self.vars[k], width=32, state="readonly" if k == "token" else "normal")
				e.grid(row=r, column=1, sticky="we", pady=1)
		# The banner picture goes on its own row under its name.
		self.banner_pic.grid(row=len(rows), column=1, sticky="w", pady=(0, 4))
		self.banner_src = None
		self.vars["banner"].trace_add("write", lambda *_: self.show_banner())
		r = len(rows) + 1
		ttk.Label(g, text="Map colour:").grid(row=r, column=0, sticky="w")
		cf = ttk.Frame(g)
		cf.grid(row=r, column=1, sticky="w")
		self.swatch = tk.Label(cf, width=8, relief="solid", bg="#808080")
		self.swatch.pack(side="left")
		ttk.Button(cf, text="Pick...", command=self.pick_color).pack(side="left", padx=4)
		ttk.Button(cf, text="Shows cyan in game", command=lambda: self.editing and app.mapmode_shows_cyan(self.editing)).pack(side="left", padx=(0, 4))
		self.colour_note = ttk.Label(cf, text="", foreground="#777")
		self.colour_note.pack(side="left")
		r += 1
		ttk.Label(g, text="Description:").grid(row=r, column=0, sticky="nw")
		self.desc = tk.Text(g, width=40, height=10 if window else 8, wrap="word", font=("Segoe UI", 9))
		self.desc.grid(row=r, column=1, sticky="we", pady=2)
		g.columnconfigure(1, weight=1)
		ttk.Label(f, text="Name, banner, quote and description are saved where the mod already has them (`<token>` /\n"
						  "`<token>_desc`, in the mod's own layout). Colour and note go into the sub-ideology's ideologies\n"
						  "file, the icon to GFX_ideology_<token>. Banner: a picture (£GFX_...) at the top of the description.",
				  foreground="#777").pack(anchor="w")
		bf = ttk.Frame(f)
		bf.pack(fill="x", pady=6)
		ttk.Button(bf, text="Save sub-ideology", command=self.save).pack(side="left")
		if window:
			ttk.Button(bf, text="Close", command=self.winfo_toplevel().destroy).pack(side="left", padx=4)
		else:
			ttk.Button(bf, text="Edit in a window...", command=lambda: self.editing and app.edit_sub_window(self.editing)).pack(side="left", padx=4)
			ttk.Button(bf, text="New sub-ideology...", command=lambda: app.new_sub()).pack(side="left", padx=4)
		self.users = ttk.Label(f, text="", foreground="#333", wraplength=430, justify="left")
		self.users.pack(anchor="w", fill="x")

	def show_banner(self):
		d = self.app.data
		name = self.vars["banner"].get().strip()
		path = self.banner_src or (d.sprite_texture(name) if name else None)
		im = load_image(path, (300, 80)) if path else None
		self._banner_photo = ImageTk.PhotoImage(im) if im else None
		if im:
			self.banner_pic.config(image=self._banner_photo, text="")
		else:
			self.banner_pic.config(image="", text="(no picture found for it)" if name else "", foreground="#a00")

	def fill(self, token):
		app, d = self.app, self.app.data
		st = d.subs[token]
		self.editing = token
		if self.window:
			self.title.config(text=f"{d.label(token, token)}  ({token})")
			self.winfo_toplevel().title(f"Sub-ideology - {d.label(token, token)}")
		else:
			app.head_title.config(text=f"{d.label(token, token)}  ({token})")
		self.main_label.config(text=f"Ideology: {d.label(st.main, st.main.title())}")
		banner, quote, by, body, self.layout = parse_desc(d.loc.get(token + "_desc", "").replace('\\"', '"'))
		if not d.loc.get(token + "_desc"):
			# No description yet: write it the way its ideology's others are written (banner, curly quotes...).
			for t in d.ideologies.get(st.main, []):
				other = parse_desc(d.loc.get(t + "_desc", "").replace('\\"', '"'))
				if other[0] or other[1]:
					self.layout = other[4]
					break
		vals = dict(name=d.loc.get(token, ""), token=token, section=st.section or "", info=st.info, banner=banner,
					quote=quote, quote_by=by)
		self.banner_src = None
		for k, v in vals.items():
			self.vars[k].set(v)
		self.section_box.config(values=[""] + d.ideo_sections.get(st.main, []))
		self.desc.delete("1.0", "end")
		self.desc.insert("1.0", body)
		self.loaded = dict(vals, body=body)
		self.new_rgb = None
		self.icon_src = None
		self.swatch.config(bg="#%02x%02x%02x" % (d.sub_rgb(token) or (128, 128, 128)))
		self.colour_note.config(text="" if st.rgb else f"(none of its own: uses {d.label(st.main, st.main)}'s)")
		path = d.sprite_texture(f"GFX_ideology_{token}")
		im = load_image(path, (96, 96)) if path else None
		self._photo = ImageTk.PhotoImage(im) if im else None
		self.icon.config(image=self._photo or "", text="" if im else "(no icon)", width=96 if im else 10, height=96 if im else 5)
		picked = getattr(app, "picked_country", None)
		if picked and d.countries.get(picked):
			lead = d.leader_for(picked, st.main)
			if lead and d.lead_sub(lead, st.main) == token:
				self.main_label.config(text=f"Ideology: {d.label(st.main, st.main.title())}\nClicked: {d.name(picked, app.ruling(picked))} "
											f"({picked}) - {d.label(lead.name_key, lead.id)}")
		users = []
		for tag in sorted(d.countries):
			lead = d.leader_for(tag, st.main)
			if lead and d.lead_sub(lead, st.main) == token:
				users.append(f"{d.name(tag)} ({tag})" + (" - rules at start" if app.ruling(tag) == st.main else ""))
		self.users.config(text=(f"Leaders with it ({len(users)}): " + "; ".join(users[:60]) + (" ..." if len(users) > 60 else ""))
						  if users else "No country has a leader with it.")

	def pick_color(self):
		c = ask_colour(color=self.swatch.cget("bg"), parent=self.winfo_toplevel())
		if c and c[0]:
			self.new_rgb = tuple(int(x) for x in c[0])
			self.swatch.config(bg=c[1])

	def _ask_image(self, title):
		p = filedialog.askopenfilename(parent=self.winfo_toplevel(), title=title,
									   filetypes=[("Images", "*.png *.dds *.jpg *.jpeg *.tga *.bmp *.webp"), ("All files", "*.*")])
		if not p:
			return None
		try:
			Image.open(p).load()
		except Exception as ex:
			messagebox.showerror(APP_NAME, f"Can't read that image:\n{ex}", parent=self.winfo_toplevel())
			return None
		return p

	def pick_icon(self):
		p = self._ask_image("Pick an icon")
		if p:
			self.icon_src = p
			self._photo = ImageTk.PhotoImage(fit_icon(p, IDEO_ICON))
			self.icon.config(image=self._photo, text="", width=IDEO_ICON[0], height=IDEO_ICON[1])

	def pick_banner(self):
		p = self._ask_image("Pick a banner picture")
		if p:
			self.banner_src = p
			if not self.vars["banner"].get().strip():
				self.vars["banner"].set(f"GFX_ideology_{self.editing}_banner")
			self.show_banner()

	def save(self):
		t = self.editing
		if not t:
			return
		app, d = self.app, self.app.data
		st = d.subs[t]
		now = {k: v.get().strip() for k, v in self.vars.items()}
		now["body"] = self.desc.get("1.0", "end").strip()
		was = self.loaded
		done = []
		loc_file = app.sub_loc_file(st.main)
		if self.banner_src:
			app.save_banner(now["banner"], self.banner_src, st.main)
			done.append("banner picture")
		if now["name"] != was["name"]:
			app.set_loc_in(t, now["name"], loc_file)
			done.append("name")
		if any(now[k] != was[k] for k in ("banner", "quote", "quote_by", "body")):
			# Quote marks need escaping for the file (curly ones don't).
			text = build_desc(now["banner"], now["quote"].strip('"'), now["quote_by"], now["body"], self.layout).replace('"', '\\"')
			app.set_loc_in(t + "_desc", text, loc_file)
			done.append("description")
		if self.new_rgb or now["info"] != was["info"]:
			app.edit_type_block(t, rgb=self.new_rgb, info=now["info"] if now["info"] != was["info"] else None)
			done.append("colour / note")
		if now["section"] != was["section"]:
			app.move_type_to_section(t, now["section"] or None)
			done.append("section")
		if self.icon_src:
			app.save_sub_icon(t, st.main, self.icon_src)
			done.append("icon")
		app.after_sub_saved(t)
		app.set_status(f"Saved {t}: {', '.join(done)}." if done else "Nothing changed.")


class Section(ttk.Frame):
	"""A titled part of a page that folds away (click its title). Put widgets in .body."""

	def __init__(self, parent, title, open_=True):
		super().__init__(parent)
		self.title, self.open = title, open_
		self.head = tk.Label(self, text="", anchor="w", font=("Segoe UI", 9, "bold"), fg="#1f3f6f", cursor="hand2")
		self.head.pack(fill="x")
		self.head.bind("<Button-1>", lambda ev: self.toggle())
		self.body = ttk.Frame(self, padding=(10, 2, 0, 6))
		self._show()

	def _show(self):
		self.head.config(text=("▾ " if self.open else "▸ ") + self.title)
		if self.open:
			self.body.pack(fill="x")
		else:
			self.body.pack_forget()

	def toggle(self, open_=None):
		self.open = (not self.open) if open_ is None else open_
		self._show()


class HScroll(ttk.Frame):
	"""A row that scrolls sideways (for the flags). Put widgets in .inner (pack side=left)."""

	def __init__(self, parent, height):
		super().__init__(parent)
		self.canvas = tk.Canvas(self, height=height, highlightthickness=0, borderwidth=0)
		self.bar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
		self.inner = ttk.Frame(self.canvas)
		self.inner.bind("<Configure>", lambda ev: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
		self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
		self.canvas.configure(xscrollcommand=self.bar.set)
		self.canvas.pack(fill="x")
		self.bar.pack(fill="x")


class RawEditor(ttk.Frame):
	"""A text box for a block of a mod file, with Save. get_target() -> (file, first, last line) or None."""

	def __init__(self, parent, app, height=14, on_saved=None):
		super().__init__(parent)
		self.app, self.on_saved, self.target = app, on_saved, None
		bar = ttk.Frame(self)
		bar.pack(fill="x")
		self.title = ttk.Label(bar, text="", foreground="#555")
		self.title.pack(side="left")
		ttk.Button(bar, text="Open file", command=self.open_file).pack(side="right")
		self.save_btn = ttk.Button(bar, text="Save text", command=self.save)
		self.save_btn.pack(side="right", padx=4)
		box = ttk.Frame(self)
		box.pack(fill="both", expand=True)
		self.text = tk.Text(box, height=height, wrap="none", font=("Consolas", 9), undo=True)
		ys = ttk.Scrollbar(box, command=self.text.yview)
		xs = ttk.Scrollbar(box, orient="horizontal", command=self.text.xview)
		self.text.config(yscrollcommand=ys.set, xscrollcommand=xs.set)
		self.text.grid(row=0, column=0, sticky="nsew")
		ys.grid(row=0, column=1, sticky="ns")
		xs.grid(row=1, column=0, sticky="ew")
		box.rowconfigure(0, weight=1)
		box.columnconfigure(0, weight=1)

	def show(self, rel, first=None, last=None):
		"""Shows a whole file (first is None) or lines first..last of it."""
		self.target = (rel, first, last) if rel else None
		self.text.delete("1.0", "end")
		if not rel:
			self.title.config(text="(nothing)")
			return
		path = self.app.data.path(rel)
		if not os.path.exists(path):
			self.title.config(text=f"{rel} (not in the mod)")
			return
		lines = TextFile(path).lines
		chunk = lines if first is None else lines[first:last + 1]
		self.text.insert("1.0", "\n".join(chunk))
		self.text.edit_reset()
		self.title.config(text=f"{rel}" + (f"  lines {first + 1}-{last + 1}" if first is not None else ""))

	def get(self):
		return self.text.get("1.0", "end-1c")

	def save(self):
		if not self.target:
			return
		rel, first, last = self.target
		self.app.write_lines(rel, first, last, self.get().split("\n"))
		if self.on_saved:
			self.on_saved()
		self.app.set_status(f"Saved the text of {rel}" + (f" (lines {first + 1}-{last + 1})" if first is not None else "") + ".")

	def open_file(self):
		if self.target:
			self.app.open_path(self.app.data.path(self.target[0]))


class App(LawsMixin):
	def __init__(self, root, mod_root):
		self.root = root
		self.mod_root = mod_root
		self.backup_root = os.path.join(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)), "backups")
		root.title(f"{APP_NAME} {VERSION} - {mod_root}")
		root.geometry("1600x950")
		self.status = ttk.Label(root, text="Loading...", anchor="w", relief="sunken")
		self.status.pack(side="bottom", fill="x")
		with LoadingScreen(root, APP_NAME) as loading:
			game = find_game_dir(mod_root)
			self.data = loading.run(lambda: CountryData(mod_root, game, progress=loading.report))
			self._use_saved_start()
			cache = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "CultureMaster")
			loading.show("Loading the state map…")
			self.map = loading.run(lambda: LayeredMap(self.data, cache, loading.report))
			self.active = []          # decisions switched on (collapses / bombs)
			self.preview = None       # a collapse / bomb clicked in the list (shown until another click)
			self.change_log = []      # (time, what was saved, files, target) - Check recent changes
			self.highlight, self.highlight_key, self.highlight_label = set(), None, ""  # Show on map
			self.selected = None      # tag
			self.selected_state = None
			self.zoom = None
			self.ox = self.oy = 0.0
			self.map_mode = tk.StringVar(value="owner")
			self._flags = {}
			self._render_pending = False
			loading.show("Building the interface…")
			self._build_ui()
			loading.show("Preparing the map colours…")
			self.recompute()
			loading.show("Building the country list…")
			self.rebuild_tree()
			loading.show("Ready")
			root.after(100, self.fit_map)
		self.set_status(f"{len(self.data.countries)} tags, {len(self.data.characters)} characters, {len(self.data.ideas)} ideas. "
						"Double-click a collapse or bomb to switch it on.")
		if hasattr(root, "_sound_feedback"):
			root._sound_feedback._ready = True
			root._sound_feedback.play_startup()
		root.protocol("WM_DELETE_WINDOW", self.quit)
		root.after(2000, self.now_doing)  # (🟢 what you're doing, for the team: Organisation Master shares it)
		root.after(3000, lambda: keep_organisation_master(self))
		try:  # (rr://country links come to this window while it's open: Map Master's "in Country Master" buttons)
			import master_bridge
			master_bridge.listen(root, "Country Master", self.open_target, self.mod_root)
		except Exception:
			pass
		try:
			from master_activity import record
			record("Country Master", mod_root, action="opened")
		except ImportError:
			pass

	def feedback(self, kind="success"):
		controller = getattr(self.root, "_sound_feedback", None)
		if controller:
			controller.feedback(kind)

	def now_doing(self):
		"""🟢 Every few seconds: what you're doing ("Editing Japan (JAP) · Characters"), for Organisation Master to share."""
		try:
			import now_doing
			from master_activity import foreign
			other = foreign(self.mod_root)  # (on another mod: said so - "Editing Germany (GER) · Spirit of Defeat")
			now_doing.report("Country Master", self.now_text() + (f" · {other}" if other else ""))
		except Exception:
			pass
		self.root.after(10000, self.now_doing)

	def now_text(self):
		tag = self.selected
		if not tag:
			return "Browsing countries"
		try:
			page = self.tabs.tab(self.tabs.select(), "text")
		except Exception:
			page = ""
		return f"Editing {self.data.name(tag)} ({tag})" + (f" · {page}" if page else "")

	def quit(self):
		try:
			import now_doing
			now_doing.clear("Country Master")
		except Exception:
			pass
		try:
			import master_bridge
			master_bridge.stop("Country Master")
		except Exception:
			pass
		controller = getattr(self.root, "_sound_feedback", None)
		controller.close() if controller else self.root.destroy()

	# ---------- helpers ----------
	def open_target(self, link):
		from master_links import parse
		try:
			target = parse(link)
			if target["master"] != APP_NAME:
				raise ValueError("This link belongs to another master.")
			if target["kind"] == "portrait":
				return self.open_linked_portrait(target["value"])
			if target["kind"] == "ideology":  # (a sub-ideology, e.g. from Organisation Master's 🖼 GFX tab)
				return self.open_linked_ideology(target["value"])
			tag = target["value"]
			if tag not in self.data.countries:
				raise ValueError(f"Country {tag} is no longer available in this mod.")
		except ValueError as error:
			messagebox.showinfo(APP_NAME, str(error), parent=self.root)
			return False
		self.layer.set("countries")
		if self.search_var.get():
			self.search_var.set("")
		if self._tree_job:
			self.root.after_cancel(self._tree_job)
			self._tree_job = None
		self.show_var.set(SHOW_ALL)
		self.gap_var.set(GAP_ALL)
		self.switch_layer()
		self.select(tag)
		self.tabs.select(0)
		if self.data.countries[tag].states:
			self.show_on_map(("linked-country", tag), self.data.countries[tag].states, self.data.name(tag))
		self.root.deiconify()
		self.root.lift()
		return True

	def open_linked_ideology(self, token):
		if self.layer.get() != "subs":
			self.layer.set("subs")
			self.switch_layer()
		for iid in (f"ityp:{token}", f"imain:{token}"):
			if self.tree.exists(iid):
				self.tree.selection_set(iid)
				self.tree.see(iid)
				break
		else:
			self.set_status(f"{token} isn't in the sub-ideology list.")
		self.root.deiconify()
		self.root.lift()
		return True

	def open_linked_portrait(self, value):
		"""Open the exact source image in Country Master, including generic/base-game portraits."""
		if value.startswith("game:"):
			path = os.path.join(self.data.game, value[5:]) if self.data.game else None
			if not path:
				from portrait_links import game_link_path
				path = game_link_path(self.mod_root, value)
		else:
			path = self.data.portrait_path(value)
			if not path and value.startswith("GFX_"):
				from portrait_links import game_portrait_path
				path = game_portrait_path(self.mod_root, self.data.game, value)
		image = load_image(path, (360, 420)) if path else None
		if image is None:
			messagebox.showinfo(APP_NAME, f"The linked portrait could not be found:\n{value}", parent=self.root)
			return False
		character = next((ch for ch in self.data.characters.values() if any(slot[2] == value for slot in ch.portrait_slots)), None)
		if character:
			tag = next((tag for tag, country in self.data.countries.items() if character.id in country.characters), None)
			tag = tag or (character.id[:3] if character.id[:3] in self.data.countries else None)
			if tag:
				from master_links import make
				self.open_target(make("country", "country", tag))
				self.tabs.select(self.leaders_tab)
				if self.lead_tree.exists(character.id):
					self.lead_tree.selection_set(character.id)
					self.lead_tree.see(character.id)
					def show_slot():
						if not self.lead_tree.exists(character.id):
							return
						self.lead_tree.selection_set(character.id)
						self.lead_tree.see(character.id)
						self.show_character()
						def choose_slot():
							if self.lead_tree.selection() == (character.id,):
								self.portrait_i = next((i for i, slot in enumerate(self.portrait_slots) if slot[2] == value), 0)
								self.show_portrait()
						self.root.after_idle(choose_slot)
					self.root.after_idle(show_slot)
		w = tk.Toplevel(self.root)
		w._om_nonmodal = True
		w.title("Linked portrait · " + value)
		body = ttk.Frame(w, padding=16)
		body.pack(fill="both", expand=True)
		ttk.Label(body, text=value, wraplength=440, font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 10))
		w._portrait_image = ImageTk.PhotoImage(image)
		picture = ttk.Label(body, image=w._portrait_image, anchor="center")
		picture.pack(fill="both", expand=True)
		ttk.Label(body, text=path, wraplength=440).pack(anchor="w", pady=(10, 6))
		buttons = ttk.Frame(body)
		buttons.pack(fill="x")
		if value.startswith("GFX_"):
			def review_menu(event):
				marked = self.rework_marks().get(value)
				used = marked[1] if marked else character.id if character else "linked portrait"
				kind = marked[3] if marked and len(marked) > 3 else "portrait" if character else "generic"
				menu = tk.Menu(w, tearoff=0)
				self.rework_menu_items(menu, value, used, kind)
				menu.tk_popup(event.x_root, event.y_root)
			button = ttk.Button(buttons, text="Review status…")
			button.pack(side="left")
			button.bind("<Button-1>", review_menu)
			picture.bind("<Button-3>", review_menu)
		ttk.Button(buttons, text="Open image file", command=lambda: os.startfile(path)).pack(side="left", padx=4)
		ttk.Button(buttons, text="Close", command=w.destroy).pack(side="right")
		self.set_status("Opened linked portrait: " + value)
		self.root.deiconify()
		self.root.lift()
		w.lift()
		return True

	def set_status(self, text):
		"""The status line. After files were written, the message that says what was saved goes in the change log."""
		self.status.config(text=text)
		written = getattr(self, "_written", [])
		if written and text.startswith(("Saved", "Made", "Added")):
			try:
				from master_activity import record
				record("Country Master", self.mod_root, files=written, detail=text)
			except ImportError:
				pass
			target = ("sub", self.sub_editing) if self.layer.get() == "subs" and getattr(self, "sub_editing", None) \
				else ("tag", self.selected) if self.selected else None
			self.change_log.append((time.strftime("%H:%M:%S"), text, list(written), target))
			self._written = []
			self.feedback("new_task" if text.startswith(("Made", "Added")) else "success")
		elif text.startswith(("Deleted ", "Removed ")):
			self.feedback("womp")

	def touched(self, rel):
		"""Remembers a file written for the change log."""
		if not hasattr(self, "_written"):
			self._written = []
		if rel not in self._written:
			self._written.append(rel)

	def last_change_text(self):
		if not self.change_log:
			return "Nothing saved yet this session (Country Master writes to the files when you press a Save button)."
		when, text, files, _ = self.change_log[-1]
		return f"Last change ({when}): {text}\nFiles: " + ", ".join(files)

	def open_path(self, path):
		try:
			os.startfile(path)
		except Exception as ex:
			messagebox.showerror(APP_NAME, f"Can't open {path}:\n{ex}")

	def into_mod(self, rel):
		"""Before a file is changed: a base-game file is copied into the mod first (the mod's copy then overrides
		it, as in the game). Returns the mod path."""
		d = self.data
		dst = d.mod_path(rel)
		if not os.path.exists(dst):
			src = d.path(rel)
			if os.path.exists(src) and os.path.abspath(src) != os.path.abspath(dst):
				os.makedirs(os.path.dirname(dst), exist_ok=True)
				shutil.copy2(src, dst)
				self.set_status(f"Copied {rel} from the base game into the mod to change it.")
		return dst

	def check_in_mod(self, path):
		"""Nothing is ever written outside the mod folder."""
		if not os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(self.data.root)) + os.sep):
			raise RuntimeError(f"Not writing outside the mod: {path}")

	def new_lines_file(self, preferred, kind):
		"""The file new lines go to: the preferred one if the mod has it, else the tool's own file in the mod."""
		d = self.data
		if d.in_mod(preferred):
			return preferred
		rel = d.new_file(kind)
		path = d.mod_path(rel)
		if not os.path.exists(path):
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
				f.write("l_english:\n" if kind == "loc" else "spriteTypes = {\n}\n")
		return rel

	def backup(self, rel):
		self.touched(rel)
		self.into_mod(rel)
		src = self.data.path(rel)
		if not os.path.exists(src):
			return
		dst = os.path.join(self.backup_root, time.strftime("%Y-%m-%d_%H-%M-%S"), rel)
		if not os.path.exists(dst):
			os.makedirs(os.path.dirname(dst), exist_ok=True)
			shutil.copy2(src, dst)

	def write_lines(self, rel, first, last, new_lines):
		"""Replaces lines first..last (the whole file when first is None) and saves, keeping BOM / line ends."""
		self.backup(rel)
		path = self.data.mod_path(rel)
		self.check_in_mod(path)
		tf = TextFile(path)
		if first is None:
			first, last = 0, len(tf.lines) - 1
		tf.lines[first:last + 1] = new_lines
		tf.ends[first:last + 1] = [tf.nl] * len(new_lines)
		if tf.ends:
			tf.ends[-1] = ""
		tf.save()
		self.reload_file(rel)
		self.set_status(f"Saved {rel} (backup in tools/country_master/backups).")
		self.feedback()

	def reload_file(self, rel):
		"""Re-reads what a saved file holds."""
		d = self.data
		if rel.startswith(cd.D_HISTORY):
			tag = os.path.basename(rel)[:3]
			c = d.countries.get(tag)
			if c:
				c.hist = parse(read_text(d.path(rel)))
				d.apply_history(c)
		elif rel.startswith(cd.D_CHARACTERS):
			for e in parse(read_text(d.path(rel))):
				if e.key == "characters" and e.block:
					for ch in e.value:
						if ch.key and ch.block:
							d.characters[ch.key] = cd.Character(ch.key, rel, ch)
		elif rel.startswith(cd.D_IDEAS):
			for e in parse(read_text(d.path(rel))):
				if e.key == "ideas" and e.block:
					for cat in e.value:
						if cat.block and cat.key:
							for idea in cat.value:
								if idea.key and idea.block:
									d.ideas[idea.key] = cd.Idea(idea.key, rel, cat.key, idea)
		elif rel.startswith(cd.D_LOC):
			d._load_loc()
		elif rel in (cd.F_COLORS, cd.F_COSMETIC):
			d._load_colors()
			self.recompute()

	def flag(self, tag, size=(24, 16), ideology=None):
		key = (tag, size, ideology)
		if key not in self._flags:
			p = self.data.flag_path(tag, ideology)
			im = load_image(p, size) if p else None
			if im is None:
				im = Image.new("RGBA", size, (90, 90, 90, 255))
			canvas = Image.new("RGBA", size, (0, 0, 0, 0))
			canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
			self._flags[key] = ImageTk.PhotoImage(canvas)
		return self._flags[key]

	def ruling(self, tag):
		c = self.data.countries.get(tag)
		pol = c.get("set_politics") if c else None
		if isinstance(pol, list):
			for e in pol:
				if e.key == "ruling_party":
					return e.value
		return None

	# ---------- UI ----------
	def _build_ui(self):
		menu = tk.Menu(self.root)
		add_guides(self, menu, "Country Master", "COUNTRY", lambda: getattr(self, "tabs", None) is not None)
		fm = tk.Menu(menu, tearoff=0)
		fm.add_command(label="Open another mod...", command=self.open_other_mod)
		fm.add_command(label="Reload from disk", command=self.reload_all)
		fm.add_command(label="Check recent changes", command=self.show_changes)
		fm.add_command(label="Open Culture Master", command=self.open_culture_master)
		fm.add_separator()
		fm.add_command(label="Quit", command=self.quit)
		menu.add_cascade(label="File", menu=fm)
		tm = tk.Menu(menu, tearoff=0)
		tm.add_command(label="Collapse all (every collapse on)", command=self.collapse_all)
		tm.add_command(label="Switch off all collapses / bombs", command=self.clear_active)
		tm.add_command(label="Problems found while loading...", command=self.show_warnings)
		tm.add_command(label="New formable nation...", command=self.new_formable)
		tm.add_command(label="Add missing sub-ideologies to the Sub-ideology map mode", command=self.sync_all_sub_mapmode)
		menu.add_cascade(label="Tools", menu=tm)
		menu.add_command(label="💬 Request", command=lambda: open_request(self, "Country Master"))
		menu.add_command(label="  ▸ Map Master", command=lambda: self.to_map_master(None))
		menu.add_command(label="  ▸ Culture Master", command=self.open_culture_master)
		menu.add_command(label="  ◂ Organisation Master", command=self.open_organisation_master)
		use_rr_theme(self.root, menu, "Country Master")  # (the theme shared with Organisation / Culture Master)

		# Start date tabs: one per bookmark date (histories, owners and cores as the game has them then).
		self.date_bar = ttk.Frame(self.root, padding=(4, 2))
		self.date_bar.pack(fill="x")
		self.build_date_tabs()

		pw = self.pw = ttk.PanedWindow(self.root, orient="horizontal")
		pw.pack(fill="both", expand=True)

		# Left: tags by how they appear (or the sub-ideologies).
		left = ttk.Frame(pw, padding=4)
		lf = ttk.Frame(left)
		lf.pack(fill="x", pady=(0, 4))
		self.layer_row = lf
		ttk.Label(lf, text="Layer:").pack(side="left")
		self.layer = tk.StringVar(value="countries")
		for key, label in (("countries", "Countries"), ("subs", "Sub-ideologies"), ("formables", "Formables")):
			ttk.Radiobutton(lf, text=label, value=key, variable=self.layer, command=self.switch_layer).pack(side="left", padx=4)
		sf = ttk.Frame(left)
		sf.pack(fill="x")
		ttk.Label(sf, text="Search:").pack(side="left")
		self.search_var = tk.StringVar()
		ttk.Entry(sf, textvariable=self.search_var).pack(side="left", fill="x", expand=True, padx=4)
		self.search_var.trace_add("write", lambda *a: self._schedule_tree())
		self._tree_job = None
		grid = self.country_controls = ttk.Frame(left)
		grid.pack(fill="x", pady=(4, 0))
		self.form_kind = tk.StringVar(value="All")
		ff = self.form_filter = ttk.Frame(grid)  # Formables layer: in the Show row, instead of its box
		for key, label in (("All", "Both"), ("Formable", "Formable"), ("Reformable", "Reformable")):
			ttk.Radiobutton(ff, text=label, value=key, variable=self.form_kind, command=self._form_kind_changed).pack(side="left", padx=(0, 6))
		ttk.Label(grid, text="Show:").grid(row=0, column=0, sticky="w")
		self.show_var = tk.StringVar(value=SHOW_ALL)
		box = self.show_box = ttk.Combobox(grid, textvariable=self.show_var, values=SHOW_OPTIONS, state="readonly", width=30,
										   height=len(SHOW_OPTIONS))  # every option visible, no scrolling
		box.grid(row=0, column=1, sticky="w", padx=4, pady=1)
		box.bind("<<ComboboxSelected>>", lambda ev: self._show_changed())
		self.show_count = ttk.Label(grid, text="", foreground="#555")
		self.show_count.grid(row=0, column=2, sticky="w")
		ttk.Label(grid, text="Gap Finder:").grid(row=1, column=0, sticky="w")
		self.gap_var = tk.StringVar(value=GAP_ALL)
		box = ttk.Combobox(grid, textvariable=self.gap_var, values=[GAP_ALL] + list(GAP_OPTIONS), state="readonly", width=30)
		box.grid(row=1, column=1, sticky="w", padx=4, pady=1)
		box.bind("<<ComboboxSelected>>", lambda ev: self.rebuild_tree())
		self.gap_count = tk.Label(grid, text="", fg="#ffffff", bg="#c0392b", font=("Segoe UI", 9, "bold"), padx=6)
		ttk.Label(grid, text="Sort by:").grid(row=2, column=0, sticky="w")
		sortf = ttk.Frame(grid)
		sortf.grid(row=2, column=1, columnspan=2, sticky="w", padx=4, pady=1)
		self.sort_var = tk.StringVar(value="Name")
		box = ttk.Combobox(sortf, textvariable=self.sort_var, values=SORT_OPTIONS, state="readonly", width=12)
		box.pack(side="left")
		box.bind("<<ComboboxSelected>>", lambda ev: self.set_sort(self.sort_var.get()))
		self.sort_reverse = False
		self.sort_dir = ttk.Button(sortf, text="▲", width=3, command=lambda: self.set_sort(self.sort_var.get(), flip=True))
		self.sort_dir.pack(side="left", padx=2)
		self.subideo_var = tk.BooleanVar(value=False)
		ttk.Checkbutton(sortf, text="Sub-ideologies", variable=self.subideo_var, command=self.rebuild_tree).pack(side="left", padx=6)
		self._build_sub_controls(left)
		tf = ttk.Frame(left)
		tf.pack(fill="both", expand=True, pady=4)
		self.tree = ttk.Treeview(tf, columns=("tag", "states", "pop"), selectmode="browse")
		self.tree.heading("#0", text="Country", command=lambda: self.set_sort("Name", flip=self.sort_var.get() == "Name"))
		self.tree.heading("tag", text="Tag", command=lambda: self.set_sort("Tag", flip=self.sort_var.get() == "Tag"))
		self.tree.heading("states", text="States", command=lambda: self.set_sort("States", flip=self.sort_var.get() == "States"))
		self.tree.heading("pop", text="Est. pop", command=lambda: self.set_sort("Est. pop", flip=self.sort_var.get() == "Est. pop"))
		self.tree.column("#0", width=220)
		self.tree.column("tag", width=42, anchor="center")
		self.tree.column("states", width=44, anchor="e")
		self.tree.column("pop", width=58, anchor="e")
		self.tree.tag_configure("gap", background="#ffd27a", foreground="#3d2600", font=("Segoe UI", 9, "bold"))
		self.tree.tag_configure("section", foreground="#1f3f6f", font=("Segoe UI", 9, "bold italic"))
		ys = ttk.Scrollbar(tf, command=self.tree.yview)
		self.tree.config(yscrollcommand=ys.set)
		self.tree.pack(side="left", fill="both", expand=True)
		ys.pack(side="left", fill="y")
		self.tree.tag_configure("category", font=("Segoe UI", 9, "bold"))
		self.tree.tag_configure("decision", foreground="#5a3d00")
		self.tree.tag_configure("active", background="#c9f0c0", font=("Segoe UI", 9, "bold"))
		self.tree.tag_configure("nospawn", foreground="#999")
		self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)
		self.tree.bind("<Double-1>", self.on_tree_double)
		self.tree.bind("<Button-3>", self.on_tree_menu)
		lb = ttk.Frame(left)
		lb.pack(fill="x")
		ttk.Button(lb, text="Collapse all", command=self.collapse_all).pack(side="left")
		style = ttk.Style()
		style.configure("Small.TButton", font=("Segoe UI", 7), padding=(2, 0))
		rc = ttk.Button(left, text="Check recent changes", style="Small.TButton", command=self.show_changes)
		rc.pack(side="bottom", fill="x", pady=(2, 0))
		Tooltip(rc, self.last_change_text)
		ttk.Button(lb, text="Switch off all", command=self.clear_active).pack(side="left", padx=4)
		ttk.Button(lb, text="New Tag", command=self.new_tag).pack(side="left")
		ttk.Button(lb, text="Fold list", command=lambda: [self.tree.item(i, open=False) for i in self._all_items()]).pack(side="right")
		ttk.Button(lb, text="Unfold list", command=lambda: [self.tree.item(i, open=True) for i in self._all_items()]).pack(side="right", padx=4)
		self.left_hint = ttk.Label(left, text="Click a collapse / bomb to preview it on the map; double-click (or right-click) to keep\n"
											  "it switched on. 'Collapse all' switches on every collapse.", foreground="#666")
		self.left_hint.pack(anchor="w")
		pw.add(left, weight=0)

		# Centre: map.
		centre = ttk.Frame(pw)
		mb = ttk.Frame(centre)
		mb.pack(fill="x")
		ttk.Label(mb, text="Map:").pack(side="left", padx=(4, 2))
		self.mode_buttons = {}
		for key, label in (("owner", "Countries"), ("cores", "Cores"), ("ideology", "Ideology"), ("subideology", "Sub-ideology"),
						   ("strength", "Brush strength"), ("formable", "Formable"), ("reformable", "Reformable"),
						   ("required", "Required for formable"), ("continent", "Continents")):
			b = self.mode_buttons[key] = ttk.Radiobutton(mb, text=label, value=key, variable=self.map_mode, command=self._map_mode_changed)
			if key not in ("formable", "reformable", "required"):  # those are the Formables layer's
				b.pack(side="left", padx=2)
		ttk.Label(mb, text="  View:").pack(side="left")
		self.view_var = tk.StringVar(value=VIEW_START)
		self.view_mains = {self.view_label(m): m for m in self.data.mains}
		vb = ttk.Combobox(mb, textvariable=self.view_var, values=[VIEW_START] + list(self.view_mains) + [VIEW_STRIPES], state="readonly", width=18)
		vb.pack(side="left")
		vb.bind("<<ComboboxSelected>>", lambda ev: self.on_view_change())
		self.active_label = ttk.Label(mb, text="", foreground="#2a6a2a")
		self.active_label.pack(side="left", padx=10)
		self.canvas = tk.Canvas(centre, bg="#1d2633", highlightthickness=0, cursor="crosshair")
		self.canvas.pack(fill="both", expand=True)
		self.canvas_img = self.canvas.create_image(0, 0, anchor="nw")
		c = self.canvas
		c.bind("<Configure>", lambda ev: self.schedule_render())
		c.bind("<MouseWheel>", self.on_wheel)
		c.bind("<ButtonPress-1>", self.on_click)
		for b in ("<ButtonPress-2>", "<ButtonPress-3>"):
			c.bind(b, self.on_pan_start)
		for b in ("<B2-Motion>", "<B3-Motion>"):
			c.bind(b, self.on_pan)
		c.bind("<ButtonRelease-3>", self.on_right_release)
		c.bind("<Motion>", self.on_motion)
		self.pan_start = None
		pw.add(centre, weight=1)

		# Right: the selected country.
		right = ttk.Frame(pw, padding=6)
		head = ttk.Frame(right)
		head.pack(fill="x")
		self.head_flag = tk.Label(head)
		self.head_flag.pack(side="left")
		self.head_title = ttk.Label(head, text="Pick a country", font=("Segoe UI", 12, "bold"))
		self.head_title.pack(side="left", padx=8)
		self.head_info = ttk.Label(right, text="", foreground="#555", wraplength=430, justify="left")
		self.head_info.pack(fill="x", pady=(2, 4))
		self._build_country_pages(right)
		self._build_overview()
		self._build_parties()
		self._build_laws()
		self.rework = load_rework()
		self._gen_cells = {}
		self._build_leaders()
		self._build_generics()
		self._build_ideas()
		self._build_oob()
		self._build_history()
		self._build_spawn()
		self.country_page.configure(values=[self.tabs.tab(t, "text") for t in self.tabs.tabs()])
		self.country_page.bind("<<ComboboxSelected>>", lambda e: self.tabs.select(self.country_page.current()))
		self.tabs.bind("<<NotebookTabChanged>>", lambda e: self.country_page.current(self.tabs.index("current")), add="+")
		self.country_page.current(0)
		self.right = right
		self._build_sub_panel(right)
		self._build_form_panel(right)
		pw.add(right, weight=0)

	def _build_country_pages(self, right):
		# A full-width selector keeps every country page reachable in a narrow panel.
		nav = ttk.Frame(right)
		nav.pack(fill="x", pady=(0, 5))
		ttk.Label(nav, text="Country page").pack(side="left", padx=(0, 8))
		self.country_page = SafeCombobox(nav, state="readonly", width=18)
		self.country_page.pack(side="left", fill="x", expand=True)
		self.tabs = PageStack(right)
		self.tabs.pack(fill="both", expand=True)

	# ---------- the list ----------
	def _schedule_tree(self):
		if self._tree_job:
			self.root.after_cancel(self._tree_job)
		self._tree_job = self.root.after(250, self.rebuild_tree)

	def set_sort(self, key, flip=False):
		self.sort_reverse = (not self.sort_reverse) if flip else False
		self.sort_var.set(key)
		numeric = key in ("States", "Est. pop")
		self.sort_dir.config(text="▼" if numeric != self.sort_reverse else "▲")
		self.rebuild_tree()

	def tag_pop(self, tag):
		return self.pops.get(tag, 0)

	def ordered_tags(self, tags):
		d = self.data
		key = self.sort_var.get()
		name = lambda t: d.name(t, self.ruling(t)).lower()
		if key == "Tag":
			k = lambda t: t
		elif key == "States":
			k = lambda t: (-self.counts.get(t, 0), name(t))
		elif key == "Est. pop":
			k = lambda t: (-self.tag_pop(t), name(t))
		elif key == "Continent":
			k = lambda t: (d.continent(t, self.owner) or "~", name(t))
		else:
			k = name
		return sorted(tags, key=k, reverse=self.sort_reverse)

	def gap_test(self):
		"""Gap Finder: a function tag -> True when it has that gap, or None."""
		key = GAP_OPTIONS.get(self.gap_var.get())
		d = self.data
		if key is None:
			return None
		if key == "leaders":
			def test(t):
				have = set()
				for cid in d.countries[t].characters:
					ch = d.characters.get(cid)
					for lead in (ch.leaders() if ch else []):
						have.add(d.sub_ideology.get(lead[0], lead[0]))
				return not set(self.data.mains) <= have
			return test
		if key == "collapse":
			collapsing = {t for x in d.decisions for t in x.collapsing} | {t for x in d.decisions for t in x.releases}
			start = set(d.state_owner.values())
			return lambda t: t in start and t not in collapsing
		if key == "flag":
			return lambda t: not d.has_flag(t) and not any(d.has_flag(t, i) for i in self.data.mains)
		if key == "ideo_flag":
			return lambda t: not d.has_flag(t) and not all(d.has_flag(t, i) for i in self.data.mains)
		if key == "name":
			return lambda t: t not in d.loc
		if key == "colour":
			return lambda t: d.countries[t].rgb is None
		if key == "badcolour":
			return lambda t: t in d.bad_colors
		if key == "cosmetic":
			return lambda t: bool(d.countries[t].cosmetic)
		if key == "cosmetic_gap":
			def test(t):
				cos = d.countries[t].cosmetic
				if not cos:
					return False
				named = any(k in d.loc for k in [cos] + [f"{cos}_{i}" for i in self.data.mains])
				flagged = d.has_flag(cos) or any(d.has_flag(cos, i) for i in self.data.mains)
				return not named or not flagged or cos not in d.cosmetic_rgb
			return test
		if key == "ideas":
			return lambda t: not d.country_ideas(t)
		if key == "portrait":
			def test(t):
				for cid in d.countries[t].characters:
					ch = d.characters.get(cid)
					if ch and not d.has_large_portrait(ch):  # the small one (units, doctrines) doesn't count
						return True
				return False
			return test
		if key == "sub_close":
			return lambda t: bool(self.close_subs(t))
		if key == "party_total":
			return lambda t: bool(d.countries[t].parties) and abs(sum(d.countries[t].parties.pop.get(x, 0)
																	  for x in d.countries[t].parties.order) - 100) > 0.5
		if key == "generics_none":
			return lambda t: d.generic_source(t)[0] == "none"
		if key == "generics_shared":
			return lambda t: d.generic_source(t)[0] != "own"
		if key.startswith("rework:"):
			cat = key.split(":", 1)[1]
			marked = {sp for sp, m in self.rework_marks().items() if not cat or m[0] == cat}

			def test(t):
				if any(sp in marked for _, _, sp in d.generics_of(t)):
					return True
				return any(v in marked for cid in d.countries[t].characters if cid in d.characters
						   for _, _, v in d.characters[cid].portrait_slots)
			return test
		if key == "generics_missing":
			return lambda t: any(any(d.generic_missing(cat, sp)) for cat, _, sp in d.generics_of(t))
		if key == "undefined":
			return lambda t: any(cid not in d.characters for cid in d.countries[t].characters)
		return None

	def main_color(self, main):
		"""An ideology's colour from 00_ideologies.txt (the fixed ones only if the file has none)."""
		rgb = self.data.main_rgb.get(main)
		if rgb:
			return rgb
		if main in IDEOLOGY_COLORS:
			hx = IDEOLOGY_COLORS[main]
			return tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))
		return tag_color(str(main), None)

	def view_main(self, tag):
		"""The main ideology the Ideology view uses for a country: its ruling party, or the one picked (All X)."""
		v = self.view_var.get() if hasattr(self, "view_var") else VIEW_START
		return self.ruling(tag) if v in (VIEW_START, VIEW_STRIPES) else self.view_mains.get(v)

	def stripes_on(self):
		return self.map_mode.get() == "subideology" and getattr(self, "view_var", None) is not None and self.view_var.get() == VIEW_STRIPES

	def country_subs(self, tag):
		"""[(main, sub-ideology, rgb)] of every leader a country has, one per main ideology, the ruling party first."""
		d = self.data
		ruling = self.ruling(tag)
		out, seen = [], set()
		for main in sorted(d.mains, key=lambda m: m != ruling):
			lead = d.leader_for(tag, main)
			sub = d.lead_sub(lead, main) if lead else None
			if sub and sub not in seen:
				seen.add(sub)
				out.append((main, sub, tuple(d.sub_rgb(sub) or self.main_color(main))))
		return out

	@staticmethod
	def colour_distance(a, b):
		"""Roughly how different two colours look (weighted RGB distance, 0 = the same)."""
		rm = (a[0] + b[0]) / 2
		dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
		return ((2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db) ** 0.5 / 3

	def close_subs(self, tag):
		"""Pairs of a country's sub-ideologies whose colours are hard to tell apart."""
		subs = self.country_subs(tag)
		own = lambda s: bool(getattr(self.data.subs.get(s), "rgb", None))  # a colour of its own (not its ideology's)
		return [(a, b) for i, a in enumerate(subs) for b in subs[i + 1:]
				if (own(a[1]) or own(b[1])) and self.colour_distance(a[2], b[2]) < CLOSE_COLOURS]

	def view_label(self, main):
		"""'All Democratic' / 'All Nationalist' (the ideology's name from localisation)."""
		return f"All {self.data.label(main, main.replace('_', ' ').title())}"

	def sub_ideology_of(self, tag):
		"""(main ideology, the sub-ideology of its leader) in the Ideology view (on game start: the ruler)."""
		main = self.view_main(tag)
		lead = self.data.leader_for(tag, main) if main else None
		return main or "(no ruling party)", (self.data.lead_sub(lead, main) if lead else "(no leader for it)")

	def on_view_change(self):
		if self.view_var.get() == VIEW_STRIPES and self.map_mode.get() != "subideology":
			self.set_status("Stripes are drawn on the Sub-ideology map: pick it at the top.")
		self.rebuild_lut()
		self.rebuild_tree()
		self.set_status(f"Ideology view: {self.view_var.get()} - the Ideology and Sub-ideology map modes, the Sub-ideologies "
						"grouping and the sub-ideology counts use " + ("each country's ruler at game start." if self.view_var.get() == VIEW_START
																	 else f"each country's {self.view_main('GER') or ''} leader."))

	def rebuild_tree(self):
		self._tree_job = None
		if getattr(self, "layer", None) is not None and self.layer.get() == "subs":
			return self.rebuild_sub_tree()
		d = self.data
		q = self.search_var.get().strip().lower()
		open_items = {i for i in self._all_items() if self.tree.item(i, "open")}
		sel = self.tree.selection()
		self.tree.delete(*self.tree.get_children())
		counts = self.counts
		gap = self.gap_test()
		found = 0
		show = self.show_var.get()

		def match(tag):
			return not q or q in tag.lower() or q in d.name(tag).lower() or q in d.name(tag, self.ruling(tag)).lower()

		def short(n):
			return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e4 else (str(n) if n else "")

		def add_tag(parent, tag, prefix):
			nonlocal found
			hit = gap is not None
			found += hit
			self.tree.insert(parent, "end", iid=f"{prefix}|{tag}", text=" " + d.name(tag, self.ruling(tag)),
							 values=(tag, counts.get(tag, ""), short(self.tag_pop(tag))), image=self.flag(tag),
							 tags=("gap",) if hit else ())

		def wanted(tags):
			return [t for t in tags if match(t) and (gap is None or gap(t))]

		def add_list(parent, tags, prefix):
			tags = wanted(tags)
			if not self.subideo_var.get():
				for t in self.ordered_tags(tags):
					add_tag(parent, t, prefix)
				return
			groups = {}
			for t in tags:
				main, sub = self.sub_ideology_of(t)
				groups.setdefault(main, {}).setdefault(sub, []).append(t)
			mains = sorted(groups, key=lambda m: (m not in self.data.mains, self.data.mains.index(m) if m in self.data.mains else 0, m))
			for main in mains:
				miid = f"ideo:{prefix}:{main}"
				n = sum(len(v) for v in groups[main].values())
				self.tree.insert(parent, "end", iid=miid, text=f"{main.title()} ({n})", open=miid in open_items or bool(q) or gap is not None,
								 tags=("section",))
				for sub in sorted(groups[main], key=lambda s: (-len(groups[main][s]), s)):
					siid = f"sub:{prefix}:{main}:{sub}"
					self.tree.insert(miid, "end", iid=siid, text=f"{sub} ({len(groups[main][sub])})",
									 open=siid in open_items or bool(q) or gap is not None, tags=("section",))
					for t in self.ordered_tags(groups[main][sub]):
						add_tag(siid, t, prefix)

		cats = dict(d.categories())
		if show == SHOW_ALL:
			add_list("", list(d.countries), "all")
			total = len(d.countries)
		elif show in cats:
			add_list("", cats[show], show)
			total = len(cats[show])
		elif show == SHOW_FORMABLES:
			only = self.form_kind.get()
			kinds = [k for k in ("Formable", "Reformable") if only in ("All", k)]
			total = sum(1 for f in d.formables if f.kind in kinds)
			for kind in kinds:
				fms = [f for f in d.formables if f.kind == kind]
				if not fms:
					continue
				kid = f"formgrp:{kind}"
				self.tree.insert("", "end", iid=kid, text=f"{kind} nations ({len(fms)})", tags=("section",),
								 open=kid in open_items or True)
				for fm in self.ordered_formables(fms):
					name = d.formable_name(fm)
					tags = wanted([t for t in fm.formers if t in d.countries])
					hay = (name + fm.key + " ".join(c for _, c in fm.results)).lower()
					if (q or gap is not None) and not tags and not (q and q in hay):
						continue
					fid = f"form:{fm.key}"
					cos = fm.results[0][1] if fm.results else ""
					self.tree.insert(kid, "end", iid=fid, text=" " + name, image=self.cos_flag(cos),
									 values=(cos, len(fm.required) or "", short(sum(d.state_pop.get(x, 0) for x in fm.required))),
									 open=fid in open_items or bool(q), tags=("decision",))
					for t in self.ordered_tags(tags):
						add_tag(fid, t, fid)
					if not fm.formers:
						self.tree.insert(fid, "end", iid=f"{fid}#any", text="  (any country)", tags=("section",))
		elif show == SHOW_GENERICS:
			groups = {}
			for t in d.countries:
				kind, key = d.generic_source(t)
				g = "Has own" if kind == "own" else f"Shared: {d.label(key, key.replace('_', ' ').title())}" if kind == "continent" \
					else "No generics" + (f" ({d.label(key, key)} has none)" if key else "")
				groups.setdefault(g, []).append(t)
			total = len(d.countries)
			order = sorted(groups, key=lambda g: (not g.startswith("Has own"), g.startswith("No generics"), g))
			for g in order:
				tags = wanted(groups[g])
				if not tags and (q or gap is not None):
					continue
				giid = f"gen:{g}"
				self.tree.insert("", "end", iid=giid, text=f"{g} ({len(tags)})", tags=("section",),
								 open=giid in open_items or bool(q) or gap is not None)
				for t in self.ordered_tags(tags):
					add_tag(giid, t, "gen-" + g)
		else:
			decs = [x for x in d.decisions if x.kind == show]
			total = len(decs)
			for dec in decs:
				tags = wanted(dec.tags)
				if (q or gap) and not tags and not (q and q in self.dec_label(dec).lower() + dec.name.lower()):
					continue
				on = dec in self.active
				did = f"dec:{dec.key}"
				parent = ""
				if dec.siblings:
					# A collapse with several types: one row for the decision, one per type under it.
					gid = f"decgrp:{dec.name}"
					if not self.tree.exists(gid):
						on_any = any(x in self.active for x in [dec] + dec.siblings)
						self.tree.insert("", "end", iid=gid, text=self.dec_label(dec, base=True) + f"  ({len(dec.siblings) + 1} types)",
										 values=("", "", ""), open=gid in open_items or bool(q) or gap is not None or on_any,
										 tags=("decision",))
					parent = gid
				label = self.dec_label(dec, type_only=bool(dec.siblings))
				self.tree.insert(parent, "end", iid=did, text=("☑ " if on else "☐ ") + label, values=("", len(dec.tags), ""),
								 open=did in open_items or bool(q) or gap is not None, tags=("active",) if on else ("decision",))
				for t in self.ordered_tags(tags):
					add_tag(did, t, dec.key)
		self.show_count.config(text=f"{total}")
		if gap is None:
			self.gap_count.grid_remove()
		else:
			self.gap_count.config(text=f"{found} found")
			self.gap_count.grid(row=1, column=2, sticky="w")
		for i in sel:
			if self.tree.exists(i):
				self.tree.selection_set(i)
				self.tree.see(i)

	def _all_items(self, parent=""):
		for i in self.tree.get_children(parent):
			yield i
			yield from self._all_items(i)

	def row_tag(self, iid):
		if "|" in iid and not iid.startswith(("dec:", "ideo:", "sub:", "decgrp:")):
			return iid.rsplit("|", 1)[1]
		return None

	def row_decision(self, iid):
		if iid.startswith("dec:"):
			key = iid[4:]
			return next((x for x in self.data.decisions if x.key == key), None)
		return None

	def dec_label(self, dec, base=False, type_only=False):
		"""'Austrian Collapse Debug', or for a collapse type 'British Collapse Debug - Devolution Collapse'."""
		d = self.data
		name = d.label(dec.name, dec.name.replace("_", " "))
		if dec.kind == "Event":
			name = f"Event {dec.name}" + (f" \"{d.label(dec.title)}\"" if dec.title and d.label(dec.title) else "")
		if base or not dec.variant:
			return name
		typ = d.label(dec.variant[1], dec.variant[1])
		return typ if type_only else f"{name} - {typ}"

	def on_tree_select(self, ev=None):
		sel = self.tree.selection()
		if not sel:
			return
		if sel[0].startswith("form:") and "|" not in sel[0] and "#" not in sel[0]:
			fm = next((f for f in self.data.formables if f.key == sel[0][5:]), None)
			if fm:
				self.show_formable(fm)
			return
		if sel[0].startswith(("ityp:", "main:")):
			self.sub_selected = sel[0].split(":", 1)[1]
			if sel[0].startswith("ityp:"):
				self.fill_sub(self.sub_selected)
			self.apply_sub_selection()
			return
		tag = self.row_tag(sel[0])
		dec = self.row_decision(sel[0])
		was = self.preview
		self.preview = dec if dec and dec not in self.active else None
		if self.preview is not None and self.preview is not was:
			self.feedback("switch")
		if tag:
			if was is not None:
				self.recompute()
			self.select(tag, from_tree=True)
		elif dec:
			self.recompute()
			self.set_status(f"Preview of {self.dec_label(dec)}: makes {', '.join(sorted(dec.tags)) or 'no countries'}"
							+ (f"; collapses {', '.join(sorted(dec.collapsing))}" if dec.collapsing else "")
							+ (". Double-click to keep it switched on." if dec not in self.active else ". It is switched on (double-click: off)."))
		else:
			self.recompute()

	def on_tree_double(self, ev):
		row = self.tree.identify_row(ev.y)
		if row and row.startswith("ityp:"):
			self.edit_sub_window(row.split(":", 1)[1])
			return "break"
		dec = self.row_decision(row) if row else None
		if dec:
			self.toggle_decision(dec)
			return "break"

	def _show_on_map_items(self, menu, key, states_fn, label):
		"""'Show on map' (highlight + zoom; again on the same entry clears it) and 'Clear Show on map'."""
		if self.highlight and self.highlight_key == key:
			menu.add_command(label="Clear Show on map", command=self.clear_highlight)
			return
		menu.add_command(label="Show on map", command=lambda: self.show_on_map(key, states_fn(), label))
		if self.highlight:
			menu.add_command(label=f"Clear Show on map ({self.highlight_label})", command=self.clear_highlight)

	def show_on_map(self, key, states, label):
		if self.highlight and self.highlight_key == key:
			return self.clear_highlight()
		self.highlight, self.highlight_key, self.highlight_label = set(states), key, label
		pts = [self.map.centroids[s] for s in self.highlight if s in self.map.centroids]
		if not pts:
			self.set_status(f"{label} isn't on the map.")
			self.render()
			return
		self.zoom_to_points(pts)
		self.set_status(f"{label}: {len(self.highlight)} states highlighted. Right-click > Clear Show on map to clear it.")

	def clear_highlight(self):
		if self.highlight:
			self.set_status(f"Show on map cleared ({self.highlight_label}).")
		self.highlight, self.highlight_key, self.highlight_label = set(), None, ""
		self.render()

	def on_tree_menu(self, ev):
		row = self.tree.identify_row(ev.y)
		if not row:
			return
		self.tree.selection_set(row)
		menu = tk.Menu(self.root, tearoff=0)
		if row.startswith(("ityp:", "main:")):
			tok = row.split(":", 1)[1]

			def states():
				out = set()
				for s_, t in self.owner.items():
					if t in self.data.countries:
						main, sub = self.sub_ideology_of(t)
						if (sub == tok) if row.startswith("ityp:") else (self.data.leader_for(t, tok) is not None):
							out.add(s_)
				return out
			if row.startswith("ityp:"):
				menu.add_command(label="Edit...", command=lambda: self.edit_sub_window(tok))
				menu.add_command(label="Add a new sub-ideology after this...", command=lambda: self.new_sub(after=tok))
			else:
				menu.add_command(label=f"Add a new sub-ideology to {self.data.label(tok, tok)}...", command=lambda: self.new_sub(main=tok))
			menu.add_separator()
			self._show_on_map_items(menu, ("sub", tok), states, self.data.label(tok, tok))
			menu.tk_popup(ev.x_root, ev.y_root)
			return
		if row.startswith("form:") and "|" not in row and "#" not in row:
			fm = next((f for f in self.data.formables if f.key == row[5:]), None)
			if fm:
				self._show_on_map_items(menu, ("form", fm.key), lambda: set(fm.required) | set(fm.cores), self.data.formable_name(fm))
				menu.add_command(label=f"Open {fm.rel}", command=lambda: self.open_path(self.data.path(fm.rel)))
				menu.tk_popup(ev.x_root, ev.y_root)
			return
		dec = self.row_decision(row)
		tag = self.row_tag(row)
		if dec:
			on = dec in self.active
			menu.add_command(label=("Switch off " if on else "Switch on ") + self.dec_label(dec), command=lambda: self.toggle_decision(dec))
			self._show_on_map_items(menu, ("dec", dec.key), lambda: {s for s, t in self.owner.items() if t in dec.tags},
									self.dec_label(dec))
			menu.add_command(label="Open the decision file", command=lambda: self.open_path(self.data.path(dec.rel)))
		if tag:
			self._show_on_map_items(menu, ("tag", tag), lambda: {s for s, t in self.owner.items() if t == tag},
									self.data.name(tag, self.ruling(tag)))
			for x in self.data.decisions:
				if tag in x.collapsing:
					on = x in self.active
					menu.add_command(label=f"{'Switch off' if on else 'Collapse it:'} {self.dec_label(x)}", command=lambda x=x: self.toggle_decision(x))
			evs = self.events_making(tag)
			if evs:
				sub = tk.Menu(menu, tearoff=0)
				for x in evs:
					sub.add_command(label=("Switch off " if x in self.active else "Launch ") + self.dec_label(x),
									command=lambda x=x: self.toggle_decision(x))
				menu.add_cascade(label=f"Events that make it ({len(evs)})", menu=sub)
			c = self.data.countries[tag]
			if c.history:
				menu.add_command(label="Open its history file", command=lambda: self.open_path(self.data.path(c.history)))
			menu.add_separator()
			menu.add_command(label="🔎 Flag for Review...", command=lambda: self.flag_country_review(tag))
		if menu.index("end") is not None:
			menu.tk_popup(ev.x_root, ev.y_root)

	def flag_country_review(self, tag):
		"""A To Do task (Country System > Review Countries) with reasons, a note and a snapshot of the country."""
		try:
			import country_review
			from master_activity import record
		except ImportError:
			messagebox.showerror(APP_NAME, "Organisation Master's files aren't next to Country Master: can't flag reviews.", parent=self.root)
			return
		name = self.data.name(tag, self.ruling(tag))
		result = country_review.ask(self.root, name, tag)
		if result is None:
			return
		reasons, note = result
		state = dict(country_review.snapshot(self, tag), reasons=reasons, note=note)
		if not record("Country Master", self.mod_root, action="country_review", state=state):
			messagebox.showerror(APP_NAME, "The review could not be queued. Please try again.", parent=self.root)
			return
		self.feedback("success")
		self.set_status(f"{name} ({tag}) flagged for Review: Country System > Review Countries in To Do Master.")

	def toggle_decision(self, dec):
		if dec in self.active:
			self.active.remove(dec)
		else:
			# Only one type of a collapse at a time.
			self.active = [x for x in self.active if x not in dec.siblings]
			self.active.append(dec)
		self.preview = None
		self.feedback("switch")
		self.recompute()
		self.rebuild_tree()
		names = ", ".join(self.dec_label(x) for x in self.active[:3]) + (f" and {len(self.active) - 3} more" if len(self.active) > 3 else "")
		self.active_label.config(text=f"Switched on: {names}" if self.active else "")
		if self.selected:
			self.fill_collapses()
			self.fill_spawn()
		self.set_status(f"{self.dec_label(dec)} switched {'on' if dec in self.active else 'off'}: "
						f"{', '.join(sorted(t for t in dec.tags if self.counts.get(t)))} on the map.")

	def collapse_all(self):
		"""Switches on every collapse (the first type of the ones with several)."""
		self.active = [x for x in self.data.decisions if x.kind == "Collapses" and (not x.siblings or x.key.endswith("#0"))]
		self.preview = None
		self.recompute()
		self.rebuild_tree()
		self.active_label.config(text=f"Switched on: all {len(self.active)} collapses")
		if self.selected:
			self.fill_collapses()
		self.set_status(f"Every collapse switched on ({len(self.active)}; the ones with several types use their first). "
						"Switch types in Show: Collapses, or Tools > Switch off all.")

	def clear_active(self):
		self.active = []
		self.preview = None
		self.active_label.config(text="")
		self.recompute()
		self.rebuild_tree()

	# ---------- select a country ----------
	def select(self, tag, from_tree=False):
		self._formable_panel(False)
		self.selected = tag
		if not from_tree:
			for iid in self._all_items():
				if self.row_tag(iid) == tag:
					self.tree.selection_set(iid)
					self.tree.see(iid)
					break
		d = self.data
		c = d.countries[tag]
		ruling = self.ruling(tag)
		self.head_flag.config(image=self.flag(tag, (82, 52), ruling))
		self.head_title.config(text=f"{d.name(tag, ruling)}  ({tag}" + (f" as {c.cosmetic})" if c.cosmetic else ")"))
		info = []
		if self.counts.get(tag):
			info.append(f"{self.counts[tag]} states on the map" + (" (with the switched-on collapses / bombs)" if self.active else ""))
		if c.history:
			info.append(c.history)
		else:
			info.append("No history file: it starts with nothing (Overview edits make one).")
		self.head_info.config(text="   ".join(info))
		self.fill_overview()
		self.fill_parties()
		self.fill_laws()
		self.fill_leaders()
		self._generics_for = None
		if self.tabs.select() == str(self.generics_tab):
			self.fill_generics()
		self.fill_ideas()
		self.fill_oob()
		self.fill_history()
		self.fill_spawn()
		self.rebuild_lut()

	# ---------- Sub-ideologies layer ----------
	def _build_sub_controls(self, left):
		g = self.sub_controls = ttk.Frame(left)
		ttk.Label(g, text="Gap Finder:").grid(row=0, column=0, sticky="w")
		self.sub_gap_var = tk.StringVar(value=GAP_ALL)
		box = ttk.Combobox(g, textvariable=self.sub_gap_var, values=[GAP_ALL] + list(SUB_GAP_OPTIONS), state="readonly", width=30)
		box.grid(row=0, column=1, sticky="w", padx=4, pady=1)
		box.bind("<<ComboboxSelected>>", lambda ev: self.rebuild_tree())
		self.sub_gap_count = tk.Label(g, text="", fg="#ffffff", bg="#c0392b", font=("Segoe UI", 9, "bold"), padx=6)
		ttk.Label(g, text="Sort by:").grid(row=1, column=0, sticky="w")
		sf = ttk.Frame(g)
		sf.grid(row=1, column=1, columnspan=2, sticky="w", padx=4, pady=1)
		self.sub_sort_var = tk.StringVar(value="File order")
		box = ttk.Combobox(sf, textvariable=self.sub_sort_var, values=SUB_SORT_OPTIONS, state="readonly", width=12)
		box.pack(side="left")
		box.bind("<<ComboboxSelected>>", lambda ev: self.rebuild_tree())
		self.sub_sort_rev = tk.BooleanVar(value=False)
		ttk.Checkbutton(sf, text="Reverse", variable=self.sub_sort_rev, command=self.rebuild_tree).pack(side="left", padx=4)
		self.sub_sections = tk.BooleanVar(value=True)
		ttk.Checkbutton(sf, text="Sections", variable=self.sub_sections, command=self.rebuild_tree).pack(side="left", padx=4)


	def apply_sub_selection(self):
		"""Map for the row picked in the Sub-ideologies list: a sub-ideology shows its Brush strength; an ideology
		row shows either every country's sub-ideology colour for that ideology (View: All X) or its popularity."""
		sel = getattr(self, "sub_selected", None)
		view_was = self.view_var.get()
		if getattr(self, "_keep_map", False):  # picked from the map: keep the map as it is
			self._keep_map = False
			return
		self.sub_highlight = None
		mode = self.map_mode.get()
		# The map mode stays what it is; the row only changes what that mode shows.
		if sel in self.data.mains and mode == "subideology":
			self.view_var.set(self.view_label(sel))
			self.set_status(f"Each country coloured by the sub-ideology of its {sel} leader (dark: it has none).")
		elif sel in self.data.mains and mode == "strength":
			self.set_status(f"Brush strength: how popular {sel} is in every country.")
		elif sel and mode == "subideology":
			# Stay on the sub-ideology colours; the countries with this one stay bright, the rest dim.
			st = self.data.subs.get(sel)
			if st and self.view_var.get() != VIEW_START:
				self.view_var.set(self.view_label(st.main))
			self.sub_highlight = sel
			n = sum(1 for t in set(self.owner.values()) if t in self.data.countries and self.sub_ideology_of(t)[1] == sel)
			self.set_status(f"{self.data.label(sel, sel)}: {n} countries on the map ({self.view_var.get()}). "
							"Brush strength (map bar) shows its popularity instead.")
		elif sel and mode == "strength":
			self.set_status(f"Brush strength: how popular {self.data.label(sel, sel)} is where the leader for its ideology has it.")
		self.rebuild_lut()
		if self.layer.get() == "subs" and self.view_var.get() != view_was:
			self.rebuild_tree()  # the country counts follow the view (only when it changed: no select loop)

	def _map_mode_changed(self):
		self.rebuild_lut()
		mode = self.map_mode.get()
		if mode == "required" and not getattr(self, "_formable", None):
			self.set_status("Required for formable: pick a formable in the list (or click a state on the Formable / Reformable map).")
		elif mode in ("formable", "reformable"):
			n = len(self.state_formables("Formable" if mode == "formable" else "Reformable"))
			self.set_status(f"{mode.title()} map: the {n} states some {mode} nation needs, in its colour. Click a state to pick it.")

	def _show_changed(self):
		"""Show > Formables is the Formables layer too (and any other choice leaves it)."""
		formables = self.show_var.get() == SHOW_FORMABLES
		if formables != (self.layer.get() == "formables"):
			self.layer.set("formables" if formables else "countries")
		self._form_filter_shown()
		self.rebuild_tree()

	def _form_filter_shown(self):
		"""Formables layer: the Show row holds the kinds, and the map has Formable / Reformable / Required maps instead
		of Ideology / Sub-ideology / Brush strength."""
		on = self.layer.get() == "formables"
		if on:
			self.show_box.grid_remove()
			self.form_filter.grid(row=0, column=1, sticky="w", padx=4, pady=1)
		else:
			self.form_filter.grid_remove()
			self.show_box.grid()
		if not hasattr(self, "mode_buttons"):
			return
		if on and hasattr(self, "form_panel"):
			self.left_hint.config(text="Click a formable to see it; right-click > Show on map zooms there. Formable / Reformable map:\n"
									   "click a state to pick the formable needing it (again: the next one there).")
			fm = getattr(self, "_formable", None)
			if fm is not None:
				self.show_formable(fm)
			else:  # nothing picked yet: say how
				self._formable_panel(True)
				self.head_flag.config(image="")
				self.head_title.config(text="Pick a formable")
				self.form_info.config(text="Click a formable nation in the list, or a state on the Formable / Reformable map.\n"
										   "Required for formable then shows the states it needs: green where a country that can "
										   "form it holds them, red elsewhere, blue for states it only cores.")
				for w in self.form_results.winfo_children():
					w.destroy()
				self.form_raw.show(None)
		elif not on and hasattr(self, "form_panel") and self.form_panel.winfo_ismapped():
			self._formable_panel(False)
			if self.selected in self.data.countries:
				self.select(self.selected)
			else:
				self.head_title.config(text="Pick a country")
		b = self.mode_buttons
		hide, show = (("ideology", "subideology", "strength"), ("formable", "reformable", "required")) if on else \
			(("formable", "reformable", "required"), ("ideology", "subideology", "strength"))
		for k in hide:
			b[k].pack_forget()
		for k in show:
			b[k].pack(side="left", padx=2, before=b["continent"])
		mode = self.map_mode.get()
		if on and mode not in show:
			self._mode_before = mode
		if mode in hide:  # its button is gone: the map mode in its place (leaving: the one used before)
			self.map_mode.set(show[hide.index(mode)] if on else getattr(self, "_mode_before", "owner"))
			self.rebuild_lut()

	def _form_kind_changed(self):
		self.rebuild_tree()
		if self.map_mode.get() in ("formable", "reformable"):
			self.rebuild_lut()

	def formable_rgb(self, fm):
		cos = fm.results[0][1] if fm.results else fm.key
		return tuple(self.data.cosmetic_rgb.get(cos) or tag_color(cos, None))

	def state_formables(self, kind):
		"""state -> its formables of this kind (required there), the ones needing the fewest states first."""
		cache = self.__dict__.setdefault("_fmap", {})
		if kind not in cache:
			m = defaultdict(list)
			for fm in sorted((f for f in self.data.formables if f.kind == kind), key=lambda f: len(f.required)):
				for sid in fm.required:
					m[sid].append(fm)
			cache[kind] = m
		return cache[kind]

	def ordered_formables(self, fms):
		"""Formables in the Sort by order: Name, Tag (the cosmetic tag), States / Est. pop (required), Continent."""
		d = self.data
		key = self.sort_var.get()
		name = lambda f: d.formable_name(f).lower()
		pop = lambda f: sum(d.state_pop.get(x, 0) for x in f.required)
		if key == "Tag":
			k = lambda f: ((f.results[0][1] if f.results else "~").lower(), name(f))
		elif key == "States":
			k = lambda f: (-len(f.required), name(f))
		elif key == "Est. pop":
			k = lambda f: (-pop(f), name(f))
		elif key == "Continent":
			k = lambda f: (next((d.state_continent.get(x) for x in f.required if x in d.state_continent), "~"), name(f))
		else:
			k = name
		return sorted(fms, key=k, reverse=self.sort_reverse)

	def switch_layer(self):
		if self.layer.get() == "formables":  # the country list showing the formable nations
			self.show_var.set(SHOW_FORMABLES)
		elif self.show_var.get() == SHOW_FORMABLES:
			self.show_var.set(SHOW_ALL)
		subs = self.layer.get() == "subs"
		if subs:
			self.country_controls.pack_forget()
			self.sub_controls.pack(fill="x", pady=(4, 0), after=self.country_controls.master.winfo_children()[1])
			self.tree.heading("#0", text="Sub-ideology")
			self.tree.heading("tag", text="Token")
			self.tree.heading("states", text="Countries")
			self.tree.column("tag", width=150)
			self.tabs.pack_forget()
			self.head_info.pack_forget()
			self.sub_panel.pack(fill="both", expand=True)
			self.head_title.config(text="Pick a sub-ideology")
			self.head_flag.config(image="")
			self.left_hint.config(text="Sections: the ####MAINLINE#### banners of 00_ideologies.txt. On the Sub-ideology map a\n"
									   "picked one lights up; on Brush strength you see its popularity. Right-click: Show on map.")
		else:
			self.sub_controls.pack_forget()
			self.country_controls.pack(fill="x", pady=(4, 0), after=self.country_controls.master.winfo_children()[1])
			self.tree.heading("#0", text="Country")
			self.tree.heading("tag", text="Tag")
			self.tree.heading("states", text="States")
			self.tree.column("tag", width=42)
			self.sub_panel.pack_forget()
			self.head_info.pack(fill="x", pady=(2, 4))
			self.tabs.pack(fill="both", expand=True)
			self.head_title.config(text="Pick a country")
			self.left_hint.config(text="Click a collapse / bomb to preview it on the map; double-click (or right-click) to keep\n"
									   "it switched on. 'Collapse all' switches on every collapse.")
		self.rebuild_tree()
		self.rebuild_lut()
		self._form_filter_shown()  # last: the Formables layer's panel / map buttons over the countries' ones

	def swatch(self, rgb, size=(14, 14)):
		key = ("sw", rgb, size)
		if key not in self._flags:
			self._flags[key] = ImageTk.PhotoImage(Image.new("RGBA", size, tuple(rgb) + (255,)))
		return self._flags[key]

	def sub_counts(self):
		"""sub-ideology -> (countries, est. pop) in the Ideology view, among countries on the map."""
		out = {}
		for tag in set(self.owner.values()):
			if tag not in self.data.countries:
				continue
			_, sub = self.sub_ideology_of(tag)
			n, p = out.get(sub, (0, 0))
			out[sub] = (n + 1, p + self.tag_pop(tag))
		return out

	def sub_gap_test(self):
		key = SUB_GAP_OPTIONS.get(self.sub_gap_var.get())
		d = self.data
		if key is None:
			return None
		if key == "icon":
			return lambda t: not d.sprite_texture(f"GFX_ideology_{t}")
		if key == "desc":
			return lambda t: not d.label(t + "_desc")
		if key == "colour":
			return lambda t: d.subs[t].rgb is None
		if key == "name":
			return lambda t: t not in d.loc
		if key == "unused":
			used = set()
			for c in d.countries.values():
				for cid in c.characters:
					ch = d.characters.get(cid)
					for lead in (ch.leaders() if ch else []):
						used.add(lead[0])
			return lambda t: t not in used
		return None

	def rebuild_sub_tree(self):
		d = self.data
		q = self.search_var.get().strip().lower()
		open_items = {i for i in self._all_items() if self.tree.item(i, "open")}
		sel = self.tree.selection()
		self.tree.delete(*self.tree.get_children())
		counts = self.sub_counts()
		gap = self.sub_gap_test()
		found = 0
		short = lambda n: f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e4 else (str(n) if n else "")
		key = self.sub_sort_var.get()

		def order(toks):
			if key == "Name":
				k = lambda t: d.label(t, t).lower()
			elif key == "Token":
				k = lambda t: t
			elif key == "Countries":
				k = lambda t: -counts.get(t, (0, 0))[0]
			elif key == "Est. pop":
				k = lambda t: -counts.get(t, (0, 0))[1]
			else:
				return list(reversed(toks)) if self.sub_sort_rev.get() else list(toks)
			return sorted(toks, key=k, reverse=self.sub_sort_rev.get())

		def wanted(t):
			return (not q or q in t.lower() or q in d.loc.get(t, "").lower()) and (gap is None or gap(t))

		def add_sub(parent, t):
			nonlocal found
			st = d.subs[t]
			found += gap is not None
			n, p = counts.get(t, (0, 0))
			self.tree.insert(parent, "end", iid=f"ityp:{t}", text=" " + d.label(t, t), values=(t, n or "", short(p)),
							 image=self.swatch(d.sub_rgb(t) or (128, 128, 128)), tags=("gap",) if gap is not None else ())

		for main in self.data.mains:
			toks = [t for t in d.ideologies.get(main, []) if wanted(t)]
			if not toks and (q or gap is not None):
				continue
			miid = f"main:{main}"
			n = sum(counts.get(t, (0, 0))[0] for t in d.ideologies.get(main, []))
			col = self.main_color(main)
			self.tree.insert("", "end", iid=miid, text=" " + d.label(main, main.title()), values=(main, n or "", ""),
							 image=self.swatch(col), open=miid in open_items or bool(q) or gap is not None, tags=("section",))
			if self.sub_sections.get():
				secs = [None] + d.ideo_sections.get(main, [])
				for sec in secs:
					in_sec = [t for t in toks if d.subs[t].section == sec]
					if not in_sec:
						continue
					if sec is None:
						for t in order(in_sec):
							add_sub(miid, t)
						continue
					siid = f"isec:{main}:{sec}"
					self.tree.insert(miid, "end", iid=siid, text=f"# {sec}", values=("", sum(counts.get(t, (0, 0))[0] for t in in_sec) or "", ""),
									 open=siid in open_items or bool(q) or gap is not None, tags=("section",))
					for t in order(in_sec):
						add_sub(siid, t)
			else:
				for t in order(toks):
					add_sub(miid, t)
		self.show_count.config(text="")
		if gap is None:
			self.sub_gap_count.grid_remove()
		else:
			self.sub_gap_count.config(text=f"{found} found")
			self.sub_gap_count.grid(row=0, column=2, sticky="w")
		for i in sel:
			if self.tree.exists(i):
				self.tree.selection_set(i)
				self.tree.see(i)

	def _build_sub_panel(self, right):
		p = self.sub_panel = ttk.Frame(right)
		self.sub_form = SubForm(p, self)
		self.sub_form.pack(fill="both", expand=True)
		self.sub_windows = []

	@property
	def sub_editing(self):
		return self.sub_form.editing if hasattr(self, "sub_form") else None

	def fill_sub(self, token):
		self.sub_form.fill(token)

	def edit_sub_window(self, token):
		"""Its own window to edit a sub-ideology (double-click, or right-click > Edit)."""
		for form in self.sub_windows:
			if form.editing == token and form.winfo_exists():
				form.winfo_toplevel().lift()
				return form
		win = tk.Toplevel(self.root)
		win.geometry("660x780")
		win.transient(self.root)
		form = SubForm(win, self, window=True)
		form.pack(fill="both", expand=True, padx=6, pady=6)
		form.fill(token)
		self.sub_windows.append(form)
		win.bind("<Destroy>", lambda ev: ev.widget is win and form in self.sub_windows and self.sub_windows.remove(form))
		return form

	def after_sub_saved(self, token):
		"""Reloads, then shows the new values in the panel and every window of that sub-ideology."""
		self.data._load_ideologies()
		self.rebuild_tree()
		for form in [self.sub_form] + self.sub_windows:
			if form.editing == token and form.winfo_exists():
				form.fill(token)
		self.rebuild_lut()

	def sub_loc_file(self, main):
		"""Where new names / descriptions of a main ideology's sub-ideologies go: the mod file its others are in."""
		d = self.data
		for t in d.ideologies.get(main, []):
			for k in (t, t + "_desc"):
				if k in d.loc_where and d.in_mod(d.loc_where[k][0]):
					return d.loc_where[k][0]
		return F_PARTIES_LOC

	def save_banner(self, sprite, src, main):
		"""A banner picture for a sub-ideology description: the same size and folder as the mod's other banners."""
		d = self.data
		existing = d.sprite_texture(sprite)
		size, folder = (300, 70), "gfx/interface/ideologies"
		for t in d.ideologies.get(main, []):
			other = parse_desc(d.loc.get(t + "_desc", ""))[0]
			p = d.sprite_texture(other) if other and other != sprite else None
			if p:
				im = load_image(p, (4096, 4096))
				if im:
					size = im.size
				folder = os.path.dirname(d.rel(p)).replace("\\", "/")
				break
		if existing:
			size = (load_image(existing, (4096, 4096)) or Image.new("RGBA", size)).size
		tex = f"{folder}/{sprite.removeprefix('GFX_')}.dds"
		path = existing if existing and os.path.abspath(existing).startswith(os.path.abspath(d.root)) else d.mod_path(tex)
		self.check_in_mod(path)
		if existing and os.path.exists(existing):
			self.backup(d.rel(existing))
		os.makedirs(os.path.dirname(path), exist_ok=True)
		self.touched(d.rel(path))
		fit_icon(src, size).save(path, "DDS")
		if not existing:
			rel = self.new_lines_file(F_IDEO_GFX, "gfx")
			self.backup(rel)
			tf = TextFile(d.mod_path(rel))
			lines = list(tf.lines)
			close = max(i for i, l in enumerate(lines) if l.strip() == "}")
			lines[close:close] = ["\tspriteType = {", f"\t\tname = \"{sprite}\"", f"\t\ttexturefile = \"{tex}\"", "\t}"]
			self.write_lines(rel, None, None, lines)
			if hasattr(d, "_sprites"):
				del d._sprites

	def set_loc_in(self, key, text, new_file):
		"""Like set_loc, but new keys go to new_file (or the tool's own file when the mod doesn't have it)."""
		d = self.data
		if key in d.loc_where or not text:
			return self.set_loc(key, text)
		new_file = self.new_lines_file(new_file, "loc")
		self.backup(new_file)
		tf = TextFile(d.mod_path(new_file))
		self.check_in_mod(tf.path)
		esc = (text if '\\"' in text else text.replace('"', '\\"')).replace("\n", "\\n")
		append_line(tf, f" {key}:0 \"{esc}\"")
		tf.save()
		d._load_loc()

	def edit_type_block(self, token, rgb=None, info=None):
		d = self.data
		st = d.subs[token]
		rel = st.rel
		tf = TextFile(d.path(rel))
		lines = list(tf.lines)
		first, last = st.entry.first, st.entry.last
		if info is not None:
			head = re.sub(r"\s*#.*$", "", lines[first]).rstrip()  # the note is the comment at the end of its first line
			lines[first] = head + (f" #{info}" if info else "")
		if rgb is not None:
			col = next((c for c in st.entry.value if c.key == "color" and c.block), None)
			if col is not None:
				lines[col.first] = re.sub(r"(color\s*=\s*)\{[^}]*\}", lambda m: m.group(1) + "{ %d %d %d }" % rgb, lines[col.first], count=1)
			else:
				indent = re.match(r"\s*", lines[first]).group(0)
				if first == last:  # 'token = { ... }' on one line
					lines[first] = re.sub(r"=\s*\{\s*", lambda m: "= { color = { %d %d %d } " % rgb, lines[first], count=1)
				else:
					lines.insert(first + 1, f"{indent}color = {{ {rgb[0]} {rgb[1]} {rgb[2]} }}")
		self.write_lines(rel, None, None, lines)
		if rgb is not None:
			self.sync_sub_mapmode(token, rgb)

	def sync_sub_mapmode(self, token, rgb=None, quiet=False):
		"""The Sub-ideology map mode file gets the colour too (as fractions of 255; added if it isn't there)."""
		import subideology_mapmode as sm
		d = self.data
		st = d.subs.get(token)
		rgb = rgb or d.sub_rgb(token)
		if st is None or not rgb or not os.path.exists(d.path(sm.REL)):
			return None
		lines = list(TextFile(d.path(sm.REL)).lines)
		new, what, triple = sm.sync(lines, token, rgb, d.ideologies.get(st.main, []), sm.load_bad())
		if what in ("updated", "added"):
			self.write_lines(sm.REL, None, None, new)
			if not quiet:
				self.set_status(f"{token}: map colour {'added to' if what == 'added' else 'set in'} the Sub-ideology map mode "
								f"(red {triple[0]}, green {triple[1]}, blue {triple[2]}).")
		return what

	def mapmode_shows_cyan(self, token):
		"""George's report: this sub-ideology's map mode colour comes out bright cyan. Remembered for everyone
		(mapmode_cyan.json), and its colour moved to the nearest values that aren't known to."""
		import subideology_mapmode as sm
		d = self.data
		lines = list(TextFile(d.path(sm.REL)).lines) if os.path.exists(d.path(sm.REL)) else []
		at = sm.find(lines, token)
		if at is None:
			messagebox.showinfo(APP_NAME, f"{token} isn't in the Sub-ideology map mode yet: Save its colour first.")
			return
		text = "\n".join(lines[at[0]:at[1] + 1])
		triple = tuple(re.search(r"%s\s*=\s*([\d.]+)" % ch, text).group(1) if re.search(r"%s\s*=\s*([\d.]+)" % ch, text) else "0.50"
					   for ch in sm.CHANNELS)
		triple = tuple(f"{float(v):.2f}" for v in triple)
		if not messagebox.askyesno(APP_NAME, f"Remember red {triple[0]}, green {triple[1]}, blue {triple[2]} as showing cyan in game?\n\n"
											 "The tool won't write it again for any sub-ideology, and this one moves to the nearest "
											 "colour that isn't known to (a step of 0.01)."):
			return
		bad = sm.load_bad()
		if list(triple) not in bad["colours"]:
			bad["colours"].append(list(triple))
		sm.save_bad(bad)
		rgb = tuple(round(float(v) * 255) for v in triple)
		new, what, fixed = sm.sync(lines, token, rgb, d.ideologies.get(d.subs[token].main, []), bad)
		self.write_lines(sm.REL, None, None, new)
		self.set_status(f"{token}: red {triple[0]} green {triple[1]} blue {triple[2]} remembered as cyan; the map mode now has "
						f"red {fixed[0]} green {fixed[1]} blue {fixed[2]} (mapmode_cyan.json: commit it so everyone avoids it).")

	def sync_all_sub_mapmode(self):
		"""Tools menu: every sub-ideology missing from the Sub-ideology map mode added (with its colour or its ideology's)."""
		import subideology_mapmode as sm
		d = self.data
		if not os.path.exists(d.path(sm.REL)):
			messagebox.showinfo(APP_NAME, f"The mod has no {sm.REL}.")
			return
		lines = list(TextFile(d.path(sm.REL)).lines)
		bad, added = sm.load_bad(), []
		for token in sorted(d.subs):
			rgb = d.sub_rgb(token)
			if rgb and sm.find(lines, token) is None:
				lines, what, _ = sm.sync(lines, token, rgb, d.ideologies.get(d.subs[token].main, []), bad)
				if what == "added":
					added.append(token)
		if added:
			self.write_lines(sm.REL, None, None, lines)
		messagebox.showinfo(APP_NAME, f"Added {len(added)} sub-ideolog{'ies' if len(added) != 1 else 'y'} to the Sub-ideology map mode"
									  + (":\n" + ", ".join(added) if added else " (they were all there)."))

	def move_type_to_section(self, token, section):
		"""Moves a type's lines under another ####SECTION#### banner of its ideology (after its last type)."""
		d = self.data
		st = d.subs[token]
		others = [d.subs[t] for t in d.ideologies[st.main] if t != token and d.subs[t].section == section]
		if not others:
			messagebox.showinfo(APP_NAME, f"The section {section or '(top)'} has no other sub-ideology to put it next to.")
			return
		anchor = max(o.entry.last for o in others)
		tf = TextFile(d.path(st.rel))
		lines = list(tf.lines)
		block = lines[st.entry.first:st.entry.last + 1]
		if anchor > st.entry.last:
			lines = lines[:anchor + 1] + block + lines[anchor + 1:]
			del lines[st.entry.first:st.entry.last + 1]
		else:
			del lines[st.entry.first:st.entry.last + 1]
			lines = lines[:anchor + 1] + block + lines[anchor + 1:]
		self.write_lines(st.rel, None, None, lines)
		d._load_ideologies()

	def save_sub_icon(self, token, main, src):
		d = self.data
		tex = f"gfx/interface/ideologies/{main}_{token}.dds"
		existing = d.sprite_texture(f"GFX_ideology_{token}")
		path = existing if existing and os.path.abspath(existing).startswith(os.path.abspath(d.root)) else d.mod_path(tex)
		self.check_in_mod(path)
		if existing and os.path.exists(existing):
			self.backup(d.rel(existing))
		os.makedirs(os.path.dirname(path), exist_ok=True)
		self.touched(d.rel(path))
		fit_icon(src, IDEO_ICON).save(path, "DDS")
		if not existing:
			rel = self.new_lines_file(F_IDEO_GFX, "gfx")
			self.backup(rel)
			tf = TextFile(d.mod_path(rel))
			lines = list(tf.lines)
			close = max(i for i, l in enumerate(lines) if l.strip() == "}")
			lines[close:close] = ["\tspriteType = {", f"\t\tname = \"GFX_ideology_{token}\"", f"\t\ttexturefile = \"{tex}\"", "\t}"]
			self.write_lines(rel, None, None, lines)
			if hasattr(d, "_sprites"):
				del d._sprites

	def suggest_sub_token(self, main, name):
		"""The next numbered token when the ideology's others are numbered (NI_VARIANT_15), else main_name."""
		d = self.data
		toks = d.ideologies.get(main, [])
		nums = [m for m in (re.fullmatch(r"(.*?)(\d+)", t) for t in toks) if m]
		if toks and len(nums) * 2 >= len(toks):
			pres = [m.group(1) for m in nums]
			pre = max(set(pres), key=pres.count)
			mine = [m for m in nums if m.group(1) == pre]
			width = max(len(m.group(2)) for m in mine)
			n = max(int(m.group(2)) for m in mine) + 1
			while f"{pre}{n:0{width}d}" in d.subs:
				n += 1
			return f"{pre}{n:0{width}d}"
		slug = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
		return "" if not slug else slug if slug.startswith(main) else f"{main}_{slug}"

	def new_sub(self, main=None, after=None):
		"""Window to add a sub-ideology: its ideology, name, token, section, note and colour."""
		d = self.data
		cur = d.subs.get(after or self.sub_editing or "")
		mains = [m for m in d.mains if m in d.ideologies]
		if not mains:
			return
		main = main if main in mains else cur.main if cur else mains[0]
		win = tk.Toplevel(self.root)
		win.title("New sub-ideology")
		win.transient(self.root)
		win.resizable(False, False)
		f = ttk.Frame(win, padding=10)
		f.pack(fill="both", expand=True)
		labels = {f"{d.label(m, m)} ({m})": m for m in mains}
		v = {k: tk.StringVar() for k in ("main", "name", "token", "section", "note")}
		v["main"].set(next(k for k, m in labels.items() if m == main))
		v["section"].set(cur.section or "" if cur and cur.main == main else "")
		state = {"token_typed": False, "note_typed": False, "rgb": None}

		def chosen():
			return labels.get(v["main"].get(), main)

		def upper_notes(m):
			infos = [d.subs[t].info for t in d.ideologies.get(m, []) if d.subs[t].info]
			return infos and sum(i.isupper() for i in infos) * 2 > len(infos)

		def refresh(*_):
			m = chosen()
			if not state["token_typed"]:
				v["token"].set(self.suggest_sub_token(m, v["name"].get()))
			if not state["note_typed"]:
				n = v["name"].get().strip()
				v["note"].set(n.upper() if upper_notes(m) else n)
			sec_box.config(values=[""] + d.ideo_sections.get(m, []))
			if v["section"].get() not in [""] + d.ideo_sections.get(m, []):
				v["section"].set("")
			if state["rgb"] is None:
				own = [d.subs[t].rgb for t in d.ideologies.get(m, []) if d.subs[t].rgb]
				swatch.config(bg="#%02x%02x%02x" % (d.main_rgb.get(m) or self.main_color(m)))
				colour_note.config(text=f"(none: uses {d.label(m, m)}'s, like {len(d.ideologies.get(m, [])) - len(own)} of its others)")

		rows = (("main", "Ideology:"), ("name", "Name:"), ("token", "Token:"), ("section", "Section:"), ("note", "Note (#):"))
		for r, (k, text) in enumerate(rows):
			ttk.Label(f, text=text).grid(row=r, column=0, sticky="w", pady=2)
		ttk.Combobox(f, textvariable=v["main"], values=list(labels), state="readonly", width=34).grid(row=0, column=1, sticky="we")
		name_e = ttk.Entry(f, textvariable=v["name"], width=36)
		name_e.grid(row=1, column=1, sticky="we")
		tok_e = ttk.Entry(f, textvariable=v["token"], width=36)
		tok_e.grid(row=2, column=1, sticky="we")
		sec_box = ttk.Combobox(f, textvariable=v["section"], width=34)
		sec_box.grid(row=3, column=1, sticky="we")
		note_e = ttk.Entry(f, textvariable=v["note"], width=36)
		note_e.grid(row=4, column=1, sticky="we")
		tok_e.bind("<Key>", lambda ev: state.update(token_typed=True))
		note_e.bind("<Key>", lambda ev: state.update(note_typed=True))
		ttk.Label(f, text="Map colour:").grid(row=5, column=0, sticky="w", pady=2)
		cf = ttk.Frame(f)
		cf.grid(row=5, column=1, sticky="w")
		swatch = tk.Label(cf, width=8, relief="solid", bg="#808080")
		swatch.pack(side="left")

		def pick():
			c = ask_colour(color=swatch.cget("bg"), parent=win)
			if c and c[0]:
				state["rgb"] = tuple(int(x) for x in c[0])
				swatch.config(bg=c[1])
				colour_note.config(text="(its own)")

		def no_colour():
			state["rgb"] = None
			refresh()
		ttk.Button(cf, text="Pick...", command=pick).pack(side="left", padx=4)
		ttk.Button(cf, text="None", command=no_colour).pack(side="left")
		colour_note = ttk.Label(f, text="", foreground="#777")
		colour_note.grid(row=6, column=1, sticky="w")
		for k in ("main", "name"):
			v[k].trace_add("write", refresh)
		refresh()

		def create():
			m, name, token = chosen(), v["name"].get().strip(), v["token"].get().strip()
			if not name:
				messagebox.showerror(APP_NAME, "Give it a name.", parent=win)
				return
			if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", token) or token in d.subs or token in d.ideologies:
				messagebox.showerror(APP_NAME, f"'{token}' can't be used (empty, odd characters, or already taken).", parent=win)
				return
			win.destroy()
			self.create_sub(m, name, token, v["section"].get().strip() or None, v["note"].get().strip(), state["rgb"])
			self.edit_sub_window(token)

		bf = ttk.Frame(f)
		bf.grid(row=7, column=0, columnspan=2, sticky="e", pady=(10, 0))
		ttk.Button(bf, text="Create", command=create).pack(side="left")
		ttk.Button(bf, text="Cancel", command=win.destroy).pack(side="left", padx=4)
		win.bind("<Return>", lambda ev: create())
		win.bind("<Escape>", lambda ev: win.destroy())
		name_e.focus_set()

	def create_sub(self, main, name, token, section, note, rgb):
		"""Writes the type after the last one of its section (in the same style: one line or a block) + its name."""
		d = self.data
		mates = [d.subs[t] for t in d.ideologies[main] if d.subs[t].section == section] or [d.subs[t] for t in d.ideologies[main]]
		last = max(mates, key=lambda m_: m_.entry.last) if mates else None
		ideo_rel = last.rel if last else d.main_rel.get(main, cd.F_IDEOLOGIES)
		lines = list(TextFile(d.path(ideo_rel)).lines)
		col = "color = { %d %d %d }" % rgb if rgb else ""
		if last is not None:
			anchor = last.entry.last
			indent = re.match(r"\s*", lines[last.entry.first]).group(0)
		else:
			types = next(t for t in d.main_entries[main].value if t.key == "types")
			anchor, indent = types.last - 1, re.match(r"\s*", lines[types.first]).group(0) + "\t"
		if last is not None and last.entry.first == last.entry.last:
			# Like the others: 'NI_VARIANT_15 = { can_be_randomly_selected = no } #NOTE'
			body = re.sub(r"\s*#.*$", "", lines[last.entry.first]).strip()
			body = re.sub(r"^[\w.\-]+", token, body, count=1)
			body = re.sub(r"color\s*=\s*\{[^}]*\}\s*", "", body)
			if col:
				body = re.sub(r"=\s*\{\s*", lambda m_: "= { " + col + " ", body, count=1)
			body = re.sub(r"\{\s+\}", "{ }", body)
			new = [indent + body + (f" #{note}" if note else "")]
		else:
			new = [f"{indent}{token} = {{" + (f" #{note}" if note else "")] + ([f"{indent}\t{col}"] if col else []) + [f"{indent}}}"]
		lines[anchor + 1:anchor + 1] = new
		self.write_lines(ideo_rel, None, None, lines)
		self.set_loc_in(token, name, self.sub_loc_file(main))
		d._load_ideologies()
		self.sync_sub_mapmode(token, quiet=True)  # (in the Sub-ideology map mode too: its colour, or its ideology's)
		self.rebuild_tree()
		if self.tree.exists(f"ityp:{token}"):
			self.tree.selection_set(f"ityp:{token}")
			self.tree.see(f"ityp:{token}")
		self.set_status(f"Added {token} to {main} in {ideo_rel} (+ its name). Give it an icon, banner, quote and description and Save.")

	# ---------- Overview ----------
	def _build_overview(self):
		outer = ttk.Frame(self.tabs)
		self.tabs.add(outer, text="Overview")
		sc = ScrollFrame(outer)
		sc.pack(fill="both", expand=True)
		f = sc.inner
		self.ov_sections = {}

		sec = Section(f, "Cosmetic tag")
		sec.pack(fill="x")
		self.ov_sections["cosmetic"] = sec
		row = ttk.Frame(sec.body)
		row.pack(fill="x")
		ttk.Label(row, text="set_cosmetic_tag =").pack(side="left")
		self.cosmetic_var = tk.StringVar()
		ttk.Entry(row, textvariable=self.cosmetic_var, width=24).pack(side="left", padx=4)
		self.cosmetic_var.trace_add("write", lambda *a: self._sync_cosmetic_ticks())
		self.cosmetic_note = ttk.Label(sec.body, text="", foreground="#666", wraplength=420, justify="left")
		self.cosmetic_note.pack(anchor="w")
		ttk.Label(sec.body, text="Its known cosmetic tags (tick one to start with it, untick to have none; Save overview "
								 "writes it):", foreground="#555", wraplength=420).pack(anchor="w", pady=(4, 0))
		vf = ttk.Frame(sec.body)
		vf.pack(fill="x", pady=(2, 2))
		self.show_vanilla_cos = tk.BooleanVar(value=load_config().get("show_vanilla_cosmetics", True))
		self.vanilla_btn = ttk.Button(vf, command=self.toggle_vanilla_cosmetics)
		self.vanilla_btn.pack(side="left")
		tk.Label(vf, text=" vanilla ", bg=VANILLA_BG, relief="solid", bd=1, font=("Segoe UI", 8)).pack(side="left", padx=(8, 2))
		self.vanilla_note = ttk.Label(vf, text="", foreground="#777")
		self.vanilla_note.pack(side="left", padx=4)
		lf = ttk.Frame(sec.body)
		lf.pack(fill="x")
		self.cos_tree = ttk.Treeview(lf, columns=("found",), height=6, selectmode="none", show="tree")
		self.cos_tree.column("#0", width=270)
		self.cos_tree.column("found", width=150)
		ys = ttk.Scrollbar(lf, command=self.cos_tree.yview)
		self.cos_tree.config(yscrollcommand=ys.set)
		self.cos_tree.pack(side="left", fill="x", expand=True)
		ys.pack(side="left", fill="y")
		self.cos_tree.tag_configure("vanilla", background=VANILLA_BG)
		self.cos_tree.tag_configure("on", background="#c9f0c0", font=("Segoe UI", 9, "bold"))
		self.cos_tree.bind("<ButtonRelease-1>", lambda ev: self._cos_click(ev))
		self.cosmetic_ticks = {}

		sec = Section(f, "Names")
		sec.pack(fill="x")
		self.ov_sections["names"] = sec
		g = sec.body
		for j, h in enumerate(("Name", "Long name (_DEF)", "Adjective (_ADJ)")):
			ttk.Label(g, text=h, foreground="#555").grid(row=0, column=1 + j, sticky="w")
		self.name_vars = {}
		for r, ideo in enumerate((None,) + self.data.mains, start=1):
			ttk.Label(g, text=(self.data.label(ideo, ideo) if ideo else "default")).grid(row=r, column=0, sticky="w")
			for j, suffix in enumerate(("", "_DEF", "_ADJ")):
				v = tk.StringVar()
				self.name_vars[(ideo, suffix)] = v
				ttk.Entry(g, textvariable=v, width=17).grid(row=r, column=1 + j, sticky="we", padx=1, pady=1)
		for col in (1, 2, 3):
			g.columnconfigure(col, weight=1)
		ttk.Label(g, text="Empty ideology names fall back to the default one.", foreground="#777").grid(row=r + 1, column=0, columnspan=4, sticky="w")

		sec = Section(f, "Colour and flags")
		sec.pack(fill="x")
		self.ov_sections["look"] = sec
		g = sec.body
		row = ttk.Frame(g)
		row.pack(fill="x")
		ttk.Label(row, text="Map colour:").pack(side="left")
		self.color_swatch = tk.Label(row, width=8, relief="solid", bg="#808080")
		self.color_swatch.pack(side="left", padx=4)
		ttk.Button(row, text="Pick...", command=self.pick_color).pack(side="left")
		ttk.Button(row, text="Flags folder", command=lambda: self.open_path(self.data.path("gfx/flags"))).pack(side="right")
		self.flag_scroll = HScroll(g, 64)
		self.flag_scroll.pack(fill="x", pady=(4, 0))
		self.flag_row = self.flag_scroll.inner

		sec = Section(f, "Start values")
		sec.pack(fill="x")
		self.ov_sections["values"] = sec
		g = sec.body
		self.hist_vars = {}
		for r, (key, label) in enumerate((("capital", "Capital (state id)"), ("set_stability", "Stability (0-1)"),
										  ("set_war_support", "War support (0-1)"), ("set_research_slots", "Research slots"))):
			ttk.Label(g, text=label + ":").grid(row=r, column=0, sticky="w")
			v = tk.StringVar()
			self.hist_vars[key] = v
			ttk.Entry(g, textvariable=v, width=10).grid(row=r, column=1, sticky="w", pady=1)
			if key == "capital":
				self.capital_name = ttk.Label(g, text="", foreground="#555")
				self.capital_name.grid(row=r, column=2, sticky="w", padx=4)

		sec = Section(f, "Politics")
		sec.pack(fill="x")
		self.ov_sections["politics"] = sec
		g = sec.body
		ttk.Label(g, text="Ruling party:").grid(row=0, column=0, sticky="w")
		self.ruling_var = tk.StringVar()
		ttk.Combobox(g, textvariable=self.ruling_var, values=self.data.mains, state="readonly", width=12).grid(row=0, column=1, sticky="w")
		self.elect_vars = {"last_election": tk.StringVar(), "election_frequency": tk.StringVar()}
		ttk.Label(g, text="Last election:").grid(row=1, column=0, sticky="w")
		ttk.Entry(g, textvariable=self.elect_vars["last_election"], width=12).grid(row=1, column=1, sticky="w")
		ttk.Label(g, text="Every (months):").grid(row=2, column=0, sticky="w")
		ttk.Entry(g, textvariable=self.elect_vars["election_frequency"], width=6).grid(row=2, column=1, sticky="w")
		self.elections_allowed = tk.BooleanVar()
		ttk.Checkbutton(g, text="Elections allowed", variable=self.elections_allowed).grid(row=3, column=0, columnspan=2, sticky="w")
		ttk.Label(g, text="Popularities (%):").grid(row=4, column=0, sticky="nw")
		pf = ttk.Frame(g)
		pf.grid(row=4, column=1, columnspan=2, sticky="w")
		self.pop_vars = {}
		for i, ideo in enumerate(self.data.mains):
			tk.Label(pf, text=self.data.label(ideo, ideo), fg="#%02x%02x%02x" % self.main_color(ideo)).grid(row=i // 2, column=(i % 2) * 2, sticky="w")
			v = tk.StringVar()
			self.pop_vars[ideo] = v
			ttk.Spinbox(pf, from_=0, to=100, textvariable=v, width=4, command=self._pop_total).grid(row=i // 2, column=(i % 2) * 2 + 1, padx=(2, 10))
			v.trace_add("write", lambda *a: self._pop_total())
		self.pop_total = ttk.Label(pf, text="")
		self.pop_total.grid(row=2, column=0, columnspan=4, sticky="w")
		ttk.Label(g, text="Leader at start:").grid(row=5, column=0, sticky="w")
		self.ruler_label = ttk.Label(g, text="", foreground="#333", wraplength=300)
		self.ruler_label.grid(row=5, column=1, columnspan=2, sticky="w")
		self.chars_link = ttk.Label(g, text="", foreground="#2b5797", cursor="hand2")  # (👥 the Characters tab, its ruler picked)
		self.chars_link.grid(row=6, column=1, columnspan=2, sticky="w")
		self.chars_link.bind("<Button-1>", lambda ev: self.open_characters())

		sec = Section(f, "Collapses")
		sec.pack(fill="x")
		self.ov_sections["collapses"] = sec
		self.collapse_box = sec.body

		bf = ttk.Frame(f)
		bf.pack(fill="x", pady=(8, 4))
		ttk.Button(bf, text="Save overview", command=self.save_overview).pack(side="left")
		ttk.Button(bf, text="Open history file", command=lambda: self.selected and self.data.countries[self.selected].history
				   and self.open_path(self.data.path(self.data.countries[self.selected].history))).pack(side="left", padx=4)
		ttk.Button(bf, text="Fold all", command=lambda: [x.toggle(False) for x in self.ov_sections.values()]).pack(side="right")
		ttk.Button(bf, text="Unfold all", command=lambda: [x.toggle(True) for x in self.ov_sections.values()]).pack(side="right", padx=4)

	def _pop_total(self):
		try:
			t = sum(int(float(v.get() or 0)) for v in self.pop_vars.values())
		except ValueError:
			t = None
		self.pop_total.config(text=f"total {t}" if t is not None else "", foreground="#1b7f2a" if t == 100 else "#b00020")

	def fill_collapses(self):
		"""Overview > Collapses: the collapses / bombs where this country breaks up or appears, with switches."""
		d, tag = self.data, self.selected
		for w in self.collapse_box.winfo_children():
			w.destroy()
		mine = [x for x in d.decisions if tag in x.collapsing or tag in x.releases]
		makes = [x for x in d.decisions if tag in x.tags and x not in mine]
		if not mine and not makes:
			ttk.Label(self.collapse_box, text="No collapse or bomb involves it.", foreground="#777").pack(anchor="w")
			return
		for x, how in [(x, "breaks it up into " + (", ".join(sorted(x.tags)) or "nothing")) for x in mine] + \
				[(x, "makes it") for x in makes]:
			row = ttk.Frame(self.collapse_box)
			row.pack(fill="x", pady=1)
			on = x in self.active
			ttk.Button(row, text="Switch off" if on else "Switch on", width=10, command=lambda x=x: self.toggle_decision(x)).pack(side="left")
			tk.Label(row, text=f"{self.dec_label(x)} ({x.kind}): {how}", anchor="w", justify="left", wraplength=330,
					 fg="#1b6a1b" if on else "#333").pack(side="left", padx=4)

	def open_characters(self):
		"""Overview's 👥 link: the Characters tab, the ruler picked."""
		self.tabs.select(self.leaders_tab)
		self._want_char = getattr(self, "_ruler_id", None)
		self.root.after(2500, lambda: setattr(self, "_want_char", None))
		self.fill_leaders(keep=True)

	def fill_overview(self):
		d, tag = self.data, self.selected
		c = d.countries[tag]
		self._filling_cosmetic = True
		self.cosmetic_var.set(c.cosmetic or "")
		self._filling_cosmetic = False
		self.fill_cosmetic_list(tag)
		self.fill_look(c.cosmetic or tag)
		for key, v in self.hist_vars.items():
			v.set(str(c.get(key, "")))
		cap = c.get("capital")
		self.capital_name.config(text=d.state_names.get(int(cap), "") if cap and str(cap).isdigit() else "")
		pol = c.get("set_politics")
		pol = pol if isinstance(pol, list) else []
		get = lambda k: next((e.value for e in reversed(pol) if e.key == k and not e.block), "")
		self.ruling_var.set(get("ruling_party"))
		for k, v in self.elect_vars.items():
			v.set(get(k))
		self.elections_allowed.set(get("elections_allowed") == "yes")
		pops = c.get("set_popularities")
		pops = pops if isinstance(pops, list) else []
		for ideo, v in self.pop_vars.items():
			v.set(next((e.value for e in reversed(pops) if e.key == ideo), ""))
		self.loaded_overview = self._overview_values()
		ruler = self.start_leader(tag)
		self.ruler_label.config(text=f"{d.label(ruler.name_key, ruler.id)} ({d.lead_sub(ruler, self.ruling(tag))})" if ruler else "(none recruited for the ruling party)")
		n = len(set(c.characters) | {x for x in d.characters if x.startswith(tag + "_")})
		self.chars_link.config(text=f"👥 {n} character{'s' if n != 1 else ''}: open the Characters tab")
		self._ruler_id = ruler.id if ruler else None
		self.fill_collapses()

	def fill_cosmetic_list(self, tag):
		"""Overview > Cosmetic tag: every known cosmetic tag of this country (one list: fast even with hundreds),
		ticked when it is the one in the box, with its flag, its name and where it was found."""
		d = self.data
		t = self.cos_tree
		t.delete(*t.get_children())
		found = d.cosmetics.get(tag, {})
		cur = self.cosmetic_var.get().strip()
		keys = sorted(found, key=lambda k: (k != cur, k.lower()))
		if cur and cur not in found:
			keys.insert(0, cur)
		vanilla = [k for k in keys if k in d.vanilla_cosmetics]
		show = self.show_vanilla_cos.get()
		self.vanilla_btn.config(text="Switch off vanilla cosmetic tags" if show else "Switch on vanilla cosmetic tags")
		self.vanilla_note.config(text=(f"{len(vanilla)} from vanilla" + ("" if show else " hidden")) if vanilla else "none from vanilla")
		if not show:
			keys = [k for k in keys if k not in d.vanilla_cosmetics or k == cur]  # the one in use always shows
		self.cosmetic_ticks = {k: None for k in keys}
		if not keys:
			t.insert("", "end", iid="__none", text="(none found)" if not vanilla else "(only vanilla ones - switched off)")
			return
		ruling = self.ruling(tag)
		for k in keys:
			name = d.label(f"{k}_{ruling}") or d.label(k) or ""
			src = sorted(found.get(k, {"typed in"}))
			files = d.cosmetic_files.get(k, set())
			tip = ", ".join(src) + (f" ({len(files)} file{'s' if len(files) != 1 else ''})" if files else "")
			if k in d.vanilla_cosmetics:
				tip = "vanilla; " + tip
			t.insert("", "end", iid=k, text=("☑ " if k == cur else "☐ ") + k + (f"  -  {name}" if name else ""),
					 values=(tip,), image=self.key_flag(k, (24, 16), ruling), tags=self._cos_tags(k, k == cur))

	def _cos_tags(self, key, on):
		return (("on",) if on else ()) + (("vanilla",) if key in self.data.vanilla_cosmetics else ())

	def toggle_vanilla_cosmetics(self):
		self.show_vanilla_cos.set(not self.show_vanilla_cos.get())
		save_config(show_vanilla_cosmetics=self.show_vanilla_cos.get())  # remembered next time
		if self.selected:
			self.fill_cosmetic_list(self.selected)

	def _cos_click(self, ev):
		k = self.cos_tree.identify_row(ev.y)
		if k and k != "__none":
			self._tick_cosmetic(k)

	def key_flag(self, key, size, ideology=None):
		"""Flag of a tag or cosmetic tag (falls back to the selected country's own)."""
		fk = ("kf", key, size, ideology)
		if fk not in self._flags:
			d = self.data
			p = d.cosmetic_flag(key, ideology) or (d.flag_path(self.selected, ideology, raw=True) if self.selected else None)
			im = load_image(p, size) if p else None
			canvas = Image.new("RGBA", size, (0, 0, 0, 0))
			if im is None:
				canvas = Image.new("RGBA", size, (90, 90, 90, 255))
			else:
				canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
			self._flags[fk] = ImageTk.PhotoImage(canvas)
		return self._flags[fk]

	def fill_look(self, key):
		"""Names, map colour and flags of the Overview for `key`: the country's tag, or the cosmetic tag ticked /
		typed (shown straight away; the name edits then go to that cosmetic tag's lines)."""
		d, tag = self.data, self.selected
		c = d.countries[tag]
		self.look_key = key
		saved = (c.cosmetic or tag) == key
		if key != tag:
			self.cosmetic_note.config(text=f"Names, map colour and flags below are {key}'s (its localisation, cosmetic.txt, "
										   f"gfx/flags/{key}*.tga)" + ("." if saved else " - not saved yet: Save overview makes it "
																			   "the start cosmetic tag.") + f" Untick it to see {tag}'s own.")
		else:
			self.cosmetic_note.config(text="No cosmetic tag: names, colour and flags are the tag's own." +
										  ("" if saved else " (Save overview removes the cosmetic tag.)"))
		for (ideo, suffix), v in self.name_vars.items():
			k = f"{key}_{ideo}{suffix}" if ideo else f"{key}{suffix}"
			v.set(d.loc.get(k, ""))
		self.loaded_names = {k: v.get() for k, v in self.name_vars.items()}
		rgb = (d.cosmetic_rgb.get(key) if key != tag else None) or d.countries[tag].rgb
		self.color_swatch.config(bg="#%02x%02x%02x" % tag_color(tag, rgb))
		self.new_rgb = None
		for w in self.flag_row.winfo_children():
			w.destroy()
		for ideo in (None,) + self.data.mains:
			col = ttk.Frame(self.flag_row)
			col.pack(side="left", padx=3)
			has = d.has_flag(key, ideo) if ideo else d.has_flag(key)
			tk.Label(col, image=self.key_flag(key, (62, 40), ideo)).pack()
			tk.Label(col, text=(ideo or "base") + ("" if has else " (missing)"), fg="#666" if has else "#b00020").pack()
		# The header shows it too.
		ruling = self.ruling(tag)
		name = d.label(f"{key}_{ruling}") or d.label(key) or d.name(tag, ruling, raw=True)
		self.head_flag.config(image=self.key_flag(key, (82, 52), ruling))
		self.head_title.config(text=f"{name}  ({tag}" + (f" as {key}" if key != tag else "") + (")" if saved else ", not saved)"))

	def _tick_cosmetic(self, key):
		"""Ticks a cosmetic tag (unticks the others), or unticks the one ticked."""
		cur = self.cosmetic_var.get().strip()
		self.cosmetic_var.set("" if cur == key else key)
		self.fill_look(self.cosmetic_var.get().strip() or self.selected)
		self.set_status("Cosmetic tag at start: " + (self.cosmetic_var.get() or "none") + " - Save overview to write it.")

	def _sync_cosmetic_ticks(self):
		cur = self.cosmetic_var.get().strip()
		t = getattr(self, "cos_tree", None)
		if t is not None:
			for k in t.get_children():
				if k == "__none":
					continue
				on = k == cur
				text = t.item(k, "text")
				t.item(k, text=("☑ " if on else "☐ ") + text[2:], tags=self._cos_tags(k, on))
		# Typed in the box: show that tag's look once typing stops.
		if self.selected and not getattr(self, "_filling_cosmetic", False):
			if getattr(self, "_look_job", None):
				self.root.after_cancel(self._look_job)
			self._look_job = self.root.after(500, lambda: self.selected and getattr(self, "look_key", None) != (
				self.cosmetic_var.get().strip() or self.selected) and self.fill_look(self.cosmetic_var.get().strip() or self.selected))

	def _overview_values(self):
		return dict({k: v.get().strip() for k, v in self.hist_vars.items()}, ruling=self.ruling_var.get(),
					set_cosmetic_tag=self.cosmetic_var.get().strip(),
					**{k: v.get().strip() for k, v in self.elect_vars.items()}, allowed=self.elections_allowed.get(),
					**{"pop_" + k: v.get().strip() for k, v in self.pop_vars.items()})

	def start_leader(self, tag):
		"""The recruited country leader whose ideology belongs to the ruling party (who the game shows)."""
		d = self.data
		ruling = self.ruling(tag)
		for cid in d.countries[tag].characters:
			ch = d.characters.get(cid)
			if ch and d.lead_sub(ch, ruling):
				return ch
		return None

	def pick_color(self):
		if not self.selected:
			return
		cur = self.color_swatch.cget("bg")
		c = ask_colour(color=cur, parent=self.root)
		if c and c[0]:
			self.new_rgb = tuple(int(x) for x in c[0])
			self.color_swatch.config(bg=c[1])

	def save_overview(self):
		tag = self.selected
		if not tag:
			return
		d = self.data
		c = d.countries[tag]
		done = []
		# Names.
		for (ideo, suffix), v in self.name_vars.items():
			new = v.get().strip()
			if new != self.loaded_names[(ideo, suffix)]:
				nk = getattr(self, "look_key", None) or d.name_key(tag)
				key = f"{nk}_{ideo}{suffix}" if ideo else f"{nk}{suffix}"
				self.set_loc(key, new)
				done.append(key)
		# Colour.
		if self.new_rgb:
			self.set_color(tag, self.new_rgb, getattr(self, "look_key", None))
			done.append("colour")
		# History values.
		now = self._overview_values()
		if now != self.loaded_overview:
			if not c.history:
				self.make_history(tag)
			self.save_history_values(tag, now, self.loaded_overview)
			done.append("history")
		if done:
			self._flags = {k: v for k, v in self._flags.items() if k[0] != tag}  # its flag may be another tag's now
			self.recompute()
			self.rebuild_tree()
			self.select(tag)
			self.set_status(f"Saved {tag}: {', '.join(done)}.")
		else:
			self.set_status("Nothing changed.")

	def set_loc(self, key, text):
		d = self.data
		text = text.replace('"', '\\"') if '\\"' not in text else text
		if key in d.loc_where:
			rel, i = d.loc_where[key]
			self.backup(rel)
			tf = TextFile(d.mod_path(rel))
			self.check_in_mod(tf.path)
			m = RX_LOC_VALUE.match(tf.lines[i])
			if m:
				tf.lines[i] = m.group(1) + text + m.group(3)
				tf.save()
		elif text:
			rel = self.new_lines_file(cd.F_COUNTRY_LOC, "loc")
			self.backup(rel)
			tf = TextFile(d.mod_path(rel))
			self.check_in_mod(tf.path)
			append_line(tf, f" {key}:0 \"{text}\"")
			tf.save()
		d._load_loc()

	def set_color(self, tag, rgb, key=None):
		d = self.data
		cos = (key if key != tag else None) if key else d.countries[tag].cosmetic
		rel = cd.F_COSMETIC if cos else cd.F_COLORS
		self.backup(rel)
		if not d.in_mod(rel):  # neither the mod nor the base game has it
			os.makedirs(os.path.dirname(d.mod_path(rel)), exist_ok=True)
			open(d.mod_path(rel), "w", encoding="utf-8").write("")
		tf = TextFile(d.mod_path(rel))
		self.check_in_mod(tf.path)
		e = d.cosmetic_entries.get(cos) if cos else d.colors_entries.get(tag)
		tag = cos or tag
		col = next((x for x in e.value if x.key == "color"), None) if e else None
		if col is not None:
			line = tf.lines[col.first]
			tf.lines[col.first] = re.sub(r"(color\s*=\s*rgb\s*\{)[^}]*\}", r"\g<1> %d %d %d }" % rgb, line, count=1)
		else:
			tf.lines += [f"{tag} = {{", f"\tcolor = rgb {{ {rgb[0]} {rgb[1]} {rgb[2]} }}",
						 f"\tcolor_ui = rgb {{ {rgb[0]} {rgb[1]} {rgb[2]} }}", "}"]
			tf.ends = tf.ends[:-1] + [tf.nl] * 4 + [""]
		tf.save()
		d._load_colors()

	def make_history(self, tag):
		d = self.data
		# Never overwrite: a file for this tag may exist under another case ("FLo - Florida.txt").
		same = [os.path.basename(f) for f in d._files(cd.D_HISTORY) if os.path.basename(f)[:3].upper() == tag.upper()
				and os.path.basename(f)[3:6] == " - "]
		if same:
			d.countries[tag].history = f"{cd.D_HISTORY}/{same[0]}"
			self.reload_file(d.countries[tag].history)
			return
		name = re.sub(r'[\\/:*?"<>|]', "", d.name(tag)) or tag
		rel = f"{cd.D_HISTORY}/{tag} - {name}.txt"
		self.touched(rel)
		os.makedirs(os.path.dirname(d.mod_path(rel)), exist_ok=True)
		with open(d.mod_path(rel), "x", encoding="utf-8-sig", newline="\r\n") as f:
			f.write("capital = 1\n\noob = \"generic\"\n\nset_research_slots = 3\nset_stability = 0.5\nset_war_support = 0.5\n\n"
					"set_politics = {\n\truling_party = neutrality\n\tlast_election = \"1930.1.1\"\n\telection_frequency = 48\n"
					"\telections_allowed = no\n}\n\nset_popularities = {\n\tdemocratic = 25\n\tfascism = 25\n\tcommunism = 25\n"
					"\tneutrality = 25\n}\n")
		d.countries[tag].history = rel
		self.reload_file(rel)

	def save_history_values(self, tag, now, was):
		"""Writes the Overview values into the history file: each one replaces the line that sets it now (the last
		one, as the game applies them in order), or goes in a new line."""
		d = self.data
		c = d.countries[tag]
		rel = c.history
		self.backup(rel)
		tf = TextFile(d.path(rel))
		# What the game applies at the start date (dated blocks, if / else): edits go to the lines that count.
		top = d.effective(parse("\n".join(tf.lines)))
		edits = {}   # line -> new text
		inserts = []  # lines added at the end

		def set_top(key, value):
			hit = [e for e in top if e.key == key and not e.block]
			if hit and value == "" and key == "set_cosmetic_tag":
				for e in hit:
					edits[e.first] = None  # no cosmetic tag any more: its lines go
				return
			if hit:
				e = hit[-1]
				edits[e.first] = re.sub(r"(\b%s\s*=\s*)(\"[^\"]*\"|\S+)" % re.escape(key), lambda m: m.group(1) + value,
										edits.get(e.first, tf.lines[e.first]), count=1)
			elif value != "":
				# A new top line goes under the capital / oob lines (else at the end).
				anchor = [e for e in top if e.key in ("oob", "capital") and not e.block]
				if anchor:
					a = anchor[-1].first
					edits[a] = edits.get(a, tf.lines[a]) + chr(10) + f"{key} = {value}"
				else:
					inserts.append(f"{key} = {value}")

		def set_in_block(block_key, values):
			blocks = [e for e in top if e.key == block_key and e.block]
			if not blocks:
				inserts.extend([f"{block_key} = {{"] + [f"\t{k} = {v}" for k, v in values.items() if v != ""] + ["}"])
				return
			b = blocks[-1]
			for k, v in values.items():
				hit = [e for e in b.value if e.key == k and not e.block]
				if hit:
					e = hit[-1]
					edits[e.first] = re.sub(r"(\b%s\s*=\s*)(\"[^\"]*\"|\S+)" % re.escape(k), lambda m: m.group(1) + v,
											edits.get(e.first, tf.lines[e.first]), count=1)
				elif v != "":
					close = b.last
					edits[close] = f"\t{k} = {v}" + "\n" + edits.get(close, tf.lines[close])

		changed = lambda k: k in now and now[k] != was.get(k)
		for key in list(self.hist_vars) + ["oob", "set_cosmetic_tag"]:
			if changed(key):
				set_top(key, now[key])
		pol = {}
		if changed("ruling"):
			pol["ruling_party"] = now["ruling"]
		if changed("last_election"):
			pol["last_election"] = f'"{now["last_election"].strip(chr(34))}"'
		if changed("election_frequency"):
			pol["election_frequency"] = now["election_frequency"]
		if changed("allowed"):
			pol["elections_allowed"] = "yes" if now["allowed"] else "no"
		if pol:
			set_in_block("set_politics", pol)
		pops = {i: now["pop_" + i] for i in self.data.mains if changed("pop_" + i)}
		if pops:
			set_in_block("set_popularities", pops)
		new_lines = []
		for i, line in enumerate(tf.lines):
			new = edits.get(i, line)
			if new is not None:
				new_lines += new.split("\n")
		new_lines += inserts
		self.write_lines(rel, None, None, new_lines)

	# ---------- Formables ----------
	def cos_flag(self, key, size=(24, 16)):
		"""The flag of a cosmetic tag (its own, any ideology version; grey when it has none)."""
		if not key:
			return ""
		fk = ("cf", key, size)
		if fk not in self._flags:
			p = self.data.cosmetic_flag(key)
			im = load_image(p, size) if p else None
			canvas = Image.new("RGBA", size, (90, 90, 90, 255) if im is None else (0, 0, 0, 0))
			if im is not None:
				canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
			self._flags[fk] = ImageTk.PhotoImage(canvas)
		return self._flags[fk]

	def _build_form_panel(self, right):
		p = self.form_panel = ttk.Frame(right)
		sc = ScrollFrame(p)
		sc.pack(fill="both", expand=True)
		f = sc.inner
		self.form_info = ttk.Label(f, text="", justify="left", wraplength=440)
		self.form_info.pack(anchor="w", fill="x")
		self.form_results = ttk.Frame(f)
		self.form_results.pack(anchor="w", fill="x", pady=4)
		bf = ttk.Frame(f)
		bf.pack(fill="x", pady=4)
		ttk.Button(bf, text="Show on map", command=lambda: self._formable and self.show_on_map(
			("form", self._formable.key), set(self._formable.required) | set(self._formable.cores), self.data.formable_name(self._formable))).pack(side="left")
		ttk.Button(bf, text="Open the file", command=lambda: self._formable and self.open_path(self.data.path(self._formable.rel))).pack(side="left", padx=4)
		ttk.Button(bf, text="New formable...", command=self.new_formable).pack(side="left")
		ttk.Label(f, text="The decision (edit and save it here):", foreground="#555").pack(anchor="w", pady=(6, 0))
		self.form_raw = RawEditor(f, self, height=18, on_saved=self._formables_changed)
		self.form_raw.pack(fill="both", expand=True)
		self._formable = None
		self._form_photos = []

	def _formable_panel(self, on):
		if not hasattr(self, "form_panel"):
			return
		if on:
			self.tabs.pack_forget()
			self.head_info.pack_forget()
			self.form_panel.pack(fill="both", expand=True)
		elif self.form_panel.winfo_ismapped():
			self.form_panel.pack_forget()
			self.head_info.pack(fill="x", pady=(2, 4))
			self.tabs.pack(fill="both", expand=True)

	def show_formable(self, fm):
		d = self.data
		self._formable = fm
		self._formable_panel(True)
		name = d.formable_name(fm)
		cos = fm.results[0][1] if fm.results else ""
		self.head_flag.config(image=self.cos_flag(cos, (82, 52)))
		self.head_title.config(text=f"{name}  ({fm.kind.lower()})")
		names = lambda tags: ", ".join(f"{d.name(t, self.ruling(t))} ({t})" for t in tags) or "-"
		lines = [f"Decision: {fm.key}   (category {fm.category})",
				 f"File: {fm.rel}  line {fm.entry.first + 1}",
				 f"Who can form it: {names(fm.formers) if fm.formers else 'any country'}",
				 f"Required states ({len(fm.required)}" + (f", any {fm.amount} of them" if fm.amount else "") + "): "
				 + ", ".join(f"{d.state_names.get(x, x)}" for x in fm.required[:25]) + (" ..." if len(fm.required) > 25 else ""),
				 f"Gets cores on {len(fm.cores)} states" + (f" ({len(set(fm.cores) - set(fm.required))} besides the required ones)" if fm.cores else ""),
				 "Once only (global flag " + fm.flag + ")" if fm.flag else "Can be formed more than once (no global flag)"]
		self.form_info.config(text="\n".join(lines))
		for w in self.form_results.winfo_children():
			w.destroy()
		self._form_photos = []
		ttk.Label(self.form_results, text="Becomes:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
		for cond, cos in fm.results:
			row = ttk.Frame(self.form_results)
			row.pack(anchor="w", fill="x")
			ph = self.cos_flag(cos, (41, 26))
			if ph:
				self._form_photos.append(ph)
				tk.Label(row, image=ph).pack(side="left")
			who = "" if cond is None else ("otherwise: " if cond == "other" else f"{cond}: ")
			label = d.label(cos) or next((d.label(f"{cos}_{i}") for i in d.mains if d.label(f"{cos}_{i}")), None) or "(no name)"
			ttk.Label(row, text=f"  {who}{label}  (set_cosmetic_tag = {cos})").pack(side="left")
		self.form_raw.show(fm.rel, fm.entry.first, fm.entry.last)
		# Its states on the map (no zooming: right-click > Show on map does that).
		self.highlight, self.highlight_key, self.highlight_label = set(fm.required) | set(fm.cores) | set(fm.highlight), ("form", fm.key), name
		self.render()
		if self.map_mode.get() in ("formable", "reformable", "required"):
			self.rebuild_lut()
		held = sum(1 for x in fm.required if self.owner.get(x) in fm.formers) if fm.formers else 0
		self.set_status(f"{name}: {len(fm.required)} required states lit up"
						+ (f" ({held} held by countries that can form it)" if fm.formers else "")
						+ ". Right-click it > Show on map to zoom there.")

	def _formables_changed(self):
		d = self.data
		key = self._formable.key if self._formable else None
		d._load_formables()
		self._fmap = {}
		self.rebuild_tree()
		fm = next((f for f in d.formables if f.key == key), None)
		if fm:
			if self.tree.exists(f"form:{fm.key}"):
				self.tree.selection_set(f"form:{fm.key}")
			self.show_formable(fm)

	def new_tag(self):
		"""A window for a brand-new country tag: its names, country file, colour, capital (typed or clicked on the map),
		ruling ideology and flag."""
		d = self.data
		w = tk.Toplevel(self.root)
		w.title("New tag")
		w.transient(self.root)
		f = ttk.Frame(w, padding=10)
		f.pack(fill="both", expand=True)
		v = {k: tk.StringVar() for k in ("tag", "name", "def", "adj", "file", "capital", "ruling")}
		typed = set()
		files = sorted(os.path.basename(p) for p in glob.glob(os.path.join(d.root, "common", "countries", "*.txt"))
					   if os.path.basename(p).lower() not in ("colors.txt", "cosmetic.txt"))
		used = defaultdict(int)
		for c in d.countries.values():
			used[os.path.basename(c.country_file or "")] += 1
		v["file"].set(max(files, key=lambda x: used.get(x, 0)) if files else "")
		v["ruling"].set("neutrality")
		state = {"rgb": tuple(int(x) for x in np.random.default_rng().integers(40, 220, 3)), "flag": None}
		rows = [("tag", "Tag (3 letters / digits):"), ("name", "Name:"), ("def", "Long name (_DEF):"), ("adj", "Adjective (_ADJ):"),
				("file", "Country file (graphics):"), ("capital", "Capital state (id):"), ("ruling", "Ruling ideology:")]
		for r, (k, text) in enumerate(rows):
			ttk.Label(f, text=text).grid(row=r, column=0, sticky="w", pady=1)
			if k == "file":
				ttk.Combobox(f, textvariable=v[k], values=files, state="readonly", width=30).grid(row=r, column=1, sticky="w")
			elif k == "ruling":
				ttk.Combobox(f, textvariable=v[k], values=list(d.mains or MAIN_IDEOLOGIES), state="readonly", width=20).grid(row=r, column=1, sticky="w")
			else:
				e = ttk.Entry(f, textvariable=v[k], width=40)
				e.grid(row=r, column=1, sticky="we")
				e.bind("<Key>", lambda ev, k=k: typed.add(k))

		def follow(*_):  # long name / adjective from the name until typed in
			name = v["name"].get().strip()
			if "def" not in typed:
				v["def"].set(name)
			if "adj" not in typed:
				v["adj"].set(name)
		v["name"].trace_add("write", follow)
		v["tag"].trace_add("write", lambda *_: v["tag"].get() != v["tag"].get().upper() and v["tag"].set(v["tag"].get().upper()))
		r = len(rows)
		pick = tk.BooleanVar(value=False)

		def picked(sid):
			v["capital"].set(str(sid))
			pick.set(False)
			self.pick_states_cb = None
			self.highlight, self.highlight_key, self.highlight_label = {sid}, ("newtag",), "the new tag's capital"
			self.render()
		ttk.Checkbutton(f, text="Click its capital on the map", variable=pick,
						command=lambda: setattr(self, "pick_states_cb", picked if pick.get() else None)).grid(row=r, column=1, sticky="w")
		r += 1
		cf = ttk.Frame(f)
		cf.grid(row=r, column=1, sticky="w", pady=2)
		sw = tk.Label(cf, width=6, relief="solid", bg="#%02x%02x%02x" % state["rgb"])
		sw.pack(side="left")

		def pick_colour():
			c = ask_colour(color=sw.cget("bg"), parent=w)
			if c and c[0]:
				state["rgb"] = tuple(int(x) for x in c[0])
				sw.config(bg=c[1])
		ttk.Button(cf, text="Map colour...", command=pick_colour).pack(side="left", padx=4)
		flag_lab = ttk.Label(cf, text="no flag", foreground="#777")

		def pick_flag():
			p = filedialog.askopenfilename(parent=w, title="Flag picture", filetypes=[("Images", "*.png *.tga *.dds *.jpg *.bmp"), ("All files", "*.*")])
			if p:
				state["flag"] = p
				flag_lab.config(text=os.path.basename(p))
		ttk.Button(cf, text="Flag...", command=pick_flag).pack(side="left", padx=4)
		flag_lab.pack(side="left")
		r += 1
		f.columnconfigure(1, weight=1)

		def close():
			self.pick_states_cb = None
			self.clear_highlight()
			w.destroy()

		def create():
			spec = {k: x.get().strip() for k, x in v.items()}
			spec.update(rgb=state["rgb"], flag=state["flag"])
			tag = spec["tag"]
			if not re.fullmatch(r"[A-Z][A-Z0-9]{2}", tag):
				messagebox.showerror(APP_NAME, "The tag is 3 capital letters or digits, starting with a letter (e.g. NRA).", parent=w)
				return
			if tag in d.countries or tag in d.loc or tag in ("AND", "CON", "NOT", "OR_", "PRN", "NUL", "AUX"):
				messagebox.showerror(APP_NAME, f"{tag} is already used (or not allowed): pick another.", parent=w)
				return
			if not spec["name"] or not spec["file"]:
				messagebox.showerror(APP_NAME, "Give it a name and a country file.", parent=w)
				return
			if spec["capital"] and (not spec["capital"].isdigit() or int(spec["capital"]) not in d.state_files):
				messagebox.showerror(APP_NAME, f"There's no state {spec['capital']}.", parent=w)
				return
			close()
			self.create_tag(spec)
		bf = ttk.Frame(f)
		bf.grid(row=r, column=0, columnspan=2, sticky="e", pady=(8, 0))
		ttk.Button(bf, text="Create", command=create).pack(side="left")
		ttk.Button(bf, text="Cancel", command=close).pack(side="left", padx=4)
		w.protocol("WM_DELETE_WINDOW", close)

	def create_tag(self, spec):
		"""Writes a new tag like the mod's others: country_tags, colors.txt, a history file, its names and flag."""
		d = self.data
		tag, name = spec["tag"], spec["name"]
		# country_tags: the mod's biggest (non-dynamic) tags file
		tag_files = [p for p in glob.glob(os.path.join(d.root, cd.D_TAGS, "*.txt")) if "dynamic" not in os.path.basename(p).lower()]
		tag_rel = d.rel(max(tag_files, key=os.path.getsize)) if tag_files else f"{cd.D_TAGS}/country_master_countries.txt"
		lines = list(TextFile(d.path(tag_rel)).lines) if os.path.exists(d.path(tag_rel)) else []
		self.write_lines(tag_rel, None, None, lines + [f'{tag} = "countries/{spec["file"]}" #{name}'])
		# colors.txt
		r, g, b = spec["rgb"]
		self.into_mod(cd.F_COLORS)
		lines = list(TextFile(d.mod_path(cd.F_COLORS)).lines) if os.path.exists(d.mod_path(cd.F_COLORS)) else []
		self.write_lines(cd.F_COLORS, None, None, lines + [f"{tag} = {{", f"\tcolor = rgb {{ {r} {g} {b} }}", f"\tcolor_ui = rgb {{ {r} {g} {b} }}", "}"])
		# history/countries/TAG - Name.txt
		safe_name = re.sub(r'[<>:"/\\|?*]+', "", name).strip() or tag
		hist_rel = f"{cd.D_HISTORY}/{tag} - {safe_name}.txt"
		ruling = spec["ruling"] or "neutrality"
		hist = ([f"capital = {spec['capital']}", ""] if spec["capital"] else []) + [
			"set_research_slots = 3", "set_stability = 0.5", "set_war_support = 0.5", "",
			"set_politics = {", f"\truling_party = {ruling}", '\tlast_election = "1932.1.1"', "\telection_frequency = 48",
			"\telections_allowed = no", "}", "set_popularities = {", f"\t{ruling} = 100", "}", ""]
		path = d.mod_path(hist_rel)
		self.check_in_mod(path)
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "w", encoding="utf-8-sig", newline="\r\n") as fh:
			fh.write("\n".join(hist))
		self.touched(hist_rel)
		# names
		for key, text in ((tag, name), (tag + "_DEF", spec["def"] or name), (tag + "_ADJ", spec["adj"] or name)):
			if key not in d.loc:
				self.set_loc_in(key, text, "localisation/english/countries_l_english.yml")
		if spec["flag"]:
			try:
				src = Image.open(spec["flag"]).convert("RGBA")
				for sub, size in (("", (82, 52)), ("medium/", (41, 26)), ("small/", (10, 7))):
					rel = f"gfx/flags/{sub}{tag}.tga"
					fp = d.mod_path(rel)
					os.makedirs(os.path.dirname(fp), exist_ok=True)
					self.touched(rel)
					src.resize(size, Image.LANCZOS).save(fp)
			except Exception as ex:
				messagebox.showerror(APP_NAME, f"The flag couldn't be made:\n{ex}")
		self.reload_all()  # (a new country touches tags, colours, history and names: everything read again)
		if tag in self.data.countries:
			self.select(tag)
		self.set_status(f"Made {tag} ({name}): {tag_rel}, {cd.F_COLORS}, {hist_rel}, its names"
						+ (" and flag" if spec["flag"] else "") + ". Give it states (owner / cores) in its capital's state file.")

	def new_formable(self):
		"""A window for a new formable nation; required states can be typed or clicked on the map."""
		d = self.data
		w = tk.Toplevel(self.root)
		w.title("New formable nation")
		w.transient(self.root)
		f = ttk.Frame(w, padding=10)
		f.pack(fill="both", expand=True)
		v = {k: tk.StringVar() for k in ("kind", "name", "desc", "button", "id", "formers", "states", "extra", "cos", "cname", "cdef", "cadj")}
		v["kind"].set("Formable")
		core = tk.BooleanVar(value=True)
		once = tk.BooleanVar(value=True)
		state = {"rgb": None, "flag": None, "typed": set()}
		rows = [("kind", "Kind:"), ("name", "Name (decision category):"), ("desc", "Description:"), ("button", "Decision text:"),
				("id", "Id (form_<id>_...):"), ("formers", "Who can form it (tags, empty = anyone):"),
				("states", "Required states (ids):"), ("extra", "Extra states to core:"), ("cos", "Becomes cosmetic tag:"),
				("cname", "Its name:"), ("cdef", "Long name (_DEF):"), ("cadj", "Adjective (_ADJ):")]
		for r, (k, text) in enumerate(rows):
			ttk.Label(f, text=text).grid(row=r, column=0, sticky="w", pady=1)
			if k == "kind":
				ttk.Combobox(f, textvariable=v[k], values=["Formable", "Reformable"], state="readonly", width=20).grid(row=r, column=1, sticky="w")
			else:
				e = ttk.Entry(f, textvariable=v[k], width=52)
				e.grid(row=r, column=1, sticky="we")
				e.bind("<Key>", lambda ev, k=k: state["typed"].add(k))

		def follow(*_):  # id / cosmetic tag / texts from the name until typed in
			slug = re.sub(r"[^a-z0-9]+", "_", v["name"].get().lower()).strip("_")
			if "id" not in state["typed"]:
				v["id"].set(slug)
			if "cos" not in state["typed"]:
				v["cos"].set(slug.upper())
			if "button" not in state["typed"]:
				v["button"].set(f"Form {v['name'].get().strip()}" if v["name"].get().strip() else "")
			if "cname" not in state["typed"]:
				v["cname"].set(v["name"].get().strip())
			if "cdef" not in state["typed"]:
				v["cdef"].set(f"the {v['name'].get().strip()}" if v["name"].get().strip() else "")
		v["name"].trace_add("write", follow)
		r = len(rows)
		pick = tk.BooleanVar(value=False)

		def picked(sid):
			cur = [int(x) for x in re.findall(r"\d+", v["states"].get())]
			cur = [x for x in cur if x != sid] if sid in cur else cur + [sid]
			v["states"].set(" ".join(map(str, cur)))

		def show_picked(*_):
			cur = {int(x) for x in re.findall(r"\d+", v["states"].get())}
			self.highlight, self.highlight_key, self.highlight_label = cur, ("newform",), "the new formable"
			self.render()
			count.config(text=f"{len(cur)} states" + (" - click states on the map to add / remove them" if pick.get() else ""))
		v["states"].trace_add("write", show_picked)

		def toggle_pick():
			self.pick_states_cb = picked if pick.get() else None
			show_picked()
		pf = ttk.Frame(f)
		pf.grid(row=r, column=1, sticky="w")
		ttk.Checkbutton(pf, text="Pick the required states on the map", variable=pick, command=toggle_pick).pack(side="left")
		count = ttk.Label(pf, text="", foreground="#555")
		count.pack(side="left", padx=6)
		r += 1
		ttk.Checkbutton(f, text="Core the required states", variable=core).grid(row=r, column=1, sticky="w")
		r += 1
		ttk.Checkbutton(f, text="Only once (global flag form_<id>_flag)", variable=once).grid(row=r, column=1, sticky="w")
		r += 1
		cf = ttk.Frame(f)
		cf.grid(row=r, column=1, sticky="w", pady=2)
		sw = tk.Label(cf, width=6, relief="solid", bg="#808080")
		sw.pack(side="left")

		def pick_colour():
			c = ask_colour(color=sw.cget("bg"), parent=w)
			if c and c[0]:
				state["rgb"] = tuple(int(x) for x in c[0])
				sw.config(bg=c[1])
		ttk.Button(cf, text="Map colour...", command=pick_colour).pack(side="left", padx=4)
		flag_lab = ttk.Label(cf, text="no flag", foreground="#777")

		def pick_flag():
			p = filedialog.askopenfilename(parent=w, title="Flag picture", filetypes=[("Images", "*.png *.tga *.dds *.jpg *.bmp"), ("All files", "*.*")])
			if p:
				state["flag"] = p
				flag_lab.config(text=os.path.basename(p))
		ttk.Button(cf, text="Flag...", command=pick_flag).pack(side="left", padx=4)
		flag_lab.pack(side="left")
		r += 1
		f.columnconfigure(1, weight=1)

		def close():
			self.pick_states_cb = None
			self.clear_highlight()
			w.destroy()

		def create():
			spec = {k: x.get().strip() for k, x in v.items()}
			spec["formers"] = [t for t in re.split(r"[\s,;]+", spec["formers"].upper()) if t]
			spec["states"] = list(dict.fromkeys(int(x) for x in re.findall(r"\d+", spec["states"])))
			spec["extra"] = [int(x) for x in re.findall(r"\d+", spec["extra"]) if int(x) not in spec["states"]]
			spec.update(core=core.get(), once=once.get(), rgb=state["rgb"], flag=state["flag"])
			bad = [t for t in spec["formers"] if t not in d.countries]
			if not spec["name"] or not re.fullmatch(r"[a-z0-9_]+", spec["id"] or "") or not re.fullmatch(r"[A-Za-z0-9_]+", spec["cos"] or ""):
				messagebox.showerror(APP_NAME, "Give it a name, an id (a-z, 0-9, _) and a cosmetic tag.", parent=w)
				return
			if bad:
				messagebox.showerror(APP_NAME, "Unknown tags: " + ", ".join(bad), parent=w)
				return
			if not spec["states"]:
				messagebox.showerror(APP_NAME, "Give it at least one required state.", parent=w)
				return
			if any(fm.key == f"form_{spec['id']}_decision" for fm in d.formables):
				messagebox.showerror(APP_NAME, f"form_{spec['id']}_decision already exists.", parent=w)
				return
			close()
			self.create_formable(spec)
		bf = ttk.Frame(f)
		bf.grid(row=r, column=0, columnspan=2, sticky="e", pady=(8, 0))
		ttk.Button(bf, text="Create", command=create).pack(side="left")
		ttk.Button(bf, text="Cancel", command=close).pack(side="left", padx=4)
		w.protocol("WM_DELETE_WINDOW", close)
		if self.selected and self.selected in d.countries:
			v["formers"].set(self.selected)

	def _decision_file(self, preferred, fallback):
		"""The mod's own file when it has it, else the tool's file (made empty)."""
		d = self.data
		if d.in_mod(preferred):
			return preferred
		path = d.mod_path(fallback)
		if not os.path.exists(path):
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
				fh.write("\n")
		return fallback

	def create_formable(self, spec):
		"""Writes a formable like RR's (RR_formable_nation_decisions.txt): category, decision, names, cosmetic tag."""
		d = self.data
		reform = spec["kind"] == "Reformable"
		cat_rel = self._decision_file("common/decisions/categories/" + ("RR_reformable_nation_categories.txt" if reform else "RR_formable_categories.txt"),
									  "common/decisions/categories/country_master_formable_categories.txt")
		dec_rel = self._decision_file("common/decisions/" + ("RR_reformable_nation_decisions.txt" if reform else "RR_formable_nation_decisions.txt"),
									  "common/decisions/country_master_formable_decisions.txt")
		loc_rel = "localisation/english/RR_formable_nations_l_english.yml"
		cat, dec, cos = f"form_{spec['id']}_category", f"form_{spec['id']}_decision", spec["cos"]
		formers = spec["formers"]
		tagcond = (["\t\t\tOR = {"] + [f"\t\t\t\toriginal_tag = {t}" for t in formers] + ["\t\t\t}"]) if len(formers) > 1 else \
			([f"\t\t\toriginal_tag = {formers[0]}"] if formers else [])
		cores = (spec["states"] if spec["core"] else []) + spec["extra"]
		block = [f"{cat} = {{", "", f"\t{dec} = {{", "", "\t\ticon = generic_form_nation", ""]
		if formers:
			block += ["\t\tallowed = {"] + tagcond + ["\t\t}", ""]
		block += ["\t\ton_map_mode = map_and_decisions_view", "", "\t\thighlight_states = {", "\t\t\thighlight_state_targets = {"]
		block += [f"\t\t\t\tstate = {x}" for x in spec["states"]] + ["\t\t\t}", "\t\t}", ""]
		block += ["\t\tvisible = {"] + tagcond + [f"\t\t\tNOT = {{ has_cosmetic_tag = {cos} }}"]
		if spec["once"]:
			block.append(f"\t\t\tNOT = {{ has_global_flag = {cat[:-9]}_flag }}")
		block += ["\t\t}", "", "\t\tavailable = {", "\t\t\tis_subject = no"] + [f"\t\t\tcontrols_state = {x}" for x in spec["states"]] + ["\t\t}", ""]
		block += ["\t\tcomplete_effect = {", f"\t\t\tset_cosmetic_tag = {cos}"]
		if cores:
			block += ["\t\t\thidden_effect = {"] + [f"\t\t\t\t{x} = {{ add_core_of = ROOT }}" for x in cores] + ["\t\t\t}"]
		if spec["once"]:
			block.append(f"\t\t\tset_global_flag = {cat[:-9]}_flag")
		block += ["\t\t}", "", "\t\tai_will_do = {", "\t\t\tfactor = 200", "\t\t\tmodifier = {", "\t\t\t\tfactor = 0",
				  "\t\t\t\tis_historical_focus_on = yes", "\t\t\t}", "\t\t}", "\t}", "}", ""]
		lines = list(TextFile(d.path(dec_rel)).lines)
		self.write_lines(dec_rel, None, None, lines + [""] + [f"### {spec['name']} (Country Master) ###"] + block)
		lines = list(TextFile(d.path(cat_rel)).lines)
		self.write_lines(cat_rel, None, None, lines + ["", f"{cat} = {{", "", "\ticon = generic_formable_nations", "", "\tpriority = 5000", "",
														"\tallowed = {", "", "\t}", "}"])
		self.set_loc_in(cat, spec["name"], loc_rel)
		if spec["desc"]:
			self.set_loc_in(cat + "_desc", spec["desc"], loc_rel)
		self.set_loc_in(dec, spec["button"] or f"Form {spec['name']}", loc_rel)
		# The cosmetic tag: its names, colour and flag.
		for key, text in ((cos, spec["cname"]), (cos + "_DEF", spec["cdef"]), (cos + "_ADJ", spec["cadj"])):
			if text and key not in d.loc:
				self.set_loc_in(key, text, "localisation/english/countries_l_english.yml")
		if spec["rgb"]:
			rel = "common/countries/cosmetic.txt"
			self.into_mod(rel) if not d.in_mod(rel) and os.path.exists(d.path(rel)) else None
			path = d.mod_path(rel)
			lines = list(TextFile(path).lines) if os.path.exists(path) else []
			r, g, b = spec["rgb"]
			self.write_lines(rel, None, None, lines + ["", f"{cos} = {{", f"\tcolor = rgb {{ {r} {g} {b} }}", f"\tcolor_ui = rgb {{ {r} {g} {b} }}", "}"])
		if spec["flag"]:
			try:
				src = Image.open(spec["flag"]).convert("RGBA")
				for sub, size in (("", (82, 52)), ("medium/", (41, 26)), ("small/", (10, 7))):
					rel = f"gfx/flags/{sub}{cos}.tga"
					path = d.mod_path(rel)
					os.makedirs(os.path.dirname(path), exist_ok=True)
					self.touched(rel)
					src.resize(size, Image.LANCZOS).save(path)
			except Exception as ex:
				messagebox.showerror(APP_NAME, f"The flag couldn't be made:\n{ex}")
		d._load_colors()
		d._load_flag_files()
		d._load_cosmetics()
		self._flags.clear()
		d._load_formables()
		self._fmap = {}
		self.show_var.set(SHOW_FORMABLES)
		self.rebuild_tree()
		fm = next((x for x in d.formables if x.key == dec), None)
		if fm:
			if self.tree.exists(f"form:{dec}"):
				self.tree.selection_set(f"form:{dec}")
				self.tree.see(f"form:{dec}")
			self.show_formable(fm)
		self.set_status(f"Made formable {spec['name']} ({dec} in {dec_rel}; category in {cat_rel}; names; cosmetic tag {cos}).")

	# ---------- Parties (Globus's party system) ----------
	ROLES = ("Opposition", "Ruling party", "Coalition partner", "Confidence and supply", "Banned")
	NO_COALITION = "(none)"
	NEW_COALITION = "Start a coalition led by this party"

	def _build_parties(self):
		self.parties_tab = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(self.parties_tab, text="Parties")
		# Scrolls: in a short window the form's buttons were cut off at the bottom
		sc = ScrollFrame(self.parties_tab)
		sc.pack(fill="both", expand=True)
		f = sc.inner
		self.party_info = ttk.Label(f, text="", foreground="#555", wraplength=440, justify="left")
		self.party_info.pack(anchor="w")
		self.party_body = ttk.Frame(f)
		self.party_body.pack(fill="both", expand=True)
		b = self.party_body
		top = ttk.Frame(b)
		top.pack(fill="x")
		self.party_generic = tk.BooleanVar()
		ttk.Checkbutton(top, text="Show every party under its sub-ideology's name (rr_party_generic_names)",
						variable=self.party_generic, command=self._party_generic_changed).pack(side="left")
		lf = ttk.Frame(b)
		lf.pack(fill="x", pady=4)
		t = self.party_tree = ttk.Treeview(lf, columns=("sub", "pop", "leader", "role", "coal"), height=8, selectmode="browse")
		for col, text, w in (("#0", "Party", 112), ("sub", "Sub-ideology", 78), ("pop", "%", 28), ("leader", "Leader", 70),
							 ("role", "Government", 70), ("coal", "Coalition", 92)):
			t.heading(col, text=text)
			t.column(col, width=w, anchor="w" if col != "pop" else "e")
		ys = ttk.Scrollbar(lf, command=t.yview)
		t.config(yscrollcommand=ys.set)
		t.pack(side="left", fill="x", expand=True)
		ys.pack(side="left", fill="y")
		t.tag_configure("gov", font=("Segoe UI", 9, "bold"))
		t.tag_configure("banned", foreground="#999")
		t.tag_configure("support", foreground="#1b6f3a")
		t.bind("<<TreeviewSelect>>", lambda ev: self._party_selected())
		self.party_total = ttk.Label(b, text="")
		self.party_total.pack(anchor="w")
		g = ttk.Frame(b)
		g.pack(fill="x", pady=4)
		self.pv = {k: tk.StringVar() for k in ("name", "sub", "pop", "leader", "bloc", "role", "coal", "coal_name")}
		ttk.Label(g, text="Name:").grid(row=0, column=0, sticky="w")
		ttk.Entry(g, textvariable=self.pv["name"], width=34).grid(row=0, column=1, sticky="we", pady=1)
		ttk.Label(g, text="Sub-ideology:").grid(row=1, column=0, sticky="w")
		self.party_sub_box = ttk.Combobox(g, textvariable=self.pv["sub"], width=32)
		self.party_sub_box.grid(row=1, column=1, sticky="we", pady=1)
		# 300+ slots: typing narrows the list (e.g. "trotsk") # Globus
		self.party_sub_box.bind("<KeyRelease>", lambda ev: self._party_sub_filter())
		ttk.Label(g, text="Popularity %:").grid(row=2, column=0, sticky="w")
		ttk.Spinbox(g, textvariable=self.pv["pop"], from_=0, to=100, increment=1, width=8).grid(row=2, column=1, sticky="w", pady=1)
		ttk.Label(g, text="Leader:").grid(row=3, column=0, sticky="w")
		self.party_leader_box = ttk.Combobox(g, textvariable=self.pv["leader"], width=32)
		self.party_leader_box.grid(row=3, column=1, sticky="we", pady=1)
		ttk.Label(g, text="Faction of:").grid(row=4, column=0, sticky="w")
		self.party_bloc_box = ttk.Combobox(g, textvariable=self.pv["bloc"], state="readonly", width=32)
		self.party_bloc_box.grid(row=4, column=1, sticky="we", pady=1)
		ttk.Label(g, text="Government:").grid(row=5, column=0, sticky="w")
		ttk.Combobox(g, textvariable=self.pv["role"], values=self.ROLES, state="readonly", width=22).grid(row=5, column=1, sticky="w", pady=1)
		# Opposition coalitions (any number; a party is in one at most) and coalition names # Globus
		ttk.Label(g, text="Coalition:").grid(row=6, column=0, sticky="w")
		self.party_coal_box = ttk.Combobox(g, textvariable=self.pv["coal"], state="readonly", width=32)
		self.party_coal_box.grid(row=6, column=1, sticky="we", pady=1)
		ttk.Label(g, text="Coalition name:").grid(row=7, column=0, sticky="w")
		ttk.Entry(g, textvariable=self.pv["coal_name"], width=34).grid(row=7, column=1, sticky="we", pady=1)
		self.party_coal_note = ttk.Label(g, text="", foreground="#777", wraplength=330)
		self.party_coal_note.grid(row=8, column=1, sticky="w")
		ttk.Label(g, text="Colour:").grid(row=9, column=0, sticky="w")
		cf = ttk.Frame(g)
		cf.grid(row=9, column=1, sticky="w")
		self.party_swatch = tk.Label(cf, width=6, relief="solid", bg="#808080")
		self.party_swatch.pack(side="left")
		ttk.Button(cf, text="Pick...", command=self.pick_party_colour).pack(side="left", padx=4)
		self.party_colour_note = ttk.Label(g, text="", foreground="#777", wraplength=330)
		self.party_colour_note.grid(row=10, column=1, sticky="w")
		self._build_party_values(g, 11)  # values, region, Particularism (cm_laws.py)
		g.columnconfigure(1, weight=1)
		bf = ttk.Frame(b)
		bf.pack(fill="x", pady=4)
		ttk.Button(bf, text="Apply to the list", command=self._apply_party_form).pack(side="left")
		ttk.Button(bf, text="New party...", command=self.new_party).pack(side="left", padx=4)
		ttk.Button(bf, text="Remove party", command=self.remove_party).pack(side="left")
		ttk.Button(bf, text="Make leading faction", command=self.make_leading_faction).pack(side="left", padx=4)
		# Save / Revert on a row of their own: next to the others they were pushed out of the narrow panel
		bf2 = ttk.Frame(b)
		bf2.pack(fill="x", pady=(0, 4))
		ttk.Button(bf2, text="Save parties", command=self.save_parties).pack(side="left")
		ttk.Button(bf2, text="Revert", command=lambda: self.fill_parties()).pack(side="left", padx=4)
		ttk.Label(b, text="A party is a sub-ideology slot of any ideology; a communist / fascist / non-aligned one in government "
						  "shows as Elected Communism / Fascism / Anocracy. 'Faction of' makes it part of another party (Make "
						  "leading faction lets it take the party over); 'Coalition partner' governs with the ruling party but "
						  "stays its own party; 'Confidence and supply' keeps a minority government alive from outside (it ends "
						  "in game once the government has more than 50%). Parties out of power can form coalitions of their own "
						  "(Coalition); a coalition without a name is called '<leading party> Coalition' (Globus, "
						  "RR_political_effects.txt). Save writes the party lines "
						  "of the history file, the names (<TAG>_party_<sub-ideology> in RR_parties_gui_l_english.yml) and "
						  "colours (the sub-ideology's: its pie / list sprites are made again).",
				  foreground="#777", wraplength=440, justify="left").pack(anchor="w")
		self.party_model = None
		self.party_names = {}
		self.coal_names = {}
		self.party_color_changes = {}
		self._party_sel = None

	def fill_parties(self):
		d, tag = self.data, self.selected
		if not tag:
			return
		if not d.has_parties:
			self.party_info.config(text="This mod has no party system (rr_party_registry_setup in RR_political_effects.txt).")
			self.party_body.pack_forget()
			return
		self.party_body.pack(fill="both", expand=True)
		c = d.countries[tag]
		self.party_model = c.parties.copy() if c.parties else cd.Parties()
		self.party_names = {t: d.party_name(tag, t) for t in self.party_model.order}
		pm = self.party_model
		self.coal_names = {lead: d.label(f"{tag}_coalition_{pm.coal_name[lead]}", "")
						   for lead in pm.coal_name if lead in pm.coalitions or lead == pm.ruling}
		self.party_color_changes = {}
		self.party_generic.set(self.party_model.generic)
		self.party_info.config(text=(f"{len(self.party_model.order)} parties" if self.party_model.order else "No parties yet")
							   + f" ({c.history or 'no history file'}). Ruling: "
							   + (self.party_names.get(self.party_model.ruling, self.party_model.ruling or "none")))
		chars = [x for x in c.characters] + sorted(x for x in d.characters if x.startswith(tag + "_") and x not in c.characters)
		self._party_char_labels = {f"{d.label(d.characters[x].name_key, x)} ({x})" if x in d.characters else x: x for x in chars}
		self.party_leader_box.config(values=["(none)"] + list(self._party_char_labels))
		self._party_sel = None
		# The sub-ideology list before any party is picked too (it was empty for a country with no parties)
		self._party_sub_labels = self._sub_choices()
		self.party_sub_box.config(values=list(self._party_sub_labels))
		self.pv["sub"].set("")
		self._party_tree()

	def _role_of(self, t):
		p = self.party_model
		return ("Banned" if t in p.banned else "Ruling party" if p.ruling == t else "Coalition partner" if t in p.coalition
				else "Confidence and supply" if t in p.confidence else "Opposition")

	def _coalition_name(self, lead):
		"""What the game calls the coalition led by lead: its custom name, or '<leading party's name> Coalition'."""
		return self.coal_names.get(lead) or f"{self._party_display_name(lead)} Coalition"

	def _coalition_label(self, t):
		"""The coalition column / box text of party t."""
		p = self.party_model
		u = p.unit(t)
		if (u == p.ruling or u in p.coalition) and p.coalition and p.ruling:
			return f"Government: {self._coalition_name(p.ruling)}"
		lead = p.coal.get(u)
		if lead in p.coalitions:
			return self._coalition_name(lead) + (" (leads it)" if lead == u and u == t else "")
		return ""

	def _party_tree(self, select=None):
		d, p = self.data, self.party_model
		t = self.party_tree
		t.delete(*t.get_children())
		self._party_swatches = {}
		# Bloc members under the party that leads their bloc; the parties in the game's order: government,
		# confidence and supply, each opposition coalition, the rest.
		first = [p.ruling] + p.coalition + p.confidence
		for lead in p.coalitions:
			first += [lead] + [x for x in p.order if p.coal.get(x) == lead]
		for tok in [x for x in dict.fromkeys(first + p.order) if x in p.order]:
			parent = p.bloc.get(tok) if p.bloc.get(tok) in p.order else ""
			if parent and not t.exists(parent):
				continue
			self._party_row(parent, tok)
			for m in p.order:
				if p.bloc.get(m) == tok and m != tok:
					self._party_row(tok, m)
		total = sum(p.pop.get(x, 0) for x in p.order)
		ok = abs(total - 100) <= 0.5
		gov = p.government_pop()
		note = f"   Government: {gov:g}%" if p.ruling else ""
		if p.confidence and gov > 50:
			note += " - over 50%, so confidence and supply ends at game start"
			ok = False
		self.party_total.config(text=(f"Total: {total:g}%" + ("  (OK)" if abs(total - 100) <= 0.5 else "  (should be 100)") + note) if p.order else "",
								foreground="#1b7f2a" if ok else "#b00020")
		sel = select or self._party_sel or (p.order[0] if p.order else None)
		if sel and t.exists(sel):
			t.selection_set(sel)
			t.see(sel)

	def _party_row(self, parent, tok):
		d, p, t = self.data, self.party_model, self.party_tree
		if t.exists(tok):
			return
		rgb = self.party_color_changes.get(tok) or d.party_rgb(tok)
		img = tk.PhotoImage(width=14, height=12)
		img.put("#202020", to=(0, 0, 14, 12))
		img.put("#%02x%02x%02x" % tuple(rgb), to=(1, 1, 13, 11))
		self._party_swatches[tok] = img
		lead = p.leader.get(tok)
		role = self._role_of(tok)
		t.insert(parent, "end", iid=tok, text=" " + self.party_names.get(tok, tok), image=img, open=True,
				 values=(d.party_ideology_label(tok), f"{p.pop.get(tok, 0):g}", d.label(d.characters[lead].name_key, lead) if lead in d.characters else (lead or ""),
						 "" if role == "Opposition" else role, self._coalition_label(tok)),
				 tags=("gov",) if role in ("Ruling party", "Coalition partner") else ("banned",) if role == "Banned"
				 else ("support",) if role == "Confidence and supply" else ())

	def _party_selected(self):
		sel = self.party_tree.selection()
		if not sel:
			return
		if self._party_sel and self._party_sel != sel[0] and self._party_sel in self.party_model.order:
			self._apply_party_form(redraw=False)
		tok = self._party_sel = sel[0]
		d, p = self.data, self.party_model
		self.pv["name"].set(self.party_names.get(tok, ""))
		self._party_sub_labels = self._sub_choices(exclude=tok)
		self.party_sub_box.config(values=list(self._party_sub_labels))
		self.pv["sub"].set(next((k for k, v in self._party_sub_labels.items() if v == d.party_base(tok)), d.party_base(tok)))
		self.pv["pop"].set(f"{p.pop.get(tok, 0):g}")
		lead = p.leader.get(tok)
		self.pv["leader"].set(next((k for k, v in self._party_char_labels.items() if v == lead), lead or "(none)"))
		others = [x for x in p.order if x != tok and not p.bloc.get(x)]
		self._party_bloc_labels = {f"{self._party_display_name(x)} (led by {self.party_names.get(x, x)})": x for x in others}
		self.party_bloc_box.config(values=["(none)"] + list(self._party_bloc_labels))
		self.pv["bloc"].set(next((k for k, v in self._party_bloc_labels.items() if v == p.bloc.get(tok)), "(none)"))
		self.pv["role"].set(self._role_of(tok))
		self._fill_coalition_form(tok)
		rgb = self.party_color_changes.get(tok) or d.party_rgb(tok)
		self.party_swatch.config(bg="#%02x%02x%02x" % tuple(rgb))
		users = [x for x, c in d.countries.items() if c.parties and tok in c.parties.order and x != self.selected]
		what = (f"the {d.label(tok, tok)} sub-ideology's" if d.party_base(tok) == tok else
				f"the one of every country's party #{d.party_variant(tok)} of {d.label(d.party_base(tok), d.party_base(tok))} ({tok})")
		self.party_colour_note.config(text=f"The colour is {what}: shared with "
										   + (f"{len(users)} other countries' parties ({', '.join(users[:5])})" if users else "every country that has this party")
										   + "." + ("  (changed - Save)" if tok in self.party_color_changes else ""))
		self._party_values_fill(tok)

	def _party_sub_filter(self):
		text = self.pv["sub"].get().strip().lower()
		labels = list(getattr(self, "_party_sub_labels", {}))
		hits = [l for l in labels if text in l.lower()] if text else labels
		self.party_sub_box.config(values=hits or labels)  # nothing matching: the whole list, never an empty drop-down

	def _sub_choices(self, exclude=None):
		"""'Socialism (socialism)' -> socialism for every democratic sub-ideology this country can still add a party of
		(up to MAX_SAME_PARTIES each; the party being edited doesn't count)."""
		d, p = self.data, self.party_model
		used = defaultdict(int)
		for t in p.order:
			if t != exclude:
				used[d.party_base(t)] += 1
		out = {}
		for main in ["democratic"] + [m for m in d.mains if m != "democratic"]:
			for sub in d.ideologies.get(main, []):
				n = used.get(sub, 0)
				if n < cd.MAX_SAME_PARTIES:
					out[f"{d.label(main, main)}: {d.label(sub, sub)} ({sub})" + (f" - party #{n + 1}" if n else "")] = sub
		return out

	def _free_token(self, sub, exclude=None):
		"""socialism, else socialism_2, socialism_3: the first this country doesn't use."""
		p = self.party_model
		for k in range(1, cd.MAX_SAME_PARTIES + 1):
			t = sub if k == 1 else f"{sub}_{k}"
			if t not in p.order or t == exclude:
				return t
		return None

	def _retoken(self, old, new):
		"""The party old becomes new (another sub-ideology): everything that names it follows."""
		p = self.party_model
		p.order = [new if t == old else t for t in p.order]
		for dct in (p.pop, p.leader, p.bloc, p.bloc_name):
			if old in dct:
				dct[new] = dct.pop(old)
		for dct in (p.bloc, p.bloc_name):
			for k, v in list(dct.items()):
				if v == old:
					dct[k] = new
		p.coalition = [new if t == old else t for t in p.coalition]
		p.banned = [new if t == old else t for t in p.banned]
		p.confidence = [new if t == old else t for t in p.confidence]
		p.coalitions = [new if t == old else t for t in p.coalitions]
		for dct in (p.coal, p.coal_name):
			if old in dct:
				dct[new] = dct.pop(old)
		for k, v in list(p.coal.items()):
			if v == old:
				p.coal[k] = new
		if old in self.coal_names:
			self.coal_names[new] = self.coal_names.pop(old)
		if p.ruling == old:
			p.ruling = new
		if old in self.party_names:
			self.party_names[new] = self.party_names.pop(old)
		if old in self.party_color_changes:
			self.party_color_changes[new] = self.party_color_changes.pop(old)
		self._retoken_values(old, new)

	def _apply_party_form(self, redraw=True):
		tok = self._party_sel
		p = self.party_model
		sub = getattr(self, "_party_sub_labels", {}).get(self.pv["sub"].get())
		if redraw and p is not None and not tok and sub:  # no party picked: Apply adds one of the chosen sub-ideology
			tok = self._free_token(sub)
			if not tok:
				return
			p.order.append(tok)
			try:
				p.pop[tok] = max(0.0, min(100.0, float(self.pv["pop"].get() or 0)))
			except ValueError:
				p.pop[tok] = 0.0
			self.party_names[tok] = self.pv["name"].get().strip() or self.data.label(tok, tok)
			self._party_sel = None
			self._party_tree(select=tok)  # selecting it fills the rest of the form
			self.set_status(f"Party {self.party_names[tok]} added: set its leader / government and Save parties.")
			return
		if not tok or p is None or tok not in p.order:
			return
		if sub and sub != self.data.party_base(tok):  # another ideology for this party
			new = self._free_token(sub, exclude=tok)
			if new:
				self._retoken(tok, new)
				self.set_status(f"{self.party_names.get(new, new)} is now {self.data.party_ideology_label(new)} ({new}).")
				tok = self._party_sel = new
		self.party_names[tok] = self.pv["name"].get().strip()
		try:
			p.pop[tok] = max(0.0, min(100.0, float(self.pv["pop"].get() or 0)))
		except ValueError:
			pass
		lead = self.pv["leader"].get().strip()
		lead = self._party_char_labels.get(lead, lead)
		if lead and lead != "(none)":
			p.leader[tok] = lead
		else:
			p.leader.pop(tok, None)
		bloc = self._party_bloc_labels.get(self.pv["bloc"].get())
		if bloc:
			p.bloc[tok] = bloc
			for m in p.order:  # a bloc member can't lead a bloc: its own members follow the new leader
				if p.bloc.get(m) == tok:
					p.bloc[m] = bloc
		else:
			p.bloc.pop(tok, None)
		role = self.pv["role"].get()
		p.coalition = [x for x in p.coalition if x != tok]
		p.confidence = [x for x in p.confidence if x != tok]
		p.banned = [x for x in p.banned if x != tok]
		if p.ruling == tok and role != "Ruling party":
			p.ruling = None
		if role == "Ruling party":
			if p.ruling and p.ruling != tok and p.ruling not in p.coalition:
				pass  # the old ruling party goes to the opposition
			p.ruling = tok
		elif role == "Coalition partner":
			p.coalition.append(tok)
		elif role == "Confidence and supply":
			p.confidence.append(tok)
		elif role == "Banned":
			p.banned.append(tok)
		self._apply_coalition_form(tok)
		self._party_values_apply(tok)
		if redraw:
			self._party_tree(select=tok)

	def _party_display_name(self, lead):
		"""The name a party (its leading faction lead) carries: its own, or the one it kept when it took over."""
		p = self.party_model
		src = p.bloc_name.get(lead, lead) if p else lead
		return self.party_names.get(src) or self.data.party_name(self.selected, src)

	def _fill_coalition_form(self, tok):
		"""The Coalition box: (none), every opposition coalition, or starting one; the name box edits the name
		of the coalition the party is in (the government's, if it is in government)."""
		p = self.party_model
		u = p.unit(tok)
		self._party_coal_labels = {self.NO_COALITION: None}
		for lead in p.coalitions:
			self._party_coal_labels[f"{self._coalition_name(lead)} (led by {self.party_names.get(lead, lead)})"] = lead
		if u not in p.coalitions:
			self._party_coal_labels[self.NEW_COALITION] = u
		self.party_coal_box.config(values=list(self._party_coal_labels))
		lead = p.coal.get(u) if p.coal.get(u) in p.coalitions else None
		self.pv["coal"].set(next((k for k, v in self._party_coal_labels.items() if v == lead and k != self.NEW_COALITION), self.NO_COALITION))
		in_gov = u == p.ruling or u in p.coalition
		self._coal_name_for = p.ruling if in_gov and p.ruling else lead
		self.pv["coal_name"].set(self.coal_names.get(self._coal_name_for, "") if self._coal_name_for else "")
		if in_gov:
			note = "In government: the name is the governing coalition's." + ("" if p.coalition else " (It has no partners yet.)")
		elif lead:
			note = f"Its slices get the coalition's line in the pie. Empty name: '{self._party_display_name(lead)} Coalition'."
		else:
			note = "Not in a coalition: pick one to join, or start one."
		if u != tok:
			note += " (A faction: the whole party is in it; change it on the leading faction.)"
		self.party_coal_note.config(text=note)

	def _leave_coalition(self, t):
		"""t leaves its opposition coalition; if it led it, the coalition ends."""
		p = self.party_model
		lead = p.coal.pop(t, None)
		if lead == t:
			p.coalitions = [x for x in p.coalitions if x != t]
			p.coal = {k: v for k, v in p.coal.items() if v != t}
			p.coal_name.pop(t, None)
			self.coal_names.pop(t, None)

	def _apply_coalition_form(self, tok):
		"""Coalition box and name of the form, for the party tok (its leading faction decides for the party)."""
		p = self.party_model
		u = p.unit(tok)
		labels = getattr(self, "_party_coal_labels", {})
		choice = self.pv["coal"].get()
		in_gov = u == p.ruling or u in p.coalition
		target = getattr(self, "_coal_name_for", None)
		if u == tok and choice in labels and not in_gov:
			want = labels[choice]
			if want != p.coal.get(u):
				self._leave_coalition(u)
				target = None  # the name box showed the old coalition's name
				if want:
					if want not in p.coalitions:
						p.coalitions.append(want)
						p.coal[want] = want
						target = want  # a coalition started just now takes the name typed with it
					p.coal[u] = want
		elif in_gov and u in p.coal:
			self._leave_coalition(u)  # a party in government is in no opposition coalition
		if target and (target == p.ruling or target in p.coalitions):
			self.coal_names[target] = self.pv["coal_name"].get().strip()

	def make_leading_faction(self):
		"""The selected faction takes over its party: the old leading faction and the others follow it, and
		the party keeps its name, government role and so on (as rr_party_make_leading_faction in game)."""
		self._apply_party_form(redraw=False)
		tok, p = self._party_sel, self.party_model
		if not tok or p is None or not p.bloc.get(tok):
			messagebox.showinfo(APP_NAME, "Pick a faction of a party (one with 'Faction of' set) to make it the party's leading faction.")
			return
		old = p.bloc[tok]
		name = p.bloc_name.pop(old, old)
		for m in p.order:
			if p.bloc.get(m) == old:
				p.bloc[m] = tok
		p.bloc.pop(tok, None)
		p.bloc[old] = tok
		if name != tok:
			p.bloc_name[tok] = name
		if p.ruling == old:
			p.ruling = tok
		p.coalition = [tok if x == old else x for x in p.coalition]
		p.coalition = [x for x in dict.fromkeys(p.coalition) if x != p.ruling]  # the ruling party is no partner of itself
		p.confidence = [tok if x == old else x for x in p.confidence]
		# its coalition (or the one it leads, with the name) goes along
		if old in p.coal:
			p.coal[tok] = p.coal.pop(old)
		if old in p.coalitions:
			p.coalitions = [tok if x == old else x for x in p.coalitions]
			p.coal = {k: (tok if v == old else v) for k, v in p.coal.items()}
		if old in p.coal_name:
			p.coal_name[tok] = p.coal_name.pop(old)
		if old in self.coal_names:
			self.coal_names[tok] = self.coal_names.pop(old)
		self._party_tree(select=tok)
		self._party_selected()
		self.set_status(f"{self.party_names.get(tok, tok)} now leads the {self._party_display_name(tok)}: Save parties to write it.")

	def _party_generic_changed(self):
		if self.party_model is not None:
			self.party_model.generic = self.party_generic.get()

	def pick_party_colour(self):
		tok = self._party_sel
		if not tok:
			return
		c = ask_colour(color=self.party_swatch.cget("bg"), parent=self.root)
		if c and c[0]:
			self.party_color_changes[tok] = tuple(int(x) for x in c[0])
			self.party_swatch.config(bg=c[1])
			self._party_tree(select=tok)
			self._party_selected()

	def new_party(self):
		d, p = self.data, self.party_model
		if p is None:
			return
		self._apply_party_form(redraw=False)
		labels = self._sub_choices()
		if not labels:
			messagebox.showinfo(APP_NAME, f"Every democratic sub-ideology already has {cd.MAX_SAME_PARTIES} parties in this country.")
			return
		w = tk.Toplevel(self.root)
		w.title("New party")
		w.transient(self.root)
		w.resizable(False, False)
		fr = ttk.Frame(w, padding=10)
		fr.pack(fill="both", expand=True)
		sv, nv, pv = tk.StringVar(), tk.StringVar(), tk.StringVar(value="0")
		ttk.Label(fr, text="Sub-ideology (democratic):").grid(row=0, column=0, sticky="w")
		box = ttk.Combobox(fr, textvariable=sv, values=list(labels), state="readonly", width=44)
		box.grid(row=0, column=1, sticky="we", pady=2)
		ttk.Label(fr, text="Party name:").grid(row=1, column=0, sticky="w")
		ttk.Entry(fr, textvariable=nv, width=46).grid(row=1, column=1, sticky="we", pady=2)
		ttk.Label(fr, text="Popularity %:").grid(row=2, column=0, sticky="w")
		ttk.Spinbox(fr, textvariable=pv, from_=0, to=100, width=8).grid(row=2, column=1, sticky="w", pady=2)
		box.bind("<<ComboboxSelected>>", lambda ev: nv.get() or nv.set(d.label(labels[sv.get()], labels[sv.get()])))

		def ok():
			sub = labels.get(sv.get())
			tok = self._free_token(sub) if sub else None
			if not tok:
				return
			p.order.append(tok)
			try:
				p.pop[tok] = max(0.0, min(100.0, float(pv.get() or 0)))
			except ValueError:
				p.pop[tok] = 0.0
			self.party_names[tok] = nv.get().strip() or d.label(tok, tok)
			w.destroy()
			self._party_sel = None
			self._party_tree(select=tok)
			self.set_status(f"Party {self.party_names[tok]} added: set its leader / government and Save parties.")
		bf = ttk.Frame(fr)
		bf.grid(row=3, column=0, columnspan=2, sticky="e", pady=(8, 0))
		ttk.Button(bf, text="Add", command=ok).pack(side="left")
		ttk.Button(bf, text="Cancel", command=w.destroy).pack(side="left", padx=4)

	def remove_party(self):
		tok = self._party_sel
		p = self.party_model
		if not tok or p is None or tok not in p.order:
			return
		p.order.remove(tok)
		for dct in (p.pop, p.leader, p.bloc):
			dct.pop(tok, None)
		for m in p.order:
			if p.bloc.get(m) == tok:
				del p.bloc[m]
		p.coalition = [x for x in p.coalition if x != tok]
		p.banned = [x for x in p.banned if x != tok]
		p.confidence = [x for x in p.confidence if x != tok]
		self._leave_coalition(tok)
		p.coal_name.pop(tok, None)
		if p.ruling == tok:
			p.ruling = None
		self._party_sel = None
		self._party_tree()
		self.set_status(f"Removed {self.party_names.get(tok, tok)} from the list: Save parties to write it.")

	def save_parties(self):
		d, tag = self.data, self.selected
		p = self.party_model
		if not tag or p is None:
			return
		self._apply_party_form(redraw=False)
		c = d.countries[tag]
		if not c.history:
			messagebox.showinfo(APP_NAME, "It has no history file to write its parties into (make one on the Overview tab).")
			return
		done = []
		new_subs = [t for t in p.order if t not in d.party_registry]
		if new_subs:
			self.register_party_subs(new_subs)
			done.append("registered " + ", ".join(new_subs))
		for t in p.order:
			if self.party_names.get(t) and self.party_names[t] != d.party_name(tag, t):
				self.set_loc_in(f"{tag}_party_{t}", self.party_names[t], cd.F_PARTY_LOC)
				done.append("names")
		# coalition names: <TAG>_coalition_<token>, used through rr_coalition_name@<leading party> = <token>
		for lead in [x for x in [p.ruling] + p.coalitions if x]:
			name = (self.coal_names.get(lead) or "").strip()
			if not name:
				p.coal_name.pop(lead, None)
				continue
			src = p.coal_name.setdefault(lead, lead)
			if d.label(f"{tag}_coalition_{src}") != name:
				self.set_loc_in(f"{tag}_coalition_{src}", name, cd.F_PARTY_LOC)
				done.append("coalition names")
		p.coal_name = {k: v for k, v in p.coal_name.items() if k == p.ruling or k in p.coalitions}
		old = c.parties or cd.Parties()
		if not p.same(old):
			rel = c.history
			tf = TextFile(d.path(rel))
			lines = list(tf.lines)
			top = parse("\n".join(lines))
			found = cd.party_lines(top)
			recruited = {e.value for e in top if e.key == "recruit_character" and not e.block}
			recruit = [x for x in dict.fromkeys(p.leader.values()) if x not in recruited]
			block = cd.party_block(tag, p, recruit)
			if found:
				first, last = min(e.first for e in found), max(e.last for e in found)
				drop = set()
				for e in found:
					drop |= set(range(e.first, e.last + 1))
				for i in range(first, last + 1):  # the blank lines and notes between them go too
					if not lines[i].strip() or lines[i].lstrip().startswith("#"):
						drop.add(i)
				header = any("### Parties" in lines[i] for i in range(max(0, first - 12), first))
				if header:
					block = block[1:]
					while block and not block[0].strip():
						block = block[1:]
				new = []
				for i, l in enumerate(lines):
					if i == first:
						new += block
					if i not in drop:
						new.append(l)
			else:
				new = lines + [""] + block
			self.write_lines(rel, None, None, new)
			self.reload_file(rel)
			done.append("parties")
		if self.party_color_changes:
			for t, rgb in self.party_color_changes.items():
				if t in d.subs:
					self.edit_type_block(t, rgb=rgb)
			d.party_colors.update(self.party_color_changes)
			self.make_party_sprites()
			d._load_ideologies()
			done.append("colours (+ pie / list sprites)")
		self.fill_parties()
		self.set_status(f"Saved {tag}'s parties: {', '.join(dict.fromkeys(done))}." if done else "Nothing changed.")

	def register_party_subs(self, subs):
		"""As RR_party_tokens.txt says: a sub-ideology becomes a party token in rr_party_registry_setup, as a dummy idea
		in RR_party_tokens.txt and a synchronized token; then the sprites get its frame."""
		d = self.data
		for rel, rx, line in ((cd.F_PARTY_EFFECTS, r"global\.(?:rr_party_registry|rr_dem_subideologies)\s*=\s*token:", "add_to_array = {{ global.rr_party_registry = token:{t} }}"),
							  (cd.F_PARTY_IDEAS, r"^\s*\w+\s*=\s*\{\s*allowed\s*=", "{t} = {{ allowed = {{ always = no }} }}"),
							  (cd.F_PARTY_TOKENS, r"^\s*[a-z]\w*\s*$", "{t}")):
			if not os.path.exists(d.path(rel)):
				continue
			lines = list(TextFile(d.path(rel)).lines)
			hits = [i for i, l in enumerate(lines) if re.search(rx, strip_comment(l))]
			at = hits[-1] if hits else len(lines) - 1
			indent = re.match(r"\s*", lines[at]).group(0) if hits else ""
			lines[at + 1:at + 1] = [indent + line.format(t=t) for t in subs]
			self.write_lines(rel, None, None, lines)
		# a 2nd / 3rd party of a communist / non-aligned / fascist slot: into its ideology's group array too
		grouped = defaultdict(list)
		for t in subs:
			main = next((m for m in cd.PARTY_GROUPS if d.party_base(t) in d.ideologies.get(m, [])), None)
			if main:
				grouped[main].append(t)
		if grouped and os.path.exists(d.path(cd.F_PARTY_EFFECTS)):
			lines = list(TextFile(d.path(cd.F_PARTY_EFFECTS)).lines)
			for main, toks in grouped.items():
				hits = [i for i, l in enumerate(lines) if re.search(r"global\.rr_party_group_%s\s*=\s*token:" % main, strip_comment(l))]
				if hits:
					indent = re.match(r"\s*", lines[hits[-1]]).group(0)
					lines[hits[-1] + 1:hits[-1] + 1] = [f"{indent}add_to_array = {{ global.rr_party_group_{main} = token:{t} }}" for t in toks]
			self.write_lines(cd.F_PARTY_EFFECTS, None, None, lines)
		# a 2nd / 3rd party of a slot takes office as that slot's sub-ideology (rr_party_take_office)
		variants = [t for t in subs if d.party_base(t) != t]
		if variants and os.path.exists(d.path(cd.F_PARTY_EFFECTS)):
			lines = list(TextFile(d.path(cd.F_PARTY_EFFECTS)).lines)
			hits = [i for i, l in enumerate(lines) if re.search(r"global\.rr_party_base@", strip_comment(l))]
			if hits:
				indent = re.match(r"\s*", lines[hits[-1]]).group(0)
				lines[hits[-1] + 1:hits[-1] + 1] = [f"{indent}set_variable = {{ global.rr_party_base@token:{t} = token:{d.party_base(t)} }}" for t in variants]
				self.write_lines(cd.F_PARTY_EFFECTS, None, None, lines)
		for t in subs:
			base = d.party_base(t)
			if base != t and t not in d.loc:  # the tooltip's "Ideology:" line reads the token's name
				self.set_loc_in(t, f"${base}$", cd.F_PARTY_LOC)
		colours = {t: tuple(d.party_rgb(t)) for t in subs}
		d._load_party_system()
		d.party_colors.update({t: colours[t] for t in subs if t not in d.party_colors})
		self.make_party_sprites()

	def _set_party_frames(self, n):
		"""noOfFrames of the pie slice / colour sprites in RR_parties_ui.gfx (64, or 128 once more parties need it)."""
		d = self.data
		if not os.path.exists(d.path(cd.F_PARTY_GFX)):
			return
		lines = list(TextFile(d.path(cd.F_PARTY_GFX)).lines)
		changed = False
		for i, l in enumerate(lines):
			if re.search(r'name\s*=\s*"(GFX_rr_party_pie_slice|GFX_rr_party_colors)"', l):
				for k in range(i, min(i + 6, len(lines))):
					m = re.search(r"noOfFrames\s*=\s*(\d+)", lines[k])
					if m:
						if int(m.group(1)) != n:
							lines[k] = re.sub(r"noOfFrames\s*=\s*\d+", f"noOfFrames = {n}", lines[k])
							changed = True
						break
		if changed:
			self.write_lines(cd.F_PARTY_GFX, None, None, lines)

	def make_party_sprites(self):
		"""The pie slice and colour swatch strips, as tools/party_gfx/make_party_gfx.py makes them: frame 1 empty,
		frame k + 2 the k-th registered sub-ideology. subs.json gets the colours."""
		from PIL import ImageDraw
		import math as _m
		d = self.data
		reg = d.party_registry
		N = len(reg) + 1
		if N * cd.PARTY_SLICE > 16384:
			messagebox.showerror(APP_NAME, f"{len(reg)} party slots don't fit in one texture ({N} x {cd.PARTY_SLICE} px > 16384).")
			return
		self._set_party_frames(N)
		frames = [None] + [tuple(d.party_rgb(t)) for t in reg]
		S, SS = cd.PARTY_SLICE, 8
		big = S * SS
		pie = Image.new("RGBA", (S * N, S), (0, 0, 0, 0))
		for k, rgb in enumerate(frames):
			if rgb is None:
				continue
			im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
			dr = ImageDraw.Draw(im)
			cx = cy = rad = big / 2
			pts = [(cx, cy)]
			for i in range(21):
				a = _m.radians(-0.25 + (4.05 + 0.25) * i / 20)
				pts.append((cx - rad * _m.sin(a), cy + rad * _m.cos(a)))
			dr.polygon(pts, fill=rgb + (255,))
			pie.paste(im.resize((S, S), Image.LANCZOS), (k * S, 0))
		sw = Image.new("RGBA", (13 * N, 13), (0, 0, 0, 0))
		dr = ImageDraw.Draw(sw)
		for k, rgb in enumerate(frames):
			if rgb is not None:
				dr.rectangle([k * 13, 0, k * 13 + 12, 12], fill=rgb + (255,))
		for rel, img in ((cd.F_PARTY_PIE, pie), (cd.F_PARTY_SWATCH, sw)):
			path = d.mod_path(rel)
			self.check_in_mod(path)
			if os.path.exists(path):
				self.backup(rel)
			self.touched(rel)
			os.makedirs(os.path.dirname(path), exist_ok=True)
			img.save(path, "DDS")
		path = d.mod_path(cd.F_PARTY_SUBS)
		if os.path.isdir(os.path.dirname(path)):
			if os.path.exists(path):
				self.backup(cd.F_PARTY_SUBS)
			self.touched(cd.F_PARTY_SUBS)
			json.dump({"subs": reg, "colors": {t: list(d.party_rgb(t)) for t in reg}}, open(path, "w"), indent=1)

	# ---------- Leaders ----------
	# ---------- Generics ----------
	def _build_generics(self):
		f = self.generics_tab = ttk.Frame(self.tabs, padding=4)
		self.tabs.add(f, text="Generics")
		self.gen_source = ttk.Label(f, text="", font=("Segoe UI", 9, "bold"), wraplength=440, justify="left")
		self.gen_source.pack(anchor="w")
		self.gen_note = ttk.Label(f, text="", foreground="#666", wraplength=440, justify="left")
		self.gen_note.pack(anchor="w", pady=(0, 2))
		rf = ttk.Frame(f)
		rf.pack(fill="x", pady=(0, 4))
		ttk.Button(rf, text="Open the rework list", style="Small.TButton", command=self.open_rework_file).pack(side="left")
		self.rework_label = tk.Label(rf, text="", fg=REWORK_COLOUR, font=("Segoe UI", 8), wraplength=320, justify="left")
		self.rework_label.pack(side="left", padx=6)
		self._gen_cells = {}
		self.gen_scroll = ScrollFrame(f)
		self.gen_scroll.pack(fill="both", expand=True)
		self._gen_photos = []
		self._gen_cache = {}
		self._generics_for = None
		self.tabs.bind("<<NotebookTabChanged>>", lambda ev: self.tabs.select() == str(self.generics_tab)
					   and self._generics_for != self.selected and self.fill_generics(), add="+")

	def fill_generics(self):
		"""Its generic portraits (own block, or its continent's), large with the small one (sprite_small) next to it."""
		d, tag = self.data, self.selected
		if not tag:
			return
		self._generics_for = tag
		body = self.gen_scroll.inner
		for w in body.winfo_children():
			w.destroy()
		self._gen_cells = {}
		self._gen_photos = []
		kind, key = d.generic_source(tag)
		items = d.generics_of(tag)
		if kind == "own":
			files = sorted(d.generic_files.get(key, ()))
			self.gen_source.config(text=f"Its own generics: {key}" + (" (its cosmetic tag)" if key != tag else ""), foreground="#1b6a1b")
			self.gen_note.config(text="From " + ", ".join(files))
		elif kind == "continent":
			same = sum(1 for t in d.countries if d.generic_source(t) == (kind, key))
			self.gen_source.config(text=f"Shared: {d.label(key, key.replace('_', ' ').title())} (its capital's continent)", foreground="#8a5a00")
			self.gen_note.config(text=f"No block of its own in portraits/: it uses continent = {{ name = {key} }} like {same - 1} other "
									  f"countries. Add a '{tag} = {{ army = {{ male = {{ ... }} }} }}' block to give it its own.")
		else:
			self.gen_source.config(text="No generic portraits", foreground="#b00")
			self.gen_note.config(text=("Its continent (" + key + ") has no generics block either" if key else
									   "It has no capital / continent") + ": the game shows the unknown portrait.")
		if not items:
			return
		groups = {}
		for cat, detail, sprite in items:
			groups.setdefault((cat, detail), []).append(sprite)
		# Cells now, pictures a few at a time after (a continent can have hundreds): the tab shows at once.
		jobs = []
		for (cat, detail), sprites in groups.items():
			sec = Section(body, f"{cat.title()}" + (f" - {detail}" if detail else "") + f" ({len(sprites)})")
			sec.pack(fill="x")
			g = sec.body
			for i, sprite in enumerate(sprites):
				cell = tk.Frame(g, padx=2, pady=2, highlightthickness=2)
				cell.grid(row=i // 3, column=i % 3, sticky="n", padx=1, pady=1)
				pics = tk.Frame(cell)
				pics.pack()
				for size, name, box in (("large", sprite, (66, 90)), ("small", sprite + "_small", (40, 54))):
					if size == "small" and not d.needs_small(cat, sprite):
						continue  # political / operative / scientist portraits have no small one
					lab = tk.Label(pics, text="...", fg="#999", relief="groove", width=5 if size == "small" else 8,
								   height=3 if size == "small" else 5, font=("Segoe UI", 7))
					lab.pack(side="left", anchor="s", padx=1)
					jobs.append((lab, size, name, box))
				name_lab = tk.Label(cell, text="", font=("Segoe UI", 7), wraplength=125)
				name_lab.pack()
				used = (f"{key} " if kind == "own" else f"continent {key} ") + f"({cat}" + (f" / {detail})" if detail else ")")
				self._gen_cells.setdefault(sprite, []).append((cell, name_lab))
				self._show_rework(sprite)
				for w in [cell, pics, name_lab] + list(pics.winfo_children()):
					w.bind("<Button-3>", lambda ev, sp=sprite, u=used: self._generic_menu(ev, sp, u))
		self._update_rework_label()
		self._gen_missing = 0
		self._gen_base_note = self.gen_note.cget("text")
		if getattr(self, "_gen_job", None):
			self.root.after_cancel(self._gen_job)
		self._gen_job = self.root.after(1, lambda: self._load_generic_pictures(tag, jobs))

	# ---------- generics marked for rework (generics_to_rework.txt next to the exe) ----------
	def rework_marks(self):
		return self.rework.get(os.path.basename(os.path.normpath(self.mod_root)), {})

	def _generic_menu(self, ev, sprite, used):
		menu = tk.Menu(self.root, tearoff=0)
		menu.add_command(label=sprite, state="disabled")
		self.rework_menu_items(menu, sprite, used, "generic")
		menu.add_separator()
		menu.add_command(label="Copy the sprite name", command=lambda: (self.root.clipboard_clear(), self.root.clipboard_append(sprite)))
		path = self.data.portrait_path(sprite)
		if path:
			menu.add_command(label="Open the picture", command=lambda: self.open_path(path))
		menu.tk_popup(ev.x_root, ev.y_root)

	def rework_menu_items(self, menu, sprite, used, kind):
		"""Mark for rework: one of the categories (ticked = its category now), or not marked."""
		cur = self.rework_marks().get(sprite, (None,))[0]
		var = tk.StringVar(value=cur or "")
		self._rework_var = var  # kept alive while the menu is open
		sub = tk.Menu(menu, tearoff=0)
		for cat, colour in REWORK_CATS.items():
			sub.add_radiobutton(label=cat, variable=var, value=cat, foreground=colour,
								command=lambda c=cat: self.mark_rework(sprite, used, c, kind, note=self.ask_rework_note(sprite, c)))
		sub.add_separator()
		sub.add_radiobutton(label="Not marked", variable=var, value="", command=lambda: self.mark_rework(sprite, used, None, kind))
		menu.add_cascade(label="Mark for rework" + (f"  (now: {cur})" if cur else ""), menu=sub)
		if cur:
			note = self.rework_note(sprite)
			menu.add_command(label="✎ Rework note..." + (f"  ({note[:40]}{'...' if len(note) > 40 else ''})" if note else ""),
							 command=lambda: self.mark_rework(sprite, used, cur, kind, note=self.ask_rework_note(sprite, cur)))

	def rework_note(self, sprite):
		m = self.rework_marks().get(sprite)
		return (m[4] if m and len(m) > 4 else "") or ""

	def ask_rework_note(self, sprite, cat):
		"""What's wrong with it (optional): the note goes with the mark to the To Do's Art Reviews and the GFX tab.
		None (Cancel) keeps the note it has."""
		return simpledialog.askstring("Rework note", f"{sprite.removeprefix('GFX_')}: {cat}\n\nWhat's wrong with it? (optional - "
									  "e.g. \"the face is blurry\", \"wrong uniform for 1936\")",
									  initialvalue=self.rework_note(sprite), parent=self.root)

	def mark_rework(self, sprite, used, cat, kind, note=None):
		"""cat: a REWORK_CATS category, or None to unmark. kind: generic / portrait (a leader's). note: what's wrong
		(None keeps the one it has)."""
		mod = os.path.basename(os.path.normpath(self.mod_root))
		self.rework = load_rework()  # someone (or another window) may have changed it
		marks = self.rework.setdefault(mod, {})
		if cat:
			old = marks.get(sprite)
			keep = (old[4] if old and len(old) > 4 else "") if note is None else note.strip()
			marks[sprite] = (cat, used, old[2] if old and old[0] == cat and note is not None else time.strftime("%Y-%m-%d"), kind, keep)
		else:
			marks.pop(sprite, None)
		try:
			save_rework(self.rework)
		except OSError as ex:
			messagebox.showerror(APP_NAME, f"Can't write {REWORK_FILE}:\n{ex}")
			return
		try:
			from master_activity import record
			record("Country Master", self.mod_root, action="portrait_marked" if cat else "portrait_unmarked", sprite=sprite,
				   state={"cat": cat, "used": used, "kind": "leader" if kind == "portrait" else "generic", "note": marks[sprite][4]} if cat else None)
		except ImportError:
			pass
		self._show_rework(sprite)
		self._update_rework_label()
		self._show_portrait_rework()
		self._mark_leader_rows()
		self.set_status(f"{sprite}: {cat or 'no longer marked for rework'}" + (f" - {marks[sprite][4]}" if cat and marks[sprite][4] else "") +
						f" ({os.path.basename(REWORK_FILE)}: "
						f"{len(marks)} marked in this mod).")
		if GAP_OPTIONS.get(self.gap_var.get(), "").startswith("rework:"):
			self.rebuild_tree()

	def _show_rework(self, sprite):
		m = self.rework_marks().get(sprite)
		for cell, name_lab in self._gen_cells.get(sprite, []):
			if not cell.winfo_exists():
				continue
			bg = cell.cget("bg")
			col = REWORK_CATS[m[0]] if m else bg
			cell.config(highlightbackground=col, highlightcolor=col)
			name_lab.config(text=(f"⚑ {m[0]}{' 📝' if len(m) > 4 and m[4] else ''}\n" if m else "") + sprite.removeprefix("GFX_"), fg=REWORK_CATS[m[0]] if m else "#555",
							font=("Segoe UI", 7, "bold" if m else "normal"))

	def _update_rework_label(self):
		marks = self.rework_marks()
		mine = sum(1 for sp in self._gen_cells if sp in marks)
		self.rework_label.config(text=(f"⚑ {mine} of these marked for rework; " if mine else "") +
								 f"{len(marks)} portraits marked in this mod (right-click a portrait to mark it)")

	def open_rework_file(self):
		if not os.path.exists(REWORK_FILE):
			save_rework(self.rework)
		self.open_path(REWORK_FILE)

	def _load_generic_pictures(self, tag, jobs):
		self._gen_job = None
		if self._generics_for != tag:
			return  # another country was picked meanwhile
		d = self.data
		t0 = time.time()
		while jobs and time.time() - t0 < 0.05:
			lab, size, name, box = jobs.pop(0)
			key = (name, box)
			if key not in self._gen_cache:  # pictures stay loaded: going back to a country is instant
				path = d.portrait_path(name)
				im = load_image(path, box) if path else None
				self._gen_cache[key] = ImageTk.PhotoImage(im) if im else None
			ph = self._gen_cache[key]
			if not lab.winfo_exists():
				continue
			if ph:
				lab.config(image=ph, text="", width=ph.width(), height=ph.height())
			else:
				self._gen_missing += 1
				lab.config(text=f"no\n{size}", fg="#b00")
		if jobs:
			self._gen_job = self.root.after(1, lambda: self._load_generic_pictures(tag, jobs))
		elif self._gen_missing:
			n = self._gen_missing
			self.gen_note.config(text=self._gen_base_note + f"  -  {n} picture{'s' if n != 1 else ''} missing (red).")

	def _build_leaders(self):
		f = self.leaders_tab = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(f, text="Characters")
		# Filters use rows and selectors rather than overflowing single-line button strips.
		qf = ttk.Frame(f)
		qf.pack(fill="x", pady=(0, 4))
		qf.columnconfigure(1, weight=1)
		ttk.Label(qf, text="Search").grid(row=0, column=0, padx=(0, 6))
		self.char_q = tk.StringVar()
		qe = ttk.Entry(qf, textvariable=self.char_q, width=12)
		qe.grid(row=0, column=1, sticky="ew")
		Tooltip(qe, "Search names, character IDs, ideologies and traits")
		self.char_q.trace_add("write", lambda *_: self.fill_leaders(keep=True))
		self.char_all = tk.BooleanVar(value=False)
		ttk.Checkbutton(qf, text="All countries", variable=self.char_all, command=lambda: self.fill_leaders(keep=True)).grid(row=0, column=2, padx=(6, 0))
		self.char_role = tk.StringVar(value="all")
		rf = self.char_role_row = ttk.Frame(f)
		rf.pack(fill="x", pady=(0, 4))
		ttk.Label(rf, text="Role").pack(side="left", padx=(0, 8))
		self.char_role_box = ttk.Combobox(rf, state="readonly", width=18)
		self.char_role_box.pack(side="left", fill="x", expand=True)
		self._char_role_keys = ["all"] + [key for key, _ in ROLE_GROUPS]
		self.char_role_box.bind("<<ComboboxSelected>>", self._character_role_changed)
		sf = ttk.Frame(f)
		sf.pack(fill="x", pady=(0, 4))
		ttk.Label(sf, text="Added later by").grid(row=0, column=0, sticky="w")
		saved = load_config().get("show_script_leaders", ["Focus", "Decision", "Event"])
		self.script_show = {}
		for col, (kind, text) in enumerate((("Focus", "Focuses"), ("Decision", "Decisions"), ("Event", "Events"))):
			v = self.script_show[kind] = tk.BooleanVar(value=kind in saved)
			ttk.Checkbutton(sf, text=text, variable=v, command=self._script_show_changed).grid(row=1, column=col, sticky="w", padx=(0, 8))
		self.script_count = ttk.Label(sf, text="")
		self.script_count.grid(row=2, column=0, columnspan=3, sticky="w")
		self.character_split = ttk.Panedwindow(f, orient="vertical")
		self.character_split.pack(fill="both", expand=True)
		top = ttk.Frame(self.character_split)
		self.character_split.add(top, weight=1)
		self.lead_tree = ttk.Treeview(top, columns=("roles", "ideology", "start"), height=9, selectmode="browse")
		self.lead_tree.tag_configure("rolegroup", font=("Segoe UI", 9, "bold"))
		for col, text, w in (("#0", "Character", 190), ("roles", "Roles", 105), ("ideology", "Ideology", 125), ("start", "At start / by", 72)):
			self.lead_tree.heading(col, text=text)
			self.lead_tree.column(col, width=w, anchor="w" if col != "start" else "center")
		ys = ttk.Scrollbar(top, command=self.lead_tree.yview)
		self.lead_tree.config(yscrollcommand=ys.set)
		xs = ttk.Scrollbar(top, orient="horizontal", command=self.lead_tree.xview)
		self.lead_tree.configure(xscrollcommand=xs.set)
		self.lead_tree.grid(row=0, column=0, sticky="nsew")
		ys.grid(row=0, column=1, sticky="ns")
		xs.grid(row=1, column=0, sticky="ew")
		top.columnconfigure(0, weight=1)
		top.rowconfigure(0, weight=1)
		self.lead_tree.bind("<<TreeviewSelect>>", lambda ev: self.character_picked())
		self.lead_tree.tag_configure("noport", foreground="#b00")  # no large portrait
		for i, colour in enumerate(REWORK_CATS.values()):
			self.lead_tree.tag_configure(f"rw_{i}", foreground=colour)  # a portrait marked for rework
		self.lead_tree.bind("<Button-3>", self._lead_menu)
		self.lead_tree.tag_configure("script", foreground="#2b5797")  # added later by a focus / decision / event
		editor_host = ttk.Frame(self.character_split)
		self.character_split.add(editor_host, weight=1)
		editor_nav = ttk.Frame(editor_host)
		editor_nav.pack(fill="x", pady=(4, 3))
		ttk.Label(editor_nav, text="Edit").pack(side="left", padx=(0, 8))
		self.character_page = SafeCombobox(editor_nav, state="readonly", values=("Character", "Dual leaders", "Script"), width=14)
		self.character_page.pack(side="left", fill="x", expand=True)
		editor = self.character_editor = PageStack(editor_host)
		editor.pack(fill="both", expand=True)
		self.character_page.current(0)
		self.character_page.bind("<<ComboboxSelected>>", lambda e: editor.select(self.character_page.current()))
		editor.bind("<<NotebookTabChanged>>", lambda e: self.character_page.current(editor.index("current")), add="+")
		details = ttk.Frame(editor)
		editor.add(details, text="Character")
		mid = ttk.Frame(details, padding=4)
		mid.pack(fill="x")
		pf = ttk.Frame(mid)
		pf.pack(side="left", anchor="n")
		self.portrait = tk.Label(pf, text="", width=16, height=8, relief="groove")
		self.portrait.pack()
		# Large / small (units, doctrines): the arrow on the picture switches between them.
		self.portrait_flip = tk.Button(self.portrait, text="▶", font=("Segoe UI", 8, "bold"), padx=3, pady=0, bd=1,
									   cursor="hand2", command=lambda: self.flip_portrait(1))
		self.portrait_kind = ttk.Label(pf, text="", foreground="#555", font=("Segoe UI", 8))
		self.portrait_kind.pack()
		self.portrait_rework = tk.Label(pf, text="", font=("Segoe UI", 8, "bold"))
		self.portrait_rework.pack()
		self.portrait.config(highlightthickness=3)
		self.portrait.bind("<Button-3>", self._leader_portrait_menu)
		self.portrait_slots, self.portrait_i = [], 0
		form = ttk.Frame(mid)
		form.pack(side="left", anchor="n", fill="x", expand=True, padx=(8, 0))
		self.ch_vars = {k: tk.StringVar() for k in ("name", "ideology", "expire", "traits")}
		for row, (key, label) in enumerate((("name", "Name"), ("ideology", "Leader ideology"), ("expire", "Expires"), ("traits", "Leader traits"))):
			ttk.Label(form, text=label).grid(row=row * 2, column=0, sticky="w")
			if key == "ideology":
				widget = self.ideo_box = SafeCombobox(form, complete=True, textvariable=self.ch_vars[key], width=12)
			else:
				widget = ttk.Entry(form, textvariable=self.ch_vars[key], width=12)
			widget.grid(row=row * 2 + 1, column=0, sticky="ew", pady=(0, 4))
		form.columnconfigure(0, weight=1)
		self.recruit_var = tk.BooleanVar()
		self.recruit_check = ttk.Checkbutton(form, text="Recruited at game start", variable=self.recruit_var)
		self.recruit_check.grid(row=8, column=0, sticky="w", pady=(2, 0))
		bf = ttk.Frame(details, padding=(4, 0, 4, 4))
		bf.pack(fill="x")
		for col, (text, command) in enumerate((("Save character", self.save_character), ("New character...", self.new_character))):
			bf.columnconfigure(col, weight=1, uniform="actions")
			ttk.Button(bf, text=text, width=1, command=command).grid(row=0, column=col, sticky="ew", padx=(0, 4) if col == 0 else (0, 0))
		# Dual leader (Globus's dual leader system): any character, one per government.
		dual_page = ScrollFrame(editor)
		editor.add(dual_page, text="Dual leaders")
		dl = ttk.Frame(dual_page.inner, padding=4)
		dl.pack(fill="x")
		self.dual_vars, self.dual_boxes = {}, {}
		for row, (g, _, label) in enumerate(cd.DUAL_GOVS):
			ttk.Label(dl, text=f"{label}:").grid(row=row, column=0, sticky="w", padx=(0, 4))
			v = self.dual_vars[g] = tk.StringVar()
			box = self.dual_boxes[g] = SafeCombobox(dl, complete=True, textvariable=v, width=12)
			box.grid(row=row, column=1, sticky="we", pady=1)
			box.bind("<KeyRelease>", lambda ev, g=g: self._dual_filter(g), add="+")
			box.bind("<<ComboboxSelected>>", lambda ev: self._dual_note())
			ttk.Button(dl, text="◀ Use", width=5, command=lambda g=g: self._dual_from_selection(g)).grid(
				row=row, column=2, sticky="w", padx=2)
		dl.columnconfigure(1, weight=1)
		dbf = ttk.Frame(dl)
		dbf.grid(row=len(cd.DUAL_GOVS), column=0, columnspan=3, sticky="we", pady=(3, 0))
		ttk.Button(dbf, text="Save dual leaders", command=self.save_dual_leaders).pack(side="left")
		self.dual_note = ttk.Label(dl, text="", foreground="#777", wraplength=420, justify="left")
		self.dual_note.grid(row=len(cd.DUAL_GOVS) + 1, column=0, columnspan=3, sticky="w")
		raw_page = ttk.Frame(editor, padding=4)
		editor.add(raw_page, text="Script")
		self.char_raw = RawEditor(raw_page, self, height=8, on_saved=lambda: self.fill_leaders(keep=True))
		self.char_raw.pack(fill="both", expand=True)

	def _character_role_changed(self, event=None):
		self.char_role.set(self._char_role_keys[self.char_role_box.current()])
		self.fill_leaders(keep=True)

	def role_of(self, ch):
		"""The ROLE_GROUPS key a character is listed under (its first role)."""
		if ch is None:
			return "missing"
		return next((k for k, _ in ROLE_GROUPS if k in (ch.roles or [])), "other")

	def char_words(self, cid, ch):
		"""What 🔍 matches: its name, id, roles, leader ideologies and every trait."""
		if ch is None:
			return cid.lower()
		d = self.data
		traits = []
		for e in (ch.entry.value if getattr(ch.entry, "block", False) else []):
			if e.block:
				for t in e.value:
					if t.key == "traits" and t.block:
						traits += [str(v) for v in t.values()]
		ideos = [r[0] or "" for r in ch.leaders()]
		return " ".join([d.label(ch.name_key, cid), cid, " ".join(ch.roles), " ".join(ideos), " ".join(d.label(i, i) for i in ideos if i),
						 " ".join(traits)]).lower()

	def char_tag(self, cid):
		"""The country a character belongs to: whose history recruits it, else its TAG_ prefix, else its own tag."""
		if not hasattr(self, "_char_tags") or self._char_tags[0] is not self.data:
			own = {}
			for tag, c in self.data.countries.items():
				for x in c.characters:
					own.setdefault(x, tag)
			self._char_tags = (self.data, own)
		ch = self.data.characters.get(cid)
		return self._char_tags[1].get(cid) or getattr(ch, "tag", None) or (cid[:3] if cid[:3] in self.data.countries else "?")

	def fill_leaders(self, keep=False):
		"""👥 Characters: the country's characters (or, searching with All countries, everyone's that match), under
		their role, with the ones its focuses / decisions / events add later in blue."""
		d, tag = self.data, self.selected
		words = self.char_q.get().lower().split()
		everyone = self.char_all.get() and bool(words)
		if not tag and not everyone:  # (searching every country works with no country picked)
			return
		t = self.lead_tree
		sel = t.selection()
		closed = {g for g in t.get_children() if g.startswith("role:") and not t.item(g, "open")}
		t.delete(*t.get_children())
		c = d.countries.get(tag)
		subs = sorted(d.sub_ideology)
		self.ideo_box.set_completion_values(subs)
		rows = []  # (cid, character or None, "At start / by", extra tags)
		if everyone:
			for cid, ch in d.characters.items():
				rows.append((cid, ch, self.char_tag(cid), ()))
		else:
			ids = list(c.characters) + sorted(cid for cid in d.characters if cid.startswith(tag + "_") and cid not in c.characters)
			rows = [(cid, d.characters.get(cid), "yes" if cid in c.characters else "", ()) for cid in ids]
			# Leaders its national focuses / decisions / events add later (ticked kinds), in blue.
			shown = {k for k, v in self.script_show.items() if v.get()}
			recs = d.script_leaders.get(tag, [])
			have = {r[0]: i for i, r in enumerate(rows)}
			later = 0
			for r in recs:
				cid = r.get("char_id")
				if r["kind"] not in shown or not cid:
					continue
				word = {"Focus": "focus", "Decision": "decision", "Event": "event"}[r["kind"]]
				if cid in have:  # already listed (recruited or a TAG_ character): say what adds it
					i = have[cid]
					if not rows[i][2]:
						rows[i] = (rows[i][0], rows[i][1], word, rows[i][3])
					continue
				later += 1
				have[cid] = len(rows)
				rows.append((cid, d.characters.get(cid), word, ("script",)))
			total = len([r for r in recs if r.get("char_id")])
			self.script_count.config(text=f"{later} added later" + (f" (of {total})" if later != total else "") if total else "none added later")
		if words:
			rows = [r for r in rows if all(w in self.char_words(r[0], r[1]) for w in words)]
		counts = {}
		for r in rows:
			counts[self.role_of(r[1])] = counts.get(self.role_of(r[1]), 0) + 1
		role = self.char_role.get()
		self.char_role_box.configure(values=[f"{'All roles' if key == 'all' else dict(ROLE_GROUPS)[key]} ({len(rows) if key == 'all' else counts.get(key, 0)})" for key in self._char_role_keys])
		self.char_role_box.current(self._char_role_keys.index(role))
		if role != "all":
			rows = [r for r in rows if self.role_of(r[1]) == role]
		if everyone and len(rows) > 300:
			rows = rows[:300]
		first = None
		for key, title in ROLE_GROUPS:
			group = [r for r in rows if self.role_of(r[1]) == key]
			if not group:
				continue
			gid = "role:" + key
			t.insert("", "end", iid=gid, text=f"{title}  ({len(group)})", open=gid not in closed or bool(words), tags=("rolegroup",))
			for cid, ch, start, extra in sorted(group, key=lambda r: (r[2] not in ("yes", ""), d.label(r[1].name_key, r[0]).lower() if r[1] else r[0])):
				if t.exists(cid):
					continue
				name = d.label(ch.name_key, cid) if ch else f"{cid} (not defined!)"
				if everyone:
					name += f"  ({start})"
				values = (", ".join(ch.roles) if ch else "", " / ".join(x[0] or "?" for x in ch.leaders()) if ch else "", "" if everyone else start)
				t.insert(gid, "end", iid=cid, text=name, values=values,
						 tags=tuple(extra) + (() if ch is not None and d.has_large_portrait(ch) else ("noport",)))
				first = first or cid
		self._mark_leader_rows()
		self.fill_dual_leaders()
		want = getattr(self, "_want_char", None)  # (a character found under 🔍 All countries: picked once its country shows)
		if want and t.exists(want):  # (kept for a moment: switching country fills the list more than once)
			t.item(t.parent(want), open=True)
			t.selection_set(want)
			t.see(want)
		elif keep and sel and t.exists(sel[0]):
			t.selection_set(sel[0])
			t.see(sel[0])
		elif first and not everyone:  # (searching every country: nothing picked until you pick one - picking moves country)
			t.selection_set(first)
		elif not everyone:
			self.char_raw.show(None)

	def character_picked(self):
		"""A role row only opens / closes (the form keeps its character); a character found in another country (🔍 All
		countries) takes you to that country with it picked."""
		t = self.lead_tree
		sel = t.selection()
		if not sel:
			return
		if sel[0].startswith("role:"):
			t.item(sel[0], open=not t.item(sel[0], "open"))
			prev = getattr(self, "_char_picked", None)
			if prev and t.exists(prev):
				t.selection_set(prev)
			else:
				t.selection_remove(sel[0])
			return
		self._char_picked = sel[0]
		if self.char_all.get() and self.char_q.get().strip():
			tag = self.char_tag(sel[0])
			if tag in self.data.countries and tag != self.selected:
				self._want_char = sel[0]
				self.root.after(2500, lambda: setattr(self, "_want_char", None))
				self.char_all.set(False)
				self.char_q.set("")
				self.select(tag)
				self.tabs.select(self.leaders_tab)
				self.fill_leaders(keep=True)
				return
		self.show_character()

	# ---------- Dual leaders ----------
	def _dual_label(self, cid):
		d = self.data
		ch = d.characters.get(cid)
		return f"{d.label(ch.name_key, cid)} ({cid})" if ch else cid

	def fill_dual_leaders(self):
		"""The dual leader boxes: the country's own characters first, then every other character of the mod."""
		d, tag = self.data, self.selected
		if not tag or not hasattr(self, "dual_boxes"):
			return
		c = d.countries[tag]
		own = list(c.characters) + sorted(x for x in d.characters if x.startswith(tag + "_") and x not in c.characters)
		rest = sorted((x for x in d.characters if x not in set(own) and not getattr(d.characters[x], "legacy", False)),
					  key=lambda x: self._dual_label(x).lower())
		self._dual_choices = {self._dual_label(x): x for x in own + rest if x in d.characters}
		values = ["(none)"] + list(self._dual_choices)
		for g, box in self.dual_boxes.items():
			box.set_completion_values(values)
			cur = c.dual.get(g)
			self.dual_vars[g].set(self._dual_label(cur) if cur else "(none)")
		self._dual_loaded = dict(c.dual)
		self._dual_note()

	def _dual_filter(self, g):
		"""Typing in a box narrows its list to the characters whose name or id has the text."""
		text = self.dual_vars[g].get().strip().lower()
		all_values = ["(none)"] + list(getattr(self, "_dual_choices", {}))
		self.dual_boxes[g].config(values=[v for v in all_values if text in v.lower()] if text else all_values)

	def _dual_from_selection(self, g):
		sel = self.lead_tree.selection()
		if sel and sel[0] in self.data.characters:
			self.dual_vars[g].set(self._dual_label(sel[0]))

	def _dual_chosen(self):
		"""{gov: character id} as the boxes are now (a typed id counts too)."""
		out = {}
		for g, v in self.dual_vars.items():
			text = v.get().strip()
			if not text or text == "(none)":
				continue
			cid = getattr(self, "_dual_choices", {}).get(text)
			if not cid:
				m = re.search(r"\((\w+)\)\s*$", text)
				cid = m.group(1) if m else text
			out[g] = cid
		return out

	def _dual_problems(self, cid):
		"""What a character still needs to work as a dual leader (Save fixes them)."""
		d = self.data
		ch = d.characters.get(cid)
		out = []
		if ch is None:
			return ["no such character"]
		if not self._sprite_defined(f"GFX_{cid}"):
			out.append(f"no GFX_{cid} sprite")
		if cid not in d.loc:
			out.append(f"no {cid} name key")
		if cid not in self._synced_tokens():
			out.append("not a synchronized token")
		return out

	def _dual_note(self):
		tag = self.selected
		if not tag:
			return
		chosen = self._dual_chosen()
		bits = []
		for g, _, label in cd.DUAL_GOVS:
			if g in chosen:
				p = self._dual_problems(chosen[g])
				bits.append(f"{label}: {chosen[g]}" + (f" ({', '.join(p)} - Save adds it)" if p and p != ["no such character"] else
														" (no such character!)" if p else ""))
		self.dual_note.config(text=("; ".join(bits) if bits else "No dual leader. Pick a character for any government and Save.")
							  + "  Countries without one for their government show none.")

	def _sprite_defined(self, name):
		"""A spriteType of that name in interface/*.gfx (not commented out)."""
		if not hasattr(self, "_sprite_names"):
			names = set()
			for f in self.data._files("interface", "*.gfx"):
				try:
					text = re.sub(r"#[^\n]*", "", read_text(f))
				except OSError:
					continue
				names.update(n.lower() for n in re.findall(r'\bname\s*=\s*"?([\w.\-]+)"?', text))
			self._sprite_names = names
		return name.lower() in self._sprite_names

	def _synced_tokens(self):
		if not hasattr(self, "_tokens_cache"):
			toks = set()
			for f in self.data._files(cd.D_TOKENS, "*.txt"):
				try:
					toks.update(l.split("#")[0].strip() for l in read_text(f).splitlines())
				except OSError:
					pass
			self._tokens_cache = toks
		return self._tokens_cache

	def save_dual_leaders(self):
		"""Writes set_variable = { dual_leader_<gov> = token:<id> } into the history and makes sure each character
		works as one: its token is synchronized, GFX_<id> exists (an alias of its large portrait in dual_leader.gfx)
		and <id> has a name (an alias of its name key)."""
		d, tag = self.data, self.selected
		if not tag:
			return
		c = d.countries[tag]
		chosen = self._dual_chosen()
		bad = [cid for cid in chosen.values() if cid not in d.characters]
		if bad:
			messagebox.showerror(APP_NAME, "Not a character of the mod: " + ", ".join(bad))
			return
		if not c.history:
			self.make_history(tag)
			c = d.countries[tag]
		done = []
		if chosen != cd.read_dual(c.hist):
			rel = c.history
			lines = list(TextFile(d.path(rel)).lines)
			found = cd.dual_lines(c.hist)
			new = [f"set_variable = {{ dual_leader_{g} = token:{chosen[g]} }}" for g, _, _ in cd.DUAL_GOVS if g in chosen]
			if found:
				at = min(e.first for e in found)
				drop = set()
				for e in found:
					drop |= set(range(e.first, e.last + 1))
				out = []
				for i, l in enumerate(lines):
					if i == at:
						out += new
					if i not in drop:
						out.append(l)
			else:
				last = max((e.last for e in c.hist if e.key == "recruit_character" and not e.block), default=None)
				if last is None:
					out = lines + ["", "# Dual leaders (dual_leader_scripted_loc.txt) # Country Master"] + new
				else:
					out = lines[:last + 1] + ["", "# Dual leaders (dual_leader_scripted_loc.txt) # Country Master"] + new + lines[last + 1:]
			self.write_lines(rel, None, None, out)
			self.reload_file(rel)
			done.append("history")
		for cid in dict.fromkeys(chosen.values()):
			done += self._make_dual_ready(cid)
		self.fill_dual_leaders()
		self.set_status(f"Saved {tag}'s dual leaders: {', '.join(dict.fromkeys(done))}." if done else "Nothing changed.")

	def _make_dual_ready(self, cid):
		"""The token, sprite alias and name alias a character needs to be shown as a dual leader."""
		d = self.data
		ch = d.characters[cid]
		done = []
		if cid not in self._synced_tokens():
			rel = cd.F_TOKENS
			lines = list(TextFile(d.path(rel)).lines)
			at = len(lines)
			while at > 0 and not lines[at - 1].strip():  # before the blank lines at the end
				at -= 1
			lines.insert(at, f" {cid}")
			self.write_lines(rel, None, None, lines)
			self._tokens_cache.add(cid)
			done.append(f"token {cid}")
		if not self._sprite_defined(f"GFX_{cid}"):
			large = next((v for typ, size, v in ch.portrait_slots if size == "large" and typ == "civilian"), None) or \
				next((v for typ, size, v in ch.portrait_slots if size == "large"), None)
			tex = None
			if large and large.startswith("GFX_"):
				d.sprite_texture(large)  # fills the sprite table
				tex = d._sprites.get(large) or d._sprites_lower.get(large.lower())
			elif large:
				tex = large
			if tex:
				rel = self.new_lines_file(cd.F_DUAL_GFX, "gfx")
				lines = list(TextFile(d.path(rel)).lines)
				end = max(i for i, l in enumerate(lines) if l.strip().startswith("}"))
				lines[end:end] = ["\t# Dual leader portrait of %s (its own sprite is %s) # Country Master" % (cid, large),
								  "\tspriteType = {", f'\t\tname = "GFX_{cid}"', f'\t\ttexturefile = "{tex}"', "\t}"]
				self.write_lines(rel, None, None, lines)
				self._sprite_names.add(f"gfx_{cid}".lower())
				done.append(f"GFX_{cid} (alias of {large})")
		if cid not in d.loc and ch.name_key in d.loc:
			self.set_loc_in(cid, f"${ch.name_key}$", cd.F_DUAL_LOC)
			done.append(f"name {cid}")
		return done

	def _script_show_changed(self):
		save_config(show_script_leaders=[k for k, v in self.script_show.items() if v.get()])
		self.fill_leaders(keep=True)

	def _lead_menu(self, ev):
		cid = self.lead_tree.identify_row(ev.y)
		ch = self.data.characters.get(cid) if cid else None
		if ch is None:
			return
		self.lead_tree.selection_set(cid)
		menu = tk.Menu(self.root, tearoff=0)
		src = getattr(ch, "src", None)
		if src:
			menu.add_command(label=f"Added by {src['kind'].lower()} {src['source']}", state="disabled")
		line = (src["line"] if src else ch.entry.first + 1)
		menu.add_command(label=f"Open {ch.rel} (line {line})", command=lambda: self.open_path(self.data.path(ch.rel)))
		menu.add_command(label="Copy the line reference", command=lambda: (self.root.clipboard_clear(),
																		   self.root.clipboard_append(f"{ch.rel}:{line}")))
		menu.tk_popup(ev.x_root, ev.y_root)

	def show_character(self):
		sel = self.lead_tree.selection()
		if not sel:
			return
		d = self.data
		ch = d.characters.get(sel[0])
		if ch is None:
			self.char_raw.show(None)
			return
		lead = ch.leader()
		self.ch_vars["name"].set(d.loc.get(ch.name_key, ch.name_key if ch.legacy else ""))
		self.ch_vars["ideology"].set(lead[0] if lead else "")
		self.ch_vars["expire"].set(lead[1] if lead and lead[1] else "")
		self.ch_vars["traits"].set(" ".join(lead[2]) if lead else "")
		self.recruit_var.set(ch.id in d.countries[self.selected].characters)
		self.recruit_check.config(state="disabled" if ch.legacy else "normal")  # made in a file, not recruited
		src = getattr(ch, "src", None)
		if src:
			self.set_status(f"{d.label(ch.name_key, ch.id)}: added by {src['kind'].lower()} {src['source']} ({src['rel']}:{src['line']})"
							+ (", fired for several countries" if src.get("shared") else "") + ". Saving edits that block.")
		self.loaded_char = {k: v.get() for k, v in self.ch_vars.items()}
		self.loaded_recruit = self.recruit_var.get()
		self.char_raw.show(ch.rel, ch.entry.first, ch.entry.last)
		self.portrait_slots = list(ch.portrait_slots)
		self.portrait_i = 0
		self.show_portrait()

	def _shown_portrait(self):
		"""(character id, (civilian/army/navy, large/small, sprite)) of the portrait on the Characters tab, or None."""
		sel = self.lead_tree.selection()
		if not sel or not self.portrait_slots:
			return None
		return sel[0], self.portrait_slots[self.portrait_i]

	def _leader_portrait_menu(self, ev):
		shown = self._shown_portrait()
		if not shown:
			return
		cid, (typ, size, value) = shown
		menu = tk.Menu(self.root, tearoff=0)
		menu.add_command(label=f"{value} ({typ} {size})", state="disabled")
		self.rework_menu_items(menu, value, f"{cid} ({typ} {size})", "portrait")
		menu.add_separator()
		menu.add_command(label="Copy the sprite name", command=lambda: (self.root.clipboard_clear(), self.root.clipboard_append(value)))
		path = self.data.portrait_path(value)
		if path:
			menu.add_command(label="Open the picture", command=lambda: self.open_path(path))
		menu.tk_popup(ev.x_root, ev.y_root)

	def _show_portrait_rework(self):
		"""The shown leader portrait: a coloured frame and its category when it is marked for rework."""
		if not hasattr(self, "portrait_rework"):
			return
		shown = self._shown_portrait()
		m = self.rework_marks().get(shown[1][2]) if shown else None
		bg = self.portrait.master.cget("background") if isinstance(self.portrait.master, tk.Frame) else ttk.Style().lookup("TFrame", "background")
		col = REWORK_CATS[m[0]] if m else bg
		self.portrait.config(highlightbackground=col, highlightcolor=col)
		self.portrait_rework.config(text=(f"⚑ {m[0]}" + (f"\n📝 {m[4]}" if len(m) > 4 and m[4] else "")) if m else "", fg=REWORK_CATS[m[0]] if m else "#555")

	def _mark_leader_rows(self):
		"""Characters list: a character with a portrait marked for rework gets a ⚑ (in the colour of its worst one)."""
		if not hasattr(self, "lead_tree"):
			return
		marks = self.rework_marks()
		order = list(REWORK_CATS)
		for cid in [x for g in self.lead_tree.get_children() for x in self.lead_tree.get_children(g)]:  # (inside the role rows)
			ch = self.data.characters.get(cid)
			cats = [marks[v][0] for _, _, v in (ch.portrait_slots if ch else []) if v in marks]
			tags = [t for t in self.lead_tree.item(cid, "tags") if not t.startswith("rw_")]
			text = self.lead_tree.item(cid, "text").removeprefix("⚑ ")
			if cats:
				worst = max(cats, key=lambda c: order.index(c) if c != "Something about it" else -1)
				tags.append("rw_" + str(order.index(worst)))
				text = "⚑ " + text
			self.lead_tree.item(cid, tags=tags, text=text)

	def flip_portrait(self, step):
		if self.portrait_slots:
			self.portrait_i = (self.portrait_i + step) % len(self.portrait_slots)
			self.show_portrait()

	def show_portrait(self):
		"""The picked portrait (large first); the arrow shows when it has more than one."""
		d = self.data
		slots = self.portrait_slots
		self._portrait = None
		kind = ""
		if slots:
			typ, size, value = slots[self.portrait_i]
			path = d.portrait_path(value)
			im = load_image(path, (156, 210)) if path else None
			if im:
				self._portrait = ImageTk.PhotoImage(im)
			kind = f"{typ} {size}" + (f"  ({self.portrait_i + 1}/{len(slots)})" if len(slots) > 1 else "")
			if not im:
				kind += f"\nmissing: {value}"
		has_large = any(s == "large" and d.portrait_path(v) for _, s, v in slots)
		text = "(no portrait)" if not slots else "(picture missing)"
		self.portrait.config(image=self._portrait or "", text="" if self._portrait else text,
							 width=156 if self._portrait else 16, height=210 if self._portrait else 8)
		self.portrait_kind.config(text=kind + ("" if has_large or not slots else "\nno large portrait (Gap Finder)"),
								  foreground="#555" if self._portrait and has_large else "#b00", wraplength=170)
		self._show_portrait_rework()
		if len(slots) > 1:
			nxt = slots[(self.portrait_i + 1) % len(slots)]
			cur = slots[self.portrait_i]
			self.portrait_flip.config(text=f"▶ {nxt[1] if nxt[1] != cur[1] else nxt[0]}")
			self.portrait_flip.place(relx=1.0, rely=1.0, x=-2, y=-2, anchor="se")
			self.portrait_flip.lift()
		else:
			self.portrait_flip.place_forget()

	def save_character(self):
		sel = self.lead_tree.selection()
		if not sel or not self.selected:
			return
		d = self.data
		ch = d.characters.get(sel[0])
		if ch is None:
			return
		now = {k: v.get().strip() for k, v in self.ch_vars.items()}
		text = self.char_raw.get()
		if now["name"] != self.loaded_char["name"]:
			if ch.legacy and ch.name_key not in d.loc:  # name = "Joseph Stalin" in the block itself
				text = re.sub(r'(\bname\s*=\s*)("[^"]*"|\S+)', lambda m: m.group(1) + '"%s"' % now["name"].replace('"', ''), text, count=1)
			else:
				self.set_loc(ch.name_key, now["name"])
		lead_changed = any(now[k] != self.loaded_char[k] for k in ("ideology", "expire", "traits"))
		if lead_changed:
			text = self._edit_leader_block(text, now)
		if text != "\n".join(TextFile(d.path(ch.rel)).lines[ch.entry.first:ch.entry.last + 1]):
			self.write_lines(ch.rel, ch.entry.first, ch.entry.last, text.split("\n"))
		if self.recruit_var.get() != self.loaded_recruit and not ch.legacy:  # history leaders aren't recruited
			self.set_recruited(self.selected, ch.id, self.recruit_var.get())
		self.fill_leaders(keep=True)
		self.set_status(f"Saved {ch.id}.")

	@staticmethod
	def _edit_leader_block(text, now):
		"""Puts ideology / expire / traits into the country_leader block of a character's text (adds one if missing)."""
		m = re.search(r"country_leader\s*=\s*\{", text)
		if not m:
			return re.sub(r"\}\s*$", "\tcountry_leader = {\n\t\t\tideology = %s\n\t\t\texpire = \"%s\"\n\t\t\tid = -1\n\t\t}\n\t}"
						  % (now["ideology"], now["expire"] or "1999.1.1.1"), text.rstrip(), count=1)
		depth, i = 0, m.end() - 1
		while i < len(text):
			if text[i] == "{":
				depth += 1
			elif text[i] == "}":
				depth -= 1
				if depth == 0:
					break
			i += 1
		inner = text[m.end():i]
		for key, val in (("ideology", now["ideology"]), ("expire", f'"{now["expire"]}"' if now["expire"] else "")):
			if re.search(r"\b%s\s*=" % key, inner):
				inner = re.sub(r"(\b%s\s*=\s*)(\"[^\"]*\"|\S+)" % key, lambda mm: mm.group(1) + val, inner, count=1) if val else inner
			elif val:
				inner = f"\n\t\t\t{key} = {val}" + inner
		traits = now["traits"].split()
		if re.search(r"\btraits\s*=\s*\{[^}]*\}", inner):
			inner = re.sub(r"(\btraits\s*=\s*\{)[^}]*\}", lambda mm: mm.group(1) + (" " + " ".join(traits) + " " if traits else " ") + "}", inner, count=1)
		elif traits:
			inner = f"\n\t\t\ttraits = {{ {' '.join(traits)} }}" + inner
		return text[:m.end()] + inner + text[i:]

	def set_recruited(self, tag, cid, on):
		d = self.data
		c = d.countries[tag]
		if not c.history:
			self.make_history(tag)
		tf = TextFile(d.path(c.history))
		lines = list(tf.lines)
		if on:
			last = max((e.last for e in c.hist if e.key == "recruit_character"), default=None)
			if last is None:
				lines += ["", "#leaders", f"recruit_character = {cid}"]
			else:
				lines.insert(last + 1, f"recruit_character = {cid}")
		else:
			lines = [l for l in lines if not re.match(r"^\s*recruit_character\s*=\s*%s\s*(#.*)?$" % re.escape(cid), l)]
		self.write_lines(c.history, None, None, lines)

	def new_character(self):
		tag = self.selected
		if not tag:
			return
		name = simpledialog.askstring(APP_NAME, f"Name of the new {tag} character (e.g. Kurt Schuschnigg):", parent=self.root)
		if not name:
			return
		cid = f"{tag}_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
		d = self.data
		if cid in d.characters:
			messagebox.showinfo(APP_NAME, f"{cid} already exists.")
			return
		ideo = f"{self.ruling(tag) or 'neutrality'}"
		subs = d.ideologies.get(ideo) or [ideo]
		block = [f"\t{cid}={{", f"\t\tname={cid}", "\t\tportraits={", "\t\t\tcivilian={", f"\t\t\t\tlarge=GFX_{cid}", "\t\t\t}", "\t\t}",
				 "\t\tcountry_leader={", f"\t\t\tideology={subs[0]}", "\t\t\texpire=\"1999.1.1.1\"", "\t\t\tid=-1", "\t\t}", "\t}"]
		rel = f"{cd.D_CHARACTERS}/{tag}.txt"
		path = d.path(rel)
		if os.path.exists(path):
			tf = TextFile(path)
			top = parse("\n".join(tf.lines))
			chars = next((e for e in top if e.key == "characters" and e.block), None)
			if chars is None:
				messagebox.showerror(APP_NAME, f"{rel} has no characters = {{ }} block.")
				return
			lines = tf.lines[:chars.last] + block + tf.lines[chars.last:]
			self.write_lines(rel, None, None, lines)
		else:
			self.touched(rel)
			path = d.mod_path(rel)
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, "x", encoding="utf-8", newline="\r\n") as f:
				f.write("characters={\n" + "\n".join(block) + "\n}\n")
			self.reload_file(rel)
		self.set_loc(cid, name)
		self.set_recruited(tag, cid, True)
		self.fill_leaders()
		if self.lead_tree.exists(cid):
			self.lead_tree.selection_set(cid)
		self.set_status(f"Made {cid} in {rel} and recruited it. Its portrait sprite GFX_{cid} still needs a picture.")

	# ---------- National ideas ----------
	def _build_ideas(self):
		f = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(f, text="National ideas")
		top = ttk.Frame(f)
		top.pack(fill="x")
		self.idea_tree = ttk.Treeview(top, columns=("start", "file"), height=7, selectmode="browse")
		for col, text, w in (("#0", "Idea", 200), ("start", "At start", 52), ("file", "File", 160)):
			self.idea_tree.heading(col, text=text)
			self.idea_tree.column(col, width=w)
		ys = ttk.Scrollbar(top, command=self.idea_tree.yview)
		self.idea_tree.config(yscrollcommand=ys.set)
		self.idea_tree.pack(side="left", fill="x", expand=True)
		ys.pack(side="left", fill="y")
		self.idea_tree.bind("<<TreeviewSelect>>", lambda ev: self.show_idea())
		mid = ttk.Frame(f)
		mid.pack(fill="x", pady=6)
		self.idea_pic = tk.Label(mid, text="", width=10, height=5, relief="groove")
		self.idea_pic.pack(side="left")
		form = ttk.Frame(mid)
		form.pack(side="left", fill="x", expand=True, padx=8)
		self.idea_vars = {"name": tk.StringVar(), "desc": tk.StringVar()}
		ttk.Label(form, text="Name:").grid(row=0, column=0, sticky="w")
		ttk.Entry(form, textvariable=self.idea_vars["name"]).grid(row=0, column=1, sticky="we")
		ttk.Label(form, text="Description:").grid(row=1, column=0, sticky="w")
		ttk.Entry(form, textvariable=self.idea_vars["desc"]).grid(row=1, column=1, sticky="we")
		self.idea_start = tk.BooleanVar()
		ttk.Checkbutton(form, text="Starts with it (add_ideas in its history)", variable=self.idea_start).grid(row=2, column=0, columnspan=2, sticky="w")
		bf = ttk.Frame(form)
		bf.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
		ttk.Button(bf, text="Save idea", command=self.save_idea).pack(side="left")
		ttk.Button(bf, text="Add an idea it starts with...", command=self.add_start_idea).pack(side="left", padx=4)
		form.columnconfigure(1, weight=1)
		ttk.Label(f, text="The whole idea (modifiers, allowed, picture...):", foreground="#555").pack(anchor="w")
		self.idea_raw = RawEditor(f, self, height=12, on_saved=lambda: self.fill_ideas(keep=True))
		self.idea_raw.pack(fill="both", expand=True)

	def fill_ideas(self, keep=False):
		d, tag = self.data, self.selected
		if not tag:
			return
		sel = self.idea_tree.selection()
		self.idea_tree.delete(*self.idea_tree.get_children())
		c = d.countries[tag]
		names = list(dict.fromkeys(d.country_ideas(tag) + [i for i in c.ideas if i not in d.ideas]))  # once each
		for n in names:
			idea = d.ideas.get(n)
			self.idea_tree.insert("", "end", iid=n, text=d.label(n, n), values=("yes" if n in c.ideas else "",
																				   idea.rel if idea else "(not defined!)"))
		if keep and sel and self.idea_tree.exists(sel[0]):
			self.idea_tree.selection_set(sel[0])
		elif names:
			self.idea_tree.selection_set(names[0])
		else:
			self.idea_raw.show(None)
			self.idea_pic.config(image="", text="(none)", width=10, height=5)

	def show_idea(self):
		sel = self.idea_tree.selection()
		if not sel:
			return
		d = self.data
		n = sel[0]
		idea = d.ideas.get(n)
		self.idea_vars["name"].set(d.loc.get(n, ""))
		self.idea_vars["desc"].set(d.loc.get(n + "_desc", ""))
		self.idea_start.set(n in d.countries[self.selected].ideas)
		self.loaded_idea = ({k: v.get() for k, v in self.idea_vars.items()}, self.idea_start.get())
		if idea:
			self.idea_raw.show(idea.rel, idea.entry.first, idea.entry.last)
		else:
			self.idea_raw.show(None)
		self._idea_photo = None
		pic = idea.picture if idea else None
		for sprite in ([f"GFX_idea_{pic}", pic] if pic else []) + [f"GFX_idea_{n}"]:
			path = d.sprite_texture(sprite) if sprite else None
			im = load_image(path, (128, 128)) if path else None
			if im:
				self._idea_photo = ImageTk.PhotoImage(im)
				break
		if self._idea_photo:
			self.idea_pic.config(image=self._idea_photo, text="", width=self._idea_photo.width(), height=self._idea_photo.height())
		else:
			self.idea_pic.config(image="", text="(no picture)", width=10, height=5)

	def save_idea(self):
		sel = self.idea_tree.selection()
		if not sel or not self.selected:
			return
		n = sel[0]
		names, start = self.loaded_idea
		if self.idea_vars["name"].get().strip() != names["name"]:
			self.set_loc(n, self.idea_vars["name"].get().strip())
		if self.idea_vars["desc"].get().strip() != names["desc"]:
			self.set_loc(n + "_desc", self.idea_vars["desc"].get().strip())
		idea = self.data.ideas.get(n)
		if idea:
			lines = TextFile(self.data.path(idea.rel)).lines
			if self.idea_raw.get() != "\n".join(lines[idea.entry.first:idea.entry.last + 1]):
				self.idea_raw.save()
		if self.idea_start.get() != start:
			self.set_start_idea(self.selected, n, self.idea_start.get())
		self.fill_ideas(keep=True)
		self.set_status(f"Saved {n}.")

	def set_start_idea(self, tag, idea, on):
		d = self.data
		c = d.countries[tag]
		if not c.history:
			self.make_history(tag)
		lines = list(TextFile(d.path(c.history)).lines)
		blocks = [e for e in c.hist if e.key == "add_ideas"]
		if on:
			b = next((e for e in blocks if e.block), None)
			if b is None:
				lines += ["", "add_ideas = {", f"\t{idea}", "}"]
			else:
				lines.insert(b.last, f"\t{idea}")
		else:
			for b in blocks:
				for i in range(b.first, b.last + 1):
					stripped = strip_comment(lines[i])
					if re.search(r"(?<![\w])%s(?![\w])" % re.escape(idea), stripped):
						if stripped.strip() == idea:
							lines[i] = None
						else:
							lines[i] = re.sub(r"(?<![\w])%s(?![\w])" % re.escape(idea), "", lines[i], count=1)
						break
			lines = [l for l in lines if l is not None]
		self.write_lines(c.history, None, None, lines)

	def add_start_idea(self):
		tag = self.selected
		if not tag:
			return
		name = simpledialog.askstring(APP_NAME, "Idea token to start with (any idea in common/ideas):", parent=self.root)
		if not name:
			return
		name = name.strip()
		if name not in self.data.ideas and not messagebox.askyesno(APP_NAME, f"{name} isn't an idea in common/ideas. Add it anyway?"):
			return
		self.set_start_idea(tag, name, True)
		self.fill_ideas()
		self.set_status(f"Saved {tag}: starts with {name}.")

	# ---------- OOB ----------
	def _build_oob(self):
		f = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(f, text="OOB")
		row = ttk.Frame(f)
		row.pack(fill="x")
		ttk.Label(row, text="oob = ").pack(side="left")
		self.oob_var = tk.StringVar()
		self.oob_box = ttk.Combobox(row, textvariable=self.oob_var, width=24)
		self.oob_box.pack(side="left")
		ttk.Button(row, text="Use this OOB", command=self.save_oob_name).pack(side="left", padx=4)
		ttk.Button(row, text="Make its own OOB file", command=self.make_own_oob).pack(side="left")
		self.oob_info = ttk.Label(f, text="", foreground="#555", wraplength=520, justify="left")
		self.oob_info.pack(fill="x", pady=4)
		self.oob_raw = RawEditor(f, self, height=24)
		self.oob_raw.pack(fill="both", expand=True)

	def fill_oob(self):
		d, tag = self.data, self.selected
		c = d.countries[tag]
		files = sorted(os.path.splitext(os.path.basename(p))[0] for p in os.listdir(d.path(cd.D_UNITS)) if p.endswith(".txt"))
		self.oob_box.config(values=files)
		self.oob_var.set(c.oob or "")
		users = sum(1 for x in d.countries.values() if x.oob == c.oob) if c.oob else 0
		rel = f"{cd.D_UNITS}/{c.oob}.txt" if c.oob else None
		if c.oob and os.path.exists(d.path(rel)):
			text = read_text(d.path(rel))
			info = (f"{rel}: {text.count('division_template')} division templates, {len(re.findall(r'\bdivision\s*=', text))} divisions, "
					f"{len(re.findall(r'\bship\s*=', text))} ships.")
			if users > 1:
				info += f" Shared by {users} countries - changes here change all of them (use 'Make its own OOB file')."
			self.oob_info.config(text=info)
			self.oob_raw.show(rel)
		else:
			self.oob_info.config(text="No OOB file." if not c.oob else f"{rel} doesn't exist.")
			self.oob_raw.show(None)

	def save_oob_name(self):
		tag = self.selected
		if not tag:
			return
		name = self.oob_var.get().strip()
		was = self.data.countries[tag].oob or ""
		if name and name != was:
			self.save_history_values(tag, {"oob": f'"{name}"'}, {"oob": was})
			self.fill_oob()
			self.set_status(f"Saved {tag}: oob = \"{name}\".")

	def make_own_oob(self):
		tag = self.selected
		if not tag:
			return
		d = self.data
		c = d.countries[tag]
		dst = f"{cd.D_UNITS}/{tag}.txt"
		if os.path.exists(d.path(dst)):
			messagebox.showinfo(APP_NAME, f"{dst} already exists; pick {tag} in the box and press 'Use this OOB'.")
			return
		src = d.path(f"{cd.D_UNITS}/{c.oob}.txt") if c.oob else None
		self.touched(dst)
		os.makedirs(os.path.dirname(d.mod_path(dst)), exist_ok=True)
		if src and os.path.exists(src):
			shutil.copy2(src, d.mod_path(dst))
		else:
			open(d.mod_path(dst), "w", encoding="utf-8").write("units = {\n}\n")
		self.oob_var.set(tag)
		self.save_oob_name()

	# ---------- History (raw) ----------
	def _build_history(self):
		f = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(f, text="History file")
		ttk.Label(f, text="Everything the country starts with (the Overview, Characters and Ideas tabs edit parts of this):",
				  foreground="#555").pack(anchor="w")
		self.hist_raw = RawEditor(f, self, height=30, on_saved=lambda: self.select(self.selected))
		self.hist_raw.pack(fill="both", expand=True)

	def fill_history(self):
		self.hist_raw.show(self.data.countries[self.selected].history)

	# ---------- Spawn ----------
	def _build_spawn(self):
		f = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(f, text="How it appears")
		self.spawn_events_title = ttk.Label(f, text="", font=("Segoe UI", 9, "bold"))
		self.spawn_events_title.pack(anchor="w")
		ef = ttk.Frame(f)
		ef.pack(fill="x", pady=(2, 6))
		self.spawn_events = ttk.Treeview(ef, columns=("gives", "file"), height=6, selectmode="browse")
		self.spawn_events.heading("#0", text="Event (option)")
		self.spawn_events.heading("gives", text="Gives it")
		self.spawn_events.heading("file", text="File")
		self.spawn_events.column("#0", width=250)
		self.spawn_events.column("gives", width=110)
		self.spawn_events.column("file", width=120)
		ys = ttk.Scrollbar(ef, command=self.spawn_events.yview)
		self.spawn_events.config(yscrollcommand=ys.set)
		self.spawn_events.pack(side="left", fill="x", expand=True)
		ys.pack(side="left", fill="y")
		self.spawn_events.tag_configure("on", foreground="#1b6a1b", font=("Segoe UI", 9, "bold"))
		self.spawn_events.bind("<Double-1>", lambda ev: self._spawn_event_row(ev, "toggle"))
		self.spawn_events.bind("<Button-3>", lambda ev: self._spawn_event_row(ev, "menu"))
		self.spawn_events_hint = ttk.Label(f, text="Double-click an event (or right-click > Launch) to see it on the map; "
											"again to switch it off.", foreground="#777", wraplength=420)
		self.spawn_events_hint.pack(anchor="w")
		self.spawn_text = tk.Text(f, wrap="word", font=("Segoe UI", 9), height=24)
		self.spawn_text.pack(fill="both", expand=True)

	def events_making(self, tag):
		return [x for x in self.data.event_spawns if tag in x.tags]

	def event_states(self, x, tag=None):
		"""States an event gives (to tag, or to anyone) when it is the only thing switched on."""
		own = self.data.simulate([x])
		return sorted(s for s, t in own.items() if self.data.state_owner.get(s) != t and (tag is None or t == tag))

	def _spawn_event_row(self, ev, what):
		row = self.spawn_events.identify_row(ev.y)
		x = next((y for y in self.data.event_spawns if y.key == row), None)
		if x is None:
			return
		self.spawn_events.selection_set(row)
		if what == "toggle":
			self.toggle_decision(x)
			return
		menu = tk.Menu(self.root, tearoff=0)
		self.event_menu_items(menu, x)
		menu.tk_popup(ev.x_root, ev.y_root)

	def event_menu_items(self, menu, x, label=None):
		on = x in self.active
		menu.add_command(label=label or (("Switch off " if on else "Launch ") + self.dec_label(x)), command=lambda: self.toggle_decision(x))
		states = self.event_states(x)
		if states:
			self._show_on_map_items(menu, ("event", x.key), lambda: set(states), self.dec_label(x))
		menu.add_command(label=f"Open the event file ({x.rel.split('/')[-1]})", command=lambda: self.open_path(self.data.path(x.rel)))

	def fill_spawn(self):
		d, tag = self.data, self.selected
		c = d.countries[tag]
		out = []
		if c.states:
			out.append(f"On the map at game start with {len(c.states)} states: "
					   + ", ".join(f"{d.state_names.get(s, s)} ({s})" for s in sorted(c.states)[:40]) + (" ..." if len(c.states) > 40 else ""))
		else:
			out.append("Not on the map at game start.")
		evs = self.events_making(tag)
		t = self.spawn_events
		t.delete(*t.get_children())
		self.spawn_events_title.config(text=f"Events that can make it ({len(evs)})" if evs else "No event makes it.")
		for x in evs:
			n = len(self.event_states(x, tag))
			mine = [s_ for s_, t_ in list(x.transfers.items()) + list(x.core_adds.items()) if t_ == tag]
			gives = f"{n} state{'s' if n != 1 else ''}" if n else ("states (unclear which)" if tag in x.vague else
											f"{len(set(mine))} states (its own at start)" if mine and all(d.state_owner.get(s_) == tag for s_ in mine)
											else "cores only" if mine else "releases it")
			t.insert("", "end", iid=x.key, text=("● " if x in self.active else "") + self.dec_label(x),
					 values=(gives, x.rel.split("/")[-1]), tags=("on",) if x in self.active else ())
		if evs:
			out.append(f"Can spawn by event: {len(evs)} event{'s' if len(evs) != 1 else ''} / option{'s' if len(evs) != 1 else ''} "
					   "(list above).")
		decs = [x for x in d.decisions if tag in x.tags]
		for x in decs:
			states = sorted(s for s, t in d.simulate([x]).items() if t == tag)
			out.append(f"\n{x.kind}: {self.dec_label(x)} ({x.name})  ->  {len(states)} states"
					   + (f"; collapses {', '.join(sorted(x.collapsing))}" if x.collapsing else "")
					   + (f"; events {', '.join(x.events)}" if x.events else ""))
		for x in d.decisions:
			if tag in x.collapsing and x not in decs:
				out.append(f"\nCollapses in {x.kind}: {self.dec_label(x)} (makes {', '.join(sorted(x.tags))})")
		fms = d.formables_of.get(tag, [])
		if fms:
			out.append("\nCan form (Show > Formables): " + "; ".join(
				f"{d.formable_name(f)} -> {', '.join(sorted({cos for cond, cos in f.results if cond in (None, tag, 'other')}))}"
				f" ({len(f.required)} states)" for f in fms[:12]) + (" ..." if len(fms) > 12 else ""))
		if c.cores:
			out.append(f"\nHas cores on {len(c.cores)} states (a collapse or release of their owner can make it): "
					   + ", ".join(f"{d.state_names.get(s, s)} ({s})" for s in sorted(c.cores)[:40]))
		if d.scripted.get(tag):
			out.append("\nScript that can bring it in (release / release_puppet / add_core_of / transfer_state):\n    "
					   + "\n    ".join(sorted(d.scripted[tag])[:30]))
		if not c.history:
			out.append("\nIt has no history file: it starts with no leaders, ideas or politics of its own.")
		self.spawn_text.config(state="normal")
		self.spawn_text.delete("1.0", "end")
		self.spawn_text.insert("1.0", "\n".join(out))
		self.spawn_text.config(state="disabled")

	# ---------- map ----------
	def recompute(self):
		"""State owners with the switched-on collapses / bombs (and the one being previewed)."""
		prev = getattr(self, "preview", None)
		self.owner = self.data.simulate(self.active + ([prev] if prev else []))
		self.counts, self.pops = {}, {}
		for sid, t in self.owner.items():
			self.counts[t] = self.counts.get(t, 0) + 1
			self.pops[t] = self.pops.get(t, 0) + self.data.state_pop.get(sid, 0)
		# What changed hands because of the collapses / bombs (outlined on the map).
		self.changed = {s for s, t in self.owner.items() if self.data.state_owner.get(s) != t}
		self.rebuild_lut()

	def state_color(self, sid):
		d = self.data
		tag = self.owner.get(sid)
		mode = self.map_mode.get()
		if mode in ("formable", "reformable"):
			kind = "Formable" if mode == "formable" else "Reformable"
			fms = self.state_formables(kind).get(sid)
			sel = getattr(self, "_formable", None)
			if sel is not None and sel.kind == kind:  # the picked one bright, the others dimmed
				if sid in sel.required:
					return tuple(min(255, int(c * 1.15 + 25)) for c in self.formable_rgb(sel))
				if sid in sel.cores:
					return tuple(int(c * 0.6 + 70) for c in self.formable_rgb(sel))
				if fms:
					return tuple(int(c * 0.3 + 40) for c in self.formable_rgb(fms[0]))
				return (52, 52, 52) if tag else UNOWNED
			if not fms:
				return (58, 58, 58) if tag else UNOWNED
			return self.formable_rgb(fms[0])
		if mode == "required":
			sel = getattr(self, "_formable", None)
			if sel is None:
				return (58, 58, 58) if tag else UNOWNED
			if sid in sel.required:
				# Held by a country that may form it (green) or by someone else (red).
				return (70, 175, 85) if tag and (not sel.formers or tag in sel.formers) else (205, 75, 60)
			if sid in sel.cores:
				return (80, 120, 200)  # cored too, not needed
			return (52, 52, 52) if tag else UNOWNED
		if mode == "cores":
			if not self.selected:
				return UNOWNED
			if sid in d.countries[self.selected].cores or any(x.core_adds.get(sid) == self.selected for x in self.active):
				base = tag_color(self.selected, d.map_rgb(self.selected))
				return base if tag == self.selected else tuple(int(c * 0.6 + 60) for c in base)
			return (60, 60, 60)
		if not tag:
			return UNOWNED
		if mode == "continent":
			cont = self.data.state_continent.get(sid, "")
			h = (sum(map(ord, cont)) * 37 % 360) / 360
			r, g, b = colorsys.hsv_to_rgb(h, 0.5, 0.85)
			return int(r * 255), int(g * 255), int(b * 255)
		if mode == "subideology":
			if not tag:
				return UNOWNED
			main, sub = self.sub_ideology_of(tag)
			hl = getattr(self, "sub_highlight", None) if self.layer.get() == "subs" else None
			if hl and sub != hl:  # a sub-ideology picked in the list: the others go grey
				base = d.sub_rgb(sub) if sub in d.subs else (55, 55, 55)
				g = int(sum(base) / 3 * 0.25 + 45)
				return (g, g, g)
			if hl and sub == hl:
				return tuple(min(255, int(c * 1.25 + 30)) for c in d.sub_rgb(sub))
			if sub in d.subs:
				return d.sub_rgb(sub)
			# A leader with an ideology that isn't a type (or none at all): the ideology's colour, darker.
			lead = d.leader_for(tag, main) if main in self.data.mains else None
			return tuple(int(c * 0.5) for c in self.main_color(main)) if lead or main in self.data.mains else (55, 55, 55)
		if mode == "strength":
			return self.strength_color(tag)
		if mode == "ideology" and self.view_var.get() != VIEW_START:
			main = self.view_main(tag) if tag else None
			if not tag or not d.leader_for(tag, main):
				return (55, 55, 55)
			return self.main_color(main)
		if mode == "ideology":
			ideo = self.ruling(tag)
			return self.main_color(ideo) if ideo else (90, 90, 90)
		return tag_color(tag, d.map_rgb(tag) if tag in d.countries else None)

	def strength_color(self, tag):
		"""Brush strength: how popular the selected (sub-)ideology is in the owner (its set_popularities). A
		sub-ideology only counts where the owner's leader for that ideology has it."""
		d = self.data
		sel = getattr(self, "sub_selected", None)
		if not tag or not sel:
			return (55, 55, 55) if tag else UNOWNED
		if sel in self.data.mains:
			main, base = sel, self.main_color(sel)
		else:
			st = d.subs.get(sel)
			if not st:
				return (55, 55, 55)
			main, base = st.main, d.sub_rgb(sel)
			lead = d.leader_for(tag, main)
			if not lead or d.lead_sub(lead, main) != sel:
				return (45, 45, 45)
		p = max(0.0, min(100.0, d.popularity(tag, main))) / 100
		if p <= 0:
			return (45, 45, 45)
		t = 0.2 + 0.8 * p
		return tuple(int(35 * (1 - t) + c * t) for c in base)

	def rebuild_lut(self):
		if not hasattr(self, "owner"):
			return
		lut = np.empty((65536, 3), dtype=np.uint8)
		lut[:] = NO_STATE
		lut[0] = WATER
		olut = np.zeros(65536, dtype=np.int32)
		ids = {t: i + 1 for i, t in enumerate(sorted(set(self.owner.values())))}
		for sid in self.map.land_states:
			if 0 < sid < 65535:
				lut[sid] = self.state_color(sid)
				olut[sid] = ids.get(self.owner.get(sid), 0)
		self.lut = lut
		self.owner_lut = olut
		if self.stripes_on():
			pal = np.repeat(lut[:, None, :], STRIPE_MAX, axis=1)
			cnt = np.ones(65536, dtype=np.int64)
			subs_of = {}
			for sid in self.map.land_states:
				tag = self.owner.get(sid)
				if not (0 < sid < 65535) or tag not in self.data.countries:
					continue
				if tag not in subs_of:
					subs_of[tag] = [c for _, _, c in self.country_subs(tag)][:STRIPE_MAX]
				cols = subs_of[tag]
				if cols:
					pal[sid, :len(cols)] = cols
					cnt[sid] = len(cols)
			self.stripe_pal, self.stripe_cnt = pal, cnt
		self.schedule_render()

	def schedule_render(self):
		if not self._render_pending:
			self._render_pending = True
			self.root.after_idle(self.render)

	def render(self):
		self._render_pending = False
		if self.zoom is None or not hasattr(self, "lut") or not self.canvas.winfo_exists():
			return  # (no canvas any more: another mod was opened in this window)
		w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
		if w < 2 or h < 2:
			return
		mw, mh = self.map.width, self.map.height
		xs = ((self.ox + (np.arange(w) + 0.5) / self.zoom).astype(np.int64)) % mw
		yf = self.oy + (np.arange(h) + 0.5) / self.zoom
		inside = (yf >= 0) & (yf < mh)
		ys = np.clip(yf.astype(np.int64), 0, mh - 1)
		ix = np.ix_(ys, xs)
		st = self.map.stmap[ix]
		img = self.lut[st]
		if self.stripes_on() and hasattr(self, "stripe_pal"):
			# Diagonal stripes, one per sub-ideology of the state's owner (screen-wide, so they line up across states).
			band = np.add.outer(np.arange(st.shape[0]), np.arange(st.shape[1])) // STRIPE_PX
			img = self.stripe_pal[st, band % self.stripe_cnt[st]]
		if self.zoom >= 0.5:
			b = self.map.border[ix]
			img[b] = (img[b] * 0.7).astype(np.uint8)
		# Country borders (where the owner changes) in dark lines, so a collapse shows even in similar colours.
		own = self.owner_lut[st]
		cb = np.zeros(st.shape, dtype=bool)
		cb[:, :-1] |= own[:, :-1] != own[:, 1:]
		cb[:-1, :] |= own[:-1, :] != own[1:, :]
		img[cb & (st > 0)] = (20, 20, 20)
		if self.changed and self.map_mode.get() == "owner":
			# States that changed hands (switched-on collapses / bombs, or the preview) get a light hatch.
			m = np.isin(st, list(self.changed))
			hatch = ((np.add.outer(np.arange(st.shape[0]), np.arange(st.shape[1])) // 3) % 4 == 0)
			img[m & hatch] = (img[m & hatch] * 0.5 + 127).astype(np.uint8)
		if self.selected and self.map_mode.get() == "owner" and not getattr(self, "preview", None):
			mine = [s for s, t in self.owner.items() if t == self.selected]
			if mine:
				m = np.isin(st, mine)
				land = st > 0
				img[land & ~m] = (img[land & ~m] * 0.55 + 25).astype(np.uint8)
		if self.selected_state:
			m = st == self.selected_state
			img[m] = (img[m] * 0.5 + 127).astype(np.uint8)
		if self.highlight:  # Show on map
			m = np.isin(st, list(self.highlight))
			img[m] = (img[m] * 0.55 + np.array([255, 230, 90]) * 0.45).astype(np.uint8)
		img[~inside] = (29, 38, 51)
		self.photo = ImageTk.PhotoImage(Image.fromarray(img))
		self.canvas.itemconfig(self.canvas_img, image=self.photo)

	def fit_map(self):
		w = self.canvas.winfo_width()
		if w < 10:
			self.root.after(100, self.fit_map)
			return
		try:  # the country side starts narrow; drag the divider to make it wider
			self.pw.sashpos(1, self.pw.winfo_width() - 470)
			self.root.update_idletasks()
			w = self.canvas.winfo_width()
		except tk.TclError:
			pass
		h = self.canvas.winfo_height()
		# The whole height of the map, centred on Europe (where most countries are).
		self.zoom = max(0.12, h / self.map.height)
		self.ox = self.map.width * 0.52 - w / 2 / self.zoom
		self.oy = 0
		self.render()

	def zoom_to_points(self, pts):
		xs, ys = [p[0] for p in pts], [p[1] for p in pts]
		w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
		span = max((max(xs) - min(xs) + 200) / w, (max(ys) - min(ys) + 200) / h)
		self.zoom = min(4.0, max(0.12, 1 / span))
		self.ox = (min(xs) + max(xs)) / 2 - w / 2 / self.zoom
		self.oy = (min(ys) + max(ys)) / 2 - h / 2 / self.zoom
		self.render()

	def zoom_to_tags(self, tags, dec=None, quiet=False):
		if dec and dec not in self.active:
			self.toggle_decision(dec)
		pts = [self.map.centroids[s] for s, t in self.owner.items() if t in tags and s in self.map.centroids]
		if not pts:
			if not quiet:
				self.set_status("Not on the map" + (" (switch its collapse / bomb on)." if not dec else "."))
			return
		xs, ys = [p[0] for p in pts], [p[1] for p in pts]
		w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
		span = max((max(xs) - min(xs) + 200) / w, (max(ys) - min(ys) + 200) / h)
		self.zoom = min(4.0, max(0.12, 1 / span))
		self.ox = (min(xs) + max(xs)) / 2 - w / 2 / self.zoom
		self.oy = (min(ys) + max(ys)) / 2 - h / 2 / self.zoom
		self.render()

	def show_country_on_map(self, tag):
		"""Moves the map to a country picked in the list (zooms out / in only when it doesn't fit)."""
		pts = [self.map.centroids[s] for s, t in self.owner.items() if t == tag and s in self.map.centroids]
		if not pts or self.zoom is None:
			return
		xs, ys = [p[0] for p in pts], [p[1] for p in pts]
		w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
		need = min(4.0, max(0.12, 1 / max((max(xs) - min(xs) + 200) / w, (max(ys) - min(ys) + 200) / h)))
		if need < self.zoom or self.zoom < need / 4:
			self.zoom = need
		self.ox = (min(xs) + max(xs)) / 2 - w / 2 / self.zoom
		self.oy = (min(ys) + max(ys)) / 2 - h / 2 / self.zoom
		self.render()

	def state_at(self, x, y):
		mx = int(self.ox + x / self.zoom) % self.map.width
		my = int(self.oy + y / self.zoom)
		if 0 <= my < self.map.height:
			s = int(self.map.stmap[my, mx])
			if 0 < s < 65535:
				return s
		return None

	def on_wheel(self, ev):
		if self.zoom is None:
			return
		f = 1.25 if ev.delta > 0 else 0.8
		nz = min(8.0, max(0.12, self.zoom * f))
		mx = self.ox + ev.x / self.zoom
		my = self.oy + ev.y / self.zoom
		self.zoom = nz
		self.ox = mx - ev.x / nz
		self.oy = my - ev.y / nz
		self.render()

	def on_pan_start(self, ev):
		self.pan_start = (ev.x, ev.y, self.ox, self.oy)

	def on_pan(self, ev):
		if self.pan_start:
			x0, y0, ox, oy = self.pan_start
			self.ox = ox - (ev.x - x0) / self.zoom
			self.oy = oy - (ev.y - y0) / self.zoom
			self.render()

	def on_click(self, ev):
		sid = self.state_at(ev.x, ev.y)
		if sid is None:
			return
		if getattr(self, "pick_states_cb", None):  # New formable: clicks add / remove required states
			self.pick_states_cb(sid)
			return
		if self.layer.get() == "formables" and self.map_mode.get() in ("formable", "reformable"):
			fms = self.state_formables("Formable" if self.map_mode.get() == "formable" else "Reformable").get(sid, [])
			if fms:
				cur = getattr(self, "_formable", None)
				fm = fms[(fms.index(cur) + 1) % len(fms)] if cur in fms else fms[0]  # clicking again: the next one there
				if self.tree.exists(f"form:{fm.key}"):
					self.tree.selection_set(f"form:{fm.key}")
					self.tree.see(f"form:{fm.key}")
				else:
					self.show_formable(fm)
				if len(fms) > 1:
					self.set_status(self.status.cget("text") + f"  ({len(fms)} need this state: click again for the next)")
			return
		if self.layer.get() == "formables" and self.map_mode.get() == "required":
			fm = getattr(self, "_formable", None)
			tag = self.owner.get(sid)
			if fm:
				what = "required" if sid in fm.required else "cored" if sid in fm.cores else "not part of it"
				self.set_status(f"{self.data.state_names.get(sid, sid)} ({sid}): {what} for {self.data.formable_name(fm)}"
								+ (f"; held by {self.data.name(tag, self.ruling(tag))} ({tag})" if tag else ""))
			return
		self.selected_state = sid
		tag = self.owner.get(sid)
		if tag not in self.data.countries:
			self.render()
			return
		if self.layer.get() == "subs":
			return self.pick_country_sub(tag)
		self.select(tag)
		if self.stripes_on():
			self.say_subs(tag)
		elif self.map_mode.get() in ("subideology", "ideology"):
			self.say_sub(tag)

	def say_subs(self, tag):
		"""Stripes view: a country's sub-ideologies, and the ones whose colours are too close."""
		d = self.data
		subs = self.country_subs(tag)
		close = self.close_subs(tag)
		text = f"{d.name(tag, self.ruling(tag))} ({tag}): " + (", ".join(f"{d.label(s, s)} {'#%02x%02x%02x' % c}" for _, s, c in subs) or "no leaders")
		if close:
			text += "  -  TOO CLOSE: " + "; ".join(f"{d.label(a[1], a[1])} / {d.label(b[1], b[1])}" for a, b in close)
		self.set_status(text)

	def say_sub(self, tag):
		d = self.data
		main, sub = self.sub_ideology_of(tag)
		lead = d.leader_for(tag, main) if main in self.data.mains else None
		who = d.label(lead.name_key, lead.id) if lead else "no leader"
		self.set_status(f"{d.name(tag, self.ruling(tag))} ({tag}): {d.label(main, main)} - {who}: "
						f"{d.label(sub, sub)} ({sub})")

	def pick_country_sub(self, tag):
		"""Sub-ideologies layer: a click on the map opens the sub-ideology of that country (in the View) on the
		right, without changing the map."""
		d = self.data
		main, sub = self.sub_ideology_of(tag)
		self.say_sub(tag)
		self.picked_country = tag
		if sub in d.subs:
			iid = f"ityp:{sub}"
			if not self.tree.exists(iid):
				self.sub_gap_var.set(GAP_ALL)
				self.search_var.set("")
				self.rebuild_sub_tree()
			# The select event comes later and must leave the map alone (only when the row changes).
			self._keep_map = self.tree.selection() != (iid,)
			self.tree.selection_set(iid)
			self.tree.see(iid)
			self.fill_sub(sub)
		self.render()

	def on_right_release(self, ev):
		if self.pan_start and abs(ev.x - self.pan_start[0]) + abs(ev.y - self.pan_start[1]) > 4:
			return
		sid = self.state_at(ev.x, ev.y)
		if sid is None:
			return
		d = self.data
		menu = tk.Menu(self.root, tearoff=0)
		menu.add_command(label=f"{d.state_names.get(sid, sid)} (state {sid})", state="disabled")
		menu.add_command(label="🗺 Show it in Map Master", command=lambda: self.to_map_master(sid))
		need = [f for f in d.formables if sid in f.required]
		if need and self.layer.get() == "formables":
			sub = tk.Menu(menu, tearoff=0)
			for f in sorted(need, key=lambda f: (f.kind, d.formable_name(f))):
				sub.add_command(label=f"{d.formable_name(f)} ({f.kind.lower()})", command=lambda f=f: self.show_formable(f))
			menu.add_cascade(label=f"Formables that need it ({len(need)})", menu=sub)
		if self.highlight:
			menu.add_command(label=f"Clear Show on map ({self.highlight_label})", command=self.clear_highlight)
		tag = self.owner.get(sid)
		if tag:
			menu.add_command(label=f"Owner: {d.name(tag, self.ruling(tag))} ({tag})", command=lambda: self.select(tag))
		cores = sorted(d.state_cores.get(sid, ()))
		for t in cores:
			if t != tag:
				menu.add_command(label=f"Core of {d.name(t)} ({t})", command=lambda t=t: self.select(t))
		for x in d.decisions:
			if sid in x.core_adds or sid in x.transfers:
				t = x.core_adds.get(sid) or x.transfers.get(sid)
				on = x in self.active
				menu.add_command(label=f"{'Switch off' if on else 'Switch on'} {self.dec_label(x)} (gives it to {t})",
								 command=lambda x=x: self.toggle_decision(x))
		# Events that make a country with this state.
		evs = []
		for x in d.event_spawns:
			t = x.transfers.get(sid) or x.core_adds.get(sid) or next(
				(r for ts in x.releases.values() for r in ts if r in d.state_cores.get(sid, ())), None)
			if t:
				evs.append((x, t))
		if evs:
			menu.add_separator()
			sub = tk.Menu(menu, tearoff=0) if len(evs) > 8 else menu
			for x, t in evs:
				on = x in self.active
				sub.add_command(label=f"{'Switch off' if on else 'Launch'} {self.dec_label(x)} (makes {d.name(t) + ' - ' if d.name(t) != t else ''}{t})",
								command=lambda x=x: self.toggle_decision(x))
			if sub is not menu:
				menu.add_cascade(label=f"Launch an event that makes a country here ({len(evs)})", menu=sub)
		if sid in d.state_files:
			menu.add_separator()
			menu.add_command(label="Open the state's file", command=lambda: self.open_path(d.path(d.state_files[sid])))
		menu.tk_popup(ev.x_root, ev.y_root)

	def on_motion(self, ev):
		if self.zoom is None:
			return
		sid = self.state_at(ev.x, ev.y)
		if sid is None:
			return
		tag = self.owner.get(sid)
		d = self.data
		self.set_status(f"{d.state_names.get(sid, sid)} ({sid})  -  {d.name(tag, self.ruling(tag)) if tag else 'no owner'}"
						+ (f" ({tag})" if tag else ""))

	# ---------- misc ----------
	def show_changes(self):
		"""Everything saved this session (newest first) with the files it wrote. Double-click to go back to it."""
		w = tk.Toplevel(self.root)
		w.title("Recent changes")
		w.transient(self.root)
		w.geometry(f"760x520+{self.root.winfo_rootx() + 200}+{self.root.winfo_rooty() + 80}")
		f = ttk.Frame(w, padding=8)
		f.pack(fill="both", expand=True)
		ttk.Label(f, text="Country Master writes to the files when you press a Save button. Old files are in "
						  "tools/country_master/backups/<time>. Double-click an entry to go back to it.", foreground="#555",
				  wraplength=720).pack(anchor="w")
		box = ttk.Frame(f)
		box.pack(fill="both", expand=True, pady=4)
		t = ttk.Treeview(box, columns=("when",), selectmode="browse")
		t.heading("#0", text="Change")
		t.heading("when", text="When")
		t.column("#0", width=620)
		t.column("when", width=80, anchor="center")
		ys = ttk.Scrollbar(box, command=t.yview)
		t.config(yscrollcommand=ys.set)
		t.pack(side="left", fill="both", expand=True)
		ys.pack(side="left", fill="y")
		targets = {}
		if not self.change_log:
			t.insert("", "end", text="Nothing saved yet this session.")
		for i, (when, text, files, target) in enumerate(reversed(self.change_log)):
			iid = f"c{i}"
			t.insert("", "end", iid=iid, text=text, values=(when,), open=False)
			targets[iid] = target
			for rel in files:
				t.insert(iid, "end", text=rel)

		def jump(ev):
			row = t.identify_row(ev.y)
			target = targets.get(row) or targets.get(t.parent(row))
			if not target:
				return
			kind, value = target
			if kind == "tag" and value in self.data.countries:
				if self.layer.get() != "countries":
					self.layer.set("countries")
					self.switch_layer()
				self.select(value)
			elif kind == "sub" and value in self.data.subs:
				if self.layer.get() != "subs":
					self.layer.set("subs")
					self.switch_layer()
				iid = f"ityp:{value}"
				if self.tree.exists(iid):
					self.tree.selection_set(iid)
					self.tree.see(iid)
		t.bind("<Double-1>", jump)
		ttk.Button(f, text="Close", command=w.destroy).pack(side="right")

	# ---------- start date (bookmarks) ----------
	@staticmethod
	def date_text(date):
		return ".".join(str(x) for x in date[:3]) if date else "?"

	def _use_saved_start(self):
		"""The start date picked last time for this mod (if it still has that bookmark)."""
		saved = load_config().get("start_dates", {}).get(os.path.normcase(os.path.abspath(self.mod_root)))
		date = cd.parse_date(saved) if saved else None
		if date and date != self.data.start_date and any(b[0] == date for b in self.data.bookmarks):
			self.data.set_start_date(date)

	def build_date_tabs(self):
		for w in self.date_bar.winfo_children():
			w.destroy()
		d = self.data
		ttk.Label(self.date_bar, text="Start date:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
		dates = {}
		for date, name in d.bookmarks:
			dates.setdefault(date, []).append(name)
		if not dates:
			ttk.Label(self.date_bar, text="(no bookmarks: only the undated history is used)", foreground="#777").pack(side="left")
			return
		self.date_var = tk.StringVar(value=self.date_text(d.start_date))
		for date, names in sorted(dates.items()):
			label = f"{self.date_text(date)}  {names[0]}" + (f" (+{len(names) - 1})" if len(names) > 1 else "")
			b = ttk.Radiobutton(self.date_bar, text=label, value=self.date_text(date), variable=self.date_var, style="Toolbutton",
								command=lambda dt=date: self.set_start(dt))
			b.pack(side="left", padx=1)
			if len(names) > 1:
				Tooltip(b, lambda n=names: "\n".join(n))
		ttk.Label(self.date_bar, text="  history, owners, cores, leaders and ideas as the game has them on that date",
				  foreground="#777").pack(side="left")

	def set_start(self, date):
		d = self.data
		if date == d.start_date:
			return
		self.set_status(f"Applying the history up to {self.date_text(date)}...")
		self.root.update_idletasks()
		d.set_start_date(date)
		if hasattr(self, "date_var"):
			self.date_var.set(self.date_text(date))
		cfg = load_config().get("start_dates", {})
		cfg[os.path.normcase(os.path.abspath(self.mod_root))] = ".".join(str(x) for x in date)
		save_config(start_dates=cfg)
		self.preview = None
		self.recompute()
		self.rebuild_tree()
		if self.selected in d.countries:
			self.select(self.selected)
		names = [n for dt, n in d.bookmarks if dt == date]
		self.set_status(f"Start date {self.date_text(date)} ({', '.join(names)}): "
						f"{len({t for t in d.state_owner.values()})} countries on the map.")

	def reload_all(self):
		self.set_status("Reloading...")
		self.root.update()
		start = self.data.start_date
		self.data = CountryData(self.mod_root, self.data.game)
		if start and start != self.data.start_date and any(b[0] == start for b in self.data.bookmarks):
			self.data.set_start_date(start)
		self._gen_cache = {}  # pictures may have changed on disk
		keys = {x.key for x in self.active}
		self.active = [x for x in self.data.decisions + self.data.event_spawns if x.key in keys]
		self._flags.clear()
		self.recompute()
		self.rebuild_tree()
		if self.selected in self.data.countries:
			self.select(self.selected)
		self.set_status("Reloaded from disk.")

	def show_warnings(self):
		w = self.data.warnings
		self.feedback("validation_problem" if w else "validation_ok")
		messagebox.showinfo(APP_NAME, "\n".join(w[:60]) if w else "Nothing found.")

	def open_other_mod(self):
		d = pick_mod_folder(self.root)
		if not d:
			return
		save_config(mod_root=d)
		# Switch in this window (a restarted one-file exe would share the old one's temp folder).
		if self._tree_job:
			self.root.after_cancel(self._tree_job)
		self._render_pending = True  # no more renders for the old map
		root = self.root
		for w in root.winfo_children():
			w.destroy()
		root.config(menu="")
		try:
			App(root, d)
		except LoadingCancelled:
			try:
				root.destroy()
			except tk.TclError:
				pass

	def open_organisation_master(self):
		"""Back to Organisation Master (tools/organisation_master), the central RR tool."""
		base = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))
		exe = os.path.join(base, "organisation_master", "OrganisationMaster.exe")
		script = os.path.join(base, "organisation_master", "organisation_master.py")
		if os.path.exists(exe):
			subprocess.Popen([exe], env=clean_env())
		elif os.path.exists(script):
			subprocess.Popen([sys.executable, script], env=clean_env())
		else:
			messagebox.showerror(APP_NAME, "Organisation Master isn't next to this tool (tools/organisation_master).")
			return
		self.set_status("Opening Organisation Master...")

	def to_map_master(self, sid):
		"""🗺 Map Master on that state - in its open window if it's open (master_bridge), else started on it."""
		try:
			import master_bridge
			from master_links import make
		except ImportError:
			return messagebox.showinfo(APP_NAME, "Map Master needs Organisation Master next to this tool.")
		tools = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))
		link = make("map", "state", sid) if sid else None
		args = [self.mod_root] + (["--open", link] if link else [])
		env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEI", "_PYI"))}
		env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
		start = lambda: master_bridge.start(tools, "map_master", "MapMaster.exe", "map_master.py", args, env)
		ok = master_bridge.send("Map Master", link, start, self.mod_root) if link else start()
		self.set_status((f"Showing state {sid} in Map Master." if sid else "Opening Map Master...") if ok else "Map Master isn't next to this tool (tools/map_master).")

	def open_culture_master(self):
		base = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))
		exe = os.path.join(base, "culture_master", "CultureMaster.exe")
		script = os.path.join(base, "culture_master", "culture_master.py")
		if os.path.exists(exe):
			subprocess.Popen([exe, self.mod_root], env=clean_env())
		elif os.path.exists(script):
			subprocess.Popen([sys.executable, script, self.mod_root], env=clean_env())
		else:
			messagebox.showerror(APP_NAME, "Culture Master isn't next to this tool (tools/culture_master).")


CONFIG = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "CountryMaster", "config.json")


def clean_env():
	"""Environment for starting the other tool: a fresh one-file exe (not tied to this one's temp folder)."""
	env = dict(os.environ)
	env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
	for k in list(env):
		if k.startswith("_MEIPASS") or k.startswith("_PYI_"):
			del env[k]
	return env


def load_config():
	try:
		return json.load(open(CONFIG, encoding="utf-8"))
	except Exception:
		return {}


def save_config(**kw):
	cfg = load_config()
	cfg.update(kw)
	os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
	json.dump(cfg, open(CONFIG, "w", encoding="utf-8"), indent=1)


def is_mod(d):
	"""Any HOI4 mod folder: it has a descriptor.mod, or the usual folders."""
	return bool(d) and os.path.isdir(d) and (os.path.isfile(os.path.join(d, "descriptor.mod")) or
											 os.path.isdir(os.path.join(d, "common")) or os.path.isdir(os.path.join(d, "history")))


def pick_mod_folder(parent=None):
	d = filedialog.askdirectory(parent=parent, title="Pick the mod folder (the one with descriptor.mod, common, history...)")
	if d and not is_mod(d):
		messagebox.showerror(APP_NAME, "That folder doesn't look like a HOI4 mod (no descriptor.mod, common or history folder).")
		return None
	return d or None


def find_mod_root(argv):
	"""The mod to open: the folder given on the command line, the mod this tool sits in, the last one opened, or
	one picked by hand."""
	if len(argv) > 1 and is_mod(argv[1]):
		return os.path.abspath(argv[1])
	base = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
	d = base
	for _ in range(6):
		if os.path.isfile(os.path.join(d, "descriptor.mod")):
			return d
		d = os.path.dirname(d)
	saved = load_config().get("mod_root")
	if is_mod(saved):
		return saved
	d = pick_mod_folder()
	if d:
		save_config(mod_root=d)
	return d


def find_game_dir(mod_root):
	"""The base game (hoi4.exe): the usual Steam folders, the last one used, or picked by hand (once)."""
	g = cd.find_game(mod_root) or load_config().get("game")
	if g and os.path.isfile(os.path.join(g, "hoi4.exe")):
		return g
	if messagebox.askyesno(APP_NAME, "Where is Hearts of Iron IV installed? Country Master reads the base game for whatever "
									 "the mod doesn't change.\n\nPick the folder with hoi4.exe now? (No: only the mod's own files)"):
		g = filedialog.askdirectory(title="Pick the Hearts of Iron IV folder (with hoi4.exe)")
		if g and os.path.isfile(os.path.join(g, "hoi4.exe")):
			save_config(game=g)
			return g
	return None


def main():
	root = tk.Tk()
	try:
		root.iconbitmap(os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "country_master.ico"))
	except Exception:
		pass
	mod = find_mod_root(sys.argv)
	if not mod:
		root.destroy()
		return
	try:
		app = App(root, mod)
	except LoadingCancelled:
		try:
			root.destroy()
		except tk.TclError:
			pass
		return
	from master_links import argument
	link = argument(sys.argv)
	if link is not None:
		root.after(200, lambda: app.open_target(link))
	root.mainloop()


if __name__ == "__main__":
	main()
