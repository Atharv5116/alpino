"""Changes(HP) #125: the Sales Order reference of each part of a Partial PO order.

When Partial PO is allowed (the order's own flag, set from the Buyer Master when it is made, else
the Buyer Master's) and the order has more than one submitted Pick List, the Accounts Format
Report shows each Pick List as its own part:

    1st Pick List  SOR-2627-05995/1
    2nd Pick List  SOR-2627-05995/2
    3rd Pick List  SOR-2627-05995/3 ...

(SO / PL / DN Change & Cancellation spec v1.0, 16.5: the first part reads /1 as well. The upload
still takes the plain order name for part 1, as exported before.)

The parts are numbered in the order the Pick Lists were made, so a part keeps its number once it
has been exported. The Invoice Mapping upload reads the same references back (parse) to find the
Pick List of each invoice. Only these references change: the Sales Order keeps its own name and
everything else about it.
"""

import re

import frappe
from frappe.utils import cint

_REF = re.compile(r"^(?P<so>.+?)/(?P<n>[0-9]+)$")


def parse(reference):
	"""("SOR-2627-05995", 2) for "SOR-2627-05995/2", ("SOR-2627-05995", 1) for ".../1";
	(reference, 1) for a plain one."""
	reference = (reference or "").strip()
	m = _REF.match(reference)
	if m and cint(m.group("n")) >= 1:
		return m.group("so").strip(), cint(m.group("n"))
	return reference, 1


def reference(so_name, n):
	"""The reference of part `n` of an order listed in parts (spec 16.5: /1, /2, /3 ...)."""
	return so_name if cint(n) < 1 else f"{so_name}/{cint(n)}"


def partial_po_allowed(so_name):
	row = frappe.db.get_value(
		"Sales Order", so_name, ["custom_partial_order_allowed", "custom_offline_buyer_master"], as_dict=True
	) if frappe.db.has_column("Sales Order", "custom_partial_order_allowed") else None
	if not row:
		return False
	if cint(row.custom_partial_order_allowed):
		return True
	buyer = row.get("custom_offline_buyer_master")
	return bool(buyer and cint(frappe.db.get_value("Buyer Master", buyer, "partial_order_allowed")))


def pick_lists(so_name):
	"""The order's submitted Pick Lists in the order they were made (part 1, 2, 3 ...)."""
	return frappe.get_all(
		"Pick List",
		filters={"custom_sales_order_id": so_name, "docstatus": 1},
		fields=["name", "custom_dispatch_date", "custom_invoice_no"],
		order_by="creation asc, name asc",
	)


def part_numbers(so_name):
	"""{pick list: part number} when the order is reported in numbered parts, else {}."""
	parts = pick_lists(so_name)
	if len(parts) < 2 or not partial_po_allowed(so_name):
		return {}
	return {p.name: i for i, p in enumerate(parts, 1)}


def pick_list_of(so_name, n):
	"""The Pick List behind part `n` of the order, or None."""
	numbers = part_numbers(so_name)
	return next((pl for pl, i in numbers.items() if i == cint(n)), None)


def resolve(key):
	"""Changes(HP) #128: what an Order Fulfilment Report row stands for, by its Sales Order ID.

	A Partial PO order with several submitted Pick Lists is listed once per Pick List, as the
	Accounts Format Report numbers them: SOR-2627-05995 (1st), SOR-2627-05995/2, /3 ... Each row
	carries its own Pick List and invoice and stays linked to the order. Returns None for a key
	that names no such row, else a dict:

	    sales_order   the order itself (SOR-2627-05995 for SOR-2627-05995/2)
	    reference     the row's Sales Order ID
	    part          1, 2, 3 ... for an order listed in parts, else 0
	    pick_list     the part's Pick List (None for an order not listed in parts)
	    invoice_no    the part's invoice (the one recorded on its Pick List), else the order's own
	    invoice_pdf   that invoice's fetched file, "" when there is none yet
	"""
	so_name, n = parse(key)
	if not so_name:
		return None
	so = frappe.db.get_value(
		"Sales Order", so_name, ["name", "custom_invoice_no", "custom_invoice_pdf"], as_dict=True
	)
	if not so:
		return None
	numbers = part_numbers(so_name)
	own_no = (so.custom_invoice_no or "").strip()
	own_pdf = (so.custom_invoice_pdf or "").strip()
	if not numbers:
		if n >= 2:
			return None
		return frappe._dict(
			sales_order=so_name, reference=so_name, part=0, pick_list=None,
			invoice_no=own_no, invoice_pdf=own_pdf,
		)
	pick_list = next((pl for pl, i in numbers.items() if i == n), None)
	if not pick_list:
		return None
	invoice_no, invoice_pdf = part_invoice(so_name, pick_list, own_no, own_pdf)
	return frappe._dict(
		sales_order=so_name, reference=reference(so_name, n), part=n, pick_list=pick_list,
		invoice_no=invoice_no, invoice_pdf=invoice_pdf,
	)


