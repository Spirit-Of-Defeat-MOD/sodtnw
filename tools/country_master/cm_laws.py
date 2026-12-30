"""Country Master: party values, regionalist parties and laws (Globus's party system and Legislature).

Mixed into App (country_master.py):
- the Parties tab's party form gets Values (the sub-ideology's value, which can be dropped, and the party's own),
  New value... (token, frame, supports / opposes, name, description, icon), and a region tag + Particularism;
- the Laws tab: a country's own laws (rr_unique_bills) and the laws in force at the start (rr_bills_enacted,
  rr_bill_amend@), and New law... (token, aspects, any modifiers, a custom tooltip, names), written through
  bill_data.py (rr_bill_modifiers.txt, RR_bill_modifiers_sync.txt, RR_bill_effects_l_english.yml). # Globus
"""
import os
import re
import runpy
import tkinter as tk
from tkinter import ttk, messagebox

import cm_data as cd
import bill_data as bd
from cm_data import parse

F_LEG = "common/scripted_effects/RR_political_legislature_effects.txt"
F_POP = "common/scripted_effects/RR_political_popularity_effects.txt"
F_WIN_LOC = "localisation/english/RR_politics_window_l_english.yml"
F_ICONS = "tools/party_gfx/make_law_ui_gfx.py"
STAGES = ("Conciliatory", "Autonomist", "Sovereigntist", "Separatist", "Rebellious")


def slug(text):
	return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_")


