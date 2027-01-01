import frappe
import json
from frappe.utils import add_days, flt

from alpinos.company_scope.helpers import (
	assert_company,
	assert_open,
	has_company_role,
	restrict_company,
	scope_companies,
)
from alpinos.mrp_batch_hooks import saved_row_lot


def _fill_short_pick_remarks(pick_list, reason):
	"""Put the short-pick reason onto any short row that has no remark yet."""
	if not reason:
		return
	for loc in pick_list.locations or []:
		if flt(loc.qty) < flt(loc.custom_ordered_qty) and not (loc.get("custom_remark") or "").strip():
			loc.custom_remark = reason


def _apply_short_pick_action(pick_list_name, action, reason, future_dispatch_date):
	"""Enact the short-pick modal choice: Partial (future dispatch date) or Forced Close (lock the order)."""
	action = (action or "").strip()
	if not action:
		return
	so = frappe.db.get_value("Pick List", pick_list_name, "custom_sales_order_id")
	if not so:
		return
	if action == "Forced Close":
		from alpinos.forced_close import apply_forced_close_after_pl
		apply_forced_close_after_pl(so, pick_list_name, reason)
	elif action == "Partial":
		from alpinos.partial_dispatch import apply_partial_future_dispatch
		apply_partial_future_dispatch(so, future_dispatch_date, reason)
	frappe.db.commit()


def _compute_expiry_from_shelf_life(item_code, mfg_date):
	if not item_code or not mfg_date:
		return None
	shelf = frappe.db.get_value("Item", item_code, "shelf_life_in_days")
	if not shelf or int(shelf) <= 0:
		return None
	return add_days(mfg_date, int(shelf))

@frappe.whitelist()
def get_pick_list_data(name):
	doc = frappe.get_doc('Pick List', name)
	doc.check_permission('read')
	assert_open(doc)

	from alpinos.sales_order_api import get_box_conversion_factor
	doc_dict = doc.as_dict()
	# Changes(HP) #55: the FSN is shown only for Flipkart, so the page is told which it is.
	doc_dict["custom_customer_type"] = (
		frappe.db.get_value("Sales Order", doc.get("custom_sales_order_id"), "order_type") or ""
	)
	doc_dict["is_flipkart"] = 1 if "flipkart" in doc_dict["custom_customer_type"].lower() else 0
	for row in doc_dict.get("locations", []):
		row["custom_conversion_factor"] = get_box_conversion_factor(row.get("item_code")) or 1
		item_info = (
			frappe.db.get_value(
				"Item",
				row.get("item_code"),
				["custom_sku_no", "custom_gross_weight", "shelf_life_in_days", "has_batch_no",
				 "custom_fsn_no"],
				as_dict=True,
			)
			or {}
		)
		row["custom_sku_no"] = item_info.get("custom_sku_no") or ""
		# Changes(HP) #55: Flipkart pickers work from the FSN, so it rides along with the SKU.
		row["custom_fsn_no"] = item_info.get("custom_fsn_no") or ""
		if not row.get("custom_weight_per_box"):
			row["custom_weight_per_box"] = item_info.get("custom_gross_weight") or 0
		row["shelf_life_in_days"] = item_info.get("shelf_life_in_days") or 0
		row["has_batch_no"] = item_info.get("has_batch_no") or 0

	# Batch / MRP of each row and the order line's MRP (alpinos.mrp_batch).
	from alpinos.mrp_batch_hooks import lot_display

	lot_display(doc_dict.get("locations", []))

	doc_dict["owner_full_name"] = frappe.utils.get_fullname(doc.owner)

	# Existing (non-cancelled) DN, so the UI can hide the Create Delivery Note button.
	doc_dict["existing_delivery_note"] = frappe.db.get_value(
		"Delivery Note Item",
		{"against_pick_list": name, "docstatus": ["<", 2]},
		"parent", order_by="name asc"
	)

	# COMBO table recomputed from the SO bundle lines so it survives reload of a
	# saved pick list, where the rows are already exploded.
	doc_dict["combos"] = []
	if doc.get("custom_sales_order_id"):
		from alpinos.sales_order_api import get_bundle_combos
		try:
			doc_dict["combos"] = get_bundle_combos(doc.custom_sales_order_id)
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Pick List combo recompute failed")

	# Sticker attachments from the linked Sales Order, read-only, for the picker to print.
	doc_dict["custom_sticker_attachments"] = []
	if doc.get("custom_sales_order_id"):
		doc_dict["custom_sticker_attachments"] = frappe.get_all(
			"Sales Order Sticker Attachment",
			filters={"parent": doc.custom_sales_order_id, "parenttype": "Sales Order"},
			fields=["attachment", "file_name", "remarks"],
			order_by="idx",
		)

	# Party Code = the SO's PO number, else the customer name. Derived on load so
	# older pick lists (which may have stored the customer) display correctly.
	_so = doc.get("custom_sales_order_id")
	_po = frappe.db.get_value("Sales Order", _so, "po_no") if _so else None
	doc_dict["custom_party_code"] = _po or doc.get("custom_customer_name") or doc_dict.get("custom_party_code") or ""

	# SO / PL / DN Change & Cancellation spec 9.5: the invoice of a record under a pending request is
	# masked for a non-Accounts user
	if doc_dict.get("custom_invoice_no") and _so:
		from alpinos.order_requests.restrictions import mask_value

		doc_dict["custom_invoice_no"] = mask_value(doc_dict["custom_invoice_no"], _so, doc.name)

	return doc_dict

