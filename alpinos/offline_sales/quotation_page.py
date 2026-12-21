"""The Quotation page ("Quotation" v1.0.1, UI/UX redesign, 30 Nov 2026): the server side of
page/quotation_entry.

The page is another screen over the same Quotation. It loads and saves the document the way the
form does (frappe.desk.form.load.getdoc / frappe.desk.form.save.savedocs), prices through
alpinos.offline_sales.quotation (line_values, preview_totals, price) and runs the same actions
(form_actions, finalize, the payment actions). What is here is only what the page needs that the
form never did:

  * context()        the user's place in the flow before a Quotation exists (Sales Officer or not)
  * entry_line()     one Order Items entry: the catalogue values of line_values, plus the
                     quantity after the buyer's box rule (3.2.2)
  * billing_gstin()  the Billing GSTIN of a Customer and Site, before the Quotation is saved
  * preview_pdf()    the PDF of the Quotation as it stands on the page, saved or not (5.1)
"""

import base64
from math import ceil, floor

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from alpinos.offline_sales import is_manager, is_sales_officer_only
from alpinos.offline_sales import quotation as Q

DOCTYPE = Q.DOCTYPE


@frappe.whitelist()
def context():
	"""Who is using the page: what the form learns from form_actions once a Quotation exists."""
	return {
		"is_manager": int(is_manager()),
		"is_officer": int(is_sales_officer_only()),
		"is_actor": int(Q.is_actor()),
		"can_create": int(bool(frappe.has_permission(DOCTYPE, "create"))),
		"can_create_buyer": int(bool(frappe.has_permission("Buyer Master", "create"))),
	}


def boxed_qty(qty, factor, mode):
	"""The Order Items quantity after the buyer's box rule (3.2.2).

	The rule itself is the existing one (sales_order_api.get_box_rounding_mode): Box Conversion
	Exclusion on the Buyer Master -> as entered; else the Customer Type's Round Up / Round Down;
	else as entered. Round Up takes the quantity to the next whole box, Round Down to the last
	whole box; a quantity that already fills whole boxes stays as it is."""
	qty, factor = flt(qty), flt(factor)
	if qty <= 0 or factor <= 0 or mode not in ("up", "down"):
		return qty
	boxes = qty / factor
	if abs(boxes - round(boxes)) < 1e-9:
		return qty
	return flt((ceil(boxes) if mode == "up" else floor(boxes)) * factor, 3)


@frappe.whitelist()
def entry_line(party_name, item_code, qty=0, mrp=None, site_name=None, order_type=None):
	"""One Order Items entry on the page: line_values (MRP, Flat Discount %, Selling Price, GST %,
	MRP options) for the quantity after the box rule, with the rule that was applied."""
	# company-scope: n/a (pricing of one SKU for one Buyer, as line_values)
	from alpinos.offline_sales.opportunity import box_count
	from alpinos.sales_order_api import get_box_conversion_factor, get_box_rounding_mode

	entered = flt(qty)
	values = Q.line_values(party_name, item_code, 0, mrp, site_name, "Buyer Master", order_type)
	customer = Q.customer_of(frappe._dict(quotation_to="Buyer Master", party_name=party_name)) if party_name else None
	mode = get_box_rounding_mode(customer, site_name, order_type)
	factor = flt(get_box_conversion_factor(item_code, strict=1))
	final = boxed_qty(entered, factor, mode)
	values.update(
		{
			"item_name": frappe.db.get_value("Item", item_code, "item_name") or "",
			"entered_qty": entered,
			"qty": final,
			"box_factor": factor,
			"box_mode": mode,
			"custom_boxes": box_count(final, item_code, mode),
		}
	)
	return values


@frappe.whitelist()
def item_images(item_codes):
	"""Changes(HP) #133: the Item Master's Image for SKUs shown on the Quotation page."""
	# company-scope: n/a (Item is GLOBAL; only its image path is returned)
	if not (frappe.has_permission("Quotation", "read") or frappe.has_permission("Quotation", "create")):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	codes = frappe.parse_json(item_codes) if isinstance(item_codes, str) else item_codes
	codes = [c for c in (codes or []) if c and isinstance(c, str)][:200]
	if not codes:
		return {}
	rows = frappe.get_all("Item", filters={"name": ("in", codes)}, fields=["name", "image"])
	return {r.name: r.image or "" for r in rows}


@frappe.whitelist()
def billing_gstin(party_name, site_name=None):
	"""The Billing GSTIN the save will store (quotation.billing_gstin), for the page before a save."""
	# company-scope: n/a (Buyer Master has no company; the caller's read permission is checked)
	if not party_name or not frappe.db.exists("Buyer Master", party_name):
		return ""
	frappe.has_permission("Buyer Master", "read", party_name, throw=True)
	customer = frappe.db.get_value("Buyer Master", party_name, "customer")
	return Q.billing_gstin(customer, site_name) or ""


@frappe.whitelist(methods=["POST"])
def preview_pdf(doc):
	"""5.1: the Quotation PDF of the Quotation on the page, including what is not saved yet.

	The unsaved document is priced as the save would price it (quotation.price, as preview_totals
	does) and printed with the Quotation's print format; nothing is written, and no Quotation is
	created, saved or submitted."""
	from alpinos.offline_sales import quotation_payments as P
	from alpinos.offline_sales.quotation_print import PF_NAME

	data = frappe.parse_json(doc) if isinstance(doc, str) else doc
	if not isinstance(data, dict) or data.get("doctype") != DOCTYPE:
		frappe.throw(_("Not a Quotation."))
	name = cstr(data.get("name"))
	saved = bool(name) and not name.startswith("new-") and frappe.db.exists(DOCTYPE, name)
	if saved:
		frappe.has_permission(DOCTYPE, "read", name, throw=True)
	elif not frappe.has_permission(DOCTYPE, "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	q = frappe.get_doc(data)
	if q.docstatus == 0 and Q.status_of(q) in Q.EDITABLE:
		before = frappe.get_doc(DOCTYPE, name) if saved else None
		try:
			Q.price(q, before)
			q.custom_billing_gstin = Q.billing_gstin(Q.customer_of(q), q.get("custom_site_name"))
			P.prepare_schedule(q, blocking=False)
			P.recompute(q)
		except Exception:
			# what the save would refuse is said by the save; the preview prints what is there
			frappe.clear_messages()
	if not saved:
		q.name = _("Not saved")

	flags = frappe.flags.ignore_print_permissions
	frappe.flags.ignore_print_permissions = True
	try:
		pdf = frappe.get_print(DOCTYPE, q.name, print_format=PF_NAME, doc=q, as_pdf=True, no_letterhead=0)
	finally:
		frappe.flags.ignore_print_permissions = flags
	return {
		"filename": f"{name if saved else 'Quotation-preview'}.pdf",
		"pdf": base64.b64encode(pdf).decode(),
	}
