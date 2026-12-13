"""Change Requests: what may change, the proposal with its calculated impact, and applying it
(spec Sections 4, 5, 6, 8, 17.5-17.10).

A proposal is a small payload, the same for the preview, the submission and the application:

    Sales Order    {"header": {shipping_address_name, po_no, custom_cash_discount},
                    "items": [{name, custom_flat_discount | custom_selling_price | custom_offer |
                               custom_additional_discount}]}
    Pick List      {"header": {custom_po_no, custom_transporter, custom_gate, custom_dispatch_date},
                    "items": [{name, qty?, custom_box?, remove?}],
                    "restore": [{removed_row, qty}]}
    Delivery Note  {"header": {custom_transporter_name, custom_dispatch_date},
                    "items": [{name, qty?, remove?}]}

`build()` never writes: it works on in-memory copies and runs the existing calculations
(validate_sales_order_pricing, the Pick List totals, the Delivery Note totals) to show the impact.
`apply()` writes the approved values through the same calculations, synchronises the linked
documents and returns what changed, for the Change Logs.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from alpinos.order_requests import records as R
from alpinos.order_requests.common import (
	DN, FORCE_CLOSE, ORDER_ITEMS, PARTIAL, PL, SO, category_of,
)

_EPS = 1e-6

SO_HEADER = {
	"shipping_address_name": "Shipping Address",
	"po_no": "Customer's Purchase Order",
	"custom_cash_discount": "Cash Discount %",
}
SO_ITEM = {
	"custom_flat_discount": "Flat Discount %",
	"custom_selling_price": "Selling Price",
	"custom_additional_discount": "Additional Discount %",
	"custom_offer": "Offer Discount %",
}
PL_HEADER = {
	"custom_po_no": "PO No.",
	"custom_transporter": "Transporter",
	"custom_gate": "Gate",
	"custom_dispatch_date": "Dispatch Date",
}
DN_HEADER = {
	"custom_transporter_name": "Transporter",
	"custom_dispatch_date": "Dispatch Date",
}
# the underlying fulfilment information a field stands for (spec 17.4: conflicts follow it)
FULFILMENT_INFO = {
	"custom_transporter": "transporter", "custom_transporter_name": "transporter",
	"custom_dispatch_date": "dispatch_date", "custom_gate": "gate", "custom_po_no": "po_no",
}

PL_TOTALS = {
	"custom_actual_box": "Actual Box", "custom_sample_box": "Sample Box", "custom_total_box": "Total Box",
	"custom_sample_weight": "Sample Weight", "custom_gross_weight": "Gross Weight", "custom_total_unit": "Total Units",
}
DN_TOTALS = {
	"custom_total_boxes": "Total Boxes", "custom_total_units_dn": "Total Units",
	"custom_dn_order_gross_weight": "Gross Weight", "grand_total": "Grand Total",
}
SO_TOTALS = {
	"custom_shipping_gstin": "Shipping GSTIN", "custom_site_name": "Site Name", "place_of_supply": "Place of Supply",
	"taxes_and_charges": "Tax Template", "net_total": "Taxable Amount", "total_taxes_and_charges": "GST Amount",
	"custom_cash_discount_amount": "Cash Discount Amount", "grand_total": "Grand Total", "rounded_total": "Rounded Total",
}
READY_STAGES = ("Ready To Dispatch", "Partial Ready To Dispatch", "Forced Ready To Dispatch")

NO_CHANGES = _("No changes have been identified. Kindly modify at least one permitted field before submitting the Change Request.")
QTY_EXCEEDS = _("The requested quantity exceeds the eligible quantity available against the Sales Order. Kindly enter a valid quantity.")
PL_EMPTY = _("A Pick List must contain at least one product with a valid Pick Qty. To remove all products, kindly raise a Cancellation Request.")
DN_EMPTY = _("A Delivery Note must contain at least one product with a valid quantity. To remove all products, kindly raise a Cancellation Request.")
NOT_PERMITTED = _("The requested field cannot be changed through a Change Request.")


class Invalid(frappe.ValidationError):
	pass


def _fail(msg):
	raise Invalid(msg)


def _parse(payload):
	if isinstance(payload, str):
		payload = json.loads(payload or "{}")
	return frappe._dict(payload or {})


def _same(a, b):
	if a in (None, "") and b in (None, ""):
		return True
	try:
		return abs(float(a) - float(b)) < 1e-6
	except (TypeError, ValueError):
		return str(a or "").strip() == str(b or "").strip()


def _num(v, label):
	try:
		return flt(v)
	except Exception:
		_fail(_("{0}: enter a valid number.").format(label))


def _fmt(v):
	if v is None:
		return ""
	if isinstance(v, float):
		return ("%.3f" % v).rstrip("0").rstrip(".")
	return str(v)


def _detail(target_doctype, target_document, field_name, field_label, previous, proposed, action="Modify",
		calculated=0, category=None, sku=None, row=None, conflict_key=None):
	return frappe._dict(
		target_doctype=target_doctype, target_document=target_document, field_name=field_name,
		field_label=field_label, change_action=action, previous_value=_fmt(previous), proposed_value=_fmt(proposed),
		calculated_field=cint(calculated), product_category=category, sku=sku, item_row_reference=row,
		conflict_key=conflict_key,
	)


# ════════════════════════════════════════════════════════════════════════════
# Sales Order (spec Section 4)
# ════════════════════════════════════════════════════════════════════════════
def _so_snapshot_doc(so_name):
	return frappe.get_doc(SO, so_name)


def _apply_so_values(doc, payload):
	"""Put the proposed values on an in-memory Sales Order and recalculate it with the existing
	pricing logic. Returns [(field, label, old, new, row)] of the requested changes."""
	header = payload.get("header") or {}
	items = {r.get("name"): r for r in (payload.get("items") or []) if r.get("name")}
	unknown = set(header) - set(SO_HEADER)
	if unknown:
		_fail(NOT_PERMITTED + " (" + ", ".join(sorted(unknown)) + ")")
	requested = []
	for f in ("po_no", "custom_cash_discount", "shipping_address_name"):
		if f not in header:
			continue
		new = header.get(f)
		old = doc.get(f)
		if f == "po_no":
			new = (new or "").strip()
			if _same(old, new):
				continue
			if not new:
				_fail(_("Customer's Purchase Order is mandatory and cannot be removed."))
			_check_duplicate_po(doc, new)
			doc.po_no = new
			if doc.meta.has_field("custom_po_number") and _same(doc.get("custom_po_number"), old):
				doc.custom_po_number = new
		elif f == "custom_cash_discount":
			new = _num(new, SO_HEADER[f])
			if new < 0 or new > 100:
				_fail(_("Cash Discount % must be between 0 and 100."))
			if _same(old, new):
				continue
			doc.custom_cash_discount = new
		else:
			new = (new or "").strip()
			if _same(old, new):
				continue
			_set_shipping_address(doc, new)
		requested.append((f, SO_HEADER[f], old, new, None))

	by_name = {r.name: r for r in doc.items}
	for rname, entry in items.items():
		row = by_name.get(rname)
		if not row:
			_fail(_("Row {0} is not on this Sales Order.").format(rname))
		extra = set(entry) - set(SO_ITEM) - {"name"}
		if extra:
			_fail(NOT_PERMITTED + " (" + ", ".join(sorted(extra)) + ")")
		mrp = flt(row.get("custom_customer_mrp"))
		old_vals = {f: row.get(f) for f in SO_ITEM}
		for f in SO_ITEM:
			if f in entry:
				v = _num(entry.get(f), SO_ITEM[f])
				if f != "custom_selling_price" and (v < 0 or v > 100):
					_fail(_("{0} must be between 0 and 100.").format(SO_ITEM[f]))
				if f == "custom_selling_price" and v < 0:
					_fail(_("Selling Price cannot be negative."))
		sp_changed = "custom_selling_price" in entry and not _same(entry.get("custom_selling_price"), old_vals["custom_selling_price"])
		flat_changed = "custom_flat_discount" in entry and not _same(entry.get("custom_flat_discount"), old_vals["custom_flat_discount"])
		offer_changed = "custom_offer" in entry and not _same(entry.get("custom_offer"), old_vals["custom_offer"])
		add_changed = "custom_additional_discount" in entry and not _same(entry.get("custom_additional_discount"), old_vals["custom_additional_discount"])
		if offer_changed:
			row.custom_offer = flt(entry.get("custom_offer"))
		if sp_changed:
			# Selling Price given: the Flat Discount % follows it (spec 4.6), on the same
			# MRP x (1 - flat) x (1 - offer) relation the entry page prices with
			row.custom_selling_price = flt(entry.get("custom_selling_price"), 2)
			base = mrp * (1 - flt(row.get("custom_offer")) / 100.0)
			if base > 0:
				row.custom_flat_discount = flt((1 - flt(row.custom_selling_price) / base) * 100.0, 2)
		elif flat_changed or offer_changed:
			if flat_changed:
				row.custom_flat_discount = flt(entry.get("custom_flat_discount"))
			if mrp:
				row.custom_selling_price = flt(mrp * (1 - flt(row.custom_flat_discount) / 100.0) * (1 - flt(row.get("custom_offer")) / 100.0), 2)
		if add_changed:
			row.custom_additional_discount = flt(entry.get("custom_additional_discount"))
		for f, label in SO_ITEM.items():
			if (f == "custom_selling_price" and sp_changed) or (f == "custom_flat_discount" and flat_changed) \
					or (f == "custom_offer" and offer_changed) or (f == "custom_additional_discount" and add_changed):
				requested.append((f, label, old_vals[f], row.get(f), row))
	if not requested:
		_fail(NO_CHANGES)
	_recalculate_so(doc)
	return requested


def _recalculate_so(doc):
	from alpinos.sales_order_api import validate_sales_order_pricing

	validate_sales_order_pricing(doc)


def _check_duplicate_po(doc, po_no):
	"""The existing duplicate-PO rule (E-com / Modern Trade orders: unique per customer)."""
	try:
		from alpinos.ecom_sales_order_api import ecom_fields_apply
	except Exception:
		return
	if not ecom_fields_apply(doc):
		return
	clash = frappe.db.exists(
		SO, {"custom_po_number": po_no, "customer": doc.customer, "name": ["!=", doc.name], "docstatus": ["<", 2]}
	)
	if clash:
		_fail(_("PO Number {0} already exists for this customer.").format(frappe.bold(po_no)))


def _set_shipping_address(doc, address):
	"""The existing address selection: an address of the order's buyer, with its GSTIN, site and
	state carried with it (spec 4.4). The billing address stays as it is."""
	row = frappe.db.get_value(
		"Address", address,
		["name", "gstin", "custom_site_name", "state", "gst_state", "gst_state_number", "disabled",
		 "address_line1", "address_line2", "city", "pincode"],
		as_dict=True,
	) if address else None
	if not row:
		_fail(_("Select a valid Shipping Address."))
	if cint(row.disabled):
		_fail(_("Shipping Address {0} is disabled.").format(address))
	linked = frappe.db.sql(
		"""SELECT link_doctype, link_name FROM `tabDynamic Link`
		WHERE parenttype = 'Address' AND parent = %s""",
		address, as_dict=True,
	)
	buyers = {l.link_name for l in linked if l.link_doctype == "Buyer Master"}
	customers = {l.link_name for l in linked if l.link_doctype == "Customer"}
	own_buyer = doc.get("custom_offline_buyer_master")
	allowed_customers, allowed_buyers = {doc.customer}, {own_buyer} if own_buyer else set()
	# the existing picker offers every address of the buyer family (parent and children): so does this
	from alpinos.sales_order_offline_buyer import buyer_family_masters

	for m in buyer_family_masters(doc.customer) or []:
		allowed_buyers.add(m.name)
		if m.get("customer"):
			allowed_customers.add(m.customer)
	if not (customers & allowed_customers or buyers & allowed_buyers):
		_fail(_("Shipping Address {0} does not belong to customer {1}.").format(address, doc.customer))
	gstin = (row.gstin or "").strip().upper()
	if gstin and row.gst_state_number and gstin[:2] != str(row.gst_state_number).zfill(2):
		_fail(_("The GSTIN {0} of the selected Shipping Address does not belong to its state {1}.").format(gstin, row.state or ""))
	from frappe.contacts.doctype.address.address import get_address_display

	doc.shipping_address_name = address
	doc.shipping_address = get_address_display(address)
	if doc.meta.has_field("custom_shipping_gstin") and gstin:
		doc.custom_shipping_gstin = gstin
	if doc.meta.has_field("custom_site_name") and row.custom_site_name:
		doc.custom_site_name = row.custom_site_name
	if doc.meta.has_field("custom_shipping_address_text") and (doc.get("custom_shipping_address_text") or "").strip():
		doc.custom_shipping_address_text = ", ".join(
			p for p in [row.address_line1, row.address_line2, row.city, row.state, row.pincode] if p
		)
	if doc.meta.has_field("place_of_supply") and row.gst_state_number and row.gst_state:
		if doc.get("place_of_supply"):
			doc.place_of_supply = f"{str(row.gst_state_number).zfill(2)}-{row.gst_state}"


def _so_keys(so, field, row=None):
	if field in ("custom_flat_discount", "custom_selling_price", "custom_offer"):
		return f"SO:{so}:price:{row}"
	if field == "custom_additional_discount":
		return f"SO:{so}:adddisc:{row}"
	return f"SO:{so}:{field}"


def build_so(so_name, payload):
	payload = _parse(payload)
	before = _so_snapshot_doc(so_name)
	after = _so_snapshot_doc(so_name)
	requested = _apply_so_values(after, payload)
	details = []
	for f, label, old, new, row in requested:
		if row is not None:
			details.append(_detail(SO, so_name, f, f"{row.item_code} – {label}", old, new, category=ORDER_ITEMS,
				sku=row.item_code, row=row.name, conflict_key=_so_keys(so_name, f, row.name)))
		else:
			prev, prop = old, new
			if f == "shipping_address_name":
				prev = _address_label(old)
				prop = _address_label(new)
			details.append(_detail(SO, so_name, f, label, prev, prop, conflict_key=_so_keys(so_name, f)))
	# calculated impact (spec 4.6, 4.8)
	b_rows = {r.name: r for r in before.items}
	for r in after.items:
		b = b_rows.get(r.name)
		for f, label in (("custom_flat_discount", "Flat Discount %"), ("custom_selling_price", "Selling Price"),
				("amount", "Taxable Amount"), ("custom_item_tax", "GST Amount")):
			if b is not None and not _same(b.get(f), r.get(f)) and not any(
				d.field_name == f and d.item_row_reference == r.name and not d.calculated_field for d in details
			):
				details.append(_detail(SO, so_name, f, f"{r.item_code} – {label}", flt(b.get(f), 2), flt(r.get(f), 2),
					calculated=1, category=ORDER_ITEMS, sku=r.item_code, row=r.name))
	for f, label in SO_TOTALS.items():
		if before.meta.has_field(f) and not _same(before.get(f), after.get(f)):
			details.append(_detail(SO, so_name, f, label, before.get(f), after.get(f), calculated=1))
	return frappe._dict(details=details, fulfilment_required=False, fulfilment_options=[],
		affected=_so_affected(so_name), doc=after)


def _address_label(name):
	if not name:
		return ""
	row = frappe.db.get_value("Address", name, ["address_line1", "city", "state", "custom_site_name"], as_dict=True)
	if not row:
		return name
	return ", ".join(p for p in [row.custom_site_name, row.address_line1, row.city, row.state] if p) or name


def _so_affected(so_name):
	out = [(SO, so_name)]
	for p in R.pick_lists(so_name):
		out.append((PL, p.name))
		for dn in R.delivery_notes_of_pick_list(p.name):
			out.append((DN, dn))
	return out


# ════════════════════════════════════════════════════════════════════════════
# Pick List / Delivery Note quantities (spec Sections 5, 6, 8)
# ════════════════════════════════════════════════════════════════════════════
_SO_TABLE_OF_CATEGORY = {
	"Marketing Freebies": "custom_marketing_freebies",
	"Scheme Products": "custom_scheme_item_table",
	"Additional Units – Damage": "custom_additional_units_damage_items",
}


def _ordered(so, category, item_code, so_line=None, bundle=None):
	"""What the order allows for one product of one category (spec 5.5, 8.15)."""
	if category == ORDER_ITEMS:
		if so_line and frappe.db.exists("Sales Order Item", so_line):
			line = frappe.db.get_value("Sales Order Item", so_line, ["item_code", "qty"], as_dict=True)
			if bundle and line.item_code != item_code:
				from alpinos.sales_order_api import _bundle_components

				comp = next((c for c in (_bundle_components(line.item_code) or []) if c.item == item_code), None)
				return flt(line.qty) * flt(comp.base_qty if comp else 1)
			return flt(line.qty)
		from alpinos.partial_dispatch import ordered_qty_by_sku

		return flt(ordered_qty_by_sku(so).get(item_code))
	field = _SO_TABLE_OF_CATEGORY.get(category)
	if not field:
		return 0.0
	child = frappe.get_meta(SO).get_field(field)
	if not child:
		return 0.0
	return flt(frappe.db.sql(
		f"SELECT SUM(qty) FROM `tab{child.options}` WHERE parent = %s AND parentfield = %s AND item_code = %s",
		(so, field, item_code),
	)[0][0])


def _committed_elsewhere(so, pl, category, item_code, so_line=None, bundle=None):
	"""Quantity of this product held by the order's other active Pick Lists (spec 8.6)."""
	sources = [k for k, v in {"": ORDER_ITEMS, "Items": ORDER_ITEMS, "Marketing Freebies": "Marketing Freebies",
		"Scheme Table": "Scheme Products", "Additional Units": "Additional Units – Damage"}.items() if v == category]
	cond = ""
	params = {"so": so, "pl": pl or "", "item": item_code, "src": tuple(sources)}
	if category == ORDER_ITEMS and so_line:
		cond = "AND IFNULL(pli.sales_order_item, '') = %(line)s"
		params["line"] = so_line
		if bundle:
			cond += " AND IFNULL(pli.custom_bundle_parent, '') = %(bundle)s"
			params["bundle"] = bundle
	return flt(frappe.db.sql(
		f"""
		SELECT SUM(pli.qty) FROM `tabPick List Item` pli
		INNER JOIN `tabPick List` pl ON pl.name = pli.parent
		WHERE pl.custom_sales_order_id = %(so)s AND pl.docstatus < 2 AND pl.name != %(pl)s
			AND pli.item_code = %(item)s AND IFNULL(pli.custom_source_table, '') IN %(src)s {cond}
		""",
		params,
	)[0][0])


