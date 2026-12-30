"""Bills (laws) of Globus's Legislature: their modifiers, and the files made from them.

Every bill rr_bill_<name> has its own hidden dynamic modifier, and so may each of its amendments, in
common/dynamic_modifiers/rr_bill_modifiers.txt:
	rr_bill_<name>_mod, rr_bill_<name>_amend1_mod, rr_bill_<name>_amend2_mod
Any modifier the game knows can go in them (they hold plain numbers), plus
custom_modifier_tooltip = <loc key> for a line of text about what the bill does by other means.

From that file this module writes:
	common/scripted_effects/RR_bill_modifiers_sync.txt	rr_bill_modifiers_sync: adds / removes each
		modifier to match the country's bills in force (rr_bills_enacted) and their amendments
		(rr_bill_amend@<bill>: 1, 2, 3 = both)
	localisation/english/RR_bill_effects_l_english.yml	<bill>_effects, <bill>_amend1_effects, ...:
		what each modifier does, in the game's own words ("Stability: +5%"), for the bills'
		descriptions ($<bill>_effects$) and the Past Laws tooltips

Run it after changing the modifiers by hand:  python bill_data.py
The Country Master's Laws tab calls the same functions. # Globus
"""
import os
import re

MOD = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
GAME = r"C:/Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV"
F_MODS = "common/dynamic_modifiers/rr_bill_modifiers.txt"
F_SYNC = "common/scripted_effects/RR_bill_modifiers_sync.txt"
F_EFFECTS_LOC = "localisation/english/RR_bill_effects_l_english.yml"
F_DOCS = "documentation/modifiers_documentation.md"

MODS_HEADER = """#################################################
#	Bills in force (RR_political_legislature_effects.txt): each bill's own hidden modifier (no icon, so no
#	national spirit), rr_bill_<name>_mod, and its amendments' (_amend1_mod, _amend2_mod). Any modifier
#	works; custom_modifier_tooltip adds a line of text. rr_bill_modifiers_sync (RR_bill_modifiers_sync.txt)
#	adds and removes them; after changing this file run tools/country_master/bill_data.py (the Country
#	Master's Laws tab does it itself) so that file and the effects text (RR_bill_effects_l_english.yml)
#	follow. # Globus
################################################
"""

# shown as a percentage besides every *_factor
PERCENT = {"monthly_population", "consumer_goods_expected_value", "research_speed_factor", "army_org_factor"}
# more is worse
BAD_WHEN_UP = ("cost", "consumer_goods", "attrition", "penalty", "_use", "weekly_casualties", "tension")


def _tokens(text):
	text = re.sub(r"#[^\n]*", "", text)
	return re.findall(r'"[^"]*"|[{}=]|[^\s{}=]+', text)


def parse_blocks(text):
	"""Top-level 'name = { key = value ... }' blocks: {name: [(key, value), ...]} (nested blocks kept as text)."""
	t = _tokens(text)
	out, i = {}, 0
	while i < len(t):
		if i + 2 < len(t) and t[i + 1] == "=" and t[i + 2] == "{":
			name, i, depth, body = t[i], i + 3, 1, []
			while i < len(t) and depth:
				if t[i] == "{":
					depth += 1
				elif t[i] == "}":
					depth -= 1
					if not depth:
						break
				body.append(t[i])
				i += 1
			pairs, k = [], 0
			while k < len(body):
				if k + 2 < len(body) and body[k + 1] == "=" and body[k + 2] != "{":
					pairs.append((body[k], body[k + 2].strip('"')))
					k += 3
				else:
					k += 1
			out[name] = pairs
		i += 1
	return out


def read_modifiers(mod=MOD):
	path = os.path.join(mod, F_MODS)
	if not os.path.exists(path):
		return {}
	with open(path, encoding="utf-8-sig") as fh:
		return parse_blocks(fh.read())


def write_modifiers(blocks, mod=MOD):
	"""Writes rr_bill_modifiers.txt from {name: [(key, value), ...]} (order kept)."""
	lines = [MODS_HEADER]
	for name, pairs in blocks.items():
		lines.append(f"{name} = {{")
		lines += [f"\t{k} = {v}" for k, v in pairs]
		lines += ["}", ""]
	with open(os.path.join(mod, F_MODS), "w", encoding="utf-8", newline="\r\n") as fh:
		fh.write("\n".join(lines))


def bills_of(blocks):
	"""{bill: [part, ...]} with part '' (the bill), 'amend1', 'amend2' for the modifiers there are."""
	out = {}
	for name in blocks:
		m = re.match(r"^(rr_bill_\w+?)(?:_(amend[12]))?_mod$", name)
		if m:
			out.setdefault(m.group(1), []).append(m.group(2) or "")
	return out


