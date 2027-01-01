"""Tally-style billing export, one row per Sales Order line."""

import difflib
import re

import frappe
from frappe.utils import cint, flt, formatdate, getdate

from alpinos.company_scope.helpers import restrict_company


# Indian States + UTs, longest-first so "Uttar Pradesh" wins over a bare "Pradesh".
_INDIAN_STATES = sorted(
	[
		"Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
		"Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa",
		"Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka",
		"Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
		"Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
		"Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
	],
	key=len,
	reverse=True,
)


# First digits of a PIN code -> state, for an address that names no state (or a typo of one).
_PIN_STATE = {
	"11": "Delhi", "12": "Haryana", "13": "Haryana", "14": "Punjab", "15": "Punjab", "16": "Punjab",
	"17": "Himachal Pradesh", "18": "Jammu and Kashmir", "19": "Jammu and Kashmir", "20": "Uttar Pradesh",
	"21": "Uttar Pradesh", "22": "Uttar Pradesh", "23": "Uttar Pradesh", "25": "Uttar Pradesh",
	"27": "Uttar Pradesh", "28": "Uttar Pradesh", "30": "Rajasthan", "31": "Rajasthan", "32": "Rajasthan",
	"33": "Rajasthan", "34": "Rajasthan", "36": "Gujarat", "37": "Gujarat", "38": "Gujarat", "39": "Gujarat",
	"40": "Maharashtra", "41": "Maharashtra", "42": "Maharashtra", "43": "Maharashtra", "44": "Maharashtra",
	"45": "Madhya Pradesh", "46": "Madhya Pradesh", "47": "Madhya Pradesh", "48": "Madhya Pradesh",
	"49": "Chhattisgarh", "50": "Telangana", "52": "Andhra Pradesh", "53": "Andhra Pradesh",
	"56": "Karnataka", "57": "Karnataka", "58": "Karnataka", "59": "Karnataka", "60": "Tamil Nadu",
	"61": "Tamil Nadu", "62": "Tamil Nadu", "63": "Tamil Nadu", "64": "Tamil Nadu", "67": "Kerala",
	"68": "Kerala", "69": "Kerala", "70": "West Bengal", "71": "West Bengal", "72": "West Bengal",
	"73": "West Bengal", "74": "West Bengal", "75": "Odisha", "76": "Odisha", "77": "Odisha", "78": "Assam",
}
# Where the first two digits are shared, more of them decide.
_PIN_STATE_LONG = {
	"403": "Goa", "160": "Chandigarh", "605": "Puducherry", "744": "Andaman and Nicobar Islands",
	"39621": "Dadra and Nagar Haveli and Daman and Diu", "39623": "Dadra and Nagar Haveli and Daman and Diu",
}
# Short names an address uses for a state whose full name it rarely spells out.
_STATE_ALIASES = {
	"Dadra and Nagar Haveli": "Dadra and Nagar Haveli and Daman and Diu",
	"Daman and Diu": "Dadra and Nagar Haveli and Daman and Diu",
	"Pondicherry": "Puducherry",
	"Orissa": "Odisha",
	"New Delhi": "Delhi",
}
_PIN_RE = re.compile(r"(?<![0-9])[1-9][0-9]{5}(?![0-9])")