@frappe.whitelist()
def get_active_batches():
	# company-scope: n/a (Batch is a GLOBAL master, it has no company)
	return frappe.get_all("Batch", pluck="name")

@frappe.whitelist()
def get_active_users():
	# company-scope: n/a (reads only User names, a GLOBAL list; no page calls it)
	return frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"}, pluck="name")


def _assert_pick_list_write(doc, header):
	"""These saves write straight to the DB (no guard), so check the company here."""
	assert_company(doc, ptype="write")
	if (header or {}).get("company") and header["company"] != doc.company:
		assert_company(header["company"], "Pick List", "write")

def create_custom_batch_field():
	if not frappe.db.exists("Custom Field", "Pick List Item-custom_batch_code"):
		frappe.get_doc({
			"doctype": "Custom Field",
			"dt": "Pick List Item",
			"fieldname": "custom_batch_code",
			"fieldtype": "Data",
			"label": "Custom Batch Code",
			"insert_after": "batch_no"
		}).insert()
		frappe.db.commit()

def create_stock_entry_field():
	if not frappe.db.exists("Custom Field", "Stock Entry-custom_customer_type"):
		frappe.get_doc({
			"doctype": "Custom Field",
			"dt": "Stock Entry",
			"fieldname": "custom_customer_type",
			"fieldtype": "Link",
			"label": "Customer Type",
			"options": "Alpino Customer Type",
			"insert_after": "company"
		}).insert()
		frappe.db.commit()

@frappe.whitelist()
def get_batch_details(batch_no, item_code):
	batch = frappe.db.get_value("Batch", {"name": batch_no}, ["manufacturing_date", "expiry_date"], as_dict=1)
	return batch or {}