def part_invoice(so_name, pick_list, own_no=None, own_pdf=None):
	"""(invoice no, invoice file) of one part of an order: the invoice the Invoice Mapping upload
	recorded on the part's Pick List (Changes(HP) #125), else a Sales Order Invoice row for that
	Pick List. The file is the order's own when it is the order's invoice, else the one the
	invoice sync attached to the order for that number."""
	from alpinos.sales_order_invoices import INVOICE_TABLE, attached_invoice_pdf

	if own_no is None or own_pdf is None:
		own = frappe.db.get_value("Sales Order", so_name, ["custom_invoice_no", "custom_invoice_pdf"], as_dict=True) or {}
		own_no, own_pdf = (own.get("custom_invoice_no") or "").strip(), (own.get("custom_invoice_pdf") or "").strip()
	invoice_no = (frappe.db.get_value("Pick List", pick_list, "custom_invoice_no") or "").strip()
	table_pdf = ""
	if not invoice_no and frappe.db.has_table("Sales Order Invoice"):
		row = frappe.db.get_value(
			"Sales Order Invoice",
			{"parent": so_name, "parenttype": "Sales Order", "parentfield": INVOICE_TABLE, "pick_list": pick_list},
			["invoice_no", "invoice_pdf"],
			as_dict=True,
		)
		if row:
			invoice_no, table_pdf = (row.invoice_no or "").strip(), (row.invoice_pdf or "").strip()
	if not invoice_no:
		return "", ""
	if invoice_no == own_no and own_pdf:
		return invoice_no, own_pdf
	return invoice_no, table_pdf or attached_invoice_pdf(so_name, invoice_no) or ""


def _earlier_part_exists(sales_order, name=None, creation=None):
	"""A submitted Pick List of the order made before this one exists: this is part 2 or later."""
	filters = {"custom_sales_order_id": sales_order, "docstatus": 1}
	if name:
		filters["name"] = ("!=", name)
	if creation:
		filters["creation"] = ("<", creation)
	return bool(frappe.db.exists("Pick List", filters))


def keep_part_invoice_no(doc, method=None):
	"""A later part's Pick List / Delivery Note does not carry the order's invoice number.

	Both copy the Sales Order's Invoice ID when they are made and on every draft save
	(fetch_from). The order's number is Part 1's invoice, so a part made after Part 1 was
	invoiced showed Part 1's invoice as its own: SOR-2627-07969/2 and its Delivery Note
	carried 13584 (12 Dec 2026). A later part's number comes only from its own upload
	(invoice_sync writes it to that Pick List), and its Delivery Note shows that one."""
	if doc.get("is_return"):
		return
	so = doc.get("custom_sales_order_id")
	current = (doc.get("custom_invoice_no") or "").strip()
	if not so or not current:
		return
	order_no = (frappe.db.get_value("Sales Order", so, "custom_invoice_no") or "").strip()
	if current != order_no:
		return
	if doc.doctype == "Pick List":
		new = doc.is_new()
		if _earlier_part_exists(so, None if new else doc.name, None if new else doc.creation):
			doc.custom_invoice_no = ""
		return
	pick_list = next((r.get("against_pick_list") for r in (doc.get("items") or []) if r.get("against_pick_list")), None)
	if not pick_list:
		return
	part = frappe.db.get_value("Pick List", pick_list, ["creation", "custom_invoice_no"], as_dict=True)
	if part and _earlier_part_exists(so, pick_list, part.creation):
		own = (part.custom_invoice_no or "").strip()
		doc.custom_invoice_no = own if own != order_no else ""


# ── each dispatch part of an order: its day, its invoice, its PDF ─────────────────────────
#
# One place for the rules every list, report and download follows (12 Dec 2026, after
# SOR-2627-07969 went missing or showed the wrong invoice on 12 screens):
#
#   * a part is one submitted Pick List, numbered in the order they were made;
#   * its day is its own Pick List's dispatch date. The order's date moves on to the next
#     part's plan once part 1 ships short (partial_dispatch.apply_partial_future_dispatch);
#   * the order's own invoice number and PDF are Part 1's. A later part's invoice is the one
#     recorded on its own Pick List (or on a Delivery Note made from it), never the order's;
#     its PDF is the file the invoice sync attached to the order under that number;
#   * an order with no submitted Pick List is one part: the order's own day, invoice and PDF.


def part_invoice_no(own, order_invoice, first):
	"""The invoice of one part from what is recorded on it (`own`) and on the order."""
	own, order_invoice = (own or "").strip(), (order_invoice or "").strip()
	if first:
		return own or order_invoice
	# a Pick List / Delivery Note made after Part 1 was invoiced copied the order's number
	return "" if own and own == order_invoice else own


