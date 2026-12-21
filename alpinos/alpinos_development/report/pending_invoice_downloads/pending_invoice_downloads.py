# Copyright (c) 2026, Alpinos and contributors
# For license information, please see license.txt
"""Pending Invoice Downloads.

Sales Orders whose invoice has been assigned an Invoice No (via invoice sync) but
which the CURRENT USER has not downloaded yet. From the report the accounts team
ticks rows and hits "Download Selected" to pull the invoice PDFs; downloading
records an Alpino Invoice Download row for that user, so the order drops off
their list while remaining on everyone else's — two people can work the same day's
invoices without one hiding them from the other.

An order dispatched in parts (two or more submitted Pick Lists) has one invoice per part,
so it has one row per part's invoice, with that part's dispatch date, Pick List and LR, and
each invoice is pending until it is downloaded itself: taking Part 1's invoice no longer
hides Part 2's (SOR-2627-07969, 12 Dec 2026). The parts follow alpinos.partial_po_ref, as
the Accounts Format Report and the Order Fulfilment Report do.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from alpinos.company_scope.helpers import company_sql


def execute(filters=None):
	filters = filters or {}

	columns = [
		# Per-row download link (rendered by the report JS formatter) + whether the
		# PDF is actually fetched. Kept at the front so they are always visible.
		{"label": _("Download"), "fieldname": "download", "fieldtype": "Data", "width": 110},
		{"label": _("PDF Ready"), "fieldname": "pdf_ready", "fieldtype": "Data", "width": 90},
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 160},
		{"label": _("Invoice ID"), "fieldname": "invoice_id", "fieldtype": "Data", "width": 130},
		{"label": _("Order Date"), "fieldname": "order_date", "fieldtype": "Date", "width": 110},
		{"label": _("Dispatch Date"), "fieldname": "dispatch_date", "fieldtype": "Date", "width": 120},
		{"label": _("Pick List"), "fieldname": "pick_list", "fieldtype": "Link", "options": "Pick List", "width": 160},
		{"label": _("LR Number"), "fieldname": "lr_number", "fieldtype": "Data", "width": 140},
		{"label": _("Customer PO No"), "fieldname": "customer_po_no", "fieldtype": "Data", "width": 170},
		{"label": _("Customer"), "fieldname": "customer_name", "fieldtype": "Data", "width": 220},
	]

	from alpinos.alpinos_development.doctype.alpino_invoice_download.alpino_invoice_download import (
		has_invoice_no,
	)

	per_invoice = has_invoice_no()
	# Pending is per user and per invoice: an invoice drops off the list of whoever
	# downloaded it and stays on everyone else's. A download recorded without an invoice
	# number (before 12 Dec 2026) stands for the order's own invoice. The legacy flag covers
	# orders downloaded before the switch to per-user tracking, when there was no record of
	# who had taken them — their own invoice stays hidden from everybody rather than
	# reappearing for the whole team.
	own_downloaded = (
		"(IFNULL(aid.invoice_no, '') = '' OR aid.invoice_no = TRIM(so.custom_invoice_no))" if per_invoice else "1 = 1"
	)
	conditions = [
		f"""(multi.so_id IS NOT NULL OR (
			IFNULL(so.custom_invoice_no, '') <> ''
			AND IFNULL(so.custom_invoice_downloaded_legacy, 0) = 0
			AND NOT EXISTS (
				SELECT 1 FROM `tabAlpino Invoice Download` aid
				WHERE aid.sales_order = so.name AND aid.user = %(download_user)s
					AND {own_downloaded}
			)
		))""",
		"so.docstatus < 2",
	]
	params = {"download_user": frappe.session.user}
	# The report's Company (checked by the report wrapper), else the companies in view.
	if filters.get("company"):
		conditions.append("so.company = %(company)s")
		params["company"] = filters["company"]
	else:
		conditions.append("1 = 1" + company_sql("Sales Order", "so"))
	if filters.get("sales_order"):
		conditions.append("so.name LIKE %(sales_order)s")
		params["sales_order"] = "%" + filters["sales_order"] + "%"
	if filters.get("order_date"):
		conditions.append("so.transaction_date = %(order_date)s")
		params["order_date"] = filters["order_date"]
	if filters.get("dispatch_date"):
		# a part is dated by its own Pick List, checked below
		conditions.append("(multi.so_id IS NOT NULL OR so.custom_dispatch_date = %(dispatch_date)s)")
		params["dispatch_date"] = filters["dispatch_date"]
	if filters.get("customer"):
		conditions.append("so.customer = %(customer)s")
		params["customer"] = filters["customer"]

	rows = frappe.db.sql(
		"""
		SELECT so.name AS sales_order,
			so.transaction_date AS order_date,
			so.custom_dispatch_date AS dispatch_date,
			so.custom_invoice_no AS invoice_id,
			COALESCE(NULLIF(so.po_no, ''), NULLIF(so.custom_po_number, ''), '') AS customer_po_no,
			so.customer_name AS customer_name,
			CASE WHEN IFNULL(so.custom_invoice_pdf, '') <> '' THEN 'Yes' ELSE 'No' END AS pdf_ready,
			IFNULL(so.custom_invoice_downloaded_legacy, 0) AS legacy,
			IF(multi.so_id IS NULL, 0, 1) AS in_parts
		FROM `tabSales Order` so
		LEFT JOIN (
			SELECT custom_sales_order_id AS so_id
			FROM `tabPick List`
			WHERE docstatus = 1 AND IFNULL(custom_sales_order_id, '') <> ''
			GROUP BY custom_sales_order_id
			HAVING COUNT(*) > 1
		) multi ON multi.so_id = so.name
		WHERE {conditions}
		ORDER BY so.transaction_date DESC, so.name DESC
		""".format(conditions=" AND ".join(conditions)),
		params,
		as_dict=True,
	)

	names = [r.sales_order for r in rows if not r.in_parts]
	pl_map, lr_map = {}, {}
	if names:
		for p in frappe.get_all(
			"Pick List",
			filters={"custom_sales_order_id": ["in", names], "docstatus": ["<", 2]},
			fields=["name", "custom_sales_order_id"],
			order_by="modified asc",
		):
			pl_map[p.custom_sales_order_id] = p.name
		for d in frappe.get_all(
			"Delivery Note",
			filters={"custom_sales_order_id": ["in", names], "docstatus": ["<", 2], "is_return": 0},
			fields=["custom_sales_order_id", "custom_lr_gr_no"],
			order_by="modified asc",
		):
			if d.get("custom_lr_gr_no"):
				lr_map[d.custom_sales_order_id] = d.custom_lr_gr_no

	parts = _pending_parts([r for r in rows if r.in_parts], filters.get("dispatch_date"), per_invoice)

	out = []
	for r in rows:
		r.pop("legacy")
		if not r.pop("in_parts"):
			r["pick_list"] = pl_map.get(r.sales_order, "")
			r["lr_number"] = lr_map.get(r.sales_order, "")
			# what the row's download names (alpinos.sales_order_api.split_download_key)
			r["row_key"] = r.sales_order
			out.append(r)
			continue
		for p in parts.get(r.sales_order, []):
			out.append(frappe._dict(
				r,
				row_key=f"{r.sales_order}/{p.part_no}",
				dispatch_date=p.dispatch_date,
				invoice_id=p.invoice_no,
				pdf_ready="Yes" if p.fetched else "No",
				pick_list=p.pick_list or "",
				lr_number=p.lr_number,
			))

	return columns, out


def _pending_parts(orders, dispatch_date, per_invoice):
	"""{sales order: [part, ...]}: the parts of orders dispatched in parts whose invoice this
	user has not downloaded, each with its own LR (lr_number)."""
	if not orders:
		return {}
	from alpinos.partial_po_ref import parts_of_orders

	user = frappe.session.user
	names = [o.sales_order for o in orders]
	own = {o.sales_order: (o.invoice_id or "").strip() for o in orders}
	legacy = {o.sales_order for o in orders if o.legacy}
	taken = {
		(d.sales_order, (d.get("invoice_no") or "").strip())
		for d in frappe.get_all(
			"Alpino Invoice Download",
			filters={"sales_order": ["in", names], "user": user},
			fields=["sales_order", "invoice_no"] if per_invoice else ["sales_order"],
		)
	}
	by_order = parts_of_orders(names)
	pls = [p.pick_list for ps in by_order.values() for p in ps if p.pick_list]
	lr = {}
	if pls:
		for d in frappe.db.sql(
			"""
			SELECT DISTINCT dni.against_pick_list AS pick_list, dn.custom_lr_gr_no AS lr, dn.modified
			FROM `tabDelivery Note` dn
			INNER JOIN `tabDelivery Note Item` dni ON dni.parent = dn.name
			WHERE dni.against_pick_list IN %(pls)s AND dn.docstatus < 2 AND IFNULL(dn.is_return, 0) = 0
				AND IFNULL(dn.custom_lr_gr_no, '') <> ''
			ORDER BY dn.modified ASC
			""",
			{"pls": tuple(pls)}, as_dict=True,
		):
			lr[d.pick_list] = d.lr
	day = getdate(dispatch_date) if dispatch_date else None

	out = {}
	for so, ps in by_order.items():
		seen = set()
		for p in ps:
			inv = p.invoice_no
			if not inv or inv in seen:
				continue
			seen.add(inv)
			if (so, inv) in taken:
				continue
			if inv == own.get(so) and ((so, "") in taken or so in legacy):
				continue
			if day and (not p.dispatch_date or getdate(p.dispatch_date) != day):
				continue
			out.setdefault(so, []).append(frappe._dict(p, lr_number=lr.get(p.pick_list, "")))
	return out
