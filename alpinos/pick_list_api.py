"""Whitelisted helpers for Pick List UI."""

from typing import Optional

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from alpinos.company_scope.helpers import assert_company, has_company_role, scope_companies, users_with_roles
from alpinos.save_safety import raise_if_undone


def _link_family_addresses_to_customer(dn):
	"""Add the DN's customer to a family-shared Address so validate_party_address passes."""
	from alpinos.sales_order_offline_buyer import buyer_family_customers

	customer = dn.get("customer")
	if not customer:
		return
	family = set(buyer_family_customers(customer))
	for field in ("customer_address", "shipping_address_name"):
		addr = dn.get(field)
		if not addr:
			continue
		linked = frappe.get_all(
			"Dynamic Link",
			filters={"parenttype": "Address", "parent": addr, "link_doctype": "Customer"},
			pluck="link_name",
		)
		if customer in linked:
			continue  # already this customer's address
		if not any(c in family for c in linked):
			continue  # foreign address, leave it so the real error shows
		addr_doc = frappe.get_doc("Address", addr)
		addr_doc.append("links", {"link_doctype": "Customer", "link_name": customer})
		addr_doc.save(ignore_permissions=True)


def _format_address_text(address_name: Optional[str]) -> str:
	"""Plain-text, comma-separated address for an Address name; "" when it can't load."""
	if not address_name:
		return ""
	try:
		addr = frappe.get_cached_doc("Address", address_name)
	except Exception:
		return ""
	parts = [
		addr.get("address_line1"),
		addr.get("address_line2"),
		addr.get("city"),
		addr.get("state"),
		addr.get("country"),
		addr.get("pincode"),
	]
	return ", ".join(p for p in parts if p)


def resolve_batch_no_for_row(row) -> Optional[str]:
	"""Batch may live on row.batch_no (legacy fields) or inside Serial and Batch Bundle."""
	bn = getattr(row, "batch_no", None)
	if bn:
		return bn
	bundle = getattr(row, "serial_and_batch_bundle", None)
	if not bundle:
		return None
	r = frappe.db.sql(
		"""
		SELECT batch_no FROM `tabSerial and Batch Entry`
		WHERE parent = %s AND IFNULL(batch_no, '') != ''
		LIMIT 1
		""",
		(bundle,),
	)
	return r[0][0] if r else None


def resolve_batch_no_from_args(batch_no=None, serial_and_batch_bundle=None) -> Optional[str]:
	if batch_no:
		return batch_no
	if not serial_and_batch_bundle:
		return None
	r = frappe.db.sql(
		"""
		SELECT batch_no FROM `tabSerial and Batch Entry`
		WHERE parent = %s AND IFNULL(batch_no, '') != ''
		LIMIT 1
		""",
		(serial_and_batch_bundle,),
	)
	return r[0][0] if r else None


@frappe.whitelist()
def get_box_conversion_factor(item_code):
	if not item_code:
		return None
	v = frappe.db.get_value(
		"UOM Conversion Detail",
		{"parent": item_code, "parenttype": "Item", "uom": "Box"},
		"conversion_factor",
	)
	return flt(v) if v else None


SAMPLE_SOURCE_TABLES = {"Marketing Freebies", "Scheme Table", "Additional Units"}

# Display order of source tables on the pick_list_entry page.
SOURCE_TABLE_ORDER = ("Items", "Marketing Freebies", "Scheme Table", "Additional Units")


def _ensure_batch_exists(item_code, batch_name, mfg_date=None, expiry_date=None):
	"""Create the Batch master if missing; return its name or None (missing input / non-batched / insert failed)."""
	if not item_code or not batch_name:
		return None
	if frappe.db.exists("Batch", batch_name):
		return batch_name
	if not frappe.db.get_value("Item", item_code, "has_batch_no"):
		return None
	try:
		batch = frappe.get_doc(
			{
				"doctype": "Batch",
				"batch_id": batch_name,
				"item": item_code,
				"manufacturing_date": mfg_date or None,
				"expiry_date": expiry_date or None,
			}
		)
		batch.flags.ignore_permissions = True
		batch.flags.ignore_mandatory = True
		batch.insert()
		return batch.name
	except Exception as e:
		raise_if_undone(e)
		frappe.log_error(
			frappe.get_traceback(),
			f"alpinos auto-create Batch failed: {batch_name} / {item_code}",
		)
		return None

# Fixed Dispatch From address for all Delivery Notes (per spec).
DEFAULT_DN_DISPATCH_FROM = (
	"Laxmi incorporation campus 01, valthan punagam, "
	"canal road, ladvi patiya surat. - 394325"
)


def combine_sample_boxes(sample_infos):
	"""Combine sample-box fractions across sample sections into whole boxes."""
	EPS = 1e-9
	units = []
	carry = 0.0        # fraction of the box currently being filled
	carry_parts = []   # rows contributing to that box

	def _mixed(parts):
		return len({p.get("sku_name") for p in parts}) > 1

	for info in sample_infos:
		remaining = flt(info.get("frac"))
		if remaining <= EPS:
			continue
		# 1. Top off a box already in progress (carried from earlier sections/rows).
		if carry > EPS:
			take = min(1.0 - carry, remaining)
			carry += take
			remaining -= take
			carry_parts.append(info)
			if carry >= 1.0 - EPS:
				units.append({"parts": carry_parts, "is_mixed": _mixed(carry_parts)})
				carry, carry_parts = 0.0, []
		# 2. Whole boxes from the integer part.
		full = int(remaining + EPS)
		for _ in range(full):
			units.append({"parts": [info], "is_mixed": False})
		remaining -= full
		# 3. Leftover fraction opens / continues the next shared box.
		if remaining > EPS:
			carry += remaining
			carry_parts.append(info)
	# Any unfilled remainder still occupies one physical box.
	if carry > EPS and carry_parts:
		units.append({"parts": carry_parts, "is_mixed": _mixed(carry_parts)})
	return units