# GSTIN state codes: a billing address with no place in it is in its GSTIN's state.
_GST_STATE = {
	"01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
	"06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
	"12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
	"18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
	"24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
	"30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
	"35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}


def _pin_state(pincode):
	pincode = (pincode or "").strip()
	if not pincode:
		return ""
	return _PIN_STATE_LONG.get(pincode[:5]) or _PIN_STATE_LONG.get(pincode[:3]) or _PIN_STATE.get(pincode[:2]) or ""


def _letters(value):
	return re.sub(r"[^a-z]", "", (value or "").lower())


def _named_state(part):
	"""The state a part of an address names, allowing for a misspelling ("westebengal",
	"Maharastra"), or ""."""
	for s in _INDIAN_STATES:
		if re.search(r"\b" + re.escape(s) + r"\b", part, re.IGNORECASE):
			return s
	for alias, s in _STATE_ALIASES.items():
		if re.search(r"\b" + re.escape(alias) + r"\b", part, re.IGNORECASE):
			return s
	words = _letters(part)
	if 4 <= len(words) <= 24:
		best = max(_INDIAN_STATES, key=lambda s: difflib.SequenceMatcher(None, words, _letters(s)).ratio())
		if difflib.SequenceMatcher(None, words, _letters(best)).ratio() >= 0.85:
			return best
	return ""


def _scp_from_free_text(text):
	"""{state, city, pincode} read from an address as it is printed.

	The PIN code is the LAST six-digit number in the text. The state is the one named in the
	last few parts of the address, where an address states it -- a state name earlier on is a
	street ("Old Delhi Road, ... Kolkata") -- else the PIN code's. The city is the part just
	before the state (or the PIN code)."""
	t = " ".join((text or "").replace("\n", " ").split())
	if not t:
		return {"state": "", "city": "", "pincode": ""}
	pins = _PIN_RE.findall(t)
	pincode = pins[-1] if pins else ""
	parts = [p.strip(" .()") for p in re.split(r",| - |\n", t) if p.strip(" .()")]
	tail = [i for i in range(len(parts) - 1, -1, -1)
		if _letters(_PIN_RE.sub("", parts[i])) not in ("", "india")][:3]
	pin_state = _pin_state(pincode)
	state, at = "", None
	for i in tail:
		part = _PIN_RE.sub("", parts[i])
		named = _named_state(part)
		if not named:
			continue
		# "Delhi Gate Road, Surat 395003": a state name inside a longer part is a street or a
		# landmark, so it only counts when the PIN code agrees with it.
		rest = _letters(re.sub(r"(?i)\b" + re.escape(named) + r"\b", "", part))
		if rest and _letters(part) != rest and pin_state and pin_state != named:
			continue
		state, at = named, i
		break
	if not state:
		state = pin_state
		at = next((i for i in range(len(parts) - 1, -1, -1) if pincode and pincode in parts[i]), None)
	city = ""
	if at is not None:
		head = _PIN_RE.sub("", parts[at])
		if state and re.search(r"(?i)\b" + re.escape(state) + r"\b", head):
			head = re.split(r"(?i)\b" + re.escape(state) + r"\b", head)[0]
		elif _named_state(head):
			head = ""
		# Only the place name: "426 & 428 JAMMU-180003" is plot numbers, then the city.
		m = re.search(r"([A-Za-z][A-Za-z .]*?)[\s.-]*$", head.strip(" .-()"))
		head = m.group(1).strip(" .-") if m else ""
		if head:
			city = head  # "Bengaluru 560102" or "Hyderabad Telangana 501401" in one part
		else:
			for p in reversed(parts[:at]):
				c = _PIN_RE.sub("", p)
				# "Teh- Rajpura Dist- Patiala", "Tiruvallur District CHENNAI": the place after it.
				m = re.search(r"(?i)\bdist(rict)?\b[\s.:-]*([A-Za-z][A-Za-z .]*)$", c)
				c = m.group(2) if m else re.sub(r"(?i)\bindia\b", "", c)
				c = " ".join(c.split()).strip(" .-()")
				if c and not c.isdigit():
					city = c
					break
	return {"state": state, "city": city, "pincode": pincode}


def _split_address(text, max_len=60, max_lines=6):
	"""Greedy word-wrap into <=max_len chunks (break on space), padded to max_lines."""
	lines, cur = [], ""
	for w in (text or "").split():
		if not cur:
			cur = w
		elif len(cur) + 1 + len(w) <= max_len:
			cur += " " + w
		else:
			lines.append(cur)
			cur = w
			if len(lines) >= max_lines:
				break
	if cur and len(lines) < max_lines:
		lines.append(cur)
	lines += [""] * (max_lines - len(lines))
	return lines[:max_lines]


def _voucher_type(registration_type, state):
	gujarat = (state or "").strip().lower() == "gujarat"
	if registration_type == "Registered":
		return "B to B GST Sales Offline" if gujarat else "B to B IGST Sales Offline"
	return "B to C GST Sales Offline" if gujarat else "B to C IGST Sales Offline"


def _picklist_map(so_name, pick_list=None):
	"""Picked qty + box per (item, source table) from the submitted Pick List(s).

	Keying by source table keeps a SKU that appears in both the Items section and a
	sample section reporting each section's qty on its own row.

	With `pick_list` the figures come from that one part only (Changes(HP) #63): an order
	dispatched in two parts must report 100 against Part 1 and 50 against Part 2, never 150
	on either.
	"""
	rows = frappe.db.sql(
		"""
		SELECT pli.item_code,
			CASE WHEN IFNULL(pli.custom_source_table, '') IN
				('Marketing Freebies', 'Scheme Table', 'Additional Units')
				THEN pli.custom_source_table ELSE 'Items' END AS src,
			SUM(IFNULL(NULLIF(pli.picked_qty, 0), pli.qty)) AS qty,
			SUM(IFNULL(pli.custom_box, 0)) AS box
		FROM `tabPick List Item` pli
		INNER JOIN `tabPick List` pl ON pl.name = pli.parent AND pl.docstatus = 1
		WHERE (pl.custom_sales_order_id = %(so)s OR pli.sales_order = %(so)s)
			AND IFNULL(pli.custom_bundle_parent, '') = ''
			AND (%(pl)s IS NULL OR pl.name = %(pl)s)
		GROUP BY pli.item_code, src
		""",
		{"so": so_name, "pl": pick_list},
		as_dict=True,
	)
	return {(r.item_code, r.src): r for r in rows}


def _combo_picklist_map(so_name, pick_list=None):
	"""Picked qty + box per (component item, combo SKU) for combo-component Pick List rows.

	Kept apart from the standalone 'Items' picks so a combo line reports its own picked qty.
	"""
	rows = frappe.db.sql(
		"""
		SELECT pli.item_code, pli.custom_bundle_parent AS combo,
			SUM(IFNULL(NULLIF(pli.picked_qty, 0), pli.qty)) AS qty,
			SUM(IFNULL(pli.custom_box, 0)) AS box
		FROM `tabPick List Item` pli
		INNER JOIN `tabPick List` pl ON pl.name = pli.parent AND pl.docstatus = 1
		WHERE (pl.custom_sales_order_id = %(so)s OR pli.sales_order = %(so)s)
			AND IFNULL(pli.custom_bundle_parent, '') <> ''
			AND (%(pl)s IS NULL OR pl.name = %(pl)s)
		GROUP BY pli.item_code, pli.custom_bundle_parent
		""",
		{"so": so_name, "pl": pick_list},
		as_dict=True,
	)
	return {(r.item_code, r.combo): r for r in rows}


def _pl_header(so_name, pick_list=None):
	"""Dispatch header (transporter, PO no, gate, total box/weight, updated-on).

	With `pick_list` the header belongs to that part alone, so Part 2's totals and PO
	number never overwrite Part 1's (Changes(HP) #63).
	"""
	pls = frappe.db.sql(
		"""
		SELECT name, custom_transporter, custom_po_no, custom_gate, custom_total_box,
		       custom_gross_weight, modified
		FROM `tabPick List`
		WHERE custom_sales_order_id = %(so)s AND docstatus = 1
			AND (%(pl)s IS NULL OR name = %(pl)s)
		ORDER BY modified DESC
		""",
		{"so": so_name, "pl": pick_list}, as_dict=True,
	)
	if not pls:
		return {}
	# Sticker grand total (custom_total_box) across the SO's submitted Pick List(s).
	total_box = sum(flt(p.custom_total_box) for p in pls)
	total_weight = sum(flt(p.custom_gross_weight) for p in pls)
	# Latest Delivery Note modified for this SO, so a post-dispatch DN edit updates the cell too.
	dn_mod = frappe.db.sql(
		"""
		SELECT MAX(dn.modified) AS m
		FROM `tabDelivery Note` dn
		INNER JOIN `tabDelivery Note Item` dni ON dni.parent = dn.name
		WHERE dni.against_sales_order = %(so)s AND dn.docstatus < 2
		""",
		{"so": so_name},
	)
	updated_on = pls[0].modified
	if dn_mod and dn_mod[0][0] and dn_mod[0][0] > updated_on:
		updated_on = dn_mod[0][0]
	_gate = (pls[0].custom_gate or "").strip()
	_po = pls[0].custom_po_no or ""
	_transporter = pls[0].custom_transporter or ""
	# Box count is whole; show it without a trailing ".0".
	_box_str = str(int(total_box)) if float(total_box).is_integer() else ("%g" % total_box)
	terms_of_delivery = (
		"PL PO No: {po} / Total Box: {box} / Total Weight: {wt} / Transporter: {tr}".format(
			po=_po, box=_box_str, wt="%.2f" % flt(total_weight), tr=_transporter
		)
	)
	return {
		"transporter": _transporter,
		"pl_po_no": _po,
		"gate_no": ("Gate No. : " + _gate) if _gate else "",
		"total_box": total_box,
		"total_weight": total_weight,
		"pl_dn_updated_on": updated_on,
		"terms_of_delivery": terms_of_delivery,
	}


def _with_buyer_id(terms_of_delivery, buyer):
	"""Terms of Delivery ending with the order's Buyer ID (Changes(HP) #122).

	"PL PO No: 1 / Total Box: 24 / Total Weight: 229.20 / Transporter: Delhivery / Buyer ID: OBM-2026-00655".
	A row without a Pick List has no dispatch part, so it reads "Buyer ID: ..." alone.
	"""
	terms_of_delivery = terms_of_delivery or ""
	if terms_of_delivery:
		return f"{terms_of_delivery} / Buyer ID: {buyer or ''}"
	return f"Buyer ID: {buyer}" if buyer else ""


def _combined_addr(city, state, pincode, mobile, pin_label):
	"""Labeled single-cell address per the Final Format."""
	parts = []
	if city:
		parts.append(f"City - {city}")
	if state:
		parts.append(f"State - {state}")
	if pincode:
		parts.append(f"{pin_label} - {pincode}")
	if mobile:
		parts.append(f"(M) - {mobile}")
	return " , ".join(parts)


def _buyer_rows(customer, cache):
	"""The order's own buyer's address rows that carry a state (parent, children and every
	master of the same business) -- never another buyer's, whatever its site is called."""
	if customer not in cache:
		from alpinos.sales_order_offline_buyer import masters_for_customer_business

		masters = masters_for_customer_business(customer) if customer else []
		cache[customer] = frappe.db.sql(
			"""
			SELECT parent, site_name, address_line, city, state, pincode, country
			FROM `tabBuyer Address`
			WHERE parenttype = 'Buyer Master' AND parent IN %(m)s AND IFNULL(state, '') <> ''
			ORDER BY parent, idx
			""",
			{"m": tuple(masters) or ("",)},
			as_dict=True,
		) if masters else []
	return cache[customer]


def _scp_for_site(customer, site_name, cache):
	"""{city, state, pincode} of the order's own buyer's row for its site, or {}."""
	site = (site_name or "").strip().lower()
	if not site:
		return {}
	for row in _buyer_rows(customer, cache):
		if (row.site_name or "").strip().lower() == site:
			return {"state": row.state or "", "city": row.city or "", "pincode": row.pincode or ""}
	return {}


def _address(name):
	if not name:
		return {}
	return dict(
		frappe.db.get_value(
			"Address", name,
			["state", "city", "pincode", "address_line1", "address_line2"],
			as_dict=True,
		)
		or {}
	)


def _has_scp(d):
	"""True when an address dict carries any of state / city / pincode."""
	return bool(d.get("state") or d.get("city") or d.get("pincode"))


def _scp_for_text(customer, text, cache):
	"""{state, city, pincode} for an address printed on the order.

	The buyer's own row for that address gives the state and PIN code when it is the same
	address -- its line followed by its city / state / PIN code, or carrying its PIN code --
	because Sales typed them there; the city stays as the address prints it. Otherwise all
	three are read from the printed text, so the columns always describe the address beside
	them."""
	parsed = _scp_from_free_text(text)
	words = re.findall(r"[a-z0-9]+", (text or "").lower())
	for row in _buyer_rows(customer, cache):
		head = re.findall(r"[a-z0-9]+", (row.address_line or "").lower())
		if not head or words[: len(head)] != head:
			continue
		tail = [w for w in words[len(head):] if w != "india"]
		extra = set(re.findall(r"[a-z0-9]+", " ".join([row.city or "", row.state or "", row.country or "", row.pincode or ""]).lower()))
		pin = (row.pincode or "").strip()
		same = not tail or (len(tail) <= 8 and (set(tail) <= extra or (pin and pin in tail)))
		if same and (not parsed["pincode"] or not pin or pin == parsed["pincode"]):
			# The city as the address prints it ("Chennai"), else the row's.
			return {"state": row.state or "", "city": parsed["city"] or row.city or "", "pincode": pin or parsed["pincode"]}
	return parsed


def _submitted_parts(so_name):
	"""The order's submitted Pick Lists, oldest dispatch first -- Part 1, Part 2, ..."""
	return frappe.db.sql(
		"""
		SELECT name, custom_dispatch_date, custom_invoice_no, creation
		FROM `tabPick List`
		WHERE custom_sales_order_id = %(so)s AND docstatus = 1
		ORDER BY IFNULL(custom_dispatch_date, '9999-12-31') ASC, creation ASC
		""",
		{"so": so_name}, as_dict=True,
	)


def _part_invoice_no(part, order_invoice="", first=False):
	"""The invoice for ONE part, or blank.

	Changes(HP) #63: "Keep the Invoice No. blank for the partial Pick List unless an
	invoice is specifically linked to that particular part." The Sales Order's own
	custom_invoice_no is deliberately not used as a fallback -- it is the number the
	invoice-sync import stamped for the order as a whole, and showing it against every
	part is exactly the bug: Part 2 would carry Part 1's invoice.

	The order's number is Part 1's (the upload writes a plain SOR-... reference to the order),
	so Part 1 falls back to it, and a later part never shows it: a Pick List or Delivery Note
	made after the order was invoiced fetches the order's number when it is made (fetch_from),
	which is not that part's invoice (SOR-2627-07969/2, 12 Dec 2026).
	"""
	from alpinos.partial_po_ref import part_invoice_no

	return part_invoice_no(_own_part_invoice_no(part), order_invoice, first)


def _own_part_invoice_no(part):
	"""The number recorded on the part's own Pick List, else on a Delivery Note made from it."""
	if (part.get("custom_invoice_no") or "").strip():
		return part["custom_invoice_no"].strip()
	# A Delivery Note raised from this part may carry it instead.
	dn_invoice = frappe.db.sql(
		"""
		SELECT dn.custom_invoice_no
		FROM `tabDelivery Note` dn
		INNER JOIN `tabDelivery Note Item` dni ON dni.parent = dn.name
		WHERE dni.against_pick_list = %(pl)s AND dn.docstatus < 2
			AND IFNULL(dn.custom_invoice_no, '') <> ''
		ORDER BY dn.modified DESC LIMIT 1
		""",
		{"pl": part["name"]},
	)
	return (dn_invoice[0][0] or "").strip() if dn_invoice else ""


def _orders_in_range(so_filters, date_range):
	"""The orders dated in the range, and the orders with a submitted Pick List dated in it."""
	order_by = "custom_dispatch_date asc, name asc"
	if not date_range:
		return frappe.get_all("Sales Order", filters=so_filters, pluck="name", order_by=order_by)
	between = ["between", [date_range[0], date_range[1]]]
	names = set(frappe.get_all("Sales Order", filters=dict(so_filters, custom_dispatch_date=between), pluck="name"))
	by_part = {
		s for s in frappe.get_all(
			"Pick List", filters={"docstatus": 1, "custom_dispatch_date": between}, pluck="custom_sales_order_id"
		) if s and s not in names
	}
	if by_part:
		rest = [[k] + list(v) if isinstance(v, (list, tuple)) else [k, "=", v] for k, v in so_filters.items()]
		names |= set(frappe.get_all("Sales Order", filters=rest + [["name", "in", list(by_part)]], pluck="name"))
	if not names:
		return []
	return frappe.get_all("Sales Order", filters={"name": ["in", list(names)]}, pluck="name", order_by=order_by)


def _part_invoice_fetched(so, invoice_no, first):
	"""Is this part's invoice PDF already fetched? Part 1's is the order's own PDF; a later
	part's is the PDF the sync attached to the order under that part's invoice number."""
	if first:
		return bool((so.get("custom_invoice_pdf") or "").strip())
	if not invoice_no:
		return False
	from alpinos.sales_order_invoices import attached_invoice_pdf

	return bool(attached_invoice_pdf(so.name, invoice_no))


def _part_dispatch_date(part, so):
	"""That part's own dispatch date; the order's only when the part has none."""
	return part.get("custom_dispatch_date") or so.get("custom_dispatch_date")


def get_columns():
	def col(label, fn, w=120, ft="Data"):
		return {"label": label, "fieldname": fn, "fieldtype": ft, "width": w}

	# Column order follows the client's Final Format.
	cols = [
		col("Invoice No", "invoice_no", 100),
		# Dispatch / Order dates are emitted as dd-MM-yyyy text so the export matches the screen.
		col("Dispatch Date", "dispatch_date", 95),
		col("Sales Order Id", "sales_order_id", 130),
		col("Customer PO Number", "customer_po_number", 130),
		col("Customer", "customer", 180),
		col("Site Name", "site_name", 130),
		col("Alpino SKU", "alpino_sku", 120),
		col("Alpino Product Name", "alpino_product_name", 220),
		col("UNIT", "unit", 70, "Float"),
		col("Box", "box", 60, "Float"),
		col("Flat Discount %", "flat_discount", 90, "Float"),
		col("Final Total Value", "final_total", 120, "Currency"),
		col("Final Taxable", "final_taxable", 110, "Currency"),
		col("IGST", "igst", 90, "Currency"),
		col("CGST", "cgst", 90, "Currency"),
		col("Is Billable", "is_billable", 80),
		col("Less Qty", "less_qty", 80, "Float"),
		col("Less Qty Amount", "less_qty_amount", 100, "Currency"),
	]
	for i in range(1, 4):
		cols.append(col(f"Bill to Address Line.{i}", f"bill_addr_{i}", 160))
	cols += [
		col("Bill to City + Place Of Supply (Bill to State) + Bill to Pincode + Mobile No", "bill_combined", 260),
		col("Place Of Supply (Bill to State)", "bill_state", 130),
		col("Bill to Pincode", "bill_pincode", 90),
		col("Bill To GST No", "bill_gst_no", 140),
	]
	for i in range(1, 4):
		cols.append(col(f"Ship to Address Line.{i}", f"ship_addr_{i}", 160))
	cols += [
		col("Ship to City + Ship to State + Ship to Pincode + Mobile No", "ship_combined", 260),
		col("Ship to State", "ship_state", 120),
		col("Ship to Pincode", "ship_pincode", 90),
		col("Ship To GST No", "ship_gst_no", 140),
		col("Warehouse", "warehouse", 130),
		col("Tally Warehouse Id", "tally_warehouse_id", 110),
		col("EAN/FSN", "ean_fsn", 130),
		col("EAN/FSN Flag", "ean_fsn_flag", 90),
		col("Alpino Product MRP", "alpino_mrp", 110, "Currency"),
		col("Additional Discount", "additional_discount", 100, "Float"),
		col("Alpino GST Rate", "gst_rate", 90, "Float"),
		col("Selling Price", "selling_price", 100, "Currency"),
		col("Channel", "channel", 120),
		col("Order Date", "order_date", 95),
		col("P&L Name / Voucher Type", "pl_voucher", 180),
		col("Registration Type", "registration_type", 110),
		col("Offer Discount", "offer_discount", 100, "Float"),
		col("Cash Discount", "cash_discount", 90, "Float"),
		col("Selling Price GST Excl. Flag", "gst_excl_flag", 130),
		col("Item Type", "item_type", 120),
		col("Transporter", "transporter", 140),
		col("Total Box", "total_box", 80, "Float"),
		col("PL PO NO", "pl_po_no", 120),
		col("Gate No", "gate_no", 80),
		col("PL / DN Updated On", "pl_dn_updated_on", 140, "Datetime"),
		col("Terms of Delivery", "terms_of_delivery", 340),
		# Changes(HP) #89: kept as the two rightmost columns
		col("Sales Order Submitted By", "so_submitted_by", 150),
		col("Sales Order Submitted On", "so_submitted_on", 150, "Datetime"),
		# Changes(HP) #108: Yes for an Only Invoice order (rows from the Sales Order itself)
		col("Only Invoice", "only_invoice", 90),
		# Changes(HP) #110: when the part's Pick List was submitted, and every export of the row
		col("Pick List Submitted At", "pl_submitted_at", 150, "Datetime"),
		col("Accounts Format Exported At", "exported_at", 260),
	]
	return cols


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), _get_data(filters)