@frappe.whitelist()
def save_pick_list_keep_draft(name, header, items):
	"""Save header + row edits on a draft Pick List without submitting it."""
	header = json.loads(header) if isinstance(header, str) else header
	items = json.loads(items) if isinstance(items, str) else items

	doc = frappe.get_doc('Pick List', name)
	doc.check_permission('write')
	_assert_pick_list_write(doc, header)
	if doc.docstatus != 0:
		frappe.throw("Only draft Pick Lists can be saved with this action.")
	# Change & Cancellation spec 9.3: these writes skip the document hooks, so check here
	from alpinos.order_requests.guards import assert_pick_list_page_save

	assert_pick_list_page_save(name, header, items)

	frappe.db.set_value('Pick List', name, {k: v for k, v in header.items()}, update_modified=False)

	for item_data in items:
		item_doc = [d for d in doc.locations if d.name == item_data.get('name')]
		if not item_doc:
			continue
		item = item_doc[0]
		batch_no_val = item_data.get('custom_batch_code') or item_data.get('batch_no')
		qty_val = float(item_data.get('qty') or 0)
		mfg = item_data.get('custom_mfg_date') or None
		exp = item_data.get('custom_expiry_date') or None
		if mfg and not exp:
			exp = _compute_expiry_from_shelf_life(item.item_code, mfg)
		frappe.db.set_value('Pick List Item', item.name, {
			'qty': qty_val,
			'stock_qty': qty_val,
			'picked_qty': qty_val,
			'conversion_factor': 1,
			'custom_box': float(item_data.get('custom_box') or 0),
			'custom_sample_quantity': 0,
			'custom_batch_code': batch_no_val,
			'batch_no': None,
			'custom_mfg_date': mfg,
			'custom_expiry_date': exp,
			'custom_remark': item_data.get('custom_remark') or None,
			**saved_row_lot(item, item_data),
		}, update_modified=False)

	frappe.db.commit()
	return True


@frappe.whitelist()
def save_pick_list_data(name, header, items, short_pick_action=None,
                        short_pick_reason=None, future_dispatch_date=None):
	header = json.loads(header) if isinstance(header, str) else header
	items = json.loads(items) if isinstance(items, str) else items

	doc = frappe.get_doc('Pick List', name)
	doc.check_permission('write')
	_assert_pick_list_write(doc, header)
	assert_company(doc, ptype="submit")
	# Change & Cancellation spec 9.3: these writes skip the document hooks, so check here
	from alpinos.order_requests.guards import assert_pick_list_page_save

	assert_pick_list_page_save(name, header, items)
	
	# Write header directly to the Pick List document in DB
	frappe.db.set_value('Pick List', name, {
		k: v for k, v in header.items()
	}, update_modified=False)

	# The header was written straight to the DB above, which no hook sees, so the Dispatch
	# Date is carried to the Sales Order and Delivery Notes here (Changes(HP) #35).
	# Without it the submit below would also reset the date to the order's.
	new_dispatch = header.get("custom_dispatch_date")
	if new_dispatch:
		from alpinos.dispatch_date_sync import from_pick_list

		from_pick_list(name, new_dispatch)


	# Write all item row values directly to DB (bypass ORM/hooks re-calculation)
	for item_data in items:
		item_doc = [d for d in doc.locations if d.name == item_data.get('name')]
		if item_doc:
			item = item_doc[0]
			batch_no_val = item_data.get('custom_batch_code') or item_data.get('batch_no')
			qty_val = float(item_data.get('qty') or 0)
			mfg = item_data.get('custom_mfg_date') or None
			exp = item_data.get('custom_expiry_date') or None
			if mfg and not exp:
				exp = _compute_expiry_from_shelf_life(item.item_code, mfg)
			# A short row without a remark inherits the short-pick modal reason.
			remark = item_data.get('custom_remark') or None
			if short_pick_reason and not remark and qty_val < flt(item.custom_ordered_qty):
				remark = short_pick_reason
			frappe.db.set_value('Pick List Item', item.name, {
				'qty': qty_val,
				'stock_qty': qty_val,
				'picked_qty': qty_val,
				'conversion_factor': 1,
				'custom_box': float(item_data.get('custom_box') or 0),
				'custom_sample_quantity': 0,
				'custom_batch_code': batch_no_val,
				'batch_no': None,
				'custom_mfg_date': mfg,
				'custom_expiry_date': exp,
				'custom_remark': remark,
				**saved_row_lot(item, item_data),
			}, update_modified=False)

	frappe.db.commit()
	
	# Reload the doc so it has the freshly written DB values
	doc.reload()
	
	# Submit; re-runs validate hooks, but the doc now holds the correct DB values.
	doc.flags.ignore_mandatory = True
	doc.submit()

	# Enact the short-pick modal choice (Partial / Forced Close).
	_apply_short_pick_action(name, short_pick_action, short_pick_reason, future_dispatch_date)

	return True