def _eligible(so, pl, category, item_code, so_line=None, bundle=None, current=0.0):
	"""The most this Pick List may hold of the product. A Force Closed order releases nothing new:
	the closed quantity stays closed (spec 8.8, 8.10)."""
	if cint(frappe.db.get_value(SO, so, "custom_force_closed")):
		return flt(current)
	return max(_ordered(so, category, item_code, so_line, bundle) - _committed_elsewhere(so, pl, category, item_code, so_line, bundle), 0.0)


def _stock_check(item_code, warehouse, extra, batch=None):
	"""An increase must be covered by stock (existing stock validations, spec 5.5)."""
	if extra <= _EPS or not warehouse:
		return
	if not cint(frappe.db.get_value("Item", item_code, "is_stock_item")):
		return
	have = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))
	if batch and frappe.db.exists("Batch", batch):
		try:
			from erpnext.stock.doctype.batch.batch import get_batch_qty

			have = flt(get_batch_qty(batch_no=batch, warehouse=warehouse, item_code=item_code))
		except Exception:
			pass
	if have + _EPS < extra:
		_fail(_("{0}: only {1} in stock at {2}; {3} more cannot be picked.").format(item_code, flt(have), warehouse, flt(extra)))


def _pl_rows_after(pl_doc, row_changes, restores, removed_rows_index):
	"""The Pick List rows as they would be after the change: a list of dicts."""
	out = []
	for loc in pl_doc.locations:
		ch = row_changes.get(loc.name) or {}
		if ch.get("remove"):
			continue
		d = frappe._dict(loc.as_dict())
		if "qty" in ch:
			d.qty = flt(ch["qty"])
			d.stock_qty = d.qty
			d.picked_qty = d.qty
			if "custom_box" not in ch:
				d.custom_box = 0  # the existing logic recalculates an unset box from the qty
		if "custom_box" in ch:
			d.custom_box = flt(ch["custom_box"], 2)
		out.append(d)
	for rs in restores:
		out.append(rs.row)
	return out