def sample_box_fraction(row):
	"""Box count for a sample row.

	The Pick List row already carries the box count the warehouse entered on the
	entry page (custom_box), and that is exactly what the page's Sample Box total
	sums — so the stickers follow it, the same way item rows do. Recomputing from
	quantity instead is what printed 50 stickers for a 50-unit freebie booked as
	one box.

	Only a row with no box count falls back to qty / Box-conversion-factor, and to
	a single box when the item has no Box conversion at all: dividing by 1 there
	reads "one unit = one box" and puts a sticker on every piece."""
	box = flt(row.get("custom_box"))
	if box > 0:
		return box
	qty = flt(row.qty)
	if qty <= 0:
		return 0.0
	factor = flt(get_box_conversion_factor(row.item_code)) if row.item_code else 0
	if factor > 0:
		return qty / factor
	return 1.0


# Kept for callers that still use the old private name.
_sample_frac = sample_box_fraction


def _buyer_master_id(doc):
	"""The Buyer Master ID behind a Pick List, through its Sales Order. "" when there is none."""
	so = doc.get("custom_sales_order_id")
	if not so:
		return ""
	return frappe.db.get_value("Sales Order", so, "custom_offline_buyer_master") or ""


def _collect_pick_list_stickers(doc):
	"""Flat list of sticker dicts for one Pick List, one per box per row, in section order."""
	# The sticker carries the Buyer Master ID, not the customer name: the warehouse matches
	# a box to an account by ID, and two sites of one chain can share a name. The Pick List
	# does not hold it, so it is resolved through the order. Where there is none -- an e-com
	# order with no offline buyer -- the customer name is kept, because a blank line on a
	# box in the warehouse is worse than the old value.
	party_name = _buyer_master_id(doc) or doc.get("custom_customer_name") or ""
	po_no = doc.get("custom_po_no") or ""
	# Gate lives on the PL header, one value for the whole pick.
	gate = doc.get("custom_gate") or ""

	# SKU No per row (not stored on Pick List Item); read from Item master once.
	from alpinos.utils import sku_sort_key
	sku_no_map = {}
	for row in doc.locations or []:
		code = row.item_code
		if code and code not in sku_no_map:
			sku_no_map[code] = frappe.db.get_value("Item", code, "custom_sku_no") or ""

	# Section order, then ascending SKU No within each section.
	def _row_sort_key(row):
		src = row.get("custom_source_table") or "Items"
		try:
			src_idx = SOURCE_TABLE_ORDER.index(src)
		except ValueError:
			src_idx = len(SOURCE_TABLE_ORDER)
		return (src_idx, sku_sort_key(sku_no_map.get(row.item_code, "")))

	sorted_rows = sorted(doc.locations or [], key=_row_sort_key)

	def _row_meta(row):
		mfg_date = ""
		if row.get("custom_mfg_date"):
			mfg_date = frappe.utils.formatdate(str(row.custom_mfg_date))
		return {
			"sku_no": sku_no_map.get(row.item_code, ""),
			"sku_name": row.item_code or "",
			"batch_no": row.get("batch_no") or row.get("custom_batch_code") or "",
			"mfg_date": mfg_date,
		}

	# Item rows print one box per custom_box; sample rows have fractional boxes combined (see combine_sample_boxes).
	item_units, sample_infos = [], []
	for row in sorted_rows:
		source_table = row.get("custom_source_table") or "Items"
		if source_table in SAMPLE_SOURCE_TABLES:
			info = _row_meta(row)
			info["frac"] = sample_box_fraction(row)
			sample_infos.append(info)
		else:
			# Box counts are fractional on the entry page (50 units at 12/box =
			# 4.17). That last part-filled box still ships, so it gets a sticker:
			# round UP, don't truncate. flt(..., 3) first so float noise on a
			# whole number can't add a phantom box.
			from math import ceil

			boxes = int(ceil(flt(row.get("custom_box") or 0, 3)))
			if boxes <= 0:
				continue
			meta = _row_meta(row)
			item_units += [{"parts": [meta], "is_mixed": False, "is_sample": False}] * boxes

	sample_units = combine_sample_boxes(sample_infos)
	for u in sample_units:
		u["is_sample"] = True

	all_units = item_units + sample_units
	grand_total = len(all_units)

	stickers = []
	for serial, unit in enumerate(all_units, start=1):
		parts = unit["parts"]
		if unit.get("is_mixed"):
			# Mixed box: one physical box holding several SKUs, numbered MIX.
			sku_no = "MIX"
			sku_name = " + ".join(
				(f"{p['sku_no']} {p['sku_name']}").strip() for p in parts
			)
			batch_no = " / ".join(dict.fromkeys(p["batch_no"] for p in parts if p["batch_no"]))
			mfg_date = " / ".join(dict.fromkeys(p["mfg_date"] for p in parts if p["mfg_date"]))
		else:
			p = parts[0]
			sku_no, sku_name = p["sku_no"], p["sku_name"]
			batch_no, mfg_date = p["batch_no"], p["mfg_date"]
		stickers.append({
			"sku_no": sku_no,
			"sku_name": sku_name,
			"batch_no": batch_no,
			"mfg_date": mfg_date,
			"box_index": serial,
			"total_box": grand_total,
			"party_name": party_name,
			"po_no": po_no,
			"dispatch_area": gate,
			"is_sample": unit.get("is_sample", False),
		})

	return stickers