@frappe.whitelist()
def get_pick_list_entry_list(
	start=0,
	page_length=20,
	search="",
	status="",
	company="",
	sales_order="",
	delivery_note="",
	sort_field="",
	sort_dir="",
):
	if not frappe.has_permission("Pick List", "read"):
		frappe.throw(frappe._("You are not permitted to view Pick Lists."), frappe.PermissionError)
	start = frappe.utils.cint(start)
	page_length = frappe.utils.cint(page_length)

	filters = {}
	if status:
		# Filters on the custom workflow status, not ERPNext's docstatus-based status.
		filters["custom_workflow_status"] = status
	if company:
		filters["company"] = company
	filters = restrict_company(filters, "Pick List")
	if sales_order:
		filters["custom_sales_order_id"] = sales_order
	if delivery_note:
		# Pick Lists that produced this DN, via Delivery Note Item.against_pick_list.
		# "__no_match__" keeps the result empty when the DN maps to no Pick List.
		pls = list({
			r for r in frappe.get_all(
				"Delivery Note Item", filters={"parent": delivery_note}, pluck="against_pick_list"
			) if r
		})
		filters["name"] = ["in", pls or ["__no_match__"]]

	# A dedicated PL User only sees Pick Lists assigned to them; admins/managers see all.
	_roles = set(frappe.get_roles())
	_override = {"System Manager", "Administrator", "Warehouse Admin", "Warehouse Manager", "DN Manager"}
	_companies = scope_companies("Pick List")
	if _companies is None:
		_roles = set(frappe.get_roles())
		_pl_user_only = "PL User" in _roles and not (_roles & _override)
	else:
		# company-wise roles: a PL User (without an override role) in any company listed
		_pl_user_only = any(
			has_company_role(["PL User"], c) and not has_company_role(_override, c) for c in _companies
		)
	if _pl_user_only:
		filters["custom_assigned_to"] = frappe.session.user

	# Changes(HP) #22: only Pick Lists of orders in the user's channels. frappe.get_all skips
	# the permission hooks that do this for the desk list, so it is applied here.
	from alpinos.channel_access import allowed_sales_orders

	_allowed_sos = allowed_sales_orders()
	if _allowed_sos is not None:
		if sales_order:
			if sales_order not in _allowed_sos:
				_allowed_sos = []
			else:
				_allowed_sos = [sales_order]
		filters["custom_sales_order_id"] = ["in", _allowed_sos or ["__no_match__"]]
		
	# Changes(HP) #111: sorted and counted over every record, not the page on screen
	from alpinos import list_page_tools as LT

	# Changes(HP) #71: a Sales Officer sees the Pick Lists of their assigned Buyers' orders
	filters = LT.scope_to_assigned_buyers(filters)

	or_filters = []
	if search:
		or_filters = [
			["name", "like", f"%{search}%"],
			["custom_customer_name", "like", f"%{search}%"]
		]
		# Changes(HP) #64: the Buyer ID finds its Pick Lists too
		_buyer_sos = LT.buyer_search_orders(search)
		if _buyer_sos:
			or_filters.append(["custom_sales_order_id", "in", _buyer_sos])

	data = frappe.get_all(
		"Pick List",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name", "custom_customer_name", "custom_order_date", "company",
			"status", "custom_workflow_status", "custom_sales_order_id",
			"custom_po_no", "custom_transporter", "custom_assigned_to",
			"custom_dispatch_date", "custom_total_box", "custom_invoice_no",
		],
		order_by=LT.order_by(sort_field, sort_dir, {
			"name": "name", "custom_sales_order_id": "custom_sales_order_id",
			"custom_customer_name": "custom_customer_name", "custom_po_no": "custom_po_no",
			"custom_order_date": "custom_order_date", "custom_dispatch_date": "custom_dispatch_date",
			"company": "company", "custom_transporter": "custom_transporter",
			"custom_assigned_to": "custom_assigned_to", "custom_total_box": "custom_total_box",
			"custom_workflow_status": "custom_workflow_status", "status": "status",
		}),
		limit_start=start,
		limit_page_length=page_length + 1
	)

	has_more = len(data) > page_length
	if has_more:
		data = data[:page_length]
	_total = LT.total("Pick List", filters, or_filters)
	_buyers = LT.buyer_ids([r.get("custom_sales_order_id") for r in data])
	for r in data:
		r["buyer_id"] = _buyers.get(r.get("custom_sales_order_id")) or ""

	# Invoice No lives on the Sales Order (set after the PL is made); the PL's own
	# copy is usually stale, so show the SO's live value. In an order dispatched in parts
	# that is Part 1's: a later part shows its own invoice, blank until it has one
	# (SOR-2627-07969/2 showed 13584, 12 Dec 2026).
	from alpinos.partial_po_ref import _earlier_part_exists, part_invoice_no, parts_of_orders

	so_ids = list({r.custom_sales_order_id for r in data if r.get("custom_sales_order_id")})
	inv_by_so = {}
	if so_ids:
		for r in frappe.get_all(
			"Sales Order", filters={"name": ["in", so_ids]}, fields=["name", "custom_invoice_no"]
		):
			inv_by_so[r.name] = r.custom_invoice_no or ""
	parts_by_so = parts_of_orders(so_ids) if so_ids else {}
	for r in data:
		so = r.get("custom_sales_order_id")
		own, order_no = r.get("custom_invoice_no"), inv_by_so.get(so, "")
		parts = parts_by_so.get(so) or []
		part = next((p for p in parts if p.pick_list == r.name), None)
		draft = None
		if not part and parts and parts[0].pick_list:
			draft = frappe.db.get_value("Pick List", r.name, ["docstatus", "creation"], as_dict=True)
		if part:
			# a submitted part: its own invoice once the order is in parts
			r["custom_invoice_no"] = part.invoice_no if len(parts) > 1 else order_no
		elif draft and draft.docstatus == 0 and _earlier_part_exists(so, r.name, draft.creation):
			# a draft made after a submitted part is the next part: only its own invoice
			r["custom_invoice_no"] = part_invoice_no(own, order_no, first=False)
		else:
			r["custom_invoice_no"] = order_no
	# Change & Cancellation spec 9.5: masked while the record is under a pending request
	from alpinos.order_requests.restrictions import mark_download_blocked, mask_rows

	mask_rows(data, so_key="custom_sales_order_id", pl_key="name", pdf_fields=())
	mark_download_blocked(data, "Pick List", so_key="custom_sales_order_id")

	return {
		"data": data,
		"has_more": has_more,
		"start": start,
		"page_length": page_length,
		"total": _total,
	}