def _pl_totals(pl_doc, rows):
	from alpinos.pick_list_hooks import _sync_rows_and_totals

	tmp = frappe.get_doc(pl_doc.as_dict())
	tmp.set("locations", [])
	for r in rows:
		r = dict(r)
		for k in ("name", "parent", "idx", "doctype"):
			r.pop(k, None)
		tmp.append("locations", r)
	_sync_rows_and_totals(tmp)
	return tmp


def _restorables(pl_doc):
	from alpinos.pick_list_api import _restorable

	return {r.name: r for r in _restorable(pl_doc)}


def _restore_row(pl_doc, removed, qty):
	"""The Pick List row a restored product comes back as: its own Sales Order line and category."""
	from alpinos.pick_list_api import _mapping_row, _so_mapping
	from alpinos.sales_order_api import get_box_conversion_factor

	m = _mapping_row(_so_mapping(pl_doc), removed)
	if not m:
		_fail(_("{0} is no longer on Sales Order {1} and cannot be restored.").format(removed.item_code, pl_doc.custom_sales_order_id))
	factor = flt(get_box_conversion_factor(removed.item_code)) or 0
	source = m.get("custom_source_table") or removed.get("source_table") or "Items"
	warehouse = m.get("warehouse") or next((l.warehouse for l in pl_doc.locations if l.warehouse), None)
	return frappe._dict(
		item_code=m.get("item_code") or removed.item_code,
		item_name=removed.item_name,
		warehouse=warehouse,
		qty=flt(qty), stock_qty=flt(qty), picked_qty=flt(qty), conversion_factor=1,
		uom=m.get("uom") or frappe.db.get_value("Item", removed.item_code, "stock_uom"),
		stock_uom=m.get("stock_uom") or frappe.db.get_value("Item", removed.item_code, "stock_uom"),
		custom_box=flt(qty / factor, 2) if (factor and source == "Items") else 0,
		custom_ordered_qty=flt(m.get("custom_ordered_qty") or m.get("qty")),
		custom_source_table=source,
		custom_bundle_parent=m.get("custom_bundle_parent") or None,
		custom_weight_per_box=m.get("custom_weight_per_box"),
		sales_order=pl_doc.custom_sales_order_id,
		sales_order_item=m.get("sales_order_item") or removed.get("sales_order_item"),
		product_bundle_item=m.get("product_bundle_item") or None,
		custom_batch_code=removed.get("batch_no") or None,
		mrp_batch=None,
		_removed_row=removed.name,
	)


