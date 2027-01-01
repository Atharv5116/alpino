"""Changes(HP) #51: several invoices against one partially dispatched Sales Order.

    "If Partial Order Allowed is ticked in the Sales Order, allow creation and linking of
     multiple Sales Invoices against that Sales Order... On clicking the Sales Invoice
     field/link, first open a pop-up listing all invoices linked to that Sales Order...
     Show the invoice number, invoice date, invoice amount, and the respective part number."

An invoice here is a Tally number brought in by the invoice sync, not an ERPNext Sales
Invoice document, so "linking" means recording it against the order and the dispatch it
belongs to. The Sales Order Invoice child table holds them; the Sales Order's own
custom_invoice_no stays exactly as it is, and an order with one invoice and no table rows
still reads correctly through the fallback below. Nothing has to be migrated for the list
to keep working.

Nothing writes the table yet: the Invoice Mapping upload stamps part 1's invoice on the order
(and its Pick List) and a later part's, SOR-.../2, /3, on that part's Pick List (Changes(HP)
#125). So the popup also lists the invoices on the order's Pick Lists, each number once.

Part numbers follow the Accounts Format Report: a Partial PO order's SOR-.../2, /3
references, else the submitted Pick Lists oldest dispatch first (#63), so Part 2 means the
same thing in both places.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from alpinos.company_scope.helpers import assert_company, assert_open, company_sql

INVOICE_TABLE = "custom_invoices"


def _parts_for(sales_order):
	"""{pick list: part number}.

	A Partial PO order is numbered as the Accounts Format Report references it (SOR-.../2, /3,
	Changes(HP) #125: the order the Pick Lists were made), so Part 2 here is the part the
	accounts team uploaded SOR-.../2 for. Any other order, oldest dispatch first as #63.
	"""
	from alpinos.partial_po_ref import part_numbers

	numbers = part_numbers(sales_order)
	if numbers:
		return numbers
	rows = frappe.db.sql(
		"""
		SELECT name FROM `tabPick List`
		WHERE custom_sales_order_id = %(so)s AND docstatus = 1
		ORDER BY IFNULL(custom_dispatch_date, '9999-12-31') ASC, creation ASC
		""",
		{"so": sales_order},
	)
	return {r[0]: i for i, r in enumerate(rows, start=1)}


def _part_invoices(sales_orders):
	"""{sales order: [part, ...]}: the parts of the orders that carry an invoice, part 1 first.

	One rule for every screen (alpinos.partial_po_ref.parts_of_orders): part 1's invoice is the
	one on its Pick List, else the order's own; a later part's is the one the Invoice Mapping
	upload put on its Pick List (SOR-.../2, /3, Changes(HP) #125), else the one on a Delivery
	Note raised from it (#63). A later part's Pick List that only copied the order's number
	when it was made (fetch_from) has no invoice of its own yet: SOR-2627-07969/2 listed
	Part 1's 13584 as "Part 2" and no Part 1 (12 Dec 2026).
	"""
	from alpinos.partial_po_ref import parts_of_orders

	names = [s for s in (sales_orders or []) if s]
	if not names:
		return {}
	out = {}
	for so, parts in parts_of_orders(names).items():
		mine = [p for p in parts if p.invoice_no]
		if mine:
			out[so] = mine
	return out


# ── the part a Delivery Note is, for the lists that show one row per note ──────────────────


def _notes(where, params):
	"""Delivery Notes with their order and first Pick List (the row partial_po_ref reads)."""
	return frappe.db.sql(
		f"""
		SELECT dn.name, dn.custom_sales_order_id AS so,
			(SELECT dni.against_pick_list FROM `tabDelivery Note Item` dni
			 WHERE dni.parent = dn.name AND IFNULL(dni.against_pick_list, '') <> ''
			 ORDER BY dni.idx ASC LIMIT 1) AS pick_list
		FROM `tabDelivery Note` dn
		WHERE {where}
		""",
		params, as_dict=True,
	)


def _parts_of_notes(notes):
	"""{delivery note: part} for rows of _notes.

	In an order in parts (two or more submitted Pick Lists) a note is the part of its Pick List
	(else part 1, as partial_po_ref.part_of_delivery_note): part 1 shows the order's invoice, a
	later part only its own, blank until it has one. An order that is not in parts keeps the
	order's own number and PDF, exactly as before.
	"""
	from alpinos.partial_po_ref import parts_of_orders

	notes = [n for n in notes if n.get("so")]
	if not notes:
		return {}
	by_order = parts_of_orders([n.so for n in notes])
	whole = {}
	single = [so for so, parts in by_order.items() if len(parts) <= 1]
	if single:
		whole = {
			r.name: r for r in frappe.get_all(
				"Sales Order", filters={"name": ["in", single]},
				fields=["name", "custom_invoice_no", "custom_invoice_pdf"],
			)
		}
	out = {}
	for n in notes:
		parts = by_order.get(n.so) or []
		if not parts:
			continue
		if len(parts) == 1:
			o = whole.get(n.so) or {}
			out[n.name] = frappe._dict(parts[0], invoice_no=(o.get("custom_invoice_no") or ""),
				invoice_pdf=(o.get("custom_invoice_pdf") or ""))
			continue
		out[n.name] = next((p for p in parts if n.pick_list and p.pick_list == n.pick_list), parts[0])
	return out


def delivery_note_parts(delivery_notes):
	"""{delivery note: part}: the invoice number and PDF each note's row shows (_parts_of_notes)."""
	names = [n for n in (delivery_notes or []) if n]
	if not names:
		return {}
	return _parts_of_notes(_notes("dn.name IN %(names)s", {"names": tuple(names)}))


def delivery_notes_with_invoice(invoice_no):
	"""The Delivery Notes whose own invoice (as delivery_note_parts reads it) contains
	`invoice_no`: the Invoice No filter of the Delivery Note and Post Dispatch lists.

	A later part is found by its own number, never by the order's (that is Part 1's); a note
	of an order that is not in parts is found by the order's number, as before.
	"""
	term = (invoice_no or "").strip()
	if not term:
		return []
	like = f"%{term}%"
	by_order = set(frappe.db.sql_list(
		"SELECT name FROM `tabSales Order` WHERE custom_invoice_no LIKE %(like)s", {"like": like}))
	candidates = set(by_order)
	candidates.update(frappe.db.sql_list(
		"""SELECT DISTINCT custom_sales_order_id FROM `tabPick List`
		WHERE docstatus = 1 AND custom_invoice_no LIKE %(like)s""", {"like": like}))
	candidates.update(frappe.db.sql_list(
		"""SELECT DISTINCT custom_sales_order_id FROM `tabDelivery Note`
		WHERE docstatus < 2 AND custom_invoice_no LIKE %(like)s""", {"like": like}))
	candidates -= {None, ""}
	if not candidates:
		return []
	in_parts = set(frappe.db.sql_list(
		"""SELECT custom_sales_order_id FROM `tabPick List`
		WHERE docstatus = 1 AND custom_sales_order_id IN %(sos)s
		GROUP BY custom_sales_order_id HAVING COUNT(*) > 1""", {"sos": tuple(candidates)}))
	whole = by_order - in_parts
	if not (whole or in_parts):
		return []
	notes = _notes("dn.custom_sales_order_id IN %(sos)s", {"sos": tuple(whole | in_parts)})
	out = [n.name for n in notes if n.so in whole]
	needle = term.lower()
	for dn, part in _parts_of_notes([n for n in notes if n.so in in_parts]).items():
		if needle in (part.invoice_no or "").lower():
			out.append(dn)
	return out


def attached_invoice_pdf(sales_order, invoice_no):
	"""The PDF the invoice sync attached to the order for this invoice, or "".

	The sync saves it as <invoice no>.pdf; Frappe adds the last 6 characters of the content
	hash when that name is already taken (live: 1230756169c.pdf for invoice 12307).
	"""
	ext = frappe.db.get_single_value("Invoice Sync Settings", "pdf_extension") or ".pdf"
	row = frappe.db.sql(
		"""
		SELECT file_url FROM `tabFile`
		WHERE attached_to_doctype = 'Sales Order' AND attached_to_name = %(so)s
			AND (file_name = %(plain)s OR file_name = CONCAT(%(inv)s, RIGHT(content_hash, 6), %(ext)s))
		ORDER BY creation DESC LIMIT 1
		""",
		{"so": sales_order, "plain": f"{invoice_no}{ext}", "inv": invoice_no, "ext": ext},
	)
	return (row[0][0] or "") if row else ""


@frappe.whitelist()
def get_sales_order_invoices(sales_order):
	"""Every invoice linked to this Sales Order, with its part number and download link.

	Reads the table rows, then the invoices recorded on the order's Pick Lists (where the
	Invoice Mapping upload puts SOR-.../2, /3), then the single invoice the order has always
	carried, each number once -- so this reads correctly for the whole history without a
	migration.
	"""
	so = frappe.db.get_value(
		"Sales Order", sales_order,
		["name", "custom_invoice_no", "custom_invoice_pdf", "custom_total_invoice_value",
		 "custom_partial_order_allowed", "company"],
		as_dict=True,
	)
	if not so:
		return {"sales_order": sales_order, "invoices": [], "count": 0, "multiple": 0}
	assert_open(so, "Sales Order")

	parts = _parts_for(sales_order)
	rows = frappe.get_all(
		"Sales Order Invoice",
		filters={"parent": sales_order, "parenttype": "Sales Order"},
		fields=["name", "invoice_no", "part_no", "invoice_date", "invoice_amount",
		        "pick_list", "invoice_pdf", "idx"],
		order_by="part_no asc, idx asc",
	)

	invoices = []
	for r in rows:
		part = cint(r.part_no) or parts.get(r.pick_list) or 0
		invoices.append({
			"invoice_no": r.invoice_no,
			"part_no": part,
			"part_label": _("Part {0}").format(part) if part else "",
			"invoice_date": str(r.invoice_date) if r.invoice_date else "",
			"invoice_amount": flt(r.invoice_amount),
			"pick_list": r.pick_list or "",
			"invoice_pdf": r.invoice_pdf or "",
		})

	seen = {i["invoice_no"] for i in invoices}
	own = (so.custom_invoice_no or "").strip()
	# each part's own invoice once, numbered as the Accounts Format Report numbers the parts
	# (the order the Pick Lists were made); part 1's is the order's own
	for p in _part_invoices([sales_order]).get(sales_order, []):
		if p.invoice_no in seen:
			continue
		seen.add(p.invoice_no)
		part = p.part_no if len(parts) > 1 else 0
		invoices.append({
			"invoice_no": p.invoice_no,
			"part_no": part,
			"part_label": _("Part {0}").format(part) if part else "",
			"invoice_date": "",
			"invoice_amount": 0,
			"pick_list": p.pick_list or "",
			"invoice_pdf": p.invoice_pdf or "",
		})

	if own and own not in seen:
		# The order's own invoice, shown the same way so one popup serves both shapes.
		first = len(parts) > 1 and all(i["part_no"] != 1 for i in invoices)
		invoices.append({
			"invoice_no": own,
			"part_no": 1 if first else 0,
			"part_label": _("Part 1") if first else "",
			"invoice_date": "",
			"invoice_amount": 0,
			"pick_list": "",
			"invoice_pdf": so.custom_invoice_pdf or "",
		})

	if len(invoices) == 1 and not invoices[0]["invoice_amount"] and invoices[0]["invoice_no"] == own:
		# The order's Total Invoice Value is the whole order's; it is that invoice's amount only
		# when the order has one invoice. Against one of several it would read as that part's.
		invoices[0]["invoice_amount"] = flt(so.custom_total_invoice_value)
	invoices.sort(key=lambda i: i["part_no"])
	# Change & Cancellation spec 9.5: a part under a pending request shows masked, without its PDF
	from alpinos.order_requests.restrictions import mask_rows

	for i in invoices:
		i["_so"] = sales_order
	mask_rows(invoices, so_key="_so", pl_key="pick_list", no_fields=("invoice_no",), pdf_fields=("invoice_pdf",))
	for i in invoices:
		i.pop("_so", None)

	return {
		"sales_order": sales_order,
		"invoices": invoices,
		"count": len(invoices),
		"multiple": 1 if len(invoices) > 1 else 0,
		"partial_order_allowed": cint(so.custom_partial_order_allowed),
		"parts": len(parts),
	}


@frappe.whitelist()
def set_part_invoice(sales_order, invoice_no, pick_list=None, invoice_date=None,
                     invoice_amount=None, invoice_pdf=None):
	"""Record one invoice against an order, optionally against a specific dispatch part.

	Re-recording the same invoice number updates that row instead of adding another, so a
	correction does not leave two rows claiming the same number.
	"""
	invoice_no = (invoice_no or "").strip()
	if not invoice_no:
		frappe.throw(_("Invoice No is required."))
	if not frappe.db.exists("Sales Order", sales_order):
		frappe.throw(_("No such Sales Order."))
	# No role gate here before; the order's company has to be one the user works in.
	assert_company(frappe.db.get_value("Sales Order", sales_order, "company") or "", "Sales Order", "read")
	if pick_list:
		owner_so = frappe.db.get_value("Pick List", pick_list, "custom_sales_order_id")
		if owner_so != sales_order:
			frappe.throw(
				_("Pick List {0} does not belong to {1}.").format(pick_list, sales_order)
			)

	parts = _parts_for(sales_order)
	part_no = parts.get(pick_list) or 0 if pick_list else 0

	# Written straight to the child table rather than through a save of the parent. Saving a
	# submitted Sales Order would re-run every validation on it and fire the Activity Trail
	# hook, so recording an invoice number would look like somebody had edited the order.
	existing = frappe.db.get_value(
		"Sales Order Invoice",
		{"parent": sales_order, "parenttype": "Sales Order", "invoice_no": invoice_no},
		"name",
	)
	values = {"invoice_no": invoice_no}
	if pick_list:
		values["pick_list"] = pick_list
		values["part_no"] = part_no
	if invoice_date:
		values["invoice_date"] = invoice_date
	if invoice_amount is not None:
		values["invoice_amount"] = flt(invoice_amount)
	if invoice_pdf:
		values["invoice_pdf"] = invoice_pdf

	if existing:
		frappe.db.set_value("Sales Order Invoice", existing, values, update_modified=False)
	else:
		last_idx = frappe.db.sql(
			"""SELECT IFNULL(MAX(idx), 0) FROM `tabSales Order Invoice`
			   WHERE parent = %(so)s AND parenttype = 'Sales Order'""",
			{"so": sales_order},
		)[0][0]
		child = frappe.get_doc(dict(
			doctype="Sales Order Invoice",
			parent=sales_order,
			parenttype="Sales Order",
			parentfield=INVOICE_TABLE,
			idx=int(last_idx) + 1,
			**values,
		))
		child.db_insert()
	frappe.db.commit()
	return get_sales_order_invoices(sales_order)


@frappe.whitelist()
def invoice_counts(sales_orders):
	"""{sales order: invoice count} for a page that wants to flag the multi-invoice rows."""
	import json

	if isinstance(sales_orders, str):
		sales_orders = json.loads(sales_orders) if sales_orders.startswith("[") else [sales_orders]
	names = [str(s).strip() for s in (sales_orders or []) if str(s).strip()]
	if not names:
		return {}
	# Only orders of the companies the user sees.
	names = frappe.db.sql_list(
		"SELECT name FROM `tabSales Order` WHERE name IN %(names)s" + company_sql("Sales Order"),
		{"names": tuple(names)},
	)
	if not names:
		return {}

	# The same numbers the popup lists, each once: the table rows, each part's own invoice
	# (SOR-.../2, /3 from the Invoice Mapping upload; never a copy of the order's) and each
	# order's own invoice.
	numbers = {}
	for r in frappe.db.sql(
		"""
		SELECT parent, invoice_no FROM `tabSales Order Invoice`
		WHERE parenttype = 'Sales Order' AND parent IN %(names)s
		""",
		{"names": tuple(names)}, as_dict=True,
	):
		numbers.setdefault(r.parent, set()).add((r.invoice_no or "").strip())
	for so, parts in _part_invoices(names).items():
		numbers.setdefault(so, set()).update(p.invoice_no for p in parts)
	for r in frappe.db.sql(
		"""
		SELECT name, custom_invoice_no FROM `tabSales Order`
		WHERE name IN %(names)s AND IFNULL(custom_invoice_no, '') <> ''
		""",
		{"names": tuple(names)}, as_dict=True,
	):
		numbers.setdefault(r.name, set()).add(r.custom_invoice_no.strip())
	return {so: len(nos - {""}) for so, nos in numbers.items() if nos - {""}}
