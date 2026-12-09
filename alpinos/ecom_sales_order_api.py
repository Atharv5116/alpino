"""
E-Commerce Sales Order — API.

Creates/edits Sales Orders on the E-com channel from the e-com entry page, reusing
the offline `_populate_so_from_entry` pricing/tax path (Selling Price is passed
through so the same GST split applies) and layering the e-com-only header fields:
channel, the 4 order-behaviour flags, PO Number/Date, Delivery-By, GSTINs, address
text, and per-line Margin %.

Also hosts the e-com validate hook (PO uniqueness, date/margin/GSTIN rules) which is
gated to E-com orders AND offline Modern-Trade orders (which carry the same fields).
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from alpinos.company_scope.helpers import assert_company, assert_open, company_filters
from alpinos.ecom_sales_order_custom_fields import CHANNEL_ECOM, is_modern_trade
from alpinos.sales_order_api import (
	_parse_so_entry_args,
	_apply_only_invoice,
	_apply_rl_no_invoice,
	_populate_so_from_entry,
	_saved_po_number,
	line_percent,
)
from alpinos.sales_order_api import get_box_conversion_factor, get_customer_item_mrp
from alpinos.sales_order_offline_buyer import (
	_masters_owning_site,
	_site_master,
	get_offline_buyer_for_customer,
	get_offline_buyer_item_rate,
	masters_for_customer_business,
)

# 15-char GSTIN: 2 state digits, 5 letters, 4 digits, 1 letter, 1 alnum, 'Z', 1 alnum.
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")


# ---------------------------------------------------------------------------
# Buyer lookup (customer selection on the e-com entry page)
# ---------------------------------------------------------------------------
@frappe.whitelist()
def get_ecom_buyer_for_customer(customer):
	"""Full buyer profile for the e-com entry page: flags, addresses, GSTIN, type."""
	# Only order creators may look up buyer GSTIN/addresses (avoid RPC data leak).
	if not frappe.has_permission("Sales Order", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	base = get_offline_buyer_for_customer(customer) or {}
	obm_name = base.get("offline_buyer_master")

	billing = {"address": "", "gstin": base.get("gst_no") or "", "state": "", "city": "", "pincode": ""}
	shipping = {"address": "", "gstin": base.get("gst_no") or "", "state": "", "city": "", "pincode": ""}

	if obm_name:
		obm = frappe.get_doc("Buyer Master", obm_name)
		rows = list(obm.get("addresses") or [])
		primary = next((r for r in rows if cint(r.get("is_primary"))), (rows[0] if rows else None))
		ship = next((r for r in rows if cint(r.get("is_shipping"))), None)

		def _fill(dst, row):
			if not row:
				return
			dst["address"] = row.get("address_line") or dst["address"]
			dst["state"] = row.get("state") or dst["state"]
			dst["city"] = row.get("city") or dst["city"]
			dst["pincode"] = row.get("pincode") or dst["pincode"]

		_fill(billing, primary)
		# Shipping: dedicated shipping row, else the header shipping_address text, else billing.
		if ship:
			_fill(shipping, ship)
		elif (obm.get("shipping_address") or "").strip():
			shipping["address"] = obm.get("shipping_address")
			shipping["state"] = obm.get("shipping_state") or shipping["state"]
			shipping["city"] = obm.get("shipping_city") or shipping["city"]
		else:
			shipping.update({k: billing[k] for k in ("address", "state", "city", "pincode")})

	return {
		**base,
		"billing": billing,
		"shipping": shipping,
	}


@frappe.whitelist()
def get_ecom_item_defaults(customer, item_code, mrp=None):
	"""SKU defaults for an e-com order row: MRP, box factor, GST %, margin, name.

	A SKU in the Item MRP table (Multiple MRP FRD 4): the MRP comes only from that table (its
	one MRP, or `mrp` once the user picks one) and the margin only from the buyer's catalogue
	row for that MRP; with none, margin and selling price stay blank (price_found = 0)."""
	# Buyer-specific pricing — restrict to order creators (avoid RPC price leak).
	if not frappe.has_permission("Sales Order", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not item_code:
		return {}
	item = frappe.db.get_value(
		"Item", item_code, ["item_name", "custom_gst_percent"], as_dict=True
	) or {}
	from alpinos import item_mrp as IM

	if IM.applicable(item_code).tracked:
		options = IM.get_sales_mrp_options(item_code)
		chosen = IM.q(mrp) if mrp not in (None, "") else flt(options.get("default"))
		rate = (get_offline_buyer_item_rate(customer, item_code, mrp=chosen) if (customer and chosen) else None) or {}
		found = rate.get("rate") is not None
		return {
			"item_code": item_code,
			"item_name": item.get("item_name") or "",
			"mrp": chosen,
			"margin_percent": flt(rate.get("margin_percent")) if found else 0,
			"selling_price": flt(rate.get("rate")) if found else 0,
			"price_found": 1 if found else 0,
			"mrp_options": options,
			"gst_percent": flt(item.get("custom_gst_percent")),
			"box_factor": flt(get_box_conversion_factor(item_code, strict=1)),
		}
	rate = get_offline_buyer_item_rate(customer, item_code) or {}
	mrp = flt(rate.get("mrp"))
	margin = flt(rate.get("margin_percent"))
	if not mrp:
		# No buyer-catalogue entry yet (first order of this SKU for the buyer) —
		# fall back to the customer's MRP so the row isn't blank; the price the
		# user enters is saved back to the catalogue on save for next time.
		mrp = flt(get_customer_item_mrp(customer, item_code))
	selling = flt(mrp * (1 - margin / 100.0), 2) if mrp else 0.0
	return {
		"item_code": item_code,
		"item_name": item.get("item_name") or "",
		"mrp": mrp,
		"margin_percent": margin,
		"selling_price": selling,
		"gst_percent": flt(item.get("custom_gst_percent")),
		"box_factor": flt(get_box_conversion_factor(item_code, strict=1)),
	}


# ---------------------------------------------------------------------------
# Create / Update
# ---------------------------------------------------------------------------
@frappe.whitelist()
def backfill_ecom_flags_from_buyer_master():
	"""One-off repair: for existing E-com Sales Orders (not cancelled), upgrade the
	4 order flags to their Buyer Master value where they were saved as 0 by the old
	pre-fix path. Never downgrades a 1. Direct DB writes so it works on submitted
	orders. Returns {changed, scanned}."""
	if not frappe.has_permission("Sales Order", "write"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	pairs = [
		("custom_appointment_required", "appointment_required"),
		("custom_grn_available", "grn_available"),
		("custom_partial_order_allowed", "partial_order_allowed"),
		("custom_gst_exclusive_buyer", "gst_exclusive_buyer"),
	]
	# Only orders of the companies the user may write in (narrowed to the active one).
	names = frappe.get_all(
		"Sales Order",
		filters={"custom_channel": "E-com", "docstatus": ["<", 2], **company_filters("Sales Order", ptype="write")},
		pluck="name",
	)
	changed = 0
	for name in names:
		so = frappe.db.get_value(
			"Sales Order", name,
			["customer"] + [f for f, _bm in pairs], as_dict=True,
		)
		bm = _buyer_master_flags(so.customer)
		did = False
		for f, bmk in pairs:
			if not cint(so.get(f)) and cint(bm.get(bmk)):
				frappe.db.set_value("Sales Order", name, f, 1, update_modified=False)
				did = True
		changed += int(did)
	frappe.db.commit()
	return {"changed": changed, "scanned": len(names)}


def _buyer_master_flags(customer):
	"""The 4 order flags as set on the customer's Buyer Master (source of truth)."""
	if not customer:
		return {}
	return frappe.db.get_value(
		"Buyer Master",
		{"customer": customer},
		["appointment_required", "grn_available", "partial_order_allowed", "gst_exclusive_buyer"],
		as_dict=True,
	) or {}