def _remaining_after(so, pl, rows_after):
	"""Unfulfilled quantity left on the order once this Pick List holds `rows_after`
	(spec 8.6: ordered - other active Pick Lists - this one, per product and category)."""
	need = {}
	for r in rows_after:
		key = (category_of(r.get("custom_source_table")), r.item_code)
		need[key] = need.get(key, 0.0) + flt(r.qty)
	# every product the order has, in every category
	from alpinos.partial_dispatch import ordered_qty_by_sku

	keys = {(ORDER_ITEMS, k) for k in ordered_qty_by_sku(so)}
	so_doc = frappe.get_doc(SO, so)
	for cat, field in _SO_TABLE_OF_CATEGORY.items():
		for r in so_doc.get(field) or []:
			if r.get("item_code"):
				keys.add((cat, r.item_code))
	left = 0.0
	for cat, item in keys:
		ordered = _ordered(so, cat, item)
		others = _committed_elsewhere(so, pl, cat, item)
		left += max(ordered - others - need.get((cat, item), 0.0), 0.0)
	return left


def _fulfilment_options(so):
	if cint(frappe.db.get_value(SO, so, "custom_force_closed")):
		return [FORCE_CLOSE]
	from alpinos.partial_dispatch import is_partial_order

	return [PARTIAL, FORCE_CLOSE] if is_partial_order(so) else [FORCE_CLOSE]


def build_pl(pl_name, payload, origin_dn=None):
	"""A Pick List change (spec Section 5); also used for the Pick List side of a Delivery Note
	change (spec 6.5, 6.6), where the restore option does not exist."""
	payload = _parse(payload)
	pl_doc = frappe.get_doc(PL, pl_name)
	so = pl_doc.custom_sales_order_id
	header = payload.get("header") or {}
	unknown = set(header) - set(PL_HEADER)
	if unknown:
		_fail(NOT_PERMITTED + " (" + ", ".join(sorted(unknown)) + ")")
	details = []
	for f, label in PL_HEADER.items():
		if f not in header:
			continue
		new = header.get(f)
		old = pl_doc.get(f)
		if f == "custom_dispatch_date":
			if not new:
				_fail(_("Dispatch Date cannot be blank."))
			new = str(getdate(new))
			old = str(getdate(old)) if old else ""
		else:
			new = (new or "").strip()
			if f in ("custom_po_no", "custom_transporter") and not new:
				_fail(_("{0} is mandatory and cannot be removed.").format(label))
		if _same(old, new):
			continue
		details.append(_detail(PL, pl_name, f, label, old, new, conflict_key=f"F:{pl_name}:{FULFILMENT_INFO[f]}"))

	row_changes = {}
	by_name = {l.name: l for l in pl_doc.locations}
	for entry in payload.get("items") or []:
		rname = entry.get("name")
		loc = by_name.get(rname)
		if not loc:
			_fail(_("Row {0} is not on Pick List {1}.").format(rname, pl_name))
		extra = set(entry) - {"name", "qty", "custom_box", "remove"}
		if extra:
			_fail(NOT_PERMITTED + " (" + ", ".join(sorted(extra)) + ")")
		ch = {}
		cat = category_of(loc.custom_source_table)
		key = f"P:{pl_name}:{cat}:{loc.item_code}"
		if cint(entry.get("remove")):
			ch["remove"] = 1
			details.append(_detail(PL, pl_name, "qty", loc.item_code, f"{_fmt(flt(loc.qty))} Units", "Removed",
				action="Remove", category=cat, sku=loc.item_code, row=loc.name, conflict_key=key))
			row_changes[rname] = ch
			continue
		if "qty" in entry and entry.get("qty") not in (None, ""):
			q = _num(entry.get("qty"), _("Pick Qty"))
			if q < 0:
				_fail(_("Pick Qty cannot be negative."))
			if not _same(q, loc.qty):
				elig = _eligible(so, pl_name, cat, loc.item_code, loc.sales_order_item, loc.custom_bundle_parent, loc.qty)
				if q > elig + _EPS:
					_fail(_("Pick Qty cannot exceed the available quantity against the Sales Order for the selected product.")
						+ f" ({loc.item_code}: {_fmt(elig)})")
				if q > flt(loc.qty):
					_stock_check(loc.item_code, loc.warehouse, q - flt(loc.qty))
				ch["qty"] = q
				details.append(_detail(PL, pl_name, "qty", f"{loc.item_code} – Pick Qty", flt(loc.qty), q,
					category=cat, sku=loc.item_code, row=loc.name, conflict_key=key))
		if "custom_box" in entry and entry.get("custom_box") not in (None, ""):
			b = _num(entry.get("custom_box"), _("Box"))
			if b < 0:
				_fail(_("Box cannot be negative."))
			if not _same(b, loc.custom_box):
				ch["custom_box"] = b
				details.append(_detail(PL, pl_name, "custom_box", f"{loc.item_code} – Box", flt(loc.custom_box), b,
					category=cat, sku=loc.item_code, row=loc.name, conflict_key=key))
		if ch:
			row_changes[rname] = ch

	restores = []
	if payload.get("restore"):
		if origin_dn:
			_fail(_("A removed product cannot be restored from a Delivery Note."))
		avail = _restorables(pl_doc)
		for rs in payload.get("restore") or []:
			removed = avail.get(rs.get("removed_row"))
			if not removed:
				_fail(_("Only products removed from this Pick List can be restored."))
			q = _num(rs.get("qty"), _("Pick Qty"))
			if q <= 0:
				_fail(_("Enter a valid Pick Qty for the restored product {0}.").format(removed.item_code))
			row = _restore_row(pl_doc, removed, q)
			cat = category_of(row.custom_source_table)
			elig = _eligible(so, pl_name, cat, row.item_code, row.sales_order_item, row.custom_bundle_parent, 0)
			held = sum(flt(l.qty) for l in pl_doc.locations if l.item_code == row.item_code
				and category_of(l.custom_source_table) == cat and (l.sales_order_item or "") == (row.sales_order_item or ""))
			if q + held > elig + _EPS:
				_fail(QTY_EXCEEDS + f" ({row.item_code}: {_fmt(max(elig - held, 0))})")
			_stock_check(row.item_code, row.warehouse, q)
			restores.append(frappe._dict(removed=removed, row=row, qty=q))
			details.append(_detail(PL, pl_name, "qty", row.item_code, "Not Included", f"{_fmt(q)} Units", action="Restore",
				category=cat, sku=row.item_code, row=removed.name, conflict_key=f"P:{pl_name}:{cat}:{row.item_code}"))

	if not details:
		_fail(NO_CHANGES)

	rows_after = _pl_rows_after(pl_doc, row_changes, restores, None)
	if not any(flt(r.qty) > _EPS for r in rows_after):
		_fail(PL_EMPTY if not origin_dn else DN_EMPTY)
	qty_touched = bool(restores) or any(("qty" in c) or c.get("remove") for c in row_changes.values())
	# a manual Box change must not move the Pick Qty (spec 5.6): nothing to do, qty is untouched
	after = _pl_totals(pl_doc, rows_after)
	for f, label in PL_TOTALS.items():
		if not _same(pl_doc.get(f), after.get(f)):
			details.append(_detail(PL, pl_name, f, label, flt(pl_doc.get(f), 2), flt(after.get(f), 2), calculated=1))
	# boxes the existing logic recalculates from a changed qty
	b_by_row = {l.name: l for l in pl_doc.locations}
	for r, a in zip(rows_after, after.locations):
		if r.get("name") in row_changes and "qty" in row_changes[r.name] and "custom_box" not in row_changes[r.name]:
			b = b_by_row.get(r.name)
			if b is not None and not _same(b.custom_box, a.custom_box):
				details.append(_detail(PL, pl_name, "custom_box", f"{b.item_code} – Box", flt(b.custom_box), flt(a.custom_box),
					calculated=1, category=category_of(b.custom_source_table), sku=b.item_code, row=b.name))
	fulfilment_required = False
	options = []
	remaining = 0.0
	if qty_touched:
		remaining = _remaining_after(so, pl_name, rows_after)
		if remaining > _EPS:
			fulfilment_required = True
			options = _fulfilment_options(so)
	affected = [(PL, pl_name)] + [(DN, d) for d in R.delivery_notes_of_pick_list(pl_name)]
	if qty_touched:
		affected.append((SO, so))
	return frappe._dict(
		details=details, fulfilment_required=fulfilment_required, fulfilment_options=options, remaining=remaining,
		affected=affected, row_changes=row_changes, restores=restores, rows_after=rows_after, totals=after,
	)