def _build_pick_list_from_mapping(so_name, header, items, removed_rows=None, remaining_only=0):
	"""Insert a draft Pick List from the SO mapping plus the UI edits, and return it (docstatus=0).

	Items may include client-side split rows (is_client_extra=1) cloned from their
	source_row mapping. With remaining_only=1 the mapping is refetched with the same
	remaining-qty reduction the UI rendered, so custom_ordered_qty snapshots the
	remaining qty and a full-remaining pick isn't treated as short.
	"""
	header = json.loads(header) if isinstance(header, str) else header
	items = json.loads(items) if isinstance(items, str) else items
	removed_rows = json.loads(removed_rows) if isinstance(removed_rows, str) else (removed_rows or [])

	from alpinos.sales_order_api import get_pick_list_mapping_data
	mapping_data = get_pick_list_mapping_data(so_name, remaining_only=frappe.utils.cint(remaining_only))
	mapping_by_name = {row.get("name"): row for row in (mapping_data.locations or [])}

	pick_list = frappe.new_doc("Pick List")
	pick_list.company = mapping_data.company
	pick_list.purpose = mapping_data.purpose
	pick_list.custom_sales_order_id = mapping_data.custom_sales_order_id
	pick_list.custom_customer_name = mapping_data.custom_customer_name
	pick_list.custom_party_code = mapping_data.custom_party_code
	pick_list.custom_order_date = mapping_data.custom_order_date
	pick_list.custom_po_no = mapping_data.custom_po_no
	pick_list.pick_manually = 1

	for k, v in header.items():
		pick_list.set(k, v)

	# Index UI items by mapping name to tell which rows survived and carry edits.
	ui_by_name = {i.get("name"): i for i in items if not i.get("is_client_extra")}

	for mapped_row in mapping_data.locations:
		ui_item = ui_by_name.get(mapped_row.get("name"))
		if not ui_item:
			# Row was removed client-side; skip.
			continue
		qty = float(ui_item.get('qty') or 0)
		pick_list.append("locations", {
			"sales_order": so_name,
			"sales_order_item": mapped_row.get("sales_order_item") or mapped_row.get("name"),
			"product_bundle_item": mapped_row.get("product_bundle_item") or None,
			"item_code": mapped_row.get("item_code"),
			"custom_ordered_qty": mapped_row.get("custom_ordered_qty"),
			"qty": qty,
			"stock_qty": qty,
			"picked_qty": qty,
			"conversion_factor": 1,
			"warehouse": mapped_row.get("warehouse"),
			"custom_box": float(ui_item.get('custom_box') or 0),
			"custom_sample_quantity": 0,
			"custom_source_table": mapped_row.get("custom_source_table"),
			"custom_bundle_parent": mapped_row.get("custom_bundle_parent") or None,
			"has_batch_no": 0,
			"use_serial_batch_fields": 0,
			"custom_mfg_date": ui_item.get('custom_mfg_date') or None,
			"custom_expiry_date": ui_item.get('custom_expiry_date') or None,
			"custom_batch_code": ui_item.get('custom_batch_code') or None,
			"batch_no": None,
			"custom_remark": ui_item.get('custom_remark') or None,
		})

	# Client-side split rows: clone from the source mapping row so they inherit
	# warehouse / source_table / ordered_qty.
	for extra in (i for i in items if i.get("is_client_extra")):
		source = mapping_by_name.get(extra.get("source_row")) or {}
		qty = float(extra.get('qty') or 0)
		pick_list.append("locations", {
			"sales_order": so_name,
			"sales_order_item": source.get("sales_order_item") or source.get("name") or extra.get("source_row"),
			"product_bundle_item": source.get("product_bundle_item") or None,
			"item_code": extra.get("item_code") or source.get("item_code"),
			"custom_ordered_qty": source.get("custom_ordered_qty"),
			"qty": qty,
			"stock_qty": qty,
			"picked_qty": qty,
			"conversion_factor": 1,
			"warehouse": source.get("warehouse"),
			"custom_box": float(extra.get('custom_box') or 0),
			"custom_sample_quantity": 0,
			"custom_source_table": extra.get("custom_source_table") or source.get("custom_source_table"),
			"custom_bundle_parent": source.get("custom_bundle_parent") or None,
			"has_batch_no": 0,
			"use_serial_batch_fields": 0,
			"custom_mfg_date": extra.get('custom_mfg_date') or None,
			"custom_expiry_date": extra.get('custom_expiry_date') or None,
			"custom_batch_code": extra.get('custom_batch_code') or None,
			"batch_no": None,
			"custom_remark": extra.get('custom_remark') or None,
		})

	# Client-side removals: write the audit child rows on the new doc.
	for removed in removed_rows:
		if not removed.get("reason"):
			continue
		pick_list.append("custom_removed_items", {
			"item_code": removed.get("item_code"),
			# the Item's own name: the page used to send the SKU No. cell here
			"item_name": frappe.get_cached_value("Item", removed.get("item_code"), "item_name")
			or removed.get("item_name"),
			"removed_qty": float(removed.get("removed_qty") or 0),
			"removed_box": float(removed.get("removed_box") or 0),
			"batch_no": removed.get("batch_no") or None,
			"reason": removed.get("reason"),
			"removed_by": frappe.session.user,
			"removed_on": frappe.utils.now_datetime(),
			# Changes(HP) #109: the Sales Order line it came from, so it can be restored
			"sales_order_item": (mapping_by_name.get(removed.get("row_name")) or {}).get("sales_order_item"),
			"source_table": (mapping_by_name.get(removed.get("row_name")) or {}).get("custom_source_table"),
			"mrp": (mapping_by_name.get(removed.get("row_name")) or {}).get("order_mrp") or None,
		})

	pick_list.flags.ignore_mandatory = True
	pick_list.insert(ignore_permissions=True)

	# Force-set qty/box/dates on every location row so the DB matches the UI exactly.
	for item in pick_list.locations:
		ui_item = (
			ui_by_name.get(item.sales_order_item)
			or next(
				(
					i for i in items
					if i.get("is_client_extra")
					and (i.get("source_row") == item.sales_order_item)
					and float(i.get('custom_box') or 0) == float(item.custom_box or 0)
					and float(i.get('qty') or 0) == float(item.qty or 0)
				),
				None,
			)
		)
		if not ui_item:
			continue
		batch_no_val = ui_item.get('custom_batch_code') or ui_item.get('batch_no')
		qty_val = float(ui_item.get('qty') or 0)
		mfg = ui_item.get('custom_mfg_date') or None
		exp = ui_item.get('custom_expiry_date') or None
		if mfg and not exp:
			exp = _compute_expiry_from_shelf_life(item.item_code, mfg)
		frappe.db.set_value('Pick List Item', item.name, {
			'qty': qty_val,
			'stock_qty': qty_val,
			'picked_qty': qty_val,
			'conversion_factor': 1,
			'custom_box': float(ui_item.get('custom_box') or 0),
			'custom_sample_quantity': 0,
			'custom_batch_code': batch_no_val,
			'batch_no': None,
			'custom_mfg_date': mfg,
			'custom_expiry_date': exp,
			'custom_remark': ui_item.get('custom_remark') or None
		}, update_modified=False)

	pick_list.reload()
	return pick_list