def _apply_ecom_header(so, *, flags, po_number, po_date, delivery_by_date,
                       billing_gstin, shipping_gstin, billing_address, shipping_address,
                       is_freebie_po, channel=CHANNEL_ECOM, customer=None):
	"""Set the e-com header fields on the Sales Order (channel overridable so the
	offline Modern-Trade path can reuse this with channel='Offline')."""
	so.custom_channel = channel
	flags = flags or {}
	# Buyer Master is the source of truth (BRD: these flags are auto-carried from
	# Buyer Master). Use the entered value, but fall back to the Buyer Master when
	# the client sent 0/blank — e.g. the async buyer autofill hadn't populated the
	# checkbox before save, which was silently storing appointment_required = 0.
	# On create, so.customer isn't set yet, so the caller passes `customer`.
	bm = _buyer_master_flags(customer or so.get("customer"))
	so.custom_appointment_required = cint(flags.get("appointment_required")) or cint(bm.get("appointment_required"))
	so.custom_grn_available = cint(flags.get("grn_available")) or cint(bm.get("grn_available"))
	so.custom_partial_order_allowed = cint(flags.get("partial_order_allowed")) or cint(bm.get("partial_order_allowed"))
	so.custom_gst_exclusive_buyer = cint(flags.get("gst_exclusive_buyer")) or cint(bm.get("gst_exclusive_buyer"))
	so.custom_po_number = (po_number or "").strip()
	so.custom_po_date = po_date or None
	so.custom_delivery_by_date = delivery_by_date or None
	so.custom_billing_gstin = (billing_gstin or "").strip().upper()
	so.custom_shipping_gstin = (shipping_gstin or "").strip().upper()
	# Billing / Shipping free text: when only one side is supplied (common on the
	# import sheet, where a row fills Shipping Address but leaves Billing Address
	# empty), the given one stands in for the missing one instead of being blank.
	_billing_txt = (billing_address or "").strip()
	_shipping_txt = (shipping_address or "").strip()
	so.custom_billing_address_text = _billing_txt or _shipping_txt
	so.custom_shipping_address_text = _shipping_txt or _billing_txt
	so.custom_is_freebie_po = cint(is_freebie_po)
	# We own the flags — stop the generic sync from re-defaulting them from the buyer.
	so.flags.skip_ecom_flag_default = True