def build_dn(dn_name, payload):
	"""A Delivery Note change (spec Section 6): its own fields, and the same quantity on the
	linked Pick List row."""
	payload = _parse(payload)
	dn = frappe.get_doc(DN, dn_name)
	if dn.docstatus == 2:
		_fail(_("A Change Request cannot be raised against a cancelled Delivery Note."))
	header = payload.get("header") or {}
	unknown = set(header) - set(DN_HEADER)
	if unknown:
		_fail(NOT_PERMITTED + " (" + ", ".join(sorted(unknown)) + ")")
	if payload.get("restore"):
		_fail(_("A removed product cannot be restored from a Delivery Note."))
	pl_name = R.pick_list_of_delivery_note(dn_name)
	details = []
	for f, label in DN_HEADER.items():
		if f not in header:
			continue
		new, old = header.get(f), dn.get(f)
		if f == "custom_dispatch_date":
			if not new:
				_fail(_("Dispatch Date cannot be blank."))
			new, old = str(getdate(new)), (str(getdate(old)) if old else "")
		else:
			new = (new or "").strip()
			if not new:
				_fail(_("{0} is mandatory and cannot be removed.").format(label))
		if _same(old, new):
			continue
		details.append(_detail(DN, dn_name, f, label, old, new,
			conflict_key=f"F:{pl_name or dn_name}:{FULFILMENT_INFO[f]}"))

	by_name = {r.name: r for r in dn.items}
	pl_items = []
	dn_changes = {}
	for entry in payload.get("items") or []:
		row = by_name.get(entry.get("name"))
		if not row:
			_fail(_("Row {0} is not on Delivery Note {1}.").format(entry.get("name"), dn_name))
		extra = set(entry) - {"name", "qty", "remove"}
		if extra:
			_fail(NOT_PERMITTED + " (" + ", ".join(sorted(extra)) + ")")
		cat = category_of(_dn_row_source(row))
		key = f"P:{pl_name or dn_name}:{cat}:{row.item_code}"
		if cint(entry.get("remove")):
			dn_changes[row.name] = {"remove": 1}
			details.append(_detail(DN, dn_name, "qty", row.item_code, f"{_fmt(flt(row.qty))} Units", "Removed",
				action="Remove", category=cat, sku=row.item_code, row=row.name, conflict_key=key))
			if row.get("pick_list_item"):
				pl_items.append({"name": row.pick_list_item, "remove": 1})
			continue
		if "qty" in entry and entry.get("qty") not in (None, ""):
			q = _num(entry.get("qty"), _("Quantity"))
			if q < 0:
				_fail(_("Quantity cannot be negative."))
			if _same(q, row.qty):
				continue
			dn_changes[row.name] = {"qty": q}
			details.append(_detail(DN, dn_name, "qty", f"{row.item_code} – Quantity", flt(row.qty), q,
				category=cat, sku=row.item_code, row=row.name, conflict_key=key))
			if row.get("pick_list_item"):
				pl_items.append({"name": row.pick_list_item, "qty": q})
			elif q > flt(row.qty):
				_stock_check(row.item_code, row.warehouse, q - flt(row.qty), row.get("batch_no"))
	if not details:
		_fail(NO_CHANGES)
	remaining_dn = [r for r in dn.items if not (dn_changes.get(r.name) or {}).get("remove")]
	if not any(flt((dn_changes.get(r.name) or {}).get("qty", r.qty)) > _EPS for r in remaining_dn):
		_fail(DN_EMPTY)

	pl_build = None
	if pl_name and pl_items:
		pl_build = build_pl(pl_name, {"items": pl_items}, origin_dn=dn_name)
		for d in pl_build.details:
			# the Pick List side of the same change: shown for review, conflicts on the same product
			d.calculated_field = 1 if d.calculated_field else 0
			details.append(d)
	# Delivery Note totals
	if dn_changes:
		tmp = _dn_after(dn, dn_changes, pl_build)
		for f, label in DN_TOTALS.items():
			if dn.meta.has_field(f) and not _same(dn.get(f), tmp.get(f)):
				details.append(_detail(DN, dn_name, f, label, flt(dn.get(f), 2), flt(tmp.get(f), 2), calculated=1))
	affected = [(DN, dn_name)]
	if pl_name:
		affected.append((PL, pl_name))
	if pl_build and any(a[0] == SO for a in pl_build.affected):
		affected.append((SO, dn.custom_sales_order_id))
	return frappe._dict(
		details=details,
		fulfilment_required=bool(pl_build and pl_build.fulfilment_required),
		fulfilment_options=(pl_build.fulfilment_options if pl_build else []),
		remaining=(pl_build.remaining if pl_build else 0),
		affected=affected, dn_changes=dn_changes, pl_build=pl_build, pick_list=pl_name,
	)


def _dn_row_source(row):
	if row.get("pick_list_item"):
		return frappe.db.get_value("Pick List Item", row.pick_list_item, "custom_source_table") or "Items"
	return row.get("custom_source_table") or "Items"


def _dn_after(dn, dn_changes, pl_build=None):
	"""An in-memory Delivery Note with the changes and its totals recalculated."""
	from alpinos import delivery_note_hooks as H

	tmp = frappe.get_doc(dn.as_dict())
	keep = []
	pl_box = {}
	if pl_build:
		for r, a in zip(pl_build.rows_after, pl_build.totals.locations):
			if r.get("name"):
				pl_box[r.name] = flt(a.custom_box)
	for r in tmp.items:
		ch = dn_changes.get(r.name) or {}
		if ch.get("remove"):
			continue
		if "qty" in ch:
			r.qty = flt(ch["qty"])
			r.stock_qty = flt(r.qty) * flt(r.conversion_factor or 1)
		if r.get("pick_list_item") in pl_box:
			r.custom_box = pl_box[r.pick_list_item]
		keep.append(r)
	tmp.set("items", keep)
	tmp.calculate_taxes_and_totals()
	try:
		H._align_value_with_sales_order(tmp)
	except Exception:
		pass
	H._recalc_dn_totals(tmp)
	return tmp


# ════════════════════════════════════════════════════════════════════════════
# entry points
# ════════════════════════════════════════════════════════════════════════════
def build(doctype, name, payload):
	if doctype == SO:
		return build_so(name, payload)
	if doctype == PL:
		return build_pl(name, payload)
	if doctype == DN:
		return build_dn(name, payload)
	_fail(NOT_PERMITTED)