def write_sync(blocks, mod=MOD):
	bills = bills_of(blocks)
	L = ["#################################################",
		 "#	Written by tools/country_master/bill_data.py from common/dynamic_modifiers/rr_bill_modifiers.txt:",
		 "#	do not edit, run it again. rr_bill_modifiers_sync (country) gives the country the hidden modifier",
		 "#	of every bill it has in force, and of their amendments (rr_bill_amend@<bill>: 1, 2, 3 = both), and",
		 "#	takes away the others. Called by rr_bills_effects_update (RR_political_legislature_effects.txt). # Globus",
		 "################################################", "", "rr_bill_modifiers_sync = {"]
	for bill, parts in bills.items():
		for part in sorted(parts):
			mod_name = f"{bill}_{part}_mod" if part else f"{bill}_mod"
			cond = [f"\t\t\tis_in_array = {{ rr_bills_enacted = token:{bill} }}"]
			if part == "amend1":
				cond += ["\t\t\tOR = {",
						 f"\t\t\t\tcheck_variable = {{ var = rr_bill_amend@token:{bill} value = 1 compare = equals }}",
						 f"\t\t\t\tcheck_variable = {{ var = rr_bill_amend@token:{bill} value = 3 compare = equals }}",
						 "\t\t\t}"]
			elif part == "amend2":
				cond += [f"\t\t\tcheck_variable = {{ rr_bill_amend@token:{bill} > 1.5 }}"]
			L += ["\tif = {", "\t\tlimit = {"] + cond + ["\t\t}",
				  f"\t\tif = {{ limit = {{ NOT = {{ has_dynamic_modifier = {{ modifier = {mod_name} }} }} }} add_dynamic_modifier = {{ modifier = {mod_name} }} }}",
				  "\t}",
				  f"\telse_if = {{ limit = {{ has_dynamic_modifier = {{ modifier = {mod_name} }} }} remove_dynamic_modifier = {{ modifier = {mod_name} }} }}"]
	# debug mode: which modifiers the country holds now, in game.log # Globus
	L += ["\tif = {", "\t\tlimit = { is_debug = yes }",
		  '\t\tlog = "[GetDateText] [THIS.GetName]: [?rr_bills_enacted^num] laws in force; their modifiers:"']
	for bill, parts in bills.items():
		for part in sorted(parts):
			mod_name = f"{bill}_{part}_mod" if part else f"{bill}_mod"
			L.append(f'\t\tif = {{ limit = {{ has_dynamic_modifier = {{ modifier = {mod_name} }} }} log = "  {mod_name}" }}')
	L += ["\t}", "}", ""]
	with open(os.path.join(mod, F_SYNC), "w", encoding="utf-8", newline="\r\n") as fh:
		fh.write("\n".join(L))


_LOC = None


def game_loc(mod=MOD, game=GAME):
	"""Every english loc key -> text, the game's then the mod's (the mod's win)."""
	global _LOC
	if _LOC is not None:
		return _LOC
	out = {}
	rx = re.compile(r'^\s*([\w.\-]+):\d*\s*"(.*)"\s*(?:#.*)?$')
	for root in (os.path.join(game, "localisation", "english"), os.path.join(mod, "localisation", "english")):
		for dp, _, files in os.walk(root):
			for f in files:
				if not f.endswith(".yml"):
					continue
				try:
					with open(os.path.join(dp, f), encoding="utf-8-sig", errors="replace") as fh:
						for line in fh:
							m = rx.match(line)
							if m:
								out[m.group(1)] = m.group(2)
				except OSError:
					pass
	_LOC = out
	return out


def modifier_label(key, loc=None):
	loc = loc if loc is not None else game_loc()
	u = key.upper()
	for k in (f"MODIFIER_{u}", f"MODIFIER_GLOBAL_{u}", u, key, f"modifier_{key}"):
		if k in loc and loc[k] and "$" not in loc[k]:
			return re.sub(r"§.|£\S+", "", loc[k]).strip()
	return key.replace("_", " ").capitalize()


def is_percent(key):
	return key.endswith("_factor") or key in PERCENT


def effect_line(key, value, loc=None):
	"""'Stability: §G+5%§!' for one modifier line ('$key$' for a custom tooltip)."""
	if key == "custom_modifier_tooltip":
		return f"${value}$"
	try:
		v = float(value)
	except ValueError:
		return f"{modifier_label(key, loc)}: {value}"
	bad = any(b in key for b in BAD_WHEN_UP)
	good = (v > 0) != bad
	if is_percent(key):
		num = f"{v * 100:+.0f}%" if abs(v * 100 - round(v * 100)) < 1e-9 else f"{v * 100:+.1f}%"
	else:
		num = f"{v:+g}"
	return f"{modifier_label(key, loc)}: §{'G' if good else 'R'}{num}§!"


def write_effects_loc(blocks, mod=MOD, game=GAME):
	loc = game_loc(mod, game)
	L = ["l_english:", "", " # Written by tools/country_master/bill_data.py from common/dynamic_modifiers/rr_bill_modifiers.txt:",
		 " # what each bill's (and amendment's) hidden modifier does. Do not edit: run it again. # Globus"]
	for name, pairs in blocks.items():
		if not name.endswith("_mod"):
			continue
		text = "\\n".join(effect_line(k, v, loc) for k, v in pairs) or "§gNothing yet.§!"
		L.append(f' {name[:-4]}_effects:0 "{text}"')
	with open(os.path.join(mod, F_EFFECTS_LOC), "w", encoding="utf-8-sig", newline="\n") as fh:
		fh.write("\n".join(L) + "\n")


def modifier_catalog(game=GAME):
	"""Every modifier the game knows (its documentation), for a picker. Templated ones (<Ideology>_drift) left out."""
	path = os.path.join(game, F_DOCS)
	if not os.path.exists(path):
		return []
	with open(path, encoding="utf-8", errors="replace") as fh:
		names = re.findall(r"^## ([a-z0-9_]+)\s*$", fh.read(), re.M)
	return sorted(set(names))


def regenerate(mod=MOD, game=GAME):
	blocks = read_modifiers(mod)
	write_sync(blocks, mod)
	write_effects_loc(blocks, mod, game)
	return blocks


if __name__ == "__main__":
	b = regenerate()
	print(f"{len(bills_of(b))} bills, {len(b)} modifiers: wrote {F_SYNC} and {F_EFFECTS_LOC}")