def apply_ecom_fields_to_so(so, ecom_fields, channel="Offline"):
	"""Apply the e-com header fields onto an offline Modern-Trade Sales Order.

	Called from the offline entry page's create/update path (channel stays 'Offline').
	Addresses are managed by the offline flow, so only flags/PO/GSTIN/freebie are set.
	"""
	data = _parse_json(ecom_fields) or {}
	if not data:
		return
	_apply_ecom_header(
		so,
		flags=data.get("flags") or {},
		po_number=data.get("po_number"),
		po_date=data.get("po_date"),
		delivery_by_date=data.get("delivery_by_date"),
		billing_gstin=data.get("billing_gstin"),
		shipping_gstin=data.get("shipping_gstin"),
		billing_address=None,
		shipping_address=None,
		is_freebie_po=data.get("is_freebie_po"),
		channel=channel,
	)
	# Sticker attachments carry through for Modern-Trade orders too.
	if "sticker_attachments" in data:
		_apply_sticker_attachments(so, data.get("sticker_attachments"))


def _apply_ecom_item_margins(so, items):
	"""Copy each line's percentage onto the appended Sales Order Item rows (1:1 by order).

	Changes(HP) #121: the entry page's column is Flat Discount % (it was Margin %, the same figure:
	Selling Price = MRP x (1 - % / 100)), so the line's Flat Discount % takes it as well. Margin %
	keeps it too, for whatever still reads that field."""
	for i, row in enumerate(so.items):
		if i < len(items):
			pct = flt(
				items[i].get("flat_discount")
				or items[i].get("margin_percent")
				or items[i].get("custom_margin_percent")
			)
			row.custom_margin_percent = pct
			row.custom_flat_discount = pct


def ecom_line_flat_discount(row):
	"""Changes(HP) #121: the Flat Discount % the e-com entry page shows for a saved line (Edit,
	Duplicate). Selling Price = MRP x (1 - % / 100), as before.

	A line made on the page stores its % (now as both Margin % and Flat Discount %): it is shown as
	it is, as it always was. A line with no stored Margin % (Sales Order Import) shows its Flat
	Discount % when that gives its Selling Price, else the % its Selling Price means (as before),
	so loading and saving again never moves a price."""
	sp, mrp = flt(row.get("custom_selling_price")), flt(row.get("custom_customer_mrp"))
	margin = flt(row.get("custom_margin_percent"))
	if margin:
		return line_percent(margin, sp, mrp)
	flat = flt(row.get("custom_flat_discount"))
	if flat and (mrp <= 0 or sp <= 0 or abs(flt(mrp * (1 - flat / 100.0), 2) - sp) <= 0.5):
		return flat
	return line_percent(0, sp, mrp)