def preview(doctype, name, payload):
	"""The proposal with its impact, for review before sending (spec 3.3 step 2, 4.8, 5.12, 6.10)."""
	try:
		b = build(doctype, name, payload)
	except Invalid as e:
		return {"ok": False, "message": str(e)}
	return {
		"ok": True,
		"details": [dict(d) for d in b.details],
		"fulfilment_required": b.fulfilment_required,
		"fulfilment_options": b.fulfilment_options,
		"remaining": b.get("remaining") or 0,
	}


# ════════════════════════════════════════════════════════════════════════════
# applying an approved change (spec 3.6, 17.9, 17.10)
# ════════════════════════════════════════════════════════════════════════════
def _check_unchanged(req, b):
	"""The values the request was raised against must still be the current ones (spec 17.7)."""
	built = {(d.target_doctype, d.target_document, d.field_name, d.item_row_reference or "", d.change_action): d
		for d in b.details if not d.calculated_field}
	for d in req.change_details:
		if cint(d.calculated_field) or d.field_name == "fulfilment_action":
			# the Remaining Quantity choice is a decision, not a field: revalidate() checks it
			continue
		cur = built.get((d.target_doctype, d.target_document, d.field_name, d.item_row_reference or "", d.change_action))
		if cur is None:
			# the change is no longer a change, or its row has gone
			_fail(_("This request can no longer be processed using the current order information. "
				"Kindly review the latest document details and the applicable validation message.")
				+ f" ({d.field_label})")
		if not _same(cur.previous_value, d.previous_value):
			_fail(_("This request can no longer be processed using the current order information. "
				"Kindly review the latest document details and the applicable validation message.")
				+ f" ({d.field_label}: {d.previous_value} → {cur.previous_value})")


def revalidate(req):
	payload = _parse(req.proposed_payload)
	b = build(req.requested_from, req.reference_document, payload)
	_check_unchanged(req, b)
	if b.fulfilment_required:
		if req.fulfilment_action not in (b.fulfilment_options or []):
			_fail(_("The selected fulfilment action is no longer permitted for this order."))
	return b


def apply(req):
	"""Apply an approved Change Request as one unit. Returns {affected, snapshots}."""
	b = revalidate(req)
	frappe.flags.order_request_applying = True
	try:
		if req.requested_from == SO:
			affected = _apply_so(req, b)
		elif req.requested_from == PL:
			affected = _apply_fulfilment(req, req.reference_document, b, None)
		else:
			affected = _apply_dn(req, b)
	finally:
		frappe.flags.order_request_applying = False
	return affected


# ── snapshots for the Change Logs (actual values before and after, spec 14.11) ──
def snapshot(doctype, name):
	doc = frappe.get_doc(doctype, name)
	if doctype == SO:
		head = ["po_no", "shipping_address_name", "custom_shipping_gstin", "custom_site_name", "custom_cash_discount",
			"place_of_supply", "taxes_and_charges", "net_total", "total_taxes_and_charges", "custom_cash_discount_amount",
			"grand_total", "rounded_total", "custom_dispatch_date", "custom_workflow_status", "custom_force_closed"]
		rows = {r.name: dict(item_code=r.item_code, cat=ORDER_ITEMS, custom_flat_discount=r.get("custom_flat_discount"),
			custom_selling_price=r.get("custom_selling_price"), custom_offer=r.get("custom_offer"),
			custom_additional_discount=r.get("custom_additional_discount"), amount=r.get("amount"),
			custom_item_tax=r.get("custom_item_tax")) for r in doc.items}
	elif doctype == PL:
		head = list(PL_HEADER) + list(PL_TOTALS) + ["custom_workflow_status"]
		rows = {r.name: dict(item_code=r.item_code, cat=category_of(r.custom_source_table), qty=r.qty,
			custom_box=r.custom_box) for r in doc.locations}
	else:
		head = list(DN_HEADER) + ["vehicle_no", "po_no", "shipping_address_name"] + list(DN_TOTALS) + ["rounded_total"]
		rows = {r.name: dict(item_code=r.item_code, cat=category_of(_dn_row_source(r)), qty=r.qty,
			custom_box=r.get("custom_box"), amount=r.amount) for r in doc.items}
	return frappe._dict(
		doctype=doctype, name=name,
		head={f: (str(getdate(doc.get(f))) if f == "custom_dispatch_date" and doc.get(f) else doc.get(f))
			for f in head if doc.meta.has_field(f)},
		rows=rows,
	)


ROW_LABELS = {"qty": "Pick Qty", "custom_box": "Box", "custom_flat_discount": "Flat Discount %",
	"custom_selling_price": "Selling Price", "custom_offer": "Offer Discount %",
	"custom_additional_discount": "Additional Discount %", "amount": "Amount", "custom_item_tax": "GST Amount"}
HEAD_LABELS = {**SO_HEADER, **SO_TOTALS, **PL_HEADER, **PL_TOTALS, **DN_HEADER, **DN_TOTALS,
	"vehicle_no": "PO No.", "custom_workflow_status": "Workflow Status", "custom_force_closed": "Force Closed",
	"rounded_total": "Rounded Total", "custom_dispatch_date": "Dispatch Date"}


def diff(before, after, requested_fields):
	"""[(field, label, old, new, change_type, category, sku)] between two snapshots."""
	out = []
	for f, old in before.head.items():
		new = after.head.get(f)
		if _same(old, new):
			continue
		if f == "custom_workflow_status":
			kind = "Automatically Updated"
		elif f in requested_fields:
			kind = "Modified"
		else:
			kind = "Automatically Calculated"
		old_v, new_v = old, new
		if f == "shipping_address_name":
			old_v, new_v = _address_label(old), _address_label(new)
		label = HEAD_LABELS.get(f, f)
		if before.doctype == DN and f == "vehicle_no":
			label = "PO No."
		out.append((f, label, old_v, new_v, kind, None, None))
	qty_label = "Quantity" if before.doctype == DN else "Pick Qty"
	for rname, b in before.rows.items():
		a = after.rows.get(rname)
		if a is None:
			out.append(("qty", b["item_code"], f"{_fmt(flt(b.get('qty')))} Units", "Removed", "Removed", b["cat"], b["item_code"]))
			continue
		for f, old in b.items():
			if f in ("item_code", "cat"):
				continue
			new = a.get(f)
			if _same(old, new):
				continue
			kind = "Modified" if (rname, f) in requested_fields or f in requested_fields else "Automatically Calculated"
			label = qty_label if f == "qty" else ROW_LABELS.get(f, f)
			out.append((f, f"{b['item_code']} – {label}", old, new, kind, b["cat"], b["item_code"]))
	for rname, a in after.rows.items():
		if rname not in before.rows:
			out.append(("qty", a["item_code"], "Not Included", f"{_fmt(flt(a.get('qty')))} Units", "Restored", a["cat"], a["item_code"]))
	return out


# ── Sales Order ─────────────────────────────────────────────────────────────
def _persist_submitted(doc):
	"""Write a recalculated submitted document and its rows (no ledger: the Sales Order and the
	value side of a Delivery Note post nothing)."""
	doc.flags.ignore_validate_update_after_submit = True
	doc.modified, doc.modified_by = now_datetime(), frappe.session.user
	doc.db_update()
	for table in doc.meta.get_table_fields():
		rows = doc.get(table.fieldname) or []
		for r in rows:
			if not r.name or not frappe.db.exists(r.doctype, r.name):
				r.parent, r.parenttype, r.parentfield = doc.name, doc.doctype, table.fieldname
				r.docstatus = doc.docstatus
				r.db_insert()
			else:
				r.db_update()
		# collected after the inserts, so rows named by db_insert are kept
		keep = [r.name for r in rows if r.name]
		frappe.db.sql(
			f"DELETE FROM `tab{table.options}` WHERE parent = %s AND parenttype = %s AND parentfield = %s"
			+ (" AND name NOT IN %s" if keep else ""),
			(doc.name, doc.doctype, table.fieldname, tuple(keep)) if keep else (doc.name, doc.doctype, table.fieldname),
		)