def _render_stickers_pdf(stickers, label, paper="label"):
	"""Render sticker dicts into a PDF, one 100x75mm sticker per page (label or a4)."""
	import pdfkit

	html = frappe.render_template(
		"alpinos/templates/print/pick_list_stickers.html",
		{"stickers": stickers, "pick_list": label},
	)
	options = {
		"page-width": "100mm",
		"page-height": "75mm",
		"margin-top": "0mm",
		"margin-bottom": "0mm",
		"margin-left": "0mm",
		"margin-right": "0mm",
		"encoding": "UTF-8",
		"print-media-type": "",
		"disable-smart-shrinking": "",
		"disable-javascript": "",
		"quiet": "",
		# No zoom: wkhtmltopdf mis-scales absolute lengths per build; size is fixed later by _normalize_stickers_to_exact_size.
	}
	# output_path=False returns bytes.
	label_pdf = pdfkit.from_string(html, False, options=options)
	# wkhtmltopdf's absolute-length scale is build-dependent; force exact 100x75mm.
	label_pdf = _normalize_stickers_to_exact_size(label_pdf)
	if paper != "a4":
		return label_pdf
	return _compose_stickers_on_a4(label_pdf)


def _normalize_stickers_to_exact_size(label_pdf):
	"""Rescale every sticker page to a true 100x75mm using its calibration anchor."""
	try:
		import io
		from pypdf import PdfReader, PdfWriter, Transformation
		from pypdf.generic import RectangleObject
	except Exception:
		return label_pdf

	pt = 72.0 / 25.4  # PDF points per mm
	w_new, h_new = 100.0 * pt, 75.0 * pt

	try:
		reader = PdfReader(io.BytesIO(label_pdf))

		# Calibration anchor's rendered rect reveals the real scale; its top-left corner anchors content.
		sx = sy = None
		anchor_x0 = anchor_y1 = 0.0
		for page in reader.pages:
			annots = page.get("/Annots")
			if not annots:
				continue
			for ref in annots:
				obj = ref.get_object()
				rect = obj.get("/Rect")
				if obj.get("/Subtype") == "/Link" and rect:
					v = [float(x) for x in rect]
					aw, ah = abs(v[2] - v[0]), abs(v[3] - v[1])
					if aw > 0 and ah > 0:
						sx, sy = w_new / aw, h_new / ah
						anchor_x0, anchor_y1 = min(v[0], v[2]), max(v[1], v[3])
						break
			if sx:
				break

		if not sx:
			# No calibration annotation; leave the PDF untouched.
			return label_pdf

		writer = PdfWriter()
		for page in reader.pages:
			# Scale about the anchor's top-left corner to exactly 100x75mm.
			page.add_transformation(
				Transformation(ctm=(sx, 0, 0, sy, -sx * anchor_x0, h_new - sy * anchor_y1))
			)
			page.mediabox = RectangleObject([0, 0, w_new, h_new])
			page.cropbox = RectangleObject([0, 0, w_new, h_new])
			if "/Annots" in page:
				del page["/Annots"]  # drop the calibration link
			writer.add_page(page)

		out = io.BytesIO()
		writer.write(out)
		return out.getvalue()
	except Exception:
		# Never let a normalization glitch break sticker printing.
		try:
			frappe.log_error(title="Pick List sticker size normalization failed")
		except Exception:
			pass
		return label_pdf


def _compose_stickers_on_a4(label_pdf):
	"""Place each 100x75mm sticker page, unscaled, centered on its own A4 page."""
	try:
		import io
		from pypdf import PdfReader, PdfWriter
	except Exception:
		return label_pdf

	pt = 72.0 / 25.4  # PDF points per mm
	a4_w, a4_h = 210.0 * pt, 297.0 * pt

	reader = PdfReader(io.BytesIO(label_pdf))
	writer = PdfWriter()
	for src in reader.pages:
		page = writer.add_blank_page(width=a4_w, height=a4_h)
		w = float(src.mediabox.width)
		h = float(src.mediabox.height)
		tx = (a4_w - w) / 2.0   # center horizontally
		ty = (a4_h - h) / 2.0   # center vertically (PDF origin is bottom-left)
		page.merge_translated_page(src, tx, ty)

	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


@frappe.whitelist()
def generate_pick_list_stickers(pick_list, paper="label"):
	"""Return a PDF stream of pick-list stickers, one per box per row (label or a4)."""
	doc = frappe.get_doc("Pick List", pick_list)
	doc.check_permission("read")

	stickers = _collect_pick_list_stickers(doc)

	# Printing stickers advances a draft Pick List to "Submission Pending".
	from alpinos.workflow_engine import mark_sticker_printed
	mark_sticker_printed(doc.name)

	frappe.local.response.filename = "stickers-{0}.pdf".format(pick_list)
	frappe.local.response.filecontent = _render_stickers_pdf(stickers, doc.name, paper=paper)
	frappe.local.response.type = "download"


@frappe.whitelist()
def generate_pick_list_stickers_bulk(pick_lists, paper="label"):
	"""Single PDF of stickers for several Pick Lists (JSON list of names)."""
	if isinstance(pick_lists, str):
		import json
		pick_lists = json.loads(pick_lists)

	if not pick_lists:
		frappe.throw(frappe._("Please select at least one Pick List."))

	stickers = []
	for name in pick_lists:
		doc = frappe.get_doc("Pick List", name)
		doc.check_permission("read")
		stickers.extend(_collect_pick_list_stickers(doc))

	label = pick_lists[0] if len(pick_lists) == 1 else "{0}-lists".format(len(pick_lists))
	frappe.local.response.filename = "stickers-{0}.pdf".format(label)
	frappe.local.response.filecontent = _render_stickers_pdf(stickers, label, paper=paper)
	frappe.local.response.type = "download"


