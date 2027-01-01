"""Fulfilment records of an order (spec Section 16).

A Sales Order is fulfilled through its Pick Lists; each Pick List (with the Delivery Note made
from it) is one fulfilment record with its own download history, requests, invoice and dispatch
date. An Only Invoice order has no Pick List: the order itself is its one record.

A record is the pair (sales order, pick list), the same key the Accounts Format Report and its
export log use; (sales order, None) for an order without a Pick List.
"""

import frappe
from frappe.utils import cint, getdate

from alpinos.order_requests.common import DN, PL, SO


def order(so_name, fields=None):
	base = [
		"name", "docstatus", "company", "customer", "customer_name", "order_type", "custom_channel",
		"custom_dispatch_date", "custom_workflow_status", "custom_invoice_no", "custom_invoice_pdf",
		"owner", "po_no",
	]
	optional = [
		"custom_only_invoice", "custom_rl_no_invoice", "custom_afr_downloaded", "custom_afr_redownload_required",
		"custom_invoice_relink_pending", "custom_partial_order_allowed", "custom_force_closed",
		"custom_offline_buyer_master", "custom_offline_buyer_customer_type",
	]
	have = [f for f in optional if frappe.db.has_column(SO, f)]
	row = frappe.db.get_value(SO, so_name, list(dict.fromkeys(base + have + list(fields or []))), as_dict=True)
	if row:
		for f in optional:
			row.setdefault(f, 0 if not f.startswith("custom_offline") else None)
	return row


def is_only_invoice(so_row):
	return cint((so_row or {}).get("custom_only_invoice"))


def is_rl_no_invoice(so_row):
	return cint((so_row or {}).get("custom_rl_no_invoice"))


def pick_lists(so_name, include_cancelled=False):
	"""The order's Pick Lists, oldest first."""
	fields = ["name", "docstatus", "custom_dispatch_date", "custom_workflow_status", "creation", "custom_invoice_no"]
	for f in ("custom_afr_downloaded", "custom_afr_redownload_required", "custom_invoice_relink_pending", "custom_po_no",
			"custom_transporter", "custom_gate"):
		if frappe.db.has_column(PL, f):
			fields.append(f)
	filters = {"custom_sales_order_id": so_name}
	if not include_cancelled:
		filters["docstatus"] = ("<", 2)
	return frappe.get_all(PL, filters=filters, fields=fields, order_by="creation asc, name asc")


def part_numbers(so_name):
	"""{pick list: n} for an order fulfilled through more than one submitted Pick List."""
	from alpinos.partial_po_ref import part_numbers as numbers

	return numbers(so_name)


def reference(so_name, pick_list=None, numbers=None):
	"""The fulfilment reference (spec 16.5): SOR-.../1, /2 ... for an order with more than one
	Pick List, else the order's own name. A display reference only."""
	if not pick_list:
		return so_name
	numbers = part_numbers(so_name) if numbers is None else numbers
	n = numbers.get(pick_list)
	return f"{so_name}/{n}" if n else so_name


def delivery_notes_of_pick_list(pick_list, include_cancelled=False):
	if not pick_list:
		return []
	cond = "" if include_cancelled else "AND dn.docstatus < 2"
	return frappe.db.sql_list(
		f"""
		SELECT DISTINCT dn.name FROM `tabDelivery Note` dn
		INNER JOIN `tabDelivery Note Item` dni ON dni.parent = dn.name
		WHERE dni.against_pick_list = %s AND IFNULL(dn.is_return, 0) = 0 {cond}
		ORDER BY dn.creation
		""",
		pick_list,
	)


def pick_list_of_delivery_note(dn_name):
	row = frappe.db.sql(
		"SELECT against_pick_list FROM `tabDelivery Note Item` WHERE parent = %s AND IFNULL(against_pick_list, '') <> '' LIMIT 1",
		dn_name,
	)
	return row[0][0] if row else None


def sales_order_of(doctype, name):
	if doctype == SO:
		return name
	if doctype in (PL, DN):
		so = frappe.db.get_value(doctype, name, "custom_sales_order_id")
		if so:
			return so
		if doctype == DN:
			r = frappe.db.sql(
				"SELECT against_sales_order FROM `tabDelivery Note Item` WHERE parent=%s AND IFNULL(against_sales_order,'')<>'' LIMIT 1",
				name,
			)
			return r[0][0] if r else None
		r = frappe.db.sql(
			"SELECT sales_order FROM `tabPick List Item` WHERE parent=%s AND IFNULL(sales_order,'')<>'' LIMIT 1", name
		)
		return r[0][0] if r else None
	return None


def record_of(doctype, name):
	"""(sales order, pick list) behind a document. A Sales Order is its own record only when it
	has no Pick List (Only Invoice); otherwise the order-level record is (so, None) too."""
	if doctype == SO:
		return name, None
	if doctype == PL:
		return sales_order_of(PL, name), name
	if doctype == DN:
		return sales_order_of(DN, name), pick_list_of_delivery_note(name)
	return None, None


def records_of_order(so_name):
	"""Every active fulfilment record of the order: one per submitted / draft Pick List, or the
	order itself when it has none (Only Invoice)."""
	pls = pick_lists(so_name)
	if not pls:
		return [(so_name, None)]
	return [(so_name, p.name) for p in pls]


def dispatch_date_of(so_name, pick_list=None):
	if pick_list:
		d = frappe.db.get_value(PL, pick_list, "custom_dispatch_date")
		if d:
			return getdate(d)
	d = frappe.db.get_value(SO, so_name, "custom_dispatch_date")
	return getdate(d) if d else None


def same_date_pick_lists(so_name, pick_list):
	"""Active Pick Lists of the same order on the same dispatch date (spec 16.6.1)."""
	day = dispatch_date_of(so_name, pick_list)
	out = []
	for p in pick_lists(so_name):
		if p.name == pick_list:
			out.append(p.name)
		elif day and p.custom_dispatch_date and getdate(p.custom_dispatch_date) == day:
			out.append(p.name)
	return out or ([pick_list] if pick_list else [])


def workflow_status(doctype, name):
	if doctype in (SO, PL) and frappe.db.has_column(doctype, "custom_workflow_status"):
		row = frappe.db.get_value(doctype, name, ["custom_workflow_status", "docstatus"], as_dict=True)
		if row:
			return row.custom_workflow_status or ("Cancelled" if row.docstatus == 2 else "Draft" if row.docstatus == 0 else "Submitted")
	ds = frappe.db.get_value(doctype, name, "docstatus")
	return {0: "Draft", 1: "Dispatched" if doctype == DN else "Submitted", 2: "Cancelled"}.get(cint(ds), "")