@frappe.whitelist()
def create_pick_list_as_draft(so_name, header, items, removed_rows=None, remaining_only=0):
	"""Save a Pick List as draft and return its name (split/remove row actions need a persisted doc)."""
	# _build_pick_list_from_mapping inserts with ignore_permissions, so gate here.
	if not frappe.has_permission("Pick List", "create"):
		frappe.throw(frappe._("You are not permitted to create Pick Lists."), frappe.PermissionError)
	assert_company(frappe.db.get_value("Sales Order", so_name, "company") or "", "Pick List", "create")
	pick_list = _build_pick_list_from_mapping(so_name, header, items, removed_rows, remaining_only)
	frappe.db.commit()
	return pick_list.name


@frappe.whitelist()
def create_and_submit_pick_list(so_name, header, items, removed_rows=None,
                                short_pick_action=None, short_pick_reason=None,
                                future_dispatch_date=None, remaining_only=0):
	if not frappe.has_permission("Pick List", "create"):
		frappe.throw(frappe._("You are not permitted to create Pick Lists."), frappe.PermissionError)
	if not frappe.has_permission("Pick List", "submit"):
		frappe.throw(frappe._("You are not permitted to submit Pick Lists."), frappe.PermissionError)
	_so_company = frappe.db.get_value("Sales Order", so_name, "company") or ""
	assert_company(_so_company, "Pick List", "create")
	assert_company(_so_company, "Pick List", "submit")
	# Dispatch Date mirrors the SO, so a user-set date must go to the SO first, else
	# the new Pick List validates back to the SO's old date (as in save_pick_list_data).
	_hdr = json.loads(header) if isinstance(header, str) else (header or {})
	_new_dispatch = _hdr.get("custom_dispatch_date")
	if _new_dispatch and so_name:
		_cur = frappe.db.get_value("Sales Order", so_name, "custom_dispatch_date")
		if str(_cur or "").split(" ")[0] != str(_new_dispatch).split(" ")[0]:
			frappe.db.set_value("Sales Order", so_name, "custom_dispatch_date", _new_dispatch, update_modified=False)
	pick_list = _build_pick_list_from_mapping(so_name, header, items, removed_rows, remaining_only)
	_fill_short_pick_remarks(pick_list, short_pick_reason)
	pick_list.submit()
	_apply_short_pick_action(pick_list.name, short_pick_action, short_pick_reason, future_dispatch_date)
	return pick_list.name