class LawsMixin:
	# ---------------------------------------------------------------- catalogs (read from the mod's files)
	def _mod_text(self, rel):
		path = self.data.path(rel)
		if not os.path.exists(path):
			return ""
		with open(path, encoding="utf-8-sig", errors="replace") as fh:
			return fh.read()

	def _value_catalog(self):
		"""Value tokens in frame order (global.rr_value_frame@ in rr_legislature_setup)."""
		found = re.findall(r"global\.rr_value_frame@token:(rr_value_\w+) = (\d+)", self._mod_text(F_LEG))
		return [v for v, _ in sorted(found, key=lambda x: int(x[1]))]

	def _aspect_catalog(self):
		return sorted(set(re.findall(r"^\s*(rr_aspect_\w+)\s*$", self._mod_text(cd.F_PARTY_TOKENS), re.M)))

	def _bill_catalog(self):
		return list(dict.fromkeys(re.findall(r"^\s*(rr_bill_\w+)\s*$", self._mod_text(cd.F_PARTY_TOKENS), re.M)))

	def _common_bills(self):
		return re.findall(r"add_to_array = \{ global\.rr_bills = token:(rr_bill_\w+) \}", self._mod_text(F_LEG))

	def _slot_value(self, tok):
		"""The value a party takes from its sub-ideology (rr_party_values_setup), or its ideology's."""
		d = self.data
		base = d.party_base(tok)
		m = re.search(r"global\.rr_party_value@token:%s = token:(rr_value_\w+)" % re.escape(base), self._mod_text(F_POP))
		if m:
			return m.group(1)
		main = d.sub_ideology.get(base)
		return {"communism": "rr_value_collectivist", "fascism": "rr_value_authoritarian",
				"neutrality": "rr_value_authoritarian"}.get(main)

	def _vlabel(self, v):
		return self.data.label(v, v.replace("rr_value_", "").replace("_", " ").title())

	# ---------------------------------------------------------------- the party form: values and region
	def _build_party_values(self, g, r):
		from culture_master import Tooltip
		VAL_TIP = ("Values decide how the party votes on bills (the first three count). The first line is the value it "
				   "gets from its sub-ideology; tick 'Drop' to leave it out. New value makes one (its token, frame, "
				   "supports / opposes, name, description and icon).")
		REG_TIP = ("A regionalist party is tied to a region: a tag, which need not exist (QUE). At game start its base "
				   "becomes that tag's primary culture or subculture. Particularism (0-100, hidden in game) shows as "
				   "Conciliatory / Autonomist / Sovereigntist / Separatist / Rebellious, 20 each. Empty tag: not regionalist.")
		lab = ttk.Label(g, text="Values:")
		lab.grid(row=r, column=0, sticky="nw")
		Tooltip(lab, lambda: VAL_TIP)
		vf = ttk.Frame(g)
		vf.grid(row=r, column=1, sticky="we", pady=1)
		# compact: the panel is narrow, the theme's buttons are wide and the tab does not scroll, so the Save
		# buttons below must stay in view # Globus
		self.party_values_list = tk.Listbox(vf, height=3, width=28, exportselection=False)
		self.party_values_list.pack(fill="x", expand=True)
		Tooltip(self.party_values_list, lambda: VAL_TIP)
		row = ttk.Frame(vf)
		row.pack(fill="x", pady=(2, 0))
		self.party_value_pick = ttk.Combobox(row, state="readonly", width=16)
		self.party_value_pick.pack(side="left", fill="x", expand=True)
		ttk.Button(row, text="Add", width=5, command=self._party_value_add).pack(side="left", padx=2)
		ttk.Button(row, text="Remove", width=7, command=self._party_value_remove).pack(side="left")
		cf = ttk.Frame(g)
		cf.grid(row=r + 1, column=1, sticky="we")
		self.party_no_slot = tk.BooleanVar()
		ttk.Checkbutton(cf, text="Drop its sub-ideology's value", variable=self.party_no_slot,
						command=self._party_values_redraw).pack(side="left")
		ttk.Button(cf, text="New value...", command=self.new_value_dialog).pack(side="right")
		lab = ttk.Label(g, text="Region (tag):")
		lab.grid(row=r + 2, column=0, sticky="w")
		Tooltip(lab, lambda: REG_TIP)
		rf = ttk.Frame(g)
		rf.grid(row=r + 2, column=1, sticky="w", pady=1)
		self.pv_region = tk.StringVar()
		self.pv_partic = tk.StringVar()
		ttk.Entry(rf, textvariable=self.pv_region, width=6).pack(side="left")
		ttk.Label(rf, text="  Particularism:").pack(side="left")
		ttk.Spinbox(rf, textvariable=self.pv_partic, from_=0, to=100, increment=5, width=5,
					command=self._party_partic_note).pack(side="left")
		self.party_partic_stage = ttk.Label(rf, text="", foreground="#555")
		self.party_partic_stage.pack(side="left", padx=4)
		Tooltip(rf, lambda: REG_TIP)
		self.pv_partic.trace_add("write", lambda *a: self._party_partic_note())
		self.pv_region.trace_add("write", lambda *a: self._party_partic_note())
		self._pv_values = []
		self._pv_tok = None

	def _party_partic_note(self):
		tag = self.pv_region.get().strip().upper()
		try:
			v = max(0.0, min(100.0, float(self.pv_partic.get() or 0)))
		except ValueError:
			v = 0
		text = ""
		if tag:
			name = self.data.name(tag) if tag in self.data.countries else "unknown tag"
			text = f"{STAGES[min(4, int(v // 20))]} - region {name}"
		self.party_partic_stage.config(text=text)

	def _party_values_fill(self, tok):
		p = self.party_model
		self._pv_tok = tok
		self._pv_values = list(p.values.get(tok, []))
		self.party_no_slot.set(tok in p.no_slot)
		self.pv_region.set(p.region.get(tok, ""))
		self.pv_partic.set(f"{p.partic.get(tok, 0):g}" if tok in p.region else "0")
		self._value_labels = {self._vlabel(v): v for v in self._value_catalog()}
		self.party_value_pick.config(values=list(self._value_labels))
		self._party_values_redraw()

	def _party_values_redraw(self):
		lb = self.party_values_list
		lb.delete(0, "end")
		sv = self._slot_value(self._pv_tok) if self._pv_tok else None
		shown = 0
		if sv:
			drop = self.party_no_slot.get()
			lb.insert("end", f"{self._vlabel(sv)}  (sub-ideology)" + ("  - dropped" if drop else ""))
			lb.itemconfig("end", foreground="#999" if drop else "#555")
			shown += 0 if drop else 1
		for v in self._pv_values:
			shown += 1
			lb.insert("end", self._vlabel(v) + ("" if shown <= 3 else "  (4th+: not used)"))

	def _party_value_add(self):
		v = self._value_labels.get(self.party_value_pick.get())
		if v and v not in self._pv_values:
			self._pv_values.append(v)
			self._party_values_redraw()

	def _party_value_remove(self):
		sel = self.party_values_list.curselection()
		if not sel:
			return
		i = sel[0]
		if self._slot_value(self._pv_tok):
			if i == 0:  # the sub-ideology's value: dropping it is the checkbox
				self.party_no_slot.set(not self.party_no_slot.get())
				self._party_values_redraw()
				return
			i -= 1
		if 0 <= i < len(self._pv_values):
			del self._pv_values[i]
			self._party_values_redraw()

	def _party_values_apply(self, tok):
		p = self.party_model
		if self._pv_tok != tok:
			return
		if self._pv_values:
			p.values[tok] = list(self._pv_values)
		else:
			p.values.pop(tok, None)
		p.no_slot = [x for x in p.no_slot if x != tok] + ([tok] if self.party_no_slot.get() else [])
		tag = self.pv_region.get().strip().upper()
		if re.fullmatch(r"[A-Z0-9]{3}", tag):
			p.region[tok] = tag
			try:
				p.partic[tok] = max(0.0, min(100.0, float(self.pv_partic.get() or 0)))
			except ValueError:
				p.partic[tok] = 0.0
		else:
			p.region.pop(tok, None)
			p.partic.pop(tok, None)

	def _retoken_values(self, old, new):
		p = self.party_model
		for dct in (p.values, p.region, p.partic):
			if old in dct:
				dct[new] = dct.pop(old)
		p.no_slot = [new if t == old else t for t in p.no_slot]
		if self._pv_tok == old:
			self._pv_tok = new

	# ---------------------------------------------------------------- shared writers
	def _insert_after_last(self, rel, rx, new_lines):
		"""new_lines go after the last line matching rx (the end of the file if none), with its indent."""
		lines = list(self._textfile(self.data.path(rel)).lines)
		hits = [i for i, l in enumerate(lines) if re.search(rx, l)]
		at = hits[-1] if hits else len(lines) - 1
		indent = re.match(r"\s*", lines[at]).group(0) if hits else ""
		lines[at + 1:at + 1] = [indent + x if x.strip() else x for x in new_lines]
		self.write_lines(rel, None, None, lines)

	def _insert_before(self, rel, marker, new_lines):
		lines = list(self._textfile(self.data.path(rel)).lines)
		at = next(i for i, l in enumerate(lines) if marker in l)
		lines[at:at] = new_lines
		self.write_lines(rel, None, None, lines)

	def _textfile(self, path):
		return cd.TextFile(path)

	def _register_tokens(self, tokens, prefix):
		"""Tokens (values, bills, aspects) as dummy ideas and synchronized tokens, after the last of their kind."""
		d = self.data
		for rel, fmt in ((cd.F_PARTY_IDEAS, "{t} = {{ allowed = {{ always = no }} }}"), (cd.F_PARTY_TOKENS, "{t}")):
			lines = list(self._textfile(d.path(rel)).lines)
			hits = [i for i, l in enumerate(lines) if re.match(r"\s*%s\w*\b" % prefix, l)]
			at = hits[-1] if hits else len(lines) - 1
			indent = re.match(r"\s*", lines[at]).group(0) if hits else ""
			lines[at + 1:at + 1] = [indent + fmt.format(t=t) for t in tokens]
			self.write_lines(rel, None, None, lines)

	def _aspect_label(self, a):
		return self.data.label(a, a.replace("rr_aspect_", "").replace("_", " ").title())

	def _multi_list(self, parent, items, height=6):
		f = ttk.Frame(parent)
		lb = tk.Listbox(f, selectmode="multiple", height=height, exportselection=False, width=24)
		for a in items:
			lb.insert("end", self._aspect_label(a))
		sb = ttk.Scrollbar(f, command=lb.yview)
		lb.config(yscrollcommand=sb.set)
		lb.pack(side="left", fill="both", expand=True)
		sb.pack(side="left", fill="y")
		return f, lb

	# ---------------------------------------------------------------- New value
	def new_value_dialog(self):
		d = self.data
		aspects = self._aspect_catalog()
		w = tk.Toplevel(self.root)
		w.title("New value")
		f = ttk.Frame(w, padding=10)
		f.pack(fill="both", expand=True)
		name = tk.StringVar()
		ttk.Label(f, text="Name:").grid(row=0, column=0, sticky="w")
		ttk.Entry(f, textvariable=name, width=36).grid(row=0, column=1, columnspan=2, sticky="we")
		ttk.Label(f, text="What it means:").grid(row=1, column=0, sticky="nw")
		rd = tk.Text(f, width=50, height=4, wrap="word")
		rd.grid(row=1, column=1, columnspan=2, sticky="we", pady=2)
		ttk.Label(f, text="Supports (aspects):").grid(row=2, column=1, sticky="w")
		ttk.Label(f, text="Opposes:").grid(row=2, column=2, sticky="w")
		fs, likes = self._multi_list(f, aspects)
		fs.grid(row=3, column=1, sticky="nsew", padx=(0, 4))
		fo, dislikes = self._multi_list(f, aspects)
		fo.grid(row=3, column=2, sticky="nsew")
		ttk.Label(f, text="Supports / opposes: how a party with this value votes on a bill's aspects. Its icon is made "
						  "by tools/party_gfx/make_law_ui_gfx.py (a coloured disc with its initials).",
				  foreground="#777", wraplength=420).grid(row=4, column=1, columnspan=2, sticky="w", pady=4)

		def create():
			text = name.get().strip()
			if not text:
				return
			tok = "rr_value_" + slug(text)
			if tok in self._value_catalog():
				messagebox.showerror("Country Master", f"{tok} already exists.", parent=w)
				return
			sup = [aspects[i] for i in likes.curselection()]
			opp = [aspects[i] for i in dislikes.curselection()]
			w.destroy()
			self.create_value(tok, text, rd_text, sup, opp)
		rd_text = ""

		def go():
			nonlocal rd_text
			rd_text = rd.get("1.0", "end").strip()
			create()
		bf = ttk.Frame(f)
		bf.grid(row=5, column=1, columnspan=2, sticky="e")
		ttk.Button(bf, text="Create", command=go).pack(side="left")
		ttk.Button(bf, text="Cancel", command=w.destroy).pack(side="left", padx=4)

	def create_value(self, tok, name, rundown, sup, opp):
		d = self.data
		frames = re.findall(r"global\.rr_value_frame@token:rr_value_\w+ = (\d+)", self._mod_text(F_LEG))
		n = max([int(x) for x in frames] or [1]) + 1
		self._register_tokens([tok], "rr_value_")
		lines = [f"\t# {name} (Country Master) # Globus"]
		lines += [f"\tadd_to_array = {{ global.rr_value_likes@token:{tok} = token:{a} }}" for a in sup]
		lines += [f"\tadd_to_array = {{ global.rr_value_dislikes@token:{tok} = token:{a} }}" for a in opp]
		self._insert_before(F_LEG, "# The frame of each value", lines)
		self._insert_after_last(F_LEG, r"global\.rr_value_frame@token:", [f"set_variable = {{ global.rr_value_frame@token:{tok} = {n} }}"])
		lst = lambda xs: ", ".join(f"§Y{self._aspect_label(a)}§!" for a in xs) or "§gnothing in particular§!"
		self.set_loc_in(tok, name, cd.F_PARTY_LOC)
		self.set_loc_in(tok + "_desc", f"{rundown}\n\nSupports: {lst(sup)}\nOpposes: {lst(opp)}", cd.F_PARTY_LOC)
		try:
			self.backup("gfx/interface/parties_ui/rr_value_icons.dds")
			self.backup("interface/RR_parties_ui.gfx")
			runpy.run_path(os.path.join(d.root, F_ICONS), run_name="__main__")
			icon = "icon made"
		except Exception as ex:
			icon = f"icon NOT made ({ex})"
		d._load_loc()
		self._value_labels = {self._vlabel(x): x for x in self._value_catalog()}
		self.party_value_pick.config(values=list(self._value_labels))
		if self._pv_tok and tok not in self._pv_values:
			self._pv_values.append(tok)
		self._party_values_redraw()
		self.set_status(f"Made value {name} ({tok}, frame {n}; {icon}). Save the parties to give it to this party.")

	# ---------------------------------------------------------------- the Laws tab
	def _build_laws(self):
		f = self.laws_tab = ttk.Frame(self.tabs, padding=6)
		self.tabs.add(f, text="Laws")
		self.laws_info = ttk.Label(f, text="", foreground="#555", wraplength=440, justify="left")
		self.laws_info.pack(anchor="w")
		lf = ttk.Frame(f)
		lf.pack(fill="x", pady=4)
		t = self.law_tree = ttk.Treeview(lf, columns=("start", "own", "amend"), height=8, selectmode="browse")
		for col, text, wd in (("#0", "Law", 230), ("start", "In force at start", 90), ("own", "Its own law", 70), ("amend", "Amendments", 80)):
			t.heading(col, text=text)
			t.column(col, width=wd, anchor="w")
		t.pack(side="left", fill="x", expand=True)
		t.bind("<<TreeviewSelect>>", lambda e: self._law_selected())
		of = ttk.Frame(f)
		of.pack(fill="x")
		self.law_start = tk.BooleanVar()
		self.law_own = tk.BooleanVar()
		self.law_a1 = tk.BooleanVar()
		self.law_a2 = tk.BooleanVar()
		for text, var in (("In force at the start", self.law_start), ("The country's own law (it can propose / repeal it)", self.law_own),
						  ("Amendment 1 in force", self.law_a1), ("Amendment 2 in force", self.law_a2)):
			ttk.Checkbutton(of, text=text, variable=var, command=self._law_options).pack(anchor="w")
		self.law_detail = ttk.Label(f, text="", foreground="#333", wraplength=440, justify="left")
		self.law_detail.pack(anchor="w", pady=4)
		af = ttk.Frame(f)
		af.pack(fill="x", pady=4)
		self.law_pick = ttk.Combobox(af, state="readonly", width=40)
		self.law_pick.pack(side="left")
		ttk.Button(af, text="Add to the country", command=self._law_add).pack(side="left", padx=4)
		bf = ttk.Frame(f)
		bf.pack(fill="x", pady=4)
		ttk.Button(bf, text="Remove from the country", command=self._law_remove).pack(side="left")
		ttk.Button(bf, text="New law...", command=self.new_law_dialog).pack(side="left", padx=4)
		bf2 = ttk.Frame(f)
		bf2.pack(fill="x", pady=(0, 4))
		ttk.Button(bf2, text="Save laws", command=self.save_laws).pack(side="left")
		ttk.Button(bf2, text="Revert", command=lambda: self.fill_laws()).pack(side="left", padx=4)
		ttk.Label(f, text="Laws are bills of the Legislature (Globus, RR_political_legislature_effects.txt). A law in force at the "
						  "start is a past law: it shows under Past Laws and works from day one. The country's own laws are "
						  "listed after the common ones in its Current Laws, where it can propose or repeal them. New law makes "
						  "the bill itself: its aspects (who votes for it), any modifiers (one hidden dynamic modifier each, "
						  "rr_bill_modifiers.txt) and a custom tooltip line. Save writes the history file's law lines.",
				  foreground="#777", wraplength=440, justify="left").pack(anchor="w")
		self.law_model = None

	def fill_laws(self):
		d, tag = self.data, self.selected
		if not tag:
			return
		c = d.countries[tag]
		laws = getattr(c, "laws", None)
		self.law_model = laws.copy() if laws else cd.Laws()
		common = set(self._common_bills())
		self._law_labels = {self._law_name(b) + ("  (common)" if b in common else "") + f"  [{b}]": b for b in self._bill_catalog()}
		self.law_pick.config(values=list(self._law_labels))
		self.laws_info.config(text=f"{len(self.law_model.enacted)} in force at the start, {len(self.law_model.unique)} of its own "
								   f"({c.history or 'no history file'}).")
		self._law_tree()

	def _law_name(self, b):
		"""A law's name without the flags in front of it (@CAN) or [commands]."""
		return re.sub(r"\[[^\]]*\]\s*|@[A-Z0-9]{3}\s*", "", self.data.label(b, b)).strip()

	def _law_tree(self, select=None):
		d, l, t = self.data, self.law_model, self.law_tree
		t.delete(*t.get_children())
		for b in dict.fromkeys(l.unique + l.enacted):
			am = l.amend.get(b, 0)
			t.insert("", "end", iid=b, text=" " + self._law_name(b),
					 values=("yes" if b in l.enacted else "", "yes" if b in l.unique else "",
							 {0: "", 1: "1", 2: "2", 3: "1 + 2"}.get(am, str(am)) if b in l.enacted else ""))
		sel = select or (t.get_children()[0] if t.get_children() else None)
		if sel and t.exists(sel):
			t.selection_set(sel)

	def _law_selected(self):
		sel = self.law_tree.selection()
		if not sel:
			return
		b, l = sel[0], self.law_model
		self.law_start.set(b in l.enacted)
		self.law_own.set(b in l.unique)
		am = l.amend.get(b, 0)
		self.law_a1.set(am in (1, 3))
		self.law_a2.set(am in (2, 3))
		bd._LOC = None  # a law made a moment ago has text now
		loc = bd.game_loc(self.data.root, self.data.game or bd.GAME)
		self.law_detail.config(text=f"{b}:\n{self._plain_loc(loc.get(b + '_desc', ''), loc)[:420]}")

	@staticmethod
	def _plain_loc(text, loc, depth=0):
		"""Loc text for showing here: $key$ filled in (a few levels deep), colours, icons and [commands] out."""
		if depth < 4:
			text = re.sub(r"\$([\w.]+)\$", lambda m: LawsMixin._plain_loc(loc.get(m.group(1), ""), loc, depth + 1), text)
		if depth:
			return text
		text = re.sub(r"§.|£\S+\s?|\[[^\]]*\]|@[A-Z0-9]{3}\s?", "", text)
		return text.replace("\\n", "\n").strip()

	def _law_options(self):
		sel = self.law_tree.selection()
		if not sel:
			return
		b, l = sel[0], self.law_model
		l.enacted = [x for x in l.enacted if x != b] + ([b] if self.law_start.get() else [])
		l.unique = [x for x in l.unique if x != b] + ([b] if self.law_own.get() else [])
		am = (1 if self.law_a1.get() else 0) + (2 if self.law_a2.get() else 0)
		if am and b in l.enacted:
			l.amend[b] = am
		else:
			l.amend.pop(b, None)
		if b not in l.enacted and b not in l.unique:
			l.enacted.append(b)  # a law the country has at all is at least one of the two
			self.law_start.set(True)
		self._law_tree(select=b)

	def _law_add(self):
		b = self._law_labels.get(self.law_pick.get())
		if not b:
			return
		l = self.law_model
		if b not in l.enacted and b not in l.unique:
			l.enacted.append(b)
		self._law_tree(select=b)

	def _law_remove(self):
		sel = self.law_tree.selection()
		if not sel:
			return
		b, l = sel[0], self.law_model
		l.enacted = [x for x in l.enacted if x != b]
		l.unique = [x for x in l.unique if x != b]
		l.amend.pop(b, None)
		self._law_tree()

	def save_laws(self):
		d, tag, l = self.data, self.selected, self.law_model
		if not tag or l is None:
			return
		c = d.countries[tag]
		if not c.history:
			messagebox.showinfo("Country Master", "It has no history file to write its laws into (make one on the Overview tab).")
			return
		old = getattr(c, "laws", None) or cd.Laws()
		if l.same(old):
			self.set_status("Nothing changed.")
			return
		rel = c.history
		lines = list(self._textfile(d.path(rel)).lines)
		found = cd.law_lines(parse("\n".join(lines)))
		block = cd.law_block(l) if (l.enacted or l.unique) else []
		if found:
			first = min(e.first for e in found)
			drop = set()
			for e in found:
				drop |= set(range(e.first, e.last + 1))
			if any("### Laws" in lines[i] for i in range(max(0, first - 3), first)):
				block = block[1:]
			new = []
			for i, x in enumerate(lines):
				if i == first:
					new += block
				if i not in drop:
					new.append(x)
		else:
			new = lines + ([""] + block if block else [])
		self.write_lines(rel, None, None, new)
		self.reload_file(rel)
		self.fill_laws()
		self.set_status(f"Saved {tag}'s laws: {len(l.enacted)} in force at the start, {len(l.unique)} of its own.")

	# ---------------------------------------------------------------- New law
	def new_law_dialog(self):
		d, tag = self.data, self.selected
		aspects = self._aspect_catalog()
		catalog = bd.modifier_catalog(d.game or bd.GAME)
		loc = bd.game_loc(d.root, d.game or bd.GAME)
		labels = {f"{bd.modifier_label(m, loc)}  ({m})": m for m in catalog}
		w = tk.Toplevel(self.root)
		w.title("New law")
		f = ttk.Frame(w, padding=10)
		f.pack(fill="both", expand=True)
		v = {k: tk.StringVar() for k in ("name", "flags", "mod", "val")}
		v["flags"].set(tag or "")
		ttk.Label(f, text="Name:").grid(row=0, column=0, sticky="w")
		ttk.Entry(f, textvariable=v["name"], width=44).grid(row=0, column=1, columnspan=3, sticky="we")
		ttk.Label(f, text="Flags before the name:").grid(row=1, column=0, sticky="w")
		ttk.Entry(f, textvariable=v["flags"], width=14).grid(row=1, column=1, sticky="w")
		ttk.Label(f, text="tags, e.g. 'CAN USA' (a country's own law has its flag)", foreground="#777").grid(row=1, column=2, columnspan=2, sticky="w")
		ttk.Label(f, text="Description:").grid(row=2, column=0, sticky="nw")
		desc = tk.Text(f, width=58, height=5, wrap="word")
		desc.grid(row=2, column=1, columnspan=3, sticky="we", pady=2)
		ttk.Label(f, text="Custom tooltip:").grid(row=3, column=0, sticky="nw")
		tip = tk.Text(f, width=58, height=2, wrap="word")
		tip.grid(row=3, column=1, columnspan=3, sticky="we", pady=2)
		ttk.Label(f, text="Aspects it stands for:").grid(row=4, column=1, sticky="w")
		ttk.Label(f, text="Aspects it goes against:").grid(row=4, column=2, sticky="w")
		fa, for_lb = self._multi_list(f, aspects, 5)
		fa.grid(row=5, column=1, sticky="nsew", padx=(0, 4))
		fb, ag_lb = self._multi_list(f, aspects, 5)
		fb.grid(row=5, column=2, sticky="nsew")
		# modifiers: any the game knows (its documentation), typed to narrow the list # Globus
		ttk.Label(f, text="Modifiers:").grid(row=6, column=0, sticky="nw", pady=(6, 0))
		mf = ttk.Frame(f)
		mf.grid(row=6, column=1, columnspan=3, sticky="we", pady=(6, 0))
		box = ttk.Combobox(mf, textvariable=v["mod"], values=list(labels), width=44)
		box.pack(side="left")
		box.bind("<KeyRelease>", lambda e: box.config(values=[x for x in labels if v["mod"].get().lower() in x.lower()]))
		ttk.Entry(mf, textvariable=v["val"], width=8).pack(side="left", padx=4)
		chosen = []
		mlist = tk.Listbox(f, height=5, width=58)
		mlist.grid(row=7, column=1, columnspan=3, sticky="we")

		def redraw():
			mlist.delete(0, "end")
			for k, x in chosen:
				mlist.insert("end", f"{bd.effect_line(k, x, loc)}".replace("§G", "").replace("§R", "").replace("§!", "") + f"   ({k} = {x})")

		def add_mod():
			key = labels.get(v["mod"].get(), v["mod"].get().strip())
			try:
				float(v["val"].get())
			except ValueError:
				messagebox.showerror("Country Master", "The value must be a number (0.05 = 5% for a factor).", parent=w)
				return
			if key not in catalog:
				if not messagebox.askyesno("Country Master", f"{key} is not in the game's list of modifiers. Use it anyway?", parent=w):
					return
			chosen.append((key, v["val"].get().strip()))
			redraw()

		def rem_mod():
			for i in reversed(mlist.curselection()):
				del chosen[i]
			redraw()
		ttk.Button(mf, text="Add", command=add_mod).pack(side="left")
		ttk.Button(mf, text="Remove", command=rem_mod).pack(side="left", padx=2)
		own, start = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
		ttk.Checkbutton(f, text=f"{tag}'s own law (it can propose / repeal it)", variable=own).grid(row=8, column=1, columnspan=3, sticky="w")
		ttk.Checkbutton(f, text="In force at the start (a past law)", variable=start).grid(row=9, column=1, columnspan=3, sticky="w")

		def create():
			name = v["name"].get().strip()
			if not name:
				return
			tok = "rr_bill_" + slug(name)
			if tok in self._bill_catalog():
				messagebox.showerror("Country Master", f"{tok} already exists.", parent=w)
				return
			spec = dict(tok=tok, name=name, flags=v["flags"].get().split(), desc=desc.get("1.0", "end").strip(),
						tip=tip.get("1.0", "end").strip(), pro=[aspects[i] for i in for_lb.curselection()],
						con=[aspects[i] for i in ag_lb.curselection()], mods=list(chosen), own=own.get(), start=start.get())
			w.destroy()
			self.create_law(spec)
		bf = ttk.Frame(f)
		bf.grid(row=10, column=1, columnspan=3, sticky="e", pady=6)
		ttk.Button(bf, text="Create", command=create).pack(side="left")
		ttk.Button(bf, text="Cancel", command=w.destroy).pack(side="left", padx=4)

	def create_law(self, s):
		d = self.data
		tok = s["tok"]
		self._register_tokens([tok], "rr_bill_")
		lines = [f"\t# {s['name']} (Country Master): no amendments # Globus"]
		lines += [f"\tadd_to_array = {{ global.rr_bill_for@token:{tok} = token:{a} }}" for a in s["pro"]]
		lines += [f"\tadd_to_array = {{ global.rr_bill_against@token:{tok} = token:{a} }}" for a in s["con"]]
		lines += [f"\tset_variable = {{ global.rr_bill_no_amend@token:{tok} = 1 }}"]
		self._insert_before(F_LEG, "# What each value supports / opposes", lines)
		# its hidden modifier (any modifier, plus the custom tooltip), then the sync effect and the effects text # Globus
		for rel in (bd.F_MODS, bd.F_SYNC, bd.F_EFFECTS_LOC):
			self.backup(rel)
		blocks = bd.read_modifiers(d.root)
		pairs = list(s["mods"]) + ([("custom_modifier_tooltip", tok + "_tt")] if s["tip"] else [])
		blocks[tok + "_mod"] = pairs
		bd.write_modifiers(blocks, d.root)
		bd._LOC = None
		if s["tip"]:
			self.set_loc_in(tok + "_tt", s["tip"], F_WIN_LOC)
		flags = "".join(f"@{t.upper()}" for t in s["flags"] if re.fullmatch(r"[A-Za-z0-9]{3}", t))  # static flag icons work everywhere # Globus
		self.set_loc_in(tok, (flags + " " if flags else "") + s["name"], F_WIN_LOC)
		asp = lambda xs, c: ", ".join(f"§{c}{self._aspect_label(a)}§!" for a in xs)
		aspects = ("§YAspects:§! " + ", ".join(x for x in ((f"for {asp(s['pro'], 'G')}" if s["pro"] else ""),
														   (f"against {asp(s['con'], 'R')}" if s["con"] else "")) if x)) if s["pro"] or s["con"] else ""
		body = "\n".join(x for x in (s["desc"], aspects, "§YIn force:§!", f"${tok}_effects$") if x)
		self.set_loc_in(tok + "_desc", body, F_WIN_LOC)
		bd._LOC = None
		bd.regenerate(d.root, d.game or bd.GAME)
		d._load_loc()
		l = self.law_model
		if l is not None:
			if s["start"]:
				l.enacted.append(tok)
			if s["own"]:
				l.unique.append(tok)
			if not s["start"] and not s["own"]:
				l.enacted.append(tok)
		self.fill_laws_keep()
		self.set_status(f"Made law {s['name']} ({tok}): {len(s['mods'])} modifiers. Press Save laws to give it to {self.selected}.")

	def fill_laws_keep(self):
		"""The law list again (after a new law) without losing unsaved changes."""
		model = self.law_model
		self.fill_laws()
		if model is not None:
			self.law_model = model
			self._law_tree()
