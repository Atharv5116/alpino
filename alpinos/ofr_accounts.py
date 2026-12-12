"""Changes(HP) #106: the Order Fulfilment Report's Accounts View.

Who: Accounts User / Accounts Manager. For someone holding only those (of the roles the
report knows), it is the report: their default and only view. Someone who also holds a
sales, e-com, warehouse or System Manager role can switch between it and the usual report.

What: submitted Sales Orders that have a Pick List (submitted, or cancelled -- kept so its
invoice can be delinked) and submitted Only Invoice orders, in a Dispatch Date range
(today by default) and a channel (E-com, Offline, or both). RL No Invoice orders are not
invoiced, so they are not here.

    Pending Invoice   no invoice linked with its PDF fetched yet (regular and Only Invoice)
    Total Invoice     invoice linked and PDF fetched (regular and Only Invoice)
    Only Invoice      every submitted Only Invoice order, whatever its invoice state; these
                      are already inside Pending or Total, never added on top

A cancelled Pick List shows in red until a new Pick List exists for the order. Invoices can
be delinked (the order's invoice number and PDF cleared, each later part's own invoice PDF,
and the invoice numbers on its Pick Lists / Delivery Notes) and resynced, one order or a
selection.

An order dispatched in parts (more than one submitted Pick List) is one row per part
(alpinos.partial_po_ref): the part's reference (SOR-.../2), its Pick List, its own dispatch day,
its own invoice and PDF, so it is Pending or Total by itself. The order's own date, invoice and
PDF are Part 1's only. Every other order is one row, exactly as before.
"""

import frappe
from frappe import _
from frappe.utils import cint, getdate, today

from alpinos.channel_access import CHANNEL_ECOM, OFFLINE_CHANNELS, resolve_access

ACCOUNTS_ROLES = {"Accounts User", "Accounts Manager"}
#: Holding any of these as well, the user keeps the usual report and may switch views.
OTHER_VIEW_ROLES = {
	"System Manager", "Sales Manager", "Sales Admin", "Sales User", "Sales Officer",
	"E-Commerce Manager", "E-Commerce Admin", "E-Commerce Coordinator",
	"Warehouse Manager", "Warehouse Admin",
}
CARDS = ("pending", "total", "only_invoice")

_LINKED = "(IFNULL(so.custom_invoice_no, '') <> '' AND IFNULL(so.custom_invoice_pdf, '') <> '')"
# The order's Pick List: its submitted one, else its latest cancelled one. Picked for every order in
# one pass over Pick List (window function), not a lookup per Sales Order: Pick List has no index on
# custom_sales_order_id, so the per-order lookup scanned the whole table once per submitted order and
# the view timed out on live (no cards, no rows). The same pass counts the order's submitted Pick
# Lists (n_sub: more than one = the order went out in parts) and those dated in the range
# (n_in_range: part 1 keeps its own day after the order's date moved on to the next part).
_PL = (
	"LEFT JOIN ("
	" SELECT p.custom_sales_order_id AS so_id, p.name, p.docstatus, p.custom_dispatch_date,"
	" ROW_NUMBER() OVER (PARTITION BY p.custom_sales_order_id ORDER BY (p.docstatus = 1) DESC, p.creation DESC) AS rn,"
	" SUM(p.docstatus = 1) OVER (PARTITION BY p.custom_sales_order_id) AS n_sub,"
	" SUM(p.docstatus = 1 AND p.custom_dispatch_date BETWEEN %(dfrom)s AND %(dto)s)"
	" OVER (PARTITION BY p.custom_sales_order_id) AS n_in_range"
	" FROM `tabPick List` p WHERE p.docstatus IN (1, 2) AND IFNULL(p.custom_sales_order_id, '') <> ''"
	") pl ON pl.so_id = so.name AND pl.rn = 1"
)


def mode(user=None):
	"""None (no Accounts View), "only" (it is their report) or "switch" (they may choose)."""
	roles = set(frappe.get_roles(user or frappe.session.user))
	if not roles & ACCOUNTS_ROLES:
		return None
	return "switch" if roles & OTHER_VIEW_ROLES else "only"


def _assert_mode():
	if not mode():
		frappe.throw(_("The Accounts View is for Accounts User and Accounts Manager."), frappe.PermissionError)