def _apply_so(req, b):
	so_name = req.reference_document
	doc = frappe.get_doc(SO, so_name)
	_apply_so_values(doc, _parse(req.proposed_payload))
	_persist_submitted(doc)
	doc.notify_update()
	touched = [(SO, so_name)]
	# linked Delivery Notes keep the order's commercial and shipping values (spec 4.9)
	for p in R.pick_lists(so_name):
		for dn in R.delivery_notes_of_pick_list(p.name):
			if _sync_dn_from_so(dn, doc):
				touched.append((DN, dn))
	return touched


def _sync_dn_from_so(dn_name, so_doc):
	from alpinos import delivery_note_hooks as H

	dn = frappe.get_doc(DN, dn_name)
	if dn.docstatus == 2:
		return False
	so_rows = {r.name: r for r in so_doc.items}
	for r in dn.items:
		s = so_rows.get(r.get("so_detail"))
		if not s:
			continue
		for f in ("rate", "price_list_rate", "base_rate", "net_rate", "base_net_rate", "discount_percentage",
				"custom_flat_discount", "custom_selling_price", "custom_offer", "custom_additional_discount", "custom_item_tax"):
			if r.meta.has_field(f) and s.meta.has_field(f):
				r.set(f, s.get(f))
	for f in ("po_no", "shipping_address_name", "shipping_address", "taxes_and_charges", "tax_category", "place_of_supply"):
		if dn.meta.has_field(f) and so_doc.meta.has_field(f):
			dn.set(f, so_doc.get(f))
	if dn.meta.has_field("taxes"):
		dn.set("taxes", [])
		for t in so_doc.get("taxes") or []:
			d = t.as_dict()
			for k in ("name", "parent", "parenttype", "idx", "creation", "modified"):
				d.pop(k, None)
			dn.append("taxes", d)
	if dn.docstatus == 0:
		dn.flags.ignore_mandatory = True
		dn.flags.ignore_permissions = True
		dn.save()
	else:
		dn.calculate_taxes_and_totals()
		try:
			H._align_value_with_sales_order(dn)
		except Exception:
			pass
		H._recalc_dn_totals(dn)
		_persist_submitted(dn)
	return True


# ── Pick List (and its Delivery Notes) ──────────────────────────────────────
def _apply_fulfilment(req, pl_name, b, origin_dn):
	pl_doc = frappe.get_doc(PL, pl_name)
	so = pl_doc.custom_sales_order_id
	touched = [(PL, pl_name)]
	header = {d.field_name: d.proposed_value for d in b.details
		if d.target_doctype == PL and d.field_name in PL_HEADER and not d.calculated_field}
	for f, v in header.items():
		pl_doc.db_set(f, v, update_modified=False)
	dns = [d for d in R.delivery_notes_of_pick_list(pl_name)]
	if "custom_transporter" in header:
		for dn in dns:
			frappe.db.set_value(DN, dn, "custom_transporter_name", header["custom_transporter"], update_modified=False)
	if "custom_po_no" in header:
		for dn in dns:
			if frappe.get_meta(DN).has_field("vehicle_no"):
				frappe.db.set_value(DN, dn, "vehicle_no", header["custom_po_no"], update_modified=False)
	if "custom_dispatch_date" in header:
		from alpinos.dispatch_date_sync import from_pick_list

		from_pick_list(pl_name, header["custom_dispatch_date"])
	if any(f in header for f in ("custom_transporter", "custom_po_no", "custom_dispatch_date")):
		touched += [(DN, d) for d in dns]
		if "custom_dispatch_date" in header:
			touched.append((SO, so))

	qty_touched = bool(b.restores) or any(("qty" in c) or c.get("remove") for c in b.row_changes.values())
	box_touched = any("custom_box" in c for c in b.row_changes.values())
	if qty_touched or box_touched:
		_write_pl_rows(req, pl_doc, b)
		touched += [(DN, d) for d in dns]
		if qty_touched:
			_sync_dns_qty(pl_name, dns, origin_dn, b)
			touched.append((SO, so))
	if qty_touched:
		_apply_fulfilment_action(req, so, pl_name, b)
	return list(dict.fromkeys(touched))


def _write_pl_rows(req, pl_doc, b):
	from alpinos.pick_list_hooks import _sync_rows_and_totals

	old_so_items = {l.sales_order_item for l in pl_doc.locations if l.sales_order_item}
	for rname, ch in b.row_changes.items():
		loc = next((l for l in pl_doc.locations if l.name == rname), None)
		if not loc:
			continue
		if ch.get("remove"):
			pl_doc.append("custom_removed_items", {
				"item_code": loc.item_code,
				"item_name": loc.item_name,
				"removed_qty": flt(loc.qty),
				"removed_box": flt(loc.custom_box),
				"batch_no": loc.get("custom_batch_code") or loc.get("batch_no") or None,
				"reason": _("{0}: {1}").format(req.name, req.reason or ""),
				"removed_by": req.requested_by,
				"removed_on": now_datetime(),
				"sales_order_item": loc.sales_order_item,
				"source_table": loc.custom_source_table,
				"mrp": _row_mrp(loc),
			})
			pl_doc.remove(loc)
			continue
		if "qty" in ch:
			loc.qty = flt(ch["qty"])
			loc.stock_qty = flt(loc.qty) * flt(loc.conversion_factor or 1)
			loc.picked_qty = flt(loc.qty)
			if "custom_box" not in ch:
				loc.custom_box = 0
		if "custom_box" in ch:
			loc.custom_box = flt(ch["custom_box"], 2)
	for rs in b.restores:
		row = dict(rs.row)
		removed_name = row.pop("_removed_row", None)
		pl_doc.append("locations", row)
		for r in pl_doc.get("custom_removed_items") or []:
			if r.name == removed_name:
				r.restored = 1
				r.restored_by = req.requested_by
				r.restored_on = now_datetime()
	for i, l in enumerate(pl_doc.locations, 1):
		l.idx = i
	_sync_rows_and_totals(pl_doc)
	_persist_submitted(pl_doc)
	# the order's picked quantities (ERPNext) follow the Pick List
	so_items = list(old_so_items | {l.sales_order_item for l in pl_doc.locations if l.sales_order_item})
	if so_items:
		try:
			pl_doc.update_sales_order_item_qty(so_items)
			pl_doc.update_sales_order_picking_status()
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Order request: picked qty refresh")
			raise
	frappe.db.set_value(PL, pl_doc.name, "custom_changed_after_submit", 1, update_modified=False) \
		if frappe.get_meta(PL).has_field("custom_changed_after_submit") else None


def _row_mrp(loc):
	if loc.get("sales_order_item"):
		return frappe.db.get_value("Sales Order Item", loc.sales_order_item, "custom_customer_mrp")
	return None