def _ecom_common_populate(so, customer, order_type, company, items, freebies,
                          dispatch_date, delivery_by_date, po_number, po_expiry_date,
                          site_name, billing_address, shipping_address, taxes_and_charges):
	"""Route e-com payload through the shared offline populate helper.

	billing/shipping here are FREE TEXT (stored in custom_*_address_text by
	_apply_ecom_header) — never passed to the offline Address-record resolution,
	which expects real ERPNext Address names."""
	_populate_so_from_entry(
		so,
		customer=customer,
		order_type=order_type,
		company=company,
		items=items,
		cash_discount=0,
		delivery_date=delivery_by_date,
		dispatch_date=dispatch_date,
		freebies=freebies,
		scheme_items=[],
		additional_units_items=[],
		additional_units_damage=0,
		billing_address=None,
		shipping_address=None,
		taxes_and_charges=taxes_and_charges,
		po_no=po_number,
		po_expiry_date=po_expiry_date,
		site_name=site_name,
		from_quotation=None,
		po_no_for_pdf=None,
	)
	_apply_ecom_item_margins(so, items)


def _write_back_addresses_to_buyer(so):
	"""BRD Module 2 section 2: an address TYPED on the e-com order is stored on the Buyer
	Master as a new address entry, so the dropdown offers it next time.

	Only a typed address. The order's text is compared with every address of the buyer
	(parent, children and every master of the same business), tolerating the city / state /
	pincode tail the entry page adds, so picking an existing address never copies it.

	And only onto the master it belongs to: a typed shipping address to the master that owns
	the order's site, a typed billing address to the master whose GSTIN the order bills
	under. The order's customer is not enough -- for Amazon or Swiggy it is the parent of
	every state, and a child state's site copied onto the parent made later orders take the
	parent's GSTIN."""
	family = masters_for_customer_business(so.customer) if so.customer else []
	if not family:
		return
	known = frappe.get_all(
		"Buyer Address",
		filters={"parenttype": "Buyer Master", "parent": ["in", family]},
		fields=["address_line", "city", "state", "pincode", "country"],
	)
	site = (so.get("custom_site_name") or "").strip()
	additions = {}
	for fieldname, is_shipping in (("custom_billing_address_text", 0), ("custom_shipping_address_text", 1)):
		text = (so.get(fieldname) or "").strip()
		if not text or _address_known(text, known):
			continue
		master = _write_back_master(so, family, site, is_shipping)
		if not master:
			continue
		rows = additions.setdefault(master, [])
		if any(_addr_tokens(text) == _addr_tokens(t) for _s, t in rows):
			continue
		rows.append((is_shipping, text))

	for master, rows in additions.items():
		obm = frappe.get_doc("Buyer Master", master)
		owns_site = bool(site) and master in _masters_owning_site([master], site)
		for is_shipping, text in rows:
			pins = re.findall(r"\b[1-9][0-9]{5}\b", text)
			obm.append("addresses", {
				"address_line": text,
				"is_shipping": is_shipping,
				"site_name": site if owns_site else None,
				# A GSTIN is per state, so the master's own state is the address's state.
				"state": obm.get("state") or None,
				"pincode": pins[-1] if pins else None,
			})
		obm.flags.ignore_permissions = True
		obm.flags.ignore_mandatory = True
		# Best-effort: syncing the address back to the Buyer Master must NEVER block
		# the Sales Order save. If the buyer can't be saved (e.g. a pre-existing
		# duplicate Buyer Master for this customer), roll back just this write and
		# log it — the order still saves.
		messages_before = len(frappe.local.message_log)
		try:
			frappe.db.savepoint("eso_addr_writeback")
			obm.save()
		except Exception:
			frappe.db.rollback(save_point="eso_addr_writeback")
			# frappe.throw queues its message before raising, and catching the exception
			# does not take it back: it would still reach the browser as an error dialog
			# over an order that saved fine. Drop what the failed buyer save queued.
			del frappe.local.message_log[messages_before:]
			frappe.log_error(frappe.get_traceback(), "E-com SO buyer address write-back skipped")


def _addr_tokens(text):
	return re.findall(r"[a-z0-9]+", (text or "").lower())