@frappe.whitelist()
def download_pick_list_pdfs_zip(pick_lists):
	"""Bulk export packing-sheet PDFs for the selected Pick Lists as one ZIP."""
	import json
	import zipfile
	from io import BytesIO

	if isinstance(pick_lists, str):
		pick_lists = json.loads(pick_lists)
	if not pick_lists:
		frappe.throw(frappe._("Please select at least one Pick List."))

	# Change & Cancellation spec 9.4: a Pick List under a pending request is left out
	from alpinos.order_requests import downloads as DL
	from alpinos.order_requests.restrictions import download_split

	pick_lists, restricted = download_split("Pick List", pick_lists)
	if restricted and not pick_lists:
		DL.refuse_all(restricted)
	DL.note(restricted)
	buf = BytesIO()
	added = 0
	with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
		for name in pick_lists:
			if not frappe.has_permission("Pick List", "read", doc=name):
				continue
			try:
				pdf = frappe.get_print("Pick List", name, print_format="Pick List Packing Sheet", as_pdf=True)
			except Exception:
				frappe.log_error(title="Bulk Pick List PDF export failed: {0}".format(name))
				continue
			if isinstance(pdf, str):
				pdf = pdf.encode("latin-1", "ignore")
			zf.writestr(str(name).replace("/", "-") + ".pdf", pdf)
			added += 1

	if not added:
		frappe.throw(frappe._("Could not generate PDFs for the selected Pick Lists."))

	frappe.local.response.filename = "pick-list-packing-sheets-{0}.zip".format(added)
	frappe.local.response.filecontent = buf.getvalue()
	frappe.local.response.type = "download"


@frappe.whitelist()
def update_pick_list_assignment(pick_list, assigned_to):
	"""Lightweight assignment update that works on any docstatus."""
	if not pick_list:
		frappe.throw("Pick List name is required.")
	if not frappe.db.exists("Pick List", pick_list):
		frappe.throw(f"Pick List {pick_list} not found.")
	frappe.has_permission("Pick List", "write", doc=pick_list, throw=True)
	company = frappe.db.get_value("Pick List", pick_list, "company")
	assert_company(company or "", "Pick List", "write")
	# A PL User cannot reassign; only the warehouse manages assignment (roles held in the PL's company).
	if has_company_role(["PL User"], company) and not has_company_role(
		["Warehouse Admin", "Warehouse Manager", "System Manager", "DN Manager"], company
	):
		frappe.throw(frappe._("You are not permitted to change the assigned picker."))
	value = (assigned_to or "").strip() or None
	frappe.db.set_value("Pick List", pick_list, "custom_assigned_to", value)
	frappe.db.commit()
	return value


@frappe.whitelist()
def remove_pick_list_row_with_reason(pick_list, row_name, reason):
	"""Remove a draft Pick List Item row, logging it in custom_removed_items."""
	if not reason or not str(reason).strip():
		frappe.throw("A reason is required to remove a row.")

	doc = frappe.get_doc("Pick List", pick_list)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw("Cannot remove rows from a submitted or cancelled Pick List.")

	row = next((r for r in doc.locations if r.name == row_name), None)
	if not row:
		frappe.throw(f"Row {row_name} not found on Pick List {pick_list}.")

	doc.append(
		"custom_removed_items",
		{
			"item_code": row.item_code,
			"item_name": row.item_name,
			"removed_qty": flt(row.qty),
			"removed_box": flt(row.custom_box),
			"batch_no": row.batch_no or row.get("custom_batch_code"),
			"reason": reason,
			"removed_by": frappe.session.user,
			"removed_on": now_datetime(),
			# Changes(HP) #109: enough to put the row back on its Sales Order line
			"mrp": flt(row.get("custom_lot_mrp")) or None,
			"sales_order_item": row.get("sales_order_item"),
			"source_table": row.get("custom_source_table"),
		},
	)
	doc.locations = [r for r in doc.locations if r.name != row_name]
	doc.flags.ignore_mandatory = True
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return True


@frappe.whitelist()
def split_pick_list_row(pick_list, row_name, split_box):
	"""Split a draft Pick List row by box count into a new row (batch cleared)."""
	split_box = cint(split_box)
	doc = frappe.get_doc("Pick List", pick_list)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw("Cannot split rows on a submitted or cancelled Pick List.")

	row = next((r for r in doc.locations if r.name == row_name), None)
	if not row:
		frappe.throw(f"Row {row_name} not found on Pick List {pick_list}.")

	current_box = cint(row.custom_box)
	if split_box <= 0 or split_box >= current_box:
		frappe.throw(
			f"Split box must be between 1 and {current_box - 1} (row has {current_box} boxes)."
		)

	factor = flt(get_box_conversion_factor(row.item_code))
	if not factor:
		frappe.throw(
			f"Define UOM 'Box' on Item {row.item_code} before splitting."
		)

	new_qty = flt(split_box * factor, 2)
	doc.append(
		"locations",
		{
			"item_code": row.item_code,
			"item_name": row.item_name,
			"custom_ordered_qty": row.custom_ordered_qty,
			"qty": new_qty,
			"stock_qty": new_qty,
			"picked_qty": new_qty,
			"conversion_factor": row.conversion_factor or 1,
			"warehouse": row.warehouse,
			"sales_order": row.sales_order,
			"sales_order_item": row.sales_order_item,
			"custom_box": split_box,
			"custom_sample_quantity": 0,
			"custom_sample_box": 0,
			"custom_weight_per_box": row.custom_weight_per_box,
			"custom_source_table": row.custom_source_table,
			"custom_remark": (row.custom_remark or "") + " [split]",
			"has_batch_no": 0,
			"use_serial_batch_fields": 0,
		},
	)

	remaining_box = current_box - split_box
	remaining_qty = flt(remaining_box * factor, 2)
	row.custom_box = remaining_box
	row.qty = remaining_qty
	row.stock_qty = remaining_qty
	row.picked_qty = remaining_qty

	doc.flags.ignore_mandatory = True
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return True