def _only_invoice_sql():
	return "IFNULL(so.custom_only_invoice, 0) = 1" if frappe.db.has_column("Sales Order", "custom_only_invoice") else "0 = 1"


def _where(dispatch_from, dispatch_to, channel):
	only = _only_invoice_sql()
	conditions = [
		"so.docstatus = 1",
		f"({only} OR pl.name IS NOT NULL)",
		# the order's day (its Pick List's, else its own), or, for an order in parts, any part's
		"(COALESCE(pl.custom_dispatch_date, so.custom_dispatch_date) BETWEEN %(dfrom)s AND %(dto)s"
		" OR IFNULL(pl.n_in_range, 0) > 0"
		" OR (IFNULL(pl.n_sub, 0) > 1 AND so.custom_dispatch_date BETWEEN %(dfrom)s AND %(dto)s))",
	]
	if frappe.db.has_column("Sales Order", "custom_rl_no_invoice"):
		conditions.append("IFNULL(so.custom_rl_no_invoice, 0) = 0")
	params = {"dfrom": getdate(dispatch_from or today()), "dto": getdate(dispatch_to or dispatch_from or today())}
	allowed = resolve_access()["channels"]
	wanted = None
	if channel == CHANNEL_ECOM:
		wanted = [CHANNEL_ECOM]
	elif channel:
		wanted = list(OFFLINE_CHANNELS) + [""]
	values = wanted
	if allowed is not None:
		allowed_values = list(allowed) + ([""] if "Offline" in allowed else [])
		values = [v for v in (wanted or allowed_values) if v in allowed_values]
	if values is not None:
		conditions.append("IFNULL(so.custom_channel, '') IN %(channels)s")
		params["channels"] = tuple(values) or ("__none__",)
	return " AND ".join(conditions), params


@frappe.whitelist()
def get_accounts_view(dispatch_from=None, dispatch_to=None, channel=None, card=None, search=None, start=0, page_length=100):
	_assert_mode()
	where, params = _where(dispatch_from, dispatch_to, channel)
	only = _only_invoice_sql()
	found = frappe.db.sql(
		f"""
		SELECT so.name AS sales_order, so.customer_name, IFNULL(so.custom_channel, '') AS channel,
			COALESCE(pl.custom_dispatch_date, so.custom_dispatch_date) AS dispatch_date,
			pl.name AS pick_list, pl.docstatus AS pl_docstatus, IFNULL(pl.n_sub, 0) AS n_sub,
			IFNULL(so.custom_invoice_no, '') AS invoice_no, IFNULL(so.custom_invoice_pdf, '') AS invoice_pdf,
			{only} AS only_invoice, {_LINKED} AS linked
		FROM `tabSales Order` so {_PL}
		WHERE {where}
		""",
		params,
		as_dict=True,
	)
	rows = _rows_per_part(found, params["dfrom"], params["dto"])
	# the cards count every row of the range and channel, whatever card or search is chosen
	counts = {
		"pending": sum(1 for r in rows if not r.linked),
		"total": sum(1 for r in rows if r.linked),
		"only_invoice": sum(1 for r in rows if r.only_invoice),
	}
	keep = {"pending": lambda r: not r.linked, "total": lambda r: r.linked, "only_invoice": lambda r: r.only_invoice}.get(card or "")
	if keep:
		rows = [r for r in rows if keep(r)]
	q = (search or "").strip().lower()
	if q:
		# a part is found by its own reference and invoice too, not only the order's
		rows = [
			r for r in rows
			if any(q in (v or "").lower() for v in (r.sales_order, r.reference, r.customer_name, r.invoice_no))
		]
	rows.sort(key=lambda r: (getdate(r.dispatch_date), r.sales_order, r.part_no), reverse=True)
	offset = max(cint(start), 0)
	rows = rows[offset: offset + min(max(cint(page_length) or 100, 1), 500)]
	return {"counts": {k: cint(counts.get(k)) for k in CARDS}, "rows": rows, "mode": mode()}