def _address_known(text, rows):
	"""Is `text` one of these Buyer Address rows, as the entry page shows it?

	The page offers "line, city, state, pincode" (sometimes ", India"), and the city may be
	spelt differently there than on the row (BANGALORE / Bengaluru). So: the row's line
	followed by nothing but a short tail of its city / state / pincode / country -- or any
	short tail that carries the row's own pincode."""
	words = _addr_tokens(text)
	if not words:
		return True
	for row in rows:
		for line in {(row.address_line or ""), (row.address_line or "")[:240]}:
			head = _addr_tokens(line)
			if not head or words[: len(head)] != head:
				continue
			tail = [w for w in words[len(head):] if w != "india"]
			if not tail:
				return True
			if len(tail) > 8:
				continue
			extra = set(_addr_tokens(" ".join([row.city or "", row.state or "", row.country or "", row.pincode or ""])))
			pin = (row.pincode or "").strip()
			if set(tail) <= extra or (pin and pin in tail):
				return True
	return False


def _write_back_master(so, family, site, is_shipping):
	"""The Buyer Master a typed address of this order belongs to."""
	own = frappe.db.get_value("Buyer Master", {"customer": so.customer}, "name")
	site_master = _site_master(so.customer, site)
	if is_shipping:
		return (site_master.name if site_master else None) or own
	gstin = (so.get("custom_billing_gstin") or "").strip().upper()
	if gstin:
		billers = frappe.get_all("Buyer Master", filters={"name": ["in", family], "gst_no": gstin}, pluck="name")
		if len(billers) == 1:
			return billers[0]
	return (site_master.name if site_master else None) or own


def _apply_sticker_attachments(so, stickers):
	"""Replace the SO's sticker-attachment child rows from the entry-page payload.

	Each sticker is {attachment, file_name, remarks}; rows without a file URL are
	dropped. Used by E-com and Modern Trade orders and shown on the Pick List."""
	so.set("custom_sticker_attachments", [])
	for s in _parse_json(stickers) or []:
		url = (s.get("attachment") or "").strip()
		if not url:
			continue
		so.append("custom_sticker_attachments", {
			"attachment": url,
			"file_name": (s.get("file_name") or "").strip(),
			"remarks": (s.get("remarks") or "").strip(),
		})