def _invoice_files(sales_orders, ext):
	"""{(sales order, invoice no): file url}: the newest file the invoice sync attached for
	each invoice, saved as <inv>.pdf, or <inv><last 6 of content hash>.pdf when the plain
	name was taken (the rule of sales_order_invoices.attached_invoice_pdf)."""
	out = {}
	for r in frappe.db.sql(
		"""
		SELECT attached_to_name AS so, file_name, file_url, content_hash
		FROM `tabFile`
		WHERE attached_to_doctype = 'Sales Order' AND attached_to_name IN %(names)s
			AND file_name LIKE %(ext)s
		ORDER BY creation ASC
		""",
		{"names": tuple(sales_orders), "ext": "%" + ext}, as_dict=True,
	):
		name = r.file_name or ""
		stem = name[: -len(ext)] if name.endswith(ext) else name
		out[(r.so, stem)] = r.file_url
		h6 = (r.content_hash or "")[-6:]
		if h6 and stem.endswith(h6):
			out[(r.so, stem[: -len(h6)])] = r.file_url
	return out


def parts_of_orders(sales_orders):
	"""{sales order: [part, ...]} for many orders in a few queries. Each part is a dict:
	pick_list, part_no, reference, first, dispatch_date, invoice_no, invoice_pdf, fetched."""
	names = sorted({s for s in (sales_orders or []) if s})
	if not names:
		return {}
	orders = {
		r.name: r for r in frappe.get_all(
			"Sales Order", filters={"name": ["in", names]},
			fields=["name", "custom_dispatch_date", "custom_invoice_no", "custom_invoice_pdf",
				"custom_partial_order_allowed", "custom_offline_buyer_master"],
		)
	}
	buyers = {o.custom_offline_buyer_master for o in orders.values() if o.get("custom_offline_buyer_master")}
	buyer_partial = set(
		frappe.get_all("Buyer Master", filters={"name": ["in", list(buyers)], "partial_order_allowed": 1}, pluck="name")
	) if buyers else set()
	pls = frappe.get_all(
		"Pick List", filters={"custom_sales_order_id": ["in", names], "docstatus": 1},
		fields=["name", "custom_sales_order_id", "custom_dispatch_date", "custom_invoice_no", "creation"],
		order_by="creation asc, name asc",
	)
	blank = [p.name for p in pls if not (p.custom_invoice_no or "").strip()]
	from_dn = {}
	if blank:
		for r in frappe.db.sql(
			"""
			SELECT dni.against_pick_list AS pl, dn.custom_invoice_no AS inv
			FROM `tabDelivery Note` dn
			INNER JOIN `tabDelivery Note Item` dni ON dni.parent = dn.name
			WHERE dni.against_pick_list IN %(pls)s AND dn.docstatus < 2
				AND IFNULL(dn.custom_invoice_no, '') <> ''
			ORDER BY dn.modified DESC
			""",
			{"pls": tuple(blank)}, as_dict=True,
		):
			from_dn.setdefault(r.pl, (r.inv or "").strip())
	by_order = {}
	for p in pls:
		by_order.setdefault(p.custom_sales_order_id, []).append(p)

	ext = frappe.db.get_single_value("Invoice Sync Settings", "pdf_extension") or ".pdf"
	files = _invoice_files(names, ext)
	out = {}
	for so in names:
		o = orders.get(so)
		if not o:
			continue
		order_no = (o.custom_invoice_no or "").strip()
		order_pdf = (o.custom_invoice_pdf or "").strip()
		mine = by_order.get(so) or []
		numbered = len(mine) > 1 and (
			cint(o.get("custom_partial_order_allowed")) or o.get("custom_offline_buyer_master") in buyer_partial
		)
		parts = []
		for n, p in enumerate(mine or [None], 1):
			first = n == 1
			own = "" if p is None else ((p.custom_invoice_no or "").strip() or from_dn.get(p.name, ""))
			inv = part_invoice_no(own, order_no, first)
			if not inv:
				pdf = ""
			elif inv == order_no and order_pdf:
				pdf = order_pdf
			else:
				pdf = files.get((so, inv), "")
			parts.append(frappe._dict(
				sales_order=so,
				pick_list=p.name if p else None,
				part_no=n,
				reference=reference(so, n) if numbered else so,
				first=first,
				dispatch_date=(p.custom_dispatch_date if p and p.custom_dispatch_date else o.custom_dispatch_date),
				invoice_no=inv,
				invoice_pdf=pdf,
				fetched=bool(pdf),
			))
		out[so] = parts
	return out


def order_parts(sales_order):
	"""The parts of one order (see parts_of_orders)."""
	return parts_of_orders([sales_order]).get(sales_order, [])


def part_of_pick_list(pick_list):
	"""The part a Pick List is, or None (not submitted / no order)."""
	so = frappe.db.get_value("Pick List", pick_list, "custom_sales_order_id") if pick_list else None
	if not so:
		return None
	return next((p for p in order_parts(so) if p.pick_list == pick_list), None)


def part_of_delivery_note(dn):
	"""The part a Delivery Note belongs to: its Pick List's, else the order's first part."""
	doc = frappe.get_doc("Delivery Note", dn) if isinstance(dn, str) else dn
	so = doc.get("custom_sales_order_id")
	if not so:
		return None
	pick_list = next((r.get("against_pick_list") for r in (doc.get("items") or []) if r.get("against_pick_list")), None)
	parts = order_parts(so)
	if pick_list:
		hit = next((p for p in parts if p.pick_list == pick_list), None)
		if hit:
			return hit
	return parts[0] if parts else None