def _rows_per_part(found, dfrom, dto):
	"""The view's rows: one per order, or one per part for an order dispatched in parts.

	A part is dated, invoiced and fetched by itself (alpinos.partial_po_ref): its own Pick
	List's day, and its own invoice and PDF (Part 1's are the order's; a later part's are on its
	own Pick List and the file attached under that number). Only the parts dated in the range
	are rows. An order with at most one submitted Pick List keeps the order's own values."""
	from alpinos.partial_po_ref import parts_of_orders

	in_parts = [r.sales_order for r in found if cint(r.n_sub) > 1]
	parts = parts_of_orders(in_parts) if in_parts else {}
	out = []
	for r in found:
		r.pop("n_sub", None)
		r["pl_cancelled"] = 1 if cint(r.pl_docstatus) == 2 else 0
		r["only_invoice"] = cint(r.only_invoice)
		r["linked"] = cint(r.linked)
		r["reference"] = r.sales_order
		r["part_no"] = 1
		mine = parts.get(r.sales_order)
		if not mine:
			if r.dispatch_date and dfrom <= getdate(r.dispatch_date) <= dto:
				out.append(r)
			continue
		for p in mine:
			if not (p.dispatch_date and dfrom <= getdate(p.dispatch_date) <= dto):
				continue
			out.append(frappe._dict(
				r,
				reference=p.reference,
				part_no=p.part_no,
				dispatch_date=p.dispatch_date,
				pick_list=p.pick_list,
				pl_docstatus=1,
				pl_cancelled=0,
				invoice_no=p.invoice_no or "",
				invoice_pdf=p.invoice_pdf or "",
				linked=1 if p.fetched else 0,
			))
	return out


@frappe.whitelist(methods=["POST"])
def delink_invoices(sales_orders):
	"""Clear the invoice of each order: number, PDF (its File too), downloaded flag, the invoice
	numbers on its Pick Lists and Delivery Notes, and each later part's own invoice PDF (the
	File the sync attached to the order under that part's number), so a wrong part-2 PDF can be
	fetched again. Logged as Delink in Invoice Sync Log."""
	_assert_mode()
	from alpinos.alpinos_development.doctype.invoice_sync_log.invoice_sync_log import log_invoice_sync
	from alpinos.partial_po_ref import order_parts

	names = frappe.parse_json(sales_orders) if isinstance(sales_orders, str) else (sales_orders or [])
	done, failed = [], []
	for i, so in enumerate([n for n in names if n]):
		sp = f"ofr_delink_{i}"
		frappe.db.savepoint(sp)
		try:
			row = frappe.db.get_value(
				"Sales Order", so, ["company", "custom_invoice_no", "custom_invoice_pdf"], as_dict=True
			)
			if not row:
				frappe.throw(_("No such Sales Order."))
			urls = [(row.custom_invoice_pdf or "").strip()]
			# read before the Pick Lists' numbers are cleared below: a later part's PDF is found
			# by the invoice number on its own Pick List
			urls += [p.invoice_pdf for p in order_parts(so) if not p.first and p.invoice_pdf]
			for pdf in dict.fromkeys(u for u in urls if u):
				for fname in frappe.get_all(
					"File", filters={"file_url": pdf, "attached_to_doctype": "Sales Order", "attached_to_name": so}, pluck="name"
				):
					frappe.delete_doc("File", fname, ignore_permissions=True, force=True)
			values = {"custom_invoice_no": "", "custom_invoice_pdf": ""}
			if frappe.db.has_column("Sales Order", "custom_invoice_downloaded"):
				values["custom_invoice_downloaded"] = 0
			frappe.db.set_value("Sales Order", so, values, update_modified=False)
			for doctype in ("Pick List", "Delivery Note"):
				if frappe.db.has_column(doctype, "custom_invoice_no"):
					frappe.db.sql(
						f"UPDATE `tab{doctype}` SET custom_invoice_no = '' WHERE custom_sales_order_id = %s",
						so,
					)
			log_invoice_sync(so, row.custom_invoice_no, "Success", _("Invoice delinked by {0}").format(frappe.session.user), sync_type="Delink")
			frappe.db.commit()
			done.append(so)
		except Exception as e:
			frappe.db.rollback(save_point=sp)
			frappe.clear_messages()
			failed.append({"name": so, "error": frappe.utils.strip_html(str(e)) or type(e).__name__})
	return {"done": done, "failed": failed}