def _sync_dns_qty(pl_name, dns, origin_dn, b):
	"""The Delivery Note(s) of the Pick List carry the same rows and quantities (spec 5.11, 6.5)."""
	if len(dns) > 1:
		_fail(_("Pick List {0} has more than one active Delivery Note; its quantities cannot be synchronised.").format(pl_name))
	for dn_name in dns:
		dn = frappe.get_doc(DN, dn_name)
		pl_rows = {l.name: l for l in frappe.get_doc(PL, pl_name).locations}
		changes = {}
		for r in dn.items:
			pli = r.get("pick_list_item")
			if pli and pli not in pl_rows:
				changes[r.name] = {"remove": 1}
			elif pli and not _same(pl_rows[pli].qty, r.qty):
				changes[r.name] = {"qty": flt(pl_rows[pli].qty)}
		on_dn = {r.get("pick_list_item") for r in dn.items}
		new_rows = [l for l in pl_rows.values() if l.name not in on_dn and flt(l.qty) > _EPS]
		if changes or new_rows:
			_rewrite_dn(dn, changes, new_rows)


def _dn_row_from_pl(dn, loc):
	so_row = frappe.db.get_value("Sales Order Item", loc.sales_order_item, ["rate", "price_list_rate", "uom", "conversion_factor",
		"item_name", "description", "stock_uom"], as_dict=True) if loc.sales_order_item else None
	return {
		"item_code": loc.item_code,
		"item_name": loc.item_name or (so_row or {}).get("item_name"),
		"description": (so_row or {}).get("description") or loc.item_code,
		"qty": flt(loc.qty),
		"stock_qty": flt(loc.qty),
		"uom": loc.uom or (so_row or {}).get("uom"),
		"stock_uom": loc.stock_uom or (so_row or {}).get("stock_uom"),
		"conversion_factor": 1,
		"warehouse": loc.warehouse,
		"rate": flt((so_row or {}).get("rate")),
		"price_list_rate": flt((so_row or {}).get("price_list_rate")),
		"against_sales_order": loc.sales_order,
		"so_detail": loc.sales_order_item,
		"against_pick_list": loc.parent,
		"pick_list_item": loc.name,
		"custom_box": flt(loc.custom_box),
		"custom_batch_code": loc.get("custom_batch_code"),
		"use_serial_batch_fields": 1,
	}


def _rewrite_dn(dn, changes, new_pl_rows):
	"""Apply row changes to a Delivery Note: a Draft is saved through its own validation; a
	Dispatched one keeps its ID and has its stock and accounting entries redone in place
	(spec 6.8.2: no cancel and recreate)."""
	from alpinos import delivery_note_hooks as H

	if dn.docstatus == 0:
		for r in list(dn.items):
			ch = changes.get(r.name) or {}
			if ch.get("remove"):
				dn.remove(r)
			elif "qty" in ch:
				r.qty = flt(ch["qty"])
				r.stock_qty = flt(r.qty) * flt(r.conversion_factor or 1)
		for loc in new_pl_rows:
			dn.append("items", _dn_row_from_pl(dn, loc))
		dn.flags.ignore_mandatory = True
		dn.flags.ignore_permissions = True
		dn.save()
		return
	# submitted: reverse its ledger, change the rows, post again (ERPNext's stock code reads
	# _action, which only submit / cancel set)
	dn.docstatus = 2
	dn._action = "cancel"
	dn.update_stock_reservation_entries()
	dn.update_stock_ledger()
	dn.make_gl_entries_on_cancel()
	dn.docstatus = 1
	dn._action = "submit"
	for r in list(dn.items):
		ch = changes.get(r.name) or {}
		if ch.get("remove"):
			dn.remove(r)
		elif "qty" in ch:
			r.qty = flt(ch["qty"])
			r.stock_qty = flt(r.qty) * flt(r.conversion_factor or 1)
	for loc in new_pl_rows:
		row = dn.append("items", _dn_row_from_pl(dn, loc))
		if loc.get("custom_batch_code"):
			from alpinos.pick_list_api import _ensure_batch_exists

			if frappe.db.get_value("Item", loc.item_code, "has_batch_no"):
				row.batch_no = _ensure_batch_exists(loc.item_code, loc.custom_batch_code, loc.get("custom_mfg_date"), loc.get("custom_expiry_date"))
	for i, r in enumerate(dn.items, 1):
		r.idx = i
		r.serial_and_batch_bundle = None
	dn.set_missing_item_details() if hasattr(dn, "set_missing_item_details") and new_pl_rows else None
	dn.calculate_taxes_and_totals()
	try:
		H._sync_items_from_pick_list(dn)
		H._align_value_with_sales_order(dn)
	except Exception:
		pass
	H._recalc_dn_totals(dn)
	_persist_submitted(dn)
	dn.update_prevdoc_status()
	dn.make_bundle_using_old_serial_batch_fields()
	for r in dn.items:
		r.db_update()
	dn.update_stock_reservation_entries()
	dn.update_stock_ledger()
	dn.make_gl_entries()
	dn.repost_future_sle_and_gle()
	try:
		dn.update_pick_list_status()
	except Exception:
		pass
	dn._action = None
	from alpinos.so_invoice_value import refresh_from_delivery_note

	refresh_from_delivery_note(dn)


def _apply_fulfilment_action(req, so, pl_name, b):
	"""Partial / Force Close / complete fulfilment and the Pick List status (spec 8.5, 8.12)."""
	from alpinos.workflow_engine import PL_FORCED_READY, PL_PARTIAL_READY, PL_READY, _recompute_so_status, _set_status

	status = frappe.db.get_value(PL, pl_name, "custom_workflow_status")
	remaining = b.get("remaining") or 0
	action = req.fulfilment_action if remaining > _EPS else ""
	if action == FORCE_CLOSE and not cint(frappe.db.get_value(SO, so, "custom_force_closed")):
		if status in READY_STAGES:
			from alpinos.forced_close import apply_forced_close_after_pl

			apply_forced_close_after_pl(so, pl_name, "Others")
		else:
			frappe.db.set_value(SO, so, {
				"custom_force_closed": 1, "custom_force_close_reason": "Others",
				"custom_force_closed_by": frappe.session.user, "custom_force_closed_on": now_datetime(),
			}, update_modified=False)
	if status in READY_STAGES:
		if remaining <= _EPS:
			new = PL_READY
		elif action == FORCE_CLOSE or cint(frappe.db.get_value(SO, so, "custom_force_closed")):
			new = PL_FORCED_READY
		else:
			new = PL_PARTIAL_READY
		_set_status(PL, pl_name, new)
	so_status = _recompute_so_status(so)
	if so_status:
		_set_status(SO, so, so_status)


# ── Delivery Note ───────────────────────────────────────────────────────────
def _apply_dn(req, b):
	dn_name = req.reference_document
	dn = frappe.get_doc(DN, dn_name)
	touched = [(DN, dn_name)]
	header = {d.field_name: d.proposed_value for d in b.details
		if d.target_doctype == DN and d.field_name in DN_HEADER and not d.calculated_field}
	pl_name = b.pick_list
	for f, v in header.items():
		frappe.db.set_value(DN, dn_name, f, v if f != "custom_dispatch_date" else _dn_datetime(dn, v), update_modified=False)
	if "custom_transporter_name" in header and pl_name:
		frappe.db.set_value(PL, pl_name, "custom_transporter", header["custom_transporter_name"], update_modified=False)
		touched.append((PL, pl_name))
	if "custom_dispatch_date" in header:
		from alpinos.dispatch_date_sync import from_delivery_note

		from_delivery_note(dn_name, header["custom_dispatch_date"])
		if pl_name:
			touched.append((PL, pl_name))
		touched.append((SO, dn.custom_sales_order_id))
	if b.pl_build:
		touched += _apply_fulfilment(req, pl_name, b.pl_build, dn_name)
	elif b.dn_changes:
		_rewrite_dn(frappe.get_doc(DN, dn_name), b.dn_changes, [])
	return list(dict.fromkeys(touched))


def _dn_datetime(dn, day):
	from alpinos.dispatch_date_sync import _stored

	return _stored(DN, getdate(day), dn.get("custom_dispatch_date"))