@frappe.whitelist()
def resolve_batch_dates_for_row(batch_no=None, serial_and_batch_bundle=None):
	"""Return resolved batch + manufacturing / expiry for a Pick List Item row."""
	if serial_and_batch_bundle and not batch_no:
		bundle_company = frappe.db.get_value("Serial and Batch Bundle", serial_and_batch_bundle, "company")
		if bundle_company:
			assert_company(bundle_company, "Serial and Batch Bundle", "read")
	bn = resolve_batch_no_from_args(batch_no=batch_no, serial_and_batch_bundle=serial_and_batch_bundle)
	if not bn:
		return {"batch_no": None, "manufacturing_date": None, "expiry_date": None}
	d = (
		frappe.db.get_value(
			"Batch",
			bn,
			["manufacturing_date", "expiry_date"],
			as_dict=True,
		)
		or {}
	)
	return {
		"batch_no": bn,
		"manufacturing_date": d.get("manufacturing_date"),
		"expiry_date": d.get("expiry_date"),
	}


@frappe.whitelist()
def bulk_edit_transporter(pick_lists, transporter):
	import json
	if isinstance(pick_lists, str):
		pick_lists = json.loads(pick_lists)

	if not pick_lists or not isinstance(pick_lists, list):
		frappe.throw("No Pick Lists selected or invalid input format.")

	for pl in pick_lists:
		if not frappe.has_permission("Pick List", "write", doc=pl):
			frappe.throw(frappe._("You are not permitted to edit Pick List {0}.").format(pl), frappe.PermissionError)
		frappe.db.set_value("Pick List", pl, "custom_transporter", transporter)

	frappe.db.commit()
	return {"status": "success"}


@frappe.whitelist()
def bulk_edit_pick_lists(pick_lists, fieldname, value):
	import json
	if isinstance(pick_lists, str):
		pick_lists = json.loads(pick_lists)

	if not pick_lists or not isinstance(pick_lists, list):
		frappe.throw("No Pick Lists selected or invalid input format.")

	if fieldname not in ["custom_transporter", "custom_qc_attended_by", "custom_dispatch_date"]:
		frappe.throw("Unauthorized field modification.")

	for pl in pick_lists:
		if not frappe.has_permission("Pick List", "write", doc=pl):
			frappe.throw(frappe._("You are not permitted to edit Pick List {0}.").format(pl), frappe.PermissionError)
		frappe.db.set_value("Pick List", pl, fieldname, value)
		if fieldname == "custom_dispatch_date" and value:
			# A direct DB write fires no hook: carry the date to the order and its notes.
			from alpinos.dispatch_date_sync import from_pick_list

			from_pick_list(pl, value)

	frappe.db.commit()
	return {"status": "success"}


