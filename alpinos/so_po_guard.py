"""Changes(HP) #127: one Sales Order per Customer's Purchase Order, also when two saves overlap.

ERPNext's Sales Order validate_po refuses a second order of the same customer for the same
Customer's Purchase Order unless Selling Settings "Allow multiple Sales Orders against a
Customer's Purchase Order" is ticked. It reads the orders already saved, so two saves of the same
order that arrive together (a double click, a re-sent request, the same order imported twice at
once) both pass it: Flipkart PO FLSSUULZIS01 became SOR-2627-04528 and SOR-2627-04529, saved by
the same user 0.8 s apart on 12 Oct 2026 with the same line, and FLSSXPNJBK9W twice in November.

Each order now also carries the hidden custom_po_claim, "<customer>::<Customer's Purchase Order>",
under a unique database index. Two overlapping saves cannot both write the same claim: the second
waits for the first, and once the first is saved it is refused ("Customer's Purchase Order must
be unique"). The rule's reach is ERPNext's own: the same customer, an order that is not cancelled,
and nothing when the setting allows several orders or the order skips the Delivery Note. A
cancelled order gives its claim up, so a replacement order can take the PO again. Orders saved
before this change carry no claim; ERPNext's own check still covers them.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import cint, cstr

FIELD = "custom_po_claim"
FIELD_LENGTH = 320


def setup_fields():
	"""after_migrate: the hidden, unique claim field on Sales Order."""
	create_custom_fields(
		{
			"Sales Order": [
				dict(
					fieldname=FIELD,
					# the label is what a refused save names: "Customer's Purchase Order must be unique"
					label="Customer's Purchase Order",
					fieldtype="Data",
					length=FIELD_LENGTH,
					unique=1,
					hidden=1,
					read_only=1,
					no_copy=1,
					print_hide=1,
					report_hide=1,
					insert_after="po_no",
					description="Changes(HP) #127: customer and Customer's Purchase Order of an active order (one order each).",
				)
			]
		},
		ignore_validate=True,
		update=True,
	)


def claim_for(doc):
	"""The claim this order holds, or None when the one-order-per-PO rule does not apply to it."""
	po_no = cstr(doc.get("po_no")).strip()
	customer = cstr(doc.get("customer")).strip()
	if not po_no or not customer or cint(doc.get("docstatus")) == 2 or cint(doc.get("skip_delivery_note")):
		return None
	if cint(frappe.db.get_single_value("Selling Settings", "allow_against_multiple_purchase_orders")):
		return None
	return f"{customer}::{po_no}"[:FIELD_LENGTH]


def validate(doc, method=None):
	"""Sales Order validate: set (or clear) the order's claim before it is written."""
	if not frappe.db.has_column("Sales Order", FIELD):
		return
	doc.set(FIELD, claim_for(doc))


def on_cancel(doc, method=None):
	"""A cancelled order gives its PO up (ERPNext's check also leaves cancelled orders out)."""
	if doc.get(FIELD):
		doc.db_set(FIELD, None, update_modified=False)