@frappe.whitelist()
def create_ecom_sales_order(customer, order_type, company, items, flags=None,
                            po_number=None, po_date=None, po_expiry_date=None,
                            delivery_by_date=None, dispatch_date=None,
                            billing_gstin=None, shipping_gstin=None,
                            billing_address=None, shipping_address=None,
                            site_name=None, is_freebie_po=0, freebies=None,
                            taxes_and_charges=None, sticker_attachments=None, submit_now=1,
                            rl_no_invoice=None, only_invoice=None):
	"""Create an E-com channel Sales Order from the e-com entry page."""
	if not frappe.has_permission("Sales Order", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	items, freebies, _s, _a = _parse_so_entry_args(items, freebies, [], [])
	flags = _parse_json(flags) or {}

	so = frappe.new_doc("Sales Order")
	_apply_ecom_header(
		so, flags=flags, po_number=po_number, po_date=po_date,
		delivery_by_date=delivery_by_date, billing_gstin=billing_gstin,
		shipping_gstin=shipping_gstin, billing_address=billing_address,
		shipping_address=shipping_address, is_freebie_po=is_freebie_po,
		customer=customer,
	)
	_ecom_common_populate(
		so, customer, order_type, company, items, freebies,
		dispatch_date, delivery_by_date, po_number, po_expiry_date,
		site_name, billing_address, shipping_address, taxes_and_charges,
	)
	assert_company(so.company, "Sales Order", "create")
	_apply_sticker_attachments(so, sticker_attachments)
	_apply_rl_no_invoice(so, rl_no_invoice)
	_apply_only_invoice(so, only_invoice)
	so.insert()
	if cint(submit_now):
		so.submit()
	_write_back_addresses_to_buyer(so)
	frappe.db.commit()
	return {"name": so.name, "docstatus": so.docstatus}


@frappe.whitelist()
def update_ecom_sales_order(name, customer, order_type, company, items, flags=None,
                            po_number=None, po_date=None, po_expiry_date=None,
                            delivery_by_date=None, dispatch_date=None,
                            billing_gstin=None, shipping_gstin=None,
                            billing_address=None, shipping_address=None,
                            site_name=None, is_freebie_po=0, freebies=None,
                            taxes_and_charges=None, sticker_attachments=None, rl_no_invoice=None,
                            only_invoice=None):
	"""Rewrite a draft E-com Sales Order from the e-com entry page (edit mode)."""
	items, freebies, _s, _a = _parse_so_entry_args(items, freebies, [], [])
	flags = _parse_json(flags) or {}

	so = frappe.get_doc("Sales Order", name)
	so.check_permission("write")
	assert_company(so, ptype="write")
	if so.docstatus != 0:
		frappe.throw(_("Only draft Sales Orders can be edited from the entry page."))

	so.set("items", [])
	so.set("custom_marketing_freebies", [])
	_apply_ecom_header(
		so, flags=flags, po_number=po_number, po_date=po_date,
		delivery_by_date=delivery_by_date, billing_gstin=billing_gstin,
		shipping_gstin=shipping_gstin, billing_address=billing_address,
		shipping_address=shipping_address, is_freebie_po=is_freebie_po,
	)
	_ecom_common_populate(
		so, customer, order_type, company, items, freebies,
		dispatch_date, delivery_by_date, po_number, po_expiry_date,
		site_name, billing_address, shipping_address, taxes_and_charges,
	)
	assert_company(so, ptype="write")
	_apply_sticker_attachments(so, sticker_attachments)
	_apply_rl_no_invoice(so, rl_no_invoice)
	_apply_only_invoice(so, only_invoice)
	so.save()
	_write_back_addresses_to_buyer(so)
	frappe.db.commit()
	return {"name": so.name, "docstatus": so.docstatus}


@frappe.whitelist()
def get_ecom_so_entry_payload(sales_order):
	"""Prefill payload for the e-com entry page (Edit drafts / Duplicate)."""
	doc = frappe.get_doc("Sales Order", sales_order)
	doc.check_permission("read")
	assert_open(doc)

	items = []
	for row in doc.items or []:
		items.append({
			"item_code": row.item_code,
			"item_name": row.get("item_name") or "",
			"warehouse": row.get("warehouse") or "",
			"qty": flt(row.qty),
			"box": flt(row.get("custom_box")),
			"mrp": flt(row.get("custom_customer_mrp")),
			# Changes(HP) #121: the line's Flat Discount % (the page's column, formerly Margin %)
			"margin_percent": ecom_line_flat_discount(row),
			"custom_selling_price": flt(row.get("custom_selling_price")),
			"gst_percent": flt(row.get("custom_gst_percent")),
			"rate": flt(row.rate),
			"amount": flt(row.amount),
		})

	freebies = [
		{"item_code": r.item_code, "item_name": r.get("item_name") or "", "qty": flt(r.qty), "box": flt(r.get("box"))}
		for r in (doc.get("custom_marketing_freebies") or [])
	]

	sticker_attachments = [
		{
			"attachment": r.get("attachment") or "",
			"file_name": r.get("file_name") or "",
			"remarks": r.get("remarks") or "",
		}
		for r in (doc.get("custom_sticker_attachments") or [])
	]

	return {
		"name": doc.name,
		"customer": doc.customer,
		"customer_name": doc.customer_name,
		"order_type": doc.order_type,
		"channel": doc.get("custom_channel") or CHANNEL_ECOM,
		"flags": {
			"appointment_required": cint(doc.get("custom_appointment_required")),
			"grn_available": cint(doc.get("custom_grn_available")),
			"partial_order_allowed": cint(doc.get("custom_partial_order_allowed")),
			"gst_exclusive_buyer": cint(doc.get("custom_gst_exclusive_buyer")),
		},
		"po_number": _saved_po_number(doc),  # Changes(HP) #120
		"po_date": str(doc.get("custom_po_date") or ""),
		"po_expiry_date": str(doc.get("custom_po_expiry_date") or ""),
		"delivery_by_date": str(doc.get("custom_delivery_by_date") or ""),
		"dispatch_date": str(doc.get("custom_dispatch_date") or ""),
		"site_name": doc.get("custom_site_name") or "",
		"billing_gstin": doc.get("custom_billing_gstin") or "",
		"shipping_gstin": doc.get("custom_shipping_gstin") or "",
		"billing_address": doc.get("custom_billing_address_text") or "",
		"shipping_address": doc.get("custom_shipping_address_text") or "",
		"is_freebie_po": cint(doc.get("custom_is_freebie_po")),
		"rl_no_invoice": cint(doc.get("custom_rl_no_invoice")),
		"only_invoice": cint(doc.get("custom_only_invoice")),
		"items": items,
		"freebies": freebies,
		"sticker_attachments": sticker_attachments,
	}


def validate_po_expiry_terminal_lock(doc, method=None):
	"""PO Expiry Date stays editable after submit (allow_on_submit) but locks the
	moment the order reaches a terminal status; a changed value must still be
	on/after the PO Date. Runs on before_update_after_submit (post-submit edits
	skip the normal validate event)."""
	before = doc.get_doc_before_save()
	if not before:
		return
	old = str(before.get("custom_po_expiry_date") or "")
	new = str(doc.get("custom_po_expiry_date") or "")
	if old == new:
		return
	status = doc.get("custom_workflow_status")
	if status in ("Completed", "Forced Completed", "Cancelled"):
		frappe.throw(
			_("PO Expiry Date can no longer be changed — the order is {0}.").format(status),
			title=_("PO Expiry Locked"),
		)
	if new and doc.get("custom_po_date") and getdate(new) < getdate(doc.custom_po_date):
		frappe.throw(_("Expiry Date must be on or after PO Date."))


# ---------------------------------------------------------------------------
# Validation (validate doc_event) — gated to E-com + offline Modern Trade
# ---------------------------------------------------------------------------
def ecom_fields_apply(doc) -> bool:
	"""True when the e-com extra fields/validations apply to this Sales Order."""
	channel = (doc.get("custom_channel") or "").strip()
	if channel == CHANNEL_ECOM:
		return True
	cust_type = doc.get("order_type") or doc.get("custom_offline_buyer_customer_type")
	return channel == "Offline" and is_modern_trade(cust_type)


def validate_ecom_sales_order(doc, method=None):
	"""E-com/MT field validations. No-op for plain offline orders."""
	if doc.docstatus == 2 or not ecom_fields_apply(doc):
		return

	# PO Number unique per customer.
	po_no = (doc.get("custom_po_number") or "").strip()
	if po_no and doc.customer:
		clash = frappe.db.exists(
			"Sales Order",
			{
				"custom_po_number": po_no,
				"customer": doc.customer,
				"name": ["!=", doc.name or ""],
				"docstatus": ["<", 2],
			},
		)
		if clash:
			frappe.throw(
				_("PO Number {0} already exists for this customer.").format(frappe.bold(po_no)),
				title=_("Duplicate PO Number"),
			)

	# PO Date cannot be in the future.
	if doc.get("custom_po_date") and getdate(doc.custom_po_date) > getdate(nowdate()):
		frappe.throw(_("PO Date cannot be in the future."))

	# PO Expiry >= PO Date.
	if doc.get("custom_po_date") and doc.get("custom_po_expiry_date"):
		if getdate(doc.custom_po_expiry_date) < getdate(doc.custom_po_date):
			frappe.throw(_("Expiry Date must be on or after PO Date."))

	# GSTIN format (billing / shipping).
	for label, val in (("Billing", doc.get("custom_billing_gstin")), ("Shipping", doc.get("custom_shipping_gstin"))):
		val = (val or "").strip().upper()
		if val and not GSTIN_RE.match(val):
			frappe.throw(_("Invalid {0} GSTIN format.").format(label))

	# Per-line: Margin 0–90 (both channels). MRP > 0 only for E-com orders, where
	# margin-based pricing needs it — offline MT orders keep their existing rules.
	is_ecom = (doc.get("custom_channel") or "").strip() == CHANNEL_ECOM
	freebie_po = cint(doc.get("custom_is_freebie_po"))
	for row in doc.get("items") or []:
		margin = flt(row.get("custom_margin_percent"))
		if margin < 0 or margin > 90:
			frappe.throw(_("Flat Discount % must be between 0 and 90 (row {0}).").format(row.idx))
		if is_ecom and not freebie_po and flt(row.get("custom_customer_mrp")) <= 0:
			frappe.throw(_("MRP must be greater than 0 (row {0}).").format(row.idx))


# ---------------------------------------------------------------------------
def _parse_json(value):
	if value is None or isinstance(value, (dict, list)):
		return value
	if isinstance(value, str) and value.strip():
		import json
		return json.loads(value)
	return None