@frappe.whitelist()
def create_delivery_note_from_pick_list(pick_list_name):
	from erpnext.stock.doctype.pick_list.pick_list import create_delivery_note
	import json

	pick_list = frappe.get_doc("Pick List", pick_list_name)
	# The note is made with ignore_permissions, as before; only from a company the user works in.
	assert_company(pick_list, ptype="read")

	if pick_list.docstatus != 1:
		frappe.throw("Pick List must be submitted to create a Delivery Note.")

	# Every referenced Sales Order must be submitted, else the SO->DN mapper throws a cryptic error.
	unsubmitted_sos = []
	seen = set()
	for loc in pick_list.locations or []:
		so = loc.sales_order
		if not so or so in seen:
			continue
		seen.add(so)
		ds = frappe.db.get_value("Sales Order", so, "docstatus")
		if ds != 1:
			unsubmitted_sos.append((so, ds))
	if unsubmitted_sos:
		details = ", ".join(
			f"{so} (docstatus={ds if ds is not None else 'missing'})"
			for so, ds in unsubmitted_sos
		)
		frappe.throw(
			"Cannot create Delivery Note — the following Sales Orders are not "
			f"submitted: {details}. Submit or amend the Sales Order(s) first."
		)

	# Return an existing DN for this pick list instead of duplicating.
	existing_dn = frappe.db.get_value(
		"Delivery Note Item",
		{"against_pick_list": pick_list_name, "docstatus": ["<", 2]},
		"parent", order_by="name asc"
	)
	if existing_dn:
		return existing_dn

	# make_packing_list reads the standard batch_no; our picker batch is in custom_batch_code,
	# so resolve it to a real Batch and stamp batch_no on bundle-component rows first.
	for loc in pick_list.locations or []:
		if loc.get("product_bundle_item") and not loc.get("batch_no") and loc.get("custom_batch_code"):
			bn = _ensure_batch_exists(
				loc.item_code,
				loc.custom_batch_code,
				loc.get("custom_mfg_date"),
				loc.get("custom_expiry_date"),
			)
			if bn:
				frappe.db.set_value("Pick List Item", loc.name, "batch_no", bn, update_modified=False)
				loc.batch_no = bn

	# Suppress the default ERPNext msgprint during DN creation
	_original_msgprint = frappe.msgprint
	def _silent_msgprint(*args, **kwargs):
		if "raise_exception" in kwargs and kwargs["raise_exception"]:
			raise_exception = kwargs["raise_exception"]
			if isinstance(raise_exception, type) and issubclass(raise_exception, Exception):
				raise raise_exception(args[0] if args else "Validation Error")
			else:
				raise frappe.ValidationError(args[0] if args else "Validation Error")
	frappe.msgprint = _silent_msgprint

	# Monkeypatch frappe.get_doc to handle custom SO child tables mapping
	_original_get_doc = frappe.get_doc
	def _custom_get_doc(*args, **kwargs):
		doctype = None
		name = None
		if args:
			if isinstance(args[0], str):
				doctype = args[0]
				if len(args) > 1:
					name = args[1]
			elif isinstance(args[0], dict):
				doctype = args[0].get("doctype")
				name = args[0].get("name")
		
		if not doctype and kwargs:
			doctype = kwargs.get("doctype")
			name = kwargs.get("name")

		if doctype == "Sales Order Item" and name:
			if not frappe.db.exists("Sales Order Item", name):
				for custom_doctype in [
					"Sales Order Marketing Freebie",
					"Sales Order Scheme Item",
					"Sales Order Additional Units Item"
				]:
					if frappe.db.exists(custom_doctype, name):
						custom_doc = _original_get_doc(custom_doctype, name)
						# Masquerade custom table doc as a Sales Order Item
						custom_doc.doctype = "Sales Order Item"
						
						# Fetch missing item fields from Item master
						item_details = frappe.db.get_value(
							"Item",
							custom_doc.item_code,
							["item_group", "item_name", "brand", "description", "stock_uom"],
							as_dict=True,
						) or {}
						for key, val in item_details.items():
							if not getattr(custom_doc, key, None):
								setattr(custom_doc, key, val)

						if not getattr(custom_doc, "uom", None):
							custom_doc.uom = custom_doc.stock_uom or "Nos"
						if not getattr(custom_doc, "conversion_factor", None):
							custom_doc.conversion_factor = 1.0
						if not getattr(custom_doc, "stock_uom", None):
							custom_doc.stock_uom = custom_doc.uom
						if not getattr(custom_doc, "rate", None):
							custom_doc.rate = 0.0
						# These rows are free (freebies, scheme, additional units) and carry no
						# price of their own. Left as None, ERPNext fills price_list_rate from
						# the Item Price list and then re-prices the row from it, which invoiced
						# every free sample at list price on the Delivery Note. Pinned to 0, both
						# the fill and the re-pricing skip the row.
						if not getattr(custom_doc, "price_list_rate", None):
							custom_doc.price_list_rate = 0.0
						if not getattr(custom_doc, "base_price_list_rate", None):
							custom_doc.base_price_list_rate = 0.0
						if not getattr(custom_doc, "delivered_qty", None):
							custom_doc.delivered_qty = 0.0
						if not getattr(custom_doc, "delivered_by_supplier", None):
							custom_doc.delivered_by_supplier = 0
						return custom_doc
				return None
		return _original_get_doc(*args, **kwargs)

	# Monkeypatch frappe.get_all to fetch details for masqueraded Sales Order Items from custom tables
	_original_get_all = frappe.get_all
	def _custom_get_all(*args, **kwargs):
		doctype = args[0] if args else kwargs.get("doctype")
		filters = kwargs.get("filters")
		if doctype == "Sales Order Item" and filters and "name" in filters:
			name_filter = filters["name"]
			names_to_query = []
			if isinstance(name_filter, (list, tuple)):
				if len(name_filter) == 2 and name_filter[0] == "in" and isinstance(name_filter[1], (list, tuple)):
					names_to_query = list(name_filter[1])
				elif len(name_filter) == 2 and isinstance(name_filter[1], str):
					names_to_query = [name_filter[1]]
			elif isinstance(name_filter, str):
				names_to_query = [name_filter]

			results = _original_get_all(*args, **kwargs)
			found_names = {r.name if hasattr(r, "name") else r.get("name") for r in results}
			missing_names = [n for n in names_to_query if n not in found_names]

			if missing_names:
				fields = kwargs.get("fields") or ["name"]
				fields_list = fields if isinstance(fields, list) else [fields]
				custom_results = []
				for custom_doctype in [
					"Sales Order Marketing Freebie",
					"Sales Order Scheme Item",
					"Sales Order Additional Units Item"
				]:
					missing_in_custom = [n for n in missing_names if frappe.db.exists(custom_doctype, n)]
					if missing_in_custom:
						valid_fields = [f.fieldname for f in frappe.get_meta(custom_doctype).fields] + ["name", "parent"]
						query_fields = [f for f in fields_list if f in valid_fields]
						custom_records = _original_get_all(
							custom_doctype,
							filters={"name": ("in", missing_in_custom)},
							fields=query_fields
						)
						for r in custom_records:
							for f in fields_list:
								if f not in r:
									r[f] = 1.0 if f == "conversion_factor" else (0.0 if f in ["rate", "qty", "delivered_qty"] else None)
						custom_results.extend(custom_records)
				results.extend(custom_results)
			return results
		return _original_get_all(*args, **kwargs)

	frappe.get_doc = _custom_get_doc
	frappe.get_all = _custom_get_all

	# Patch create_dn_with_so / create_dn_wo_so to drop zero-qty rows before save.
	from erpnext.stock.doctype.pick_list import pick_list as _pl_module
	_orig_create_dn_with_so = _pl_module.create_dn_with_so
	_orig_create_dn_wo_so = _pl_module.create_dn_wo_so

	def _patched_create_dn_with_so(sales_dict, pl):
		delivery_note = None
		for customer in sales_dict:
			delivery_note = _pl_module.create_dn_from_so(pl, sales_dict[customer], None)
			if not delivery_note:
				continue
			delivery_note.items = [it for it in delivery_note.items if flt(it.qty) > 0]
			if not delivery_note.items:
				delivery_note = None
				continue
			_link_family_addresses_to_customer(delivery_note)
			delivery_note.flags.ignore_mandatory = True
			delivery_note.save()
		return delivery_note

	def _patched_create_dn_wo_so(pl, delivery_note=None):
		dn_local = _orig_create_dn_wo_so(pl, delivery_note)
		if dn_local:
			dn_local.items = [it for it in dn_local.items if flt(it.qty) > 0]
		return dn_local

	_pl_module.create_dn_with_so = _patched_create_dn_with_so
	_pl_module.create_dn_wo_so = _patched_create_dn_wo_so

	# ERPNext 16 makes the note through create_delivery_with_so / create_delivery_wo_so and
	# never calls the two functions above, so on v16 the family address was not linked ("Billing
	# Address does not belong to the <buyer>" for an order using a site's address) and zero-qty
	# rows were not dropped. The same two steps, on v16's functions.
	_orig_create_delivery_with_so = getattr(_pl_module, "create_delivery_with_so", None)
	_orig_create_delivery_wo_so = getattr(_pl_module, "create_delivery_wo_so", None)

	def _patched_create_delivery_with_so(sales_dict, pl, target):
		documents = []
		for key in sales_dict:
			document = _pl_module.create_delivery_from_so(pl, sales_dict[key], target)
			if not document:
				continue
			document.items = [it for it in document.items if flt(it.qty) > 0]
			if not document.items:
				continue
			_link_family_addresses_to_customer(document)
			document.flags.ignore_mandatory = True
			if target == "Sales Invoice":
				document.update_stock = 1
			document.save()
			documents.append(document)
		return documents

	def _patched_create_delivery_wo_so(pl, target, target_doc=None):
		document = _orig_create_delivery_wo_so(pl, target, target_doc)
		if document:
			document.items = [it for it in document.items if flt(it.qty) > 0]
		return document

	if _orig_create_delivery_with_so:
		_pl_module.create_delivery_with_so = _patched_create_delivery_with_so
	if _orig_create_delivery_wo_so:
		_pl_module.create_delivery_wo_so = _patched_create_delivery_wo_so

	try:
		dn = create_delivery_note(pick_list_name)

		if not dn:
			frappe.throw(
				"Could not create Delivery Note: no remaining quantity to deliver "
				"for this Pick List (all items appear to be already delivered)."
			)

		if isinstance(dn, str):
			dn = frappe.get_doc("Delivery Note", dn)

		dn.custom_sales_order_id = pick_list.custom_sales_order_id
		dn.custom_dn_so_customer_name = pick_list.custom_customer_name
		# Use the Pick List's dispatch date, not its order date.
		dn.custom_dispatch_date = (
			pick_list.custom_dispatch_date or pick_list.custom_order_date or frappe.utils.now_datetime()
		)
		dn.custom_delivery_date = pick_list.custom_order_date or frappe.utils.now_datetime()

		# Transporter: copy verbatim from Pick List.
		dn.custom_transporter_name = pick_list.custom_transporter or ""
		# Picklist PO No. lives in vehicle_no (re-labelled via Property Setter).
		dn.vehicle_no = pick_list.custom_po_no or ""

		# Copy custom_mfg_date / custom_expiry_date / custom_box from the Pick List rows (mapper drops them).
		pl_rows_by_name = {row.name: row for row in (pick_list.locations or [])}
		for dn_item in dn.items:
			pl_row = pl_rows_by_name.get(dn_item.get("pick_list_item"))
			if not pl_row:
				continue
			if not dn_item.get("custom_mfg_date") and pl_row.get("custom_mfg_date"):
				dn_item.custom_mfg_date = pl_row.custom_mfg_date
			if not dn_item.get("custom_expiry_date") and pl_row.get("custom_expiry_date"):
				dn_item.custom_expiry_date = pl_row.custom_expiry_date
			if not dn_item.get("custom_box") and pl_row.get("custom_box"):
				dn_item.custom_box = pl_row.custom_box
			# Mirror the free-text batch code onto DN Item unconditionally.
			if pl_row.get("custom_batch_code") and not dn_item.get("custom_batch_code"):
				dn_item.custom_batch_code = pl_row.custom_batch_code
			# Standard batch_no link only when the Item is batched.
			if not dn_item.get("batch_no") and pl_row.get("custom_batch_code"):
				bn = _ensure_batch_exists(
					dn_item.item_code,
					pl_row.custom_batch_code,
					pl_row.get("custom_mfg_date"),
					pl_row.get("custom_expiry_date"),
				)
				if bn:
					dn_item.batch_no = bn

		# Dispatch From: fixed company address (per spec).
		if not dn.get("custom_dispatch_from"):
			dn.custom_dispatch_from = DEFAULT_DN_DISPATCH_FROM

		if not (dn.get("custom_dispatch_to") or []):
			dispatch_to = _format_address_text(dn.get("shipping_address_name"))
			if not dispatch_to:
				# E-com orders keep the address as free text on the SO; fall back to it.
				so_name = dn.get("custom_sales_order_id")
				if so_name:
					addr = frappe.db.get_value(
						"Sales Order", so_name,
						["custom_shipping_address_text", "custom_billing_address_text"],
						as_dict=True,
					) or {}
					dispatch_to = (addr.get("custom_shipping_address_text")
						or addr.get("custom_billing_address_text") or "").strip()
			if dispatch_to:
				dn.append("custom_dispatch_to", {"dispatch_to_address": dispatch_to})

		dn.flags.ignore_mandatory = True
		# still part of making the note: checked as a creation, not as an edit of a locked note
		dn.flags.order_request_creating = True
		dn.save(ignore_permissions=True)
		frappe.db.commit()
	finally:
		frappe.msgprint = _original_msgprint
		frappe.get_doc = _original_get_doc
		frappe.get_all = _original_get_all
		_pl_module.create_dn_with_so = _orig_create_dn_with_so
		_pl_module.create_dn_wo_so = _orig_create_dn_wo_so
		if _orig_create_delivery_with_so:
			_pl_module.create_delivery_with_so = _orig_create_delivery_with_so
		if _orig_create_delivery_wo_so:
			_pl_module.create_delivery_wo_so = _orig_create_delivery_wo_so

	return dn.name



