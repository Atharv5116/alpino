"""Changes(HP) #125: the Sales Order reference of each part of a Partial PO order.

When Partial PO is allowed (the order's own flag, set from the Buyer Master when it is made, else
the Buyer Master's) and the order has more than one submitted Pick List, the Accounts Format
Report shows each Pick List as its own part:

    1st Pick List  SOR-2627-05995
    2nd Pick List  SOR-2627-05995/2
    3rd Pick List  SOR-2627-05995/3 ...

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
	"""("SOR-2627-05995", 2) for "SOR-2627-05995/2"; (reference, 1) for a plain one."""
	reference = (reference or "").strip()
	m = _REF.match(reference)
	if m and cint(m.group("n")) >= 2:
		return m.group("so").strip(), cint(m.group("n"))
	return reference, 1


def reference(so_name, n):
	return so_name if cint(n) <= 1 else f"{so_name}/{cint(n)}"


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