def _buyer_master_scope_customers(filters):
	"""Customers whose Buyer Master matches the parent and/or site-name filters, or None when neither is set."""
	parent = (filters.get("buyer_master_parent") or "").strip()
	site = (filters.get("site_name") or "").strip()
	if not parent and not site:
		return None
	conditions = ["IFNULL(bm.customer, '') <> ''"]
	params = {}
	if parent:
		conditions.append("(bm.name = %(parent)s OR bm.parent_buyer = %(parent)s)")
		params["parent"] = parent
	if site:
		conditions.append("bm.site_name = %(site)s")
		params["site"] = site
	rows = frappe.db.sql(
		"SELECT DISTINCT bm.customer FROM `tabBuyer Master` bm WHERE " + " AND ".join(conditions),
		params, as_dict=True,
	)
	return {r.customer for r in rows}


def _channel_scoped(so_names):
	"""Changes(HP) #22: the report, and so its export, keeps only the user's channels."""
	from alpinos.channel_access import allowed_sales_orders

	allowed = allowed_sales_orders()
	if allowed is None:
		return so_names
	allowed = set(allowed)
	return [s for s in so_names if s in allowed]


def _get_data(filters):
	so_filters = {"docstatus": 1}
	# Changes(HP) #88: an RL No Invoice order is picked, delivered and stocked as usual but is
	# not invoiced, so it has no place here.
	if frappe.get_meta("Sales Order").has_field("custom_rl_no_invoice"):
		so_filters["custom_rl_no_invoice"] = ["!=", 1]
	# Changes(HP) #108: Only Invoice = Yes / No / both (blank). Submitted orders only, as above.
	_only = (filters.get("only_invoice") or "").strip()
	if _only and frappe.get_meta("Sales Order").has_field("custom_only_invoice"):
		so_filters["custom_only_invoice"] = 1 if _only == "Yes" else ["!=", 1]
	# Dispatch Date is the primary date filter (Order Date From/To removed). Each row is dated
	# by its own Pick List (_row_dispatch_date), so a part that went out on an earlier day
	# still shows on that day after the order's date moved on for the rest (SOR-2627-07969).
	date_range = None
	if filters.get("from_date") and filters.get("to_date"):
		date_range = (getdate(filters.from_date), getdate(filters.to_date))
	show_all = cint(filters.get("show_all"))
	if filters.get("customer"):
		so_filters["customer"] = filters.customer
	if filters.get("sales_order"):
		so_filters["name"] = ["like", "%" + filters.get("sales_order") + "%"]
	# The report's Company (checked by the report wrapper), else the companies in view.
	if filters.get("company"):
		so_filters["company"] = filters.company
	else:
		so_filters = restrict_company(so_filters, "Sales Order")

	# Buyer Master parent / site scoping restricts the SO scan to matching customers.
	allowed_customers = _buyer_master_scope_customers(filters)
	if allowed_customers is not None:
		if not allowed_customers:
			return []
		if filters.get("customer"):
			if filters.customer not in allowed_customers:
				return []
		else:
			so_filters["customer"] = ["in", list(allowed_customers)]

	so_names = _orders_in_range(so_filters, date_range)

	so_names = _channel_scoped(so_names)

	# Changes(HP) #60: search by Invoice No. The number can sit on the Sales Order, on a
	# partial Pick List, or on the Delivery Note raised from one, so all three are matched
	# before the scan narrows -- otherwise searching a part's invoice would find nothing.
	_invoice_q = (filters.get("invoice_no") or "").strip()
	if _invoice_q and so_names:
		like = f"%{_invoice_q}%"
		matched = set(
			frappe.db.sql_list(
				"""
				SELECT name FROM `tabSales Order`
				WHERE name IN %(names)s AND IFNULL(custom_invoice_no, '') LIKE %(like)s
				""",
				{"names": tuple(so_names), "like": like},
			)
		)
		matched |= set(
			frappe.db.sql_list(
				"""
				SELECT custom_sales_order_id FROM `tabPick List`
				WHERE custom_sales_order_id IN %(names)s AND docstatus = 1
					AND IFNULL(custom_invoice_no, '') LIKE %(like)s
				""",
				{"names": tuple(so_names), "like": like},
			)
		)
		matched |= set(
			frappe.db.sql_list(
				"""
				SELECT dn.custom_sales_order_id FROM `tabDelivery Note` dn
				WHERE dn.custom_sales_order_id IN %(names)s AND dn.docstatus < 2
					AND IFNULL(dn.custom_invoice_no, '') LIKE %(like)s
				""",
				{"names": tuple(so_names), "like": like},
			)
		)
		so_names = [s for s in so_names if s in matched]

	# Only report orders whose Pick List is submitted (docstatus=1).
	if so_names:
		picked = set(
			frappe.get_all(
				"Pick List",
				filters={"custom_sales_order_id": ["in", so_names], "docstatus": 1},
				pluck="custom_sales_order_id",
			)
		)
		# Changes(HP) #108: an Only Invoice order has no Pick List by design; its rows come from
		# the Sales Order itself (the no-Pick-List path in emit below)
		if frappe.get_meta("Sales Order").has_field("custom_only_invoice"):
			picked |= set(
				frappe.get_all(
					"Sales Order", filters={"name": ["in", so_names], "custom_only_invoice": 1}, pluck="name"
				)
			)
		so_names = [s for s in so_names if s in picked]

	# Hide orders whose invoice PDF is already fetched, unless "Show All" is set.
	# An order reported in numbered parts stays: its parts are checked one by one below, as the
	# order's PDF is Part 1's invoice, not a later part's.
	if so_names and not show_all:
		pdf_rows = frappe.get_all(
			"Sales Order", filters={"name": ["in", so_names]},
			fields=["name", "custom_invoice_pdf"],
		)
		fetched = {r.name for r in pdf_rows if (r.get("custom_invoice_pdf") or "").strip()}
		from alpinos.partial_po_ref import part_numbers as _numbered

		fetched = {s for s in fetched if not _numbered(s)}
		so_names = [s for s in so_names if s not in fetched]

	item_cache, obm_cache, ct_channel_cache = {}, {}, {}

	def item_info(code):
		if code not in item_cache:
			item_cache[code] = frappe.db.get_value(
				"Item", code,
				["custom_tally_sku", "custom_tally_item_name", "item_name", "custom_ean_no",
				 "custom_fsn_no", "custom_is_billable", "valuation_rate", "custom_gst_percent",
				 "item_group"],
				as_dict=True,
			) or {}
		return item_cache[code]

	def obm_info(customer):
		if customer not in obm_cache:
			obm_cache[customer] = frappe.db.get_value(
				"Buyer Master", {"customer": customer},
				["tally_buyer_name", "tally_pl_name", "gst_type", "gst_no", "contact_no",
				 "custom_tally_warehouse_id", "custom_tally_warehouse", "customer_type", "combine_product_bundles"],
				as_dict=True,
			) or {}
		return obm_cache[customer]

	def channel_of(customer_type):
		if customer_type not in ct_channel_cache:
			ct_channel_cache[customer_type] = frappe.db.get_value("Alpino Customer Type", customer_type, "channel") or ""
		return ct_channel_cache[customer_type]

	data = []
	addr_cache = {}  # customer: the buyer's own Buyer Address rows (_buyer_rows)
	for so_name in so_names:
		so = frappe.get_doc("Sales Order", so_name)
		# Buyer-wise "Round Off Per Unit Amount".
		_round_pu = bool(frappe.db.get_value("Buyer Master", {"customer": so.customer}, "round_off_per_unit"))
		# GST-exclusive buyer: SO value is the taxable; the report adds GST separately.
		_gst_excl = int(so.get("custom_gst_exclusive_buyer") or 0)
		obm = obm_info(so.customer)
		cust_type = so.get("custom_offline_buyer_customer_type") or obm.get("customer_type") or ""
		channel = channel_of(cust_type) if cust_type else ""

		# Channel / customer-type filters
		if filters.get("channel") and channel != filters.channel:
			continue
		if filters.get("customer_type") and cust_type != filters.customer_type:
			continue

		registered = obm.get("gst_type") == "Registered Business"
		registration_type = "Registered" if registered else "Unregistered"
		gst_no = obm.get("gst_no") if registered else ""
		pl_voucher = obm.get("tally_pl_name") or ""

		bill = _address(so.get("customer_address"))
		ship = _address(so.get("shipping_address_name"))
		# City / State / PIN describe the address printed beside them. A free-text (e-com)
		# address decides its own (_scp_for_text); the order's linked Address only stands in
		# when there is no text. The site's row -- the order's OWN buyer's, never a stranger's
		# with the same site name -- only fills what is still blank, and only where it is the
		# same place: the shipping address, or an order with no billing text at all.
		bill_free = (so.get("custom_billing_address_text") or "").strip()
		ship_free = (so.get("custom_shipping_address_text") or "").strip()
		if bill_free:
			bill.update(_scp_for_text(so.customer, bill_free, addr_cache))
		if ship_free:
			ship.update(_scp_for_text(so.customer, ship_free, addr_cache))
		site_scp = _scp_for_site(so.customer, so.get("custom_site_name"), addr_cache)
		for _d, _free in ((ship, ship_free), (bill, bill_free)):
			if site_scp and (_d is ship or not _free):
				for _k in ("state", "city", "pincode"):
					_d[_k] = _d.get(_k) or site_scp.get(_k) or ""
		# A billing address that names no place is in its GSTIN's state (Place of Supply).
		if not bill.get("state"):
			bill["state"] = _GST_STATE.get((so.get("custom_billing_gstin") or so.get("tax_id") or "")[:2], "")
		# No distinct shipping address: mirror the billing state/city/pincode.
		if not _has_scp(ship):
			ship["state"] = bill.get("state") or ""
			ship["city"] = bill.get("city") or ""
			ship["pincode"] = bill.get("pincode") or ""
		if not pl_voucher:
			pl_voucher = _voucher_type(registration_type, bill.get("state"))

		# Address lines: prefer the SO's free-text address (e-com), else the structured Address record.
		bill_text = (so.get("custom_billing_address_text") or "").strip() \
			or " ".join(filter(None, [bill.get("address_line1"), bill.get("address_line2")]))
		ship_text = (so.get("custom_shipping_address_text") or "").strip() \
			or " ".join(filter(None, [ship.get("address_line1"), ship.get("address_line2")]))
		bill_lines = _split_address(bill_text, max_lines=3)
		ship_lines = _split_address(ship_text, max_lines=3)

		customer_name = obm.get("tally_buyer_name") or so.get("customer_name") or so.customer

		# Bill/Ship GST No come from the SO's own GST fields; fall back to the buyer master for older orders.
		bill_gst = so.get("custom_billing_gstin") or so.get("tax_id") or gst_no or ""
		ship_gst = so.get("custom_shipping_gstin") or so.get("custom_billing_gstin") or so.get("tax_id") or gst_no or ""

		mobile = obm.get("contact_no") or ""
		bill_city = bill.get("city") or ""
		bill_state = bill.get("state") or ""
		bill_pincode = bill.get("pincode") or ""
		ship_city = ship.get("city") or ""
		ship_state = ship.get("state") or ""
		ship_pincode = ship.get("pincode") or ""

		header = {
			# Invoice No assigned by the invoice-sync import; blank until then.
			"invoice_no": so.get("custom_invoice_no") or "",
			"dispatch_date": formatdate(so.get("custom_dispatch_date"), "dd-MM-yyyy") if so.get("custom_dispatch_date") else "",
			"sales_order_id": so.name,
			"customer_po_number": so.get("po_no") or "",
			"customer": customer_name,
			"pl_voucher": pl_voucher,
			"registration_type": registration_type,
			"bill_gst_no": bill_gst,
			"ship_gst_no": ship_gst,
			"bill_state": bill_state,
			"bill_pincode": bill_pincode,
			"bill_combined": _combined_addr(bill_city, bill_state, bill_pincode, mobile, "Bill To Pincode"),
			"ship_state": ship_state,
			"ship_pincode": ship_pincode,
			"ship_combined": _combined_addr(ship_city, ship_state, ship_pincode, mobile, "Ship To Pincode"),
			# Warehouse from the Buyer Master's Tally Warehouse, else the SO's set_warehouse.
			"warehouse": obm.get("custom_tally_warehouse") or so.get("set_warehouse") or "",
			"tally_warehouse_id": obm.get("custom_tally_warehouse_id") or "T24",
			"channel": channel,
			"site_name": so.get("custom_site_name") or "",
			"order_date": formatdate(so.transaction_date, "dd-MM-yyyy") if so.transaction_date else "",
			"gst_excl_flag": "Yes" if _gst_excl else "",
			"so_submitted_by": frappe.utils.get_fullname(so.get("custom_submitted_by")) if so.get("custom_submitted_by") else "",
			"so_submitted_on": so.get("custom_submitted_on"),
			# Changes(HP) #108: an Only Invoice order has no Pick List; its rows are the order's
			"only_invoice": "Yes" if so.get("custom_only_invoice") else "No",
			# Less Qty / Less Qty Amount are computed per line in emit().
			"less_qty": None,
			"less_qty_amount": None,
		}
		# Changes(HP) #63: a Sales Order dispatched through several partial Pick Lists is
		# reported one part at a time. Each part keeps its own dispatch date, its own items
		# and quantities, and its own invoice number; creating Part 2 no longer rewrites what
		# Part 1 said. A single-part order (the overwhelming majority) takes _parts = [None]
		# and behaves exactly as before.
		_all_parts = _submitted_parts(so.name)
		_parts = _all_parts if len(_all_parts) > 1 else [None]
		# Changes(HP) #125: a Partial PO order's parts read SOR-.../2, /3 ... in Sales Order Id
		# (the export log and the Invoice Mapping upload key on the order itself, _sales_order)
		from alpinos.partial_po_ref import part_numbers
		from alpinos.partial_po_ref import reference as _part_reference

		_part_no = part_numbers(so.name) if len(_all_parts) > 1 else {}
		_first_pl = (min(_all_parts, key=lambda p: (p.creation, p.name)).name) if _all_parts else None
		header["_sales_order"] = so.name
		_base_header = header
		for _part in _parts:
			header = dict(_base_header)
			_part_name = _part["name"] if _part else None
			# Changes(HP) #110: the Pick List behind this row (its part, else the order's one
			# submitted Pick List; none for an order with no Pick List) keys the export log
			_row_pl = _part_name or (_all_parts[0]["name"] if _all_parts else "")
			header["_pick_list"] = _row_pl
			header["pl_submitted_at"] = (
				frappe.db.get_value("Pick List", _row_pl, "custom_submitted_on")
				if _row_pl and frappe.db.has_column("Pick List", "custom_submitted_on") else None
			)
			# the row's own day: its Pick List's dispatch date, else the order's
			_row_part = _part or (_all_parts[0] if _all_parts else None)
			_pd = _part_dispatch_date(_row_part, so) if _row_part else so.get("custom_dispatch_date")
			if date_range and not (_pd and date_range[0] <= getdate(_pd) <= date_range[1]):
				continue
			header["dispatch_date"] = formatdate(_pd, "dd-MM-yyyy") if _pd else ""
			if _part:
				_first = (_part_no.get(_part_name) == 1) if _part_no else (_part_name == _first_pl)
				header["invoice_no"] = _part_invoice_no(_part, so.get("custom_invoice_no"), first=_first)
				if _part_name in _part_no:
					header["sales_order_id"] = _part_reference(so.name, _part_no[_part_name])
				if not show_all and _part_no and _part_invoice_fetched(so, header["invoice_no"], _first):
					continue
			header.update(_pl_header(so.name, _part_name))
			# Changes(HP) #122: the Buyer ID has no column of its own; it ends Terms of Delivery
			header["terms_of_delivery"] = _with_buyer_id(header.get("terms_of_delivery"), so.get("custom_offline_buyer_master"))
			for i in range(3):
				header[f"bill_addr_{i+1}"] = bill_lines[i]
				header[f"ship_addr_{i+1}"] = ship_lines[i]

			pl_map = _picklist_map(so.name, _part_name)
			combo_pl_map = _combo_picklist_map(so.name, _part_name)
			has_pl = bool(pl_map) or bool(combo_pl_map)
			# Cash discount % is a flat % of the grand total; applying it per line keeps the
			# rows summing to the SO grand total after cash discount.
			cash_pct = flt(so.get("custom_cash_discount"))

			def emit(item_code, fallback_qty, fallback_box, mrp, selling_price, flat, offer, additional, is_priced, from_picklist=True, source_table="Items", ordered_qty=None):
				it = item_info(item_code)
				if _round_pu and selling_price:
					selling_price = round(flt(selling_price))
				# UNIT/Box mirror the submitted Pick List: a line not in it is dropped; with no
				# submitted pick list at all, fall back to the ordered qty/box.
				if not from_picklist:
					unit, box = flt(fallback_qty), flt(fallback_box)
				else:
					plr = pl_map.get((item_code, source_table))
					if not plr and source_table == "Items":
						# Exploded components can land under a source table other than "Items",
						# so fall back to this item's total picked qty/box across all sections.
						tq = sum(flt(v.get("qty")) for (ic, _s), v in pl_map.items() if ic == item_code)
						tb = sum(flt(v.get("box")) for (ic, _s), v in pl_map.items() if ic == item_code)
						if tq:
							plr = {"qty": tq, "box": tb}
					if plr:
						unit, box = flt(plr.get("qty")), flt(plr.get("box"))
					elif has_pl:
						# On the SO but not in the submitted Pick List: not dispatched, drop it.
						return
					else:
						unit, box = flt(fallback_qty), flt(fallback_box)

				gst_pct = flt(it.get("custom_gst_percent"))
				gst_rate = 100 + gst_pct
			
				if not is_priced:
					mrp, selling_price = 0, 0
			
				if selling_price:
					base_line = flt(flt(selling_price) * flt(unit) * (1 - flt(additional) / 100.0), 2)
				else:
					base_line = flt(
						flt(mrp) * flt(unit)
						* (1 - flt(flat) / 100.0)
						* (1 - flt(offer) / 100.0)
						* (1 - flt(additional) / 100.0),
						2,
					)
				# Deduct the cash discount % per line (freebies are 0, unaffected).
				if cash_pct:
					base_line = flt(base_line * (1 - cash_pct / 100.0), 2)

				if _gst_excl:
					# GST-exclusive buyer: the SO line value is the taxable; add GST on top.
					final_taxable = base_line
					igst = flt(final_taxable * gst_pct / 100.0, 2)
					cgst = flt(igst / 2.0, 2)
					final_total = flt(final_taxable + igst, 2)
				else:
					final_total = base_line
					final_taxable = flt(final_total * 100.0 / gst_rate, 2) if gst_rate else final_total
					igst = flt(final_total - final_taxable, 2)
					cgst = flt(igst / 2.0, 2)

				# EAN for Amazon, FSN for Flipkart; flag "Missing" when the required code is absent.
				ean_fsn, ean_fsn_flag = "", ""
				if cust_type == "Amazon":
					ean_fsn = it.get("custom_ean_no") or ""
					if not ean_fsn:
						ean_fsn_flag = "Missing"
				elif cust_type == "Flipkart":
					ean_fsn = it.get("custom_fsn_no") or ""
					if not ean_fsn:
						ean_fsn_flag = "Missing"

				# Less Qty = ordered - dispatched qty, valued at the GST-inclusive selling price.
				less_qty = flt(flt(ordered_qty) - flt(unit), 3) if ordered_qty is not None else 0
				if less_qty and selling_price:
					sp_incl = flt(selling_price) * (1 + gst_pct / 100.0) if _gst_excl else flt(selling_price)
					less_qty_amount = flt(less_qty * sp_incl, 2)
				else:
					less_qty_amount = None
				row = dict(header)
				row.update({
					"alpino_sku": it.get("custom_tally_sku") or item_code,
					"ean_fsn": ean_fsn,
					"ean_fsn_flag": ean_fsn_flag,
					"alpino_product_name": it.get("custom_tally_item_name") or it.get("item_name") or item_code,
					"unit": flt(unit),
					"box": flt(box),
					"alpino_mrp": mrp,
					"selling_price": flt(selling_price) or None,
					"flat_discount": flt(flat),
					"offer_discount": flt(offer),
					"additional_discount": flt(additional),
					"item_type": it.get("item_group") or "",
					"cash_discount": cash_pct,
					"gst_rate": gst_rate,
					"final_taxable": final_taxable if is_priced else 0,
					"cgst": cgst if is_priced else 0,
					"igst": igst if is_priced else 0,
					"final_total": final_total,
					"is_billable": "Yes" if it.get("custom_is_billable") else "No",
					"less_qty": less_qty or None,
					"less_qty_amount": less_qty_amount,
				})
				data.append(row)

			combine_product_bundles = True
			val = obm.get("combine_product_bundles")
			if val is not None:
				combine_product_bundles = bool(val)

			# Main item lines (priced). One row per SO line's own contribution; a combo's
			# components are never merged into a standalone line of the same SKU. Qty follows
			# the submitted Pick List, but has to be allocated back onto the SO lines first: the
			# Pick List holds only exploded components, and a component also ordered standalone
			# sits in one merged picked row. Walking the lines in order and consuming picked
			# stock as we go keeps them from double-counting that shared row.
			import math
			from alpinos.sales_order_offline_buyer import get_offline_buyer_item_rate
			from alpinos.sales_order_api import get_customer_item_mrp, get_box_conversion_factor, _bundle_components

			def _combo_components(r):
				"""[(component_item, qty_per_combo_unit)] for a bundle SO line, else None."""
				packed = [p for p in (so.get("packed_items") or []) if p.parent_detail_docname == r.name]
				oq = flt(r.qty) or 1
				if packed:
					return [(p.item_code, (flt(p.qty) / oq) if oq else flt(p.qty)) for p in packed]
				comps = _bundle_components(r.item_code)
				if comps:
					return [(c.item, flt(c.base_qty)) for c in comps]
				pb_name = frappe.db.get_value("Product Bundle", {"new_item_code": r.item_code}, "name")
				if pb_name:
					pbis = frappe.db.get_all("Product Bundle Item", filters={"parent": pb_name}, fields=["item_code", "qty"])
					return [(p.item_code, flt(p.qty)) for p in pbis]
				return None

			def _component_price(item_code):
				"""(mrp, flat%, selling price) for an exploded component from the buyer catalog."""
				from alpinos import item_mrp as IM

				info = IM.applicable(item_code)
				if info.tracked and len(info.mrps) == 1:
					# Multiple MRP: a component with one applicable MRP is priced at that MRP,
					# from the catalogue row of that MRP only, never the Item valuation rate.
					mrp = info.mrps[0]
					res = get_offline_buyer_item_rate(so.customer, item_code, mrp=mrp) or {}
					if res.get("rate") is not None:
						return mrp, flt(res.get("margin_percent")), flt(res.get("rate"))
					return mrp, 0.0, mrp
				res = get_offline_buyer_item_rate(so.customer, item_code)
				if res and flt(res.get("mrp")) > 0:
					return flt(res.get("mrp")), flt(res.get("margin_percent")), flt(res.get("rate"))
				res_mrp = get_customer_item_mrp(so.customer, item_code)
				mrp = flt(res_mrp) if res_mrp else flt(frappe.db.get_value("Item", item_code, "valuation_rate") or 0)
				return mrp, 0.0, mrp

			# Picked-but-not-yet-allocated stock per item, from the submitted Pick List.
			avail, box_pool = {}, {}
			for (ic, src), v in pl_map.items():
				if src == "Items":
					avail[ic] = flt(avail.get(ic, 0.0)) + flt(v.get("qty"))
					box_pool[ic] = flt(box_pool.get(ic, 0.0)) + flt(v.get("box"))
			for (ic, _src), v in pl_map.items():
				# Fall back to the item's total picked qty when it has no "Items" row (same as emit()).
				if ic not in avail:
					avail[ic] = sum(flt(x.get("qty")) for (c, _s), x in pl_map.items() if c == ic)
					box_pool[ic] = sum(flt(x.get("box")) for (c, _s), x in pl_map.items() if c == ic)
			picked_total = dict(avail)  # snapshot, before the lines consume it

			def _take(item_code, want):
				"""Consume up to `want` of item_code from the unallocated picked stock."""
				got = min(flt(avail.get(item_code, 0.0)), flt(want))
				if got > 0:
					avail[item_code] = flt(avail.get(item_code, 0.0)) - got
				return got

			def _box_share(item_code, units):
				"""This line's slice of the item's picked boxes, pro rata on units."""
				tot = flt(picked_total.get(item_code, 0.0))
				if not tot or not flt(units):
					return 0.0
				return flt(round(flt(box_pool.get(item_code, 0.0)) * flt(units) / tot))

			for r in so.items:
				ordered = flt(r.qty)
				comps = _combo_components(r)
				if not has_pl:
					picked = ordered
				elif comps:
					# This combo's own picked qty, from Pick List rows tagged with this combo.
					picked = ordered
					for (citem, per) in comps:
						per = flt(per) or 1
						cp = combo_pl_map.get((citem, r.item_code))
						comp_picked = flt(cp.get("qty")) if cp else 0.0
						picked = min(picked, math.floor(comp_picked / per))
					picked = max(flt(picked), 0.0)
				else:
					picked = _take(r.item_code, ordered)

				if has_pl and not picked:
					# Nothing of this line survived in the Pick List: not dispatched.
					continue

				if comps and combine_product_bundles:
					# Combined: explode this combo line into component rows priced from the buyer catalog.
					for (citem, per) in comps:
						cqty = picked * (flt(per) or 1)
						if not cqty:
							continue
						if has_pl:
							cp = combo_pl_map.get((citem, r.item_code))
							cbox = flt(cp.get("box")) if cp else 0.0
						else:
							cf = flt(get_box_conversion_factor(citem))
							cbox = math.ceil(cqty / cf) if cf else 0
						# Price the component from the COMBO LINE, not from the catalog.
						#
						# _component_price falls back to (mrp, 0.0, mrp) when the buyer catalog
						# has no entry for the component, and emit() below takes its
						# selling-price branch whenever selling_price is truthy -- a branch that
						# never applies `flat`. So an exploded component silently reported at
						# FULL MRP: on a 50%-flat order that is exactly double what was sold.
						# The line already knows its own discount; carry it.
						mrp_v, _catalog_flat, _catalog_sp = _component_price(citem)
						flat_v = flt(r.get("custom_flat_discount"))
						sp_v = flt(mrp_v) * (1 - flat_v / 100.0) if mrp_v else 0
						emit(
							r.item_code, cqty, cbox,
							mrp_v, sp_v, flat_v,
							r.get("custom_offer"), r.get("custom_additional_discount"),
							is_priced=True, from_picklist=False,
							ordered_qty=ordered * (flt(per) or 1),
						)
					continue

				# The line itself: a plain item, or the combo SKU as entered when Combine Product
				# Bundles is off. A combo SKU has no picked row, so its Box is its components' picked boxes.
				if not has_pl:
					box = flt(r.get("custom_box"))
				elif comps:
					box = sum(flt((combo_pl_map.get((citem, r.item_code)) or {}).get("box") or 0) for (citem, per) in comps)
				else:
					box = _box_share(r.item_code, picked)

				emit(
					r.item_code, picked, box,
					r.get("custom_customer_mrp"),
					r.get("custom_selling_price") or r.get("rate"),
					r.get("custom_flat_discount"), r.get("custom_offer"),
					r.get("custom_additional_discount"), is_priced=True,
					from_picklist=False,
					ordered_qty=ordered,
				)

			# Marketing freebies / scheme / additional-unit (damage) items: selling rate 0.
			# One row per item per table: the Pick List figure is per (item, table), so an item
			# entered twice in the same table must not report that figure twice
			# (SOR-2627-08040: WB-CC-40 twice in the Scheme Table, 10 + 10, showed 20 + 20).
			for _field, _src in (
				("custom_marketing_freebies", "Marketing Freebies"),
				("custom_scheme_item_table", "Scheme Table"),
				("custom_additional_units_damage_items", "Additional Units"),
			):
				_free_qty = {}
				for r in (so.get(_field) or []):
					if r.get("item_code"):
						_free_qty[r.item_code] = flt(_free_qty.get(r.item_code)) + flt(r.get("qty"))
				for _ic, _q in _free_qty.items():
					emit(_ic, _q, 0, 0, 0, 0, 0, 0, is_priced=False, from_picklist=True, source_table=_src, ordered_qty=_q)

	if _invoice_q:
		needle = _invoice_q.lower()
		data = [r for r in data if needle in (r.get("invoice_no") or "").lower()]

	# Change & Cancellation spec 12.6: Revised Orders – Re-download Required
	if cint(filters.get("revised_only")) and data:
		from alpinos.afr_export import row_key as _rk
		from alpinos.order_requests.afr import revised_keys

		_revised = revised_keys({_rk(r) for r in data})
		data = [r for r in data if _rk(r) in _revised]
	# spec 12.8: an export leaves out previously downloaded records with an unresolved request
	if frappe.flags.get("afr_exporting") and data:
		from alpinos.order_requests.afr import split_rows

		data, _excluded = split_rows(data)

	# Changes(HP) #110: every export of each row, oldest first
	from alpinos.afr_export import fill_history

	fill_history(data)
	return data