@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def warehouse_user_query(doctype, txt, searchfield, start, page_len, filters):
	"""Link query for Pick List 'Assigned To': enabled PL User / PL Manager users.

	With company-wise roles: holders in the Pick List's company (filters.company), else in
	the companies in view.
	"""
	txt = txt or ""
	roles = ["PL User", "PL Manager"]
	companies = scope_companies()
	holders = None
	if companies is not None:
		company = (filters or {}).get("company") if isinstance(filters, dict) else None
		if company:
			companies = [company] if company in companies else []
		holders = set()
		for c in companies:
			holders.update(users_with_roles(roles, c))
		if not holders:
			return []
	return frappe.db.sql(
		"""
		SELECT DISTINCT u.name, u.full_name
		FROM `tabUser` u
		INNER JOIN `tabHas Role` r ON r.parent = u.name AND r.role IN (%(role1)s, %(role2)s)
		WHERE IFNULL(u.enabled, 0) = 1
			AND u.name NOT IN ('Administrator', 'Guest')
			AND (u.name LIKE %(txt)s OR IFNULL(u.full_name, '') LIKE %(txt)s)
			{users}
		ORDER BY u.full_name ASC
		LIMIT %(page_len)s OFFSET %(start)s
		""".format(users="AND u.name IN %(users)s" if holders is not None else ""),
		{
			"role1": "PL User",
			"role2": "PL Manager",
			"txt": f"%{txt}%",
			"start": int(start or 0),
			"page_len": int(page_len or 20),
			"users": tuple(holders or ()),
		},
	)


# --------------------------------------------------------------------- Changes(HP) #109


def _restorable(doc):
	return [r for r in doc.get("custom_removed_items") or [] if not frappe.utils.cint(r.get("restored"))]


@frappe.whitelist()
def get_restorable_rows(pick_list):
	"""Removed rows of a Draft Pick List that can still be put back, with their MRP."""
	doc = frappe.get_doc("Pick List", pick_list)
	doc.check_permission("read")
	if doc.docstatus != 0:
		return []
	mapping = _so_mapping(doc)
	out = []
	for r in _restorable(doc):
		m = _mapping_row(mapping, r)
		out.append({
			"name": r.name,
			"item_code": r.item_code,
			"item_name": r.item_name,
			"mrp": flt(r.get("mrp")) or flt((m or {}).get("order_mrp")),
			"removed_qty": flt(r.removed_qty),
			"removed_box": flt(r.removed_box),
			"reason": r.reason,
		})
	return out


def _so_mapping(doc):
	from alpinos.sales_order_api import get_pick_list_mapping_data

	if not doc.get("custom_sales_order_id"):
		frappe.throw(_("This Pick List has no Sales Order to restore rows from."))
	return get_pick_list_mapping_data(doc.custom_sales_order_id).locations or []


def _mapping_row(mapping, removed):
	"""The Sales Order line a removed row came from: its line if recorded, else its SKU."""
	if removed.get("sales_order_item"):
		row = next((m for m in mapping if m.get("sales_order_item") == removed.sales_order_item), None)
		if row:
			return row
	same = [m for m in mapping if m.get("item_code") == removed.item_code]
	if removed.get("source_table"):
		same = [m for m in same if m.get("custom_source_table") == removed.source_table] or same
	return same[0] if same else None


@frappe.whitelist()
def restore_pick_list_rows(pick_list, removed_rows):
	"""Put removed rows back on a Draft Pick List (Changes(HP) #109).

	Each row goes back on its own Sales Order line, with that line's SKU, warehouse, MRP and
	source table. The quantity is what was removed, but never more than the line still needs
	on this Pick List: a line already on it gets the quantity added (no second row) up to the
	ordered quantity. The Pick List then saves through its usual checks, so batches must match
	the line's MRP and the stock must be there, or nothing is restored.
	"""
	removed_rows = frappe.parse_json(removed_rows) if isinstance(removed_rows, str) else (removed_rows or [])
	doc = frappe.get_doc("Pick List", pick_list)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("Rows can be restored only while the Pick List is a Draft."))
	mapping = _so_mapping(doc)
	wanted = set(removed_rows or [])
	done, skipped = [], []
	for r in _restorable(doc):
		if r.name not in wanted:
			continue
		m = _mapping_row(mapping, r)
		if not m:
			skipped.append(_("{0}: no longer on Sales Order {1}").format(r.item_code, doc.custom_sales_order_id))
			continue
		line = m.get("sales_order_item")
		on_list = [
			loc for loc in doc.locations
			if (loc.get("sales_order_item") == line if line else loc.item_code == r.item_code)
			and (loc.get("custom_source_table") or "Items") == (m.get("custom_source_table") or "Items")
		]
		ordered = flt(m.get("custom_ordered_qty") or m.get("qty"))
		room = ordered - sum(flt(loc.qty) for loc in on_list)
		qty = min(flt(r.removed_qty), room)
		if qty <= 0:
			skipped.append(_("{0}: the Sales Order quantity is already on the Pick List").format(r.item_code))
			continue
		factor = flt(get_box_conversion_factor(r.item_code)) or 0
		if on_list:
			target = on_list[0]
			target.qty = flt(target.qty) + qty
			target.stock_qty = flt(target.qty) * flt(target.get("conversion_factor") or 1)
			if factor:
				target.custom_box = flt(target.qty) / factor
		else:
			doc.append("locations", {
				"item_code": m.get("item_code"),
				"warehouse": m.get("warehouse"),
				"qty": qty,
				"stock_qty": qty,
				"conversion_factor": 1,
				"custom_box": (qty / factor) if factor else flt(r.removed_box),
				"custom_ordered_qty": ordered,
				"custom_source_table": m.get("custom_source_table") or "Items",
				"custom_bundle_parent": m.get("custom_bundle_parent") or None,
				"custom_weight_per_box": m.get("custom_weight_per_box"),
				"sales_order": doc.custom_sales_order_id,
				"sales_order_item": line,
				"custom_batch_code": r.get("batch_no") or None,
			})
		r.restored = 1
		r.restored_by = frappe.session.user
		r.restored_on = now_datetime()
		done.append(f"{r.item_code} x {flt(qty)}")
	if done:
		doc.flags.ignore_mandatory = True
		doc.save()
	return {"restored": done, "skipped": skipped}
