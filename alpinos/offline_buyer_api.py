"""Python API for the Offline Buyer Catalog page."""

import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from alpinos.company_scope.helpers import (
	company_sql,
	scope_companies,
	tagged_condition,
	tagged_names,
	users_with_roles,
)

ALLOWED_OFFLINE_BUYER_ITEM_GROUPS = [
	"Super Vital",
	"SuperOne",
	"Vinegar",
	"Peanut Crackers",
	"Cornflakes",
	"Protein",
	"Peanut Butter",
	"Oats",
	"Muesli",
	"Bar",
]


@frappe.whitelist()
def get_all_records():
	"""Return all Buyer Items records for the list view (incl. Buyer Master context)."""
	records = frappe.db.sql(
		"""
		SELECT
			obi.name,
			obi.title,
			obi.buyer,
			IFNULL(bcust.customer_name, '') AS buyer_customer_name,
			obi.modified,
			(
				SELECT COUNT(obil.name)
				FROM `tabBuyer Item` obil
				WHERE obil.parent = obi.name
			) AS item_count,
			obm.name AS offline_buyer_master,
			(
				SELECT oba.site_name
				FROM `tabBuyer Address` oba
				WHERE oba.parent = obm.name AND oba.parenttype = 'Buyer Master'
				ORDER BY oba.is_primary DESC, oba.idx ASC
				LIMIT 1
			) AS site_name,
			obm.customer,
			obm.customer_business_name,
			obm.customer_type,
			obm.level,
			obm.payment_term,
			obm.payment_term_days,
			obm.party_owner
		FROM `tabBuyer Items` obi
		LEFT JOIN `tabCustomer` bcust ON bcust.name = obi.buyer
		LEFT JOIN `tabBuyer Master` obm ON obm.customer = obi.buyer
		WHERE 1 = 1 {scope}
		ORDER BY obi.modified DESC
		""".format(scope=tagged_condition("Customer", "bcust")),
		as_dict=True,
	)
	return records


@frappe.whitelist()
def get_buyer_items(record_name):
	"""Active variant items for the catalog grid, merged with saved rows and Buyer Master margins."""
	# All active, saleable variant items from Item master
	items = frappe.get_all(
		"Item",
		filters={
			"disabled": 0,
			"is_sales_item": 1,
		},
		# sellable = variants OR bundles; bundles have empty variant_of, templates fall out
		or_filters=[["variant_of", "!=", ""], ["custom_is_bundle", "=", 1]],
		fields=["name", "item_name", "item_group", "valuation_rate", "variant_of"],
		order_by="item_group, item_name",
	)
	usable = set(tagged_names("Item", [i.name for i in items]))
	items = [i for i in items if i.name in usable]

	saved: dict = {}
	buyer = None
	if frappe.db.exists("Buyer Items", record_name):
		doc = frappe.get_doc("Buyer Items", record_name)
		buyer = doc.buyer
		if buyer and not tagged_names("Customer", [buyer]):
			frappe.throw(_("{0} is not a customer of your company.").format(buyer), frappe.PermissionError)
		for row in doc.get("items") or []:
			if row.item_code:
				saved.setdefault(row.item_code, []).append(row)

	obm_margin_by_sku: dict = {}
	if buyer:
		obm_name = frappe.db.get_value("Buyer Master", {"customer": buyer}, "name")
		if obm_name:
			for r in frappe.get_all(
				"Buyer Margin",
				filters={"parent": obm_name, "parenttype": "Buyer Master"},
				fields=["sku", "margin_percent"],
			):
				if r.sku:
					obm_margin_by_sku[r.sku] = flt(r.margin_percent)

	# Restrict grid to master SKUs (+ saved lines) when the master defines at least one margin row
	allowed_skus = None
	if obm_margin_by_sku:
		allowed_skus = set(obm_margin_by_sku.keys()) | set(saved.keys())

	from alpinos import item_mrp as IM

	def grid_row(item, row, mrp, margin_pct, **extra):
		return dict(
			{
				"item_code": item.name,
				"item_name": item.item_name,
				"item_group": item.item_group or "",
				"mrp": mrp,
				"margin_percent": margin_pct,
				"selling_rate": flt(mrp * (1 - margin_pct / 100), 2) if mrp else 0,
				"selected": bool(row),
				"row_key": item.name,
			},
			**extra,
		)

	result = []
	for item in items:
		if allowed_skus is not None and item.name not in allowed_skus:
			continue
		rows = saved.get(item.name) or []
		info = IM.applicable(item.name)
		if not info.tracked:
			# Not in the Item MRP table yet: one row per SKU, MRP typed (as before).
			row = rows[0] if rows else None
			mrp = flt(row.mrp if row else item.valuation_rate)
			margin_pct = flt(row.margin_percent) if row else flt(obm_margin_by_sku.get(item.name, 0))
			result.append(grid_row(item, row, mrp, margin_pct))
			continue
		# Multiple MRP FRD 3: one row per SKU + MRP, the MRP fixed from the Item MRP table. A
		# saved row at an MRP no longer applicable stays listed so its price is kept (3.3).
		by_mrp = {IM.q(r.mrp): r for r in rows}
		for mrp in list(info.mrps) + [m for m in by_mrp if m not in info.mrps]:
			row = by_mrp.get(mrp)
			margin_pct = flt(row.margin_percent) if row else (0 if info.multiple else flt(obm_margin_by_sku.get(item.name, 0)))
			result.append(grid_row(
				item, row, mrp, margin_pct,
				row_key=f"{item.name}::{mrp:.2f}", mrp_fixed=1, multiple=int(info.multiple),
				mrp_active=int(mrp in info.mrps),
			))

	return result


@frappe.whitelist()
def save_buyer_items(record_name, items):
	"""Save selected items back to the specified Buyer Items record."""
	if isinstance(items, str):
		items = json.loads(items)

	if not frappe.db.exists("Buyer Items", record_name):
		frappe.throw(f"Record {record_name} not found")

	from alpinos import item_mrp as IM

	doc = frappe.get_doc("Buyer Items", record_name)
	before = {(r.item_code, IM.q(r.mrp)) for r in doc.get("items") or [] if r.item_code}
	doc.set("items", [])

	seen = set()
	for item in items:
		if not item.get("selected"):
			continue
		mrp = flt(item.get("mrp", 0))
		margin_pct = flt(item.get("margin_percent", 0))
		# Multiple MRP FRD 3.4: one row per Buyer + SKU + MRP, and only an MRP from the Item MRP
		# table (a row already saved at a retired MRP is kept as it is).
		info = IM.applicable(item["item_code"])
		key = (item["item_code"], IM.q(mrp)) if info.tracked else (item["item_code"], None)
		if key in seen:
			frappe.throw(
				_("SKU {0} at MRP {1} is in the catalogue twice.").format(item["item_code"], IM.money(mrp))
				if info.tracked else _("SKU {0} is in the catalogue twice.").format(item["item_code"])
			)
		seen.add(key)
		if info.tracked and IM.q(mrp) not in info.mrps and (item["item_code"], IM.q(mrp)) not in before:
			frappe.throw(
				_("MRP {0} is not an applicable MRP for SKU {1}. Applicable MRPs: {2}.").format(
					IM.money(mrp), item["item_code"], ", ".join(IM.money(m) for m in info.mrps) or _("none")
				)
			)
		selling_rate = flt(mrp * (1 - margin_pct / 100), 2) if mrp else 0

		doc.append(
			"items",
			{
				"item_code": item["item_code"],
				"item_name": item.get("item_name", ""),
				"item_group": item.get("item_group", ""),
				"mrp": mrp,
				"margin_percent": margin_pct,
				"selling_rate": selling_rate,
			},
		)

	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return {"saved": len(doc.items)}


@frappe.whitelist()
def create_record(title, buyer=None, offline_buyer_master=None, description=None):
	"""Create a new Buyer Items record and return its name."""
	cust = None
	if offline_buyer_master:
		cust = frappe.db.get_value("Buyer Master", offline_buyer_master, "customer")
		if not cust:
			# Customer not yet linked — auto-save OBM to trigger customer creation
			obm_doc = frappe.get_doc("Buyer Master", offline_buyer_master)
			obm_doc.flags.ignore_mandatory = True  # legacy rows may lack Channel
			obm_doc.save(ignore_permissions=True)
			frappe.db.commit()
			cust = obm_doc.customer
		if not cust:
			frappe.throw(
				_("Could not auto-create a Customer for Buyer Master {0}. Please open the record and save it manually.").format(
					frappe.bold(offline_buyer_master)
				)
			)
	elif buyer:
		cust = buyer
	if not cust:
		frappe.throw(_("Choose an Buyer Master (or Customer) for this catalog."))

	if not offline_buyer_master and not frappe.db.exists("Buyer Master", {"customer": cust}):
		frappe.throw(_("The selected Customer must have an Buyer Master."))

	doc = frappe.new_doc("Buyer Items")
	doc.title = title
	doc.buyer = cust
	if description:
		doc.description = description
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	return doc.name


@frappe.whitelist()
def catalog_for_buyer(buyer_master):
	"""Changes(HP) #136: "Set Up Buyer Catalog" on a Buyer Master opens that buyer's Buyer Catalog.

	The buyer's existing catalog (Buyer Items of its Customer) is opened, or one is created and
	linked to it ("<Customer Name> Catalogue"); the buyer details come with the record. When the
	catalog has no items yet and no Sales Order exists for the buyer, the SKUs (and MRPs) of the
	buyer's first Quotation are returned to be preselected: the user only enters Flat Discount %.
	A Sales Officer is refused by the Buyer Items validate (catalog_gate) as on the page."""
	# company-scope: n/a (one Buyer Master's catalog; Buyer Items checks the Customer's company)
	frappe.has_permission("Buyer Master", "read", buyer_master, throw=True)
	bm = frappe.db.get_value("Buyer Master", buyer_master, ["name", "customer", "customer_business_name"], as_dict=True)
	if not bm:
		frappe.throw(_("Buyer Master {0} not found.").format(buyer_master))
	name = frappe.db.get_value("Buyer Items", {"buyer": bm.customer}, "name", order_by="creation asc") if bm.customer else None
	created = 0
	if not name:
		title = "{0} Catalogue".format((bm.customer_business_name or bm.customer or bm.name).strip())
		name = create_record(title, offline_buyer_master=bm.name)
		created = 1
		bm.customer = frappe.db.get_value("Buyer Master", bm.name, "customer")

	preselect, quotation = [], None
	has_items = frappe.db.count("Buyer Item", {"parent": name, "parenttype": "Buyer Items"})
	has_order = bm.customer and frappe.db.exists("Sales Order", {"customer": bm.customer, "docstatus": ("<", 2)})
	if not has_items and not has_order:
		first = frappe.get_all(
			"Quotation",
			filters={"quotation_to": "Buyer Master", "party_name": bm.name, "docstatus": ("<", 2)},
			or_filters=[["custom_quotation_status", "is", "not set"], ["custom_quotation_status", "!=", "Cancelled"]],
			fields=["name"],
			order_by="creation asc",
			limit=1,
		)
		if first:
			quotation = first[0].name
			seen = set()
			for r in frappe.get_all(
				"Quotation Item",
				filters={"parent": quotation, "parenttype": "Quotation"},
				fields=["item_code", "custom_mrp"],
				order_by="idx asc",
			):
				key = (r.item_code, round(flt(r.custom_mrp), 2))
				if r.item_code and key not in seen:
					seen.add(key)
					preselect.append({"item_code": r.item_code, "mrp": flt(r.custom_mrp)})
	return {"name": name, "created": created, "quotation": quotation, "preselect": preselect}


@frappe.whitelist()
def get_parent_group_filter_data(item_groups):
	"""Return parent Item Groups and each parent's descendant group names."""
	# company-scope: n/a (reads only the GLOBAL Item Group tree)
	if isinstance(item_groups, str):
		item_groups = json.loads(item_groups)
	item_groups = list({g for g in item_groups if g})
	if not item_groups:
		return {"parents": [], "descendants_map": {}}

	leaf_rows = frappe.db.sql(
		"""
		SELECT name, lft, rgt FROM `tabItem Group`
		WHERE name IN %s
		""",
		(item_groups,),
		as_dict=True,
	)
	if not leaf_rows:
		return {"parents": [], "descendants_map": {}}

	meta = frappe.get_meta("Item Group")
	has_is_group = meta.has_field("is_group")

	ancestors = set()
	for row in leaf_rows:
		if has_is_group:
			names = frappe.db.sql(
				"""
				SELECT name FROM `tabItem Group`
				WHERE lft <= %(lft)s AND rgt >= %(rgt)s AND IFNULL(`is_group`, 0) = 1
				""",
				{"lft": row.lft, "rgt": row.rgt},
				pluck="name",
			)
		else:
			names = frappe.db.sql(
				"""
				SELECT ig.name FROM `tabItem Group` ig
				INNER JOIN `tabItem Group` leaf ON leaf.name = %(leaf)s
				WHERE ig.lft <= leaf.lft AND ig.rgt >= leaf.rgt AND ig.name != leaf.name
				""",
				{"leaf": row.name},
				pluck="name",
			)
		ancestors.update(names)

	parents = sorted(ancestors)
	descendants_map = {}
	for name in parents:
		root = frappe.db.get_value("Item Group", name, ["lft", "rgt"], as_dict=True)
		if not root:
			continue
		descendants_map[name] = frappe.get_all(
			"Item Group",
			filters={"lft": [">=", root.lft], "rgt": ["<=", root.rgt]},
			pluck="name",
		)

	return {"parents": parents, "descendants_map": descendants_map}


@frappe.whitelist()
def get_allowed_item_groups():
	"""Return the fixed list of item groups allowed in Buyer Margin."""
	return ALLOWED_OFFLINE_BUYER_ITEM_GROUPS


@frappe.whitelist()
def get_variant_items_for_group(item_group):
	"""Return variant items for selected group and all descendant groups."""
	if not item_group:
		return []

	if item_group not in ALLOWED_OFFLINE_BUYER_ITEM_GROUPS:
		frappe.throw(f"Item Group '{item_group}' is not allowed for Buyer Margin")

	root = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	if not root:
		return []

	group_names = frappe.get_all(
		"Item Group",
		filters={
			"lft": [">=", root.lft],
			"rgt": ["<=", root.rgt],
		},
		pluck="name",
	)
	if not group_names:
		return []

	items = frappe.get_all(
		"Item",
		filters={
			"disabled": 0,
			"item_group": ["in", group_names],
		},
		# Variants OR bundles (bundles have an empty variant_of); templates fall out.
		or_filters=[["variant_of", "!=", ""], ["custom_is_bundle", "=", 1]],
		fields=["name", "item_name", "item_group", "variant_of"],
		order_by="item_group asc, item_name asc",
		limit_page_length=2000,
	)
	usable = set(tagged_names("Item", [i.name for i in items]))
	return [i for i in items if i.name in usable]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def sellable_item_link_query(doctype, txt, searchfield, start, page_len, filters):
	"""Link-field query for SO/Quotation/Opportunity items: variants plus bundle SKUs."""
	like = "%{0}%".format(txt or "")
	params = {"txt": like, "start": int(start or 0), "page_len": int(page_len or 20)}

	# optional customer-type gate: no restriction = all allowed, else the type or its channel must be granted
	ct_clause = ""
	customer_type = (filters or {}).get("customer_type") if filters else None
	if customer_type:
		params["ct"] = customer_type
		params["chan"] = frappe.db.get_value("Alpino Customer Type", customer_type, "channel")
		ct_clause = """
			AND (
				(
					NOT EXISTS (SELECT 1 FROM `tabItem Allowed Customer Type` t WHERE t.parent = i.name)
					AND NOT EXISTS (SELECT 1 FROM `tabItem Allowed Channel` c WHERE c.parent = i.name)
				)
				OR EXISTS (SELECT 1 FROM `tabItem Allowed Customer Type` t WHERE t.parent = i.name AND t.customer_type = %(ct)s)
				OR EXISTS (SELECT 1 FROM `tabItem Allowed Channel` c WHERE c.parent = i.name AND c.channel = %(chan)s)
			)
		"""

	return frappe.db.sql(
		f"""
		SELECT i.name, i.item_name, i.item_group
		FROM `tabItem` i
		WHERE i.disabled = 0
			AND i.is_sales_item = 1
			AND i.has_variants = 0
			AND (IFNULL(i.variant_of, '') != '' OR IFNULL(i.custom_is_bundle, 0) = 1)
			AND (i.name LIKE %(txt)s OR i.item_name LIKE %(txt)s)
			{ct_clause}
			{tagged_condition("Item", "i")}
		ORDER BY i.name
		LIMIT %(start)s, %(page_len)s
		""",
		params,
	)


@frappe.whitelist()
def get_item_channel_tree():
	"""Channels with their Alpino Customer Types (for the Item 'Allowed Customer Types' widget).
	A trailing group with channel='' holds customer types that have no channel assigned."""
	# company-scope: n/a (reads only GLOBAL masters: Channel, Alpino Customer Type)
	channels = frappe.get_all("Channel", pluck="name", order_by="name")
	types = frappe.get_all("Alpino Customer Type", fields=["name", "channel"], order_by="name")
	by_channel = {}
	for t in types:
		by_channel.setdefault(t.channel or "", []).append(t.name)
	tree = [{"channel": ch, "types": by_channel.get(ch, [])} for ch in channels]
	if by_channel.get(""):
		tree.append({"channel": "", "types": by_channel[""]})
	return tree


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def party_owner_user_query(doctype, txt, searchfield, start, page_len, filters):
	"""Party Owner: only enabled Users tied to Sales Person (via Employee), or Sales roles as fallback."""
	doctype = "User"
	txt = txt or ""

	if frappe.db.exists("DocType", "Sales Person") and frappe.db.exists("DocType", "Employee"):
		# Sales people of the companies in view (their Employee's company)
		rows = frappe.db.sql(
			"""
			SELECT DISTINCT u.name, u.full_name
			FROM `tabUser` u
			INNER JOIN `tabEmployee` e ON e.user_id = u.name AND IFNULL(e.status, 'Active') = 'Active'
			INNER JOIN `tabSales Person` sp ON sp.employee = e.name
				AND IFNULL(sp.enabled, 1) = 1
				AND IFNULL(sp.is_group, 0) = 0
			WHERE IFNULL(u.enabled, 0) = 1
				AND IFNULL(u.user_type, 'System User') = 'System User'
				AND (u.name LIKE %(txt)s OR IFNULL(u.full_name, '') LIKE %(txt)s)
				{scope}
			ORDER BY u.full_name ASC
			LIMIT %(page_len)s OFFSET %(start)s
			""".format(scope=company_sql("Employee", "e")),
			{"txt": f"%{txt}%", "start": int(start), "page_len": int(page_len)},
		)
		if rows:
			return rows

	holders = _role_holders(("Sales User", "Sales Manager"))
	if holders is not None and not holders:
		return []
	return frappe.db.sql(
		"""
		SELECT DISTINCT u.name, u.full_name
		FROM `tabUser` u
		INNER JOIN `tabHas Role` hr ON hr.parent = u.name AND hr.parenttype = 'User'
	WHERE hr.role IN ('Sales User', 'Sales Manager')
		AND IFNULL(u.enabled, 0) = 1
		AND (u.name LIKE %(txt)s OR IFNULL(u.full_name, '') LIKE %(txt)s)
		{users}
	ORDER BY u.full_name ASC
	LIMIT %(page_len)s OFFSET %(start)s
	""".format(users="AND u.name IN %(users)s" if holders is not None else ""),
	{"txt": f"%{txt}%", "start": int(start), "page_len": int(page_len), "users": tuple(holders or ())},
)


def _role_holders(roles):
	"""Users holding `roles` in a company in view (company-wise roles); None = anyone."""
	companies = scope_companies()
	if companies is None:
		return None
	users = set()
	for company in companies:
		users.update(users_with_roles(list(roles), company))
	return users


# Changes(HP) #75: Employee Name (poc_employee) and its picker are gone; Sales Officer(s),
# Primary POC(s) and Secondary POC are the only employee-responsibility fields.


@frappe.whitelist()
def get_offline_buyer_master_details(obm_name):
	"""Return all editable fields of an Buyer Master for the catalog edit dialog."""
	doc = frappe.get_doc("Buyer Master", obm_name)
	return {
		"customer_business_name": doc.customer_business_name,
		"level": doc.level or "",
		"customer_type": doc.customer_type or "",
		"gst_type": doc.gst_type or "",
		"gst_no": doc.gst_no or "",
		"pan_no": doc.pan_no or "",
		"payment_term": doc.payment_term or "",
		"payment_term_days": doc.payment_term_days,
		"email": doc.email or "",
		"contact_no": doc.contact_no or "",
		"alternate_no": doc.alternate_no or "",
		"contact_person": doc.contact_person or "",
		"shipping_same_as_profile": int(doc.shipping_same_as_profile or 0),
		"is_parent": int(doc.is_parent or 0),
		"parent_buyer": doc.parent_buyer or "",
		"addresses": [
			{
				"site_name": r.get("site_name") or "",
				"address_label": r.get("address_label") or "",
				"address_line": r.address_line or "",
				"pincode": r.pincode or "",
				"country": r.country or "",
				"state": r.state or "",
				"city": r.city or "",
				"area": r.area or "",
				"sub_area": r.get("sub_area") or "",
				"is_primary": int(r.get("is_primary") or 0),
				"is_shipping": int(r.get("is_shipping") or 0),
			}
			for r in (doc.addresses or [])
		],
	}


@frappe.whitelist()
def update_offline_buyer_master(obm_name, updates, addresses):
	"""Save scalar fields and the full addresses child table for an Buyer Master."""
	import json as _json

	if isinstance(updates, str):
		updates = _json.loads(updates)
	if isinstance(addresses, str):
		addresses = _json.loads(addresses)

	doc = frappe.get_doc("Buyer Master", obm_name)

	editable = [
		"customer_business_name", "customer_type", "level", "gst_type",
		"gst_no", "pan_no", "payment_term", "payment_term_days",
		"email", "contact_no", "alternate_no", "contact_person",
		"shipping_same_as_profile", "is_parent", "parent_buyer",
		"combine_product_bundles",
	]
	for f in editable:
		if f in updates:
			doc.set(f, updates[f])

	# Replace entire addresses child table
	doc.addresses = []
	for addr in addresses:
		doc.append("addresses", {
			"site_name": addr.get("site_name") or "",
			"address_label": addr.get("address_label") or "",
			"address_line": addr.get("address_line") or "",
			"pincode": addr.get("pincode") or "",
			"country": addr.get("country") or "",
			"state": addr.get("state") or "",
			"city": addr.get("city") or "",
			"area": addr.get("area") or "",
			"sub_area": addr.get("sub_area") or "",
			"is_primary": int(addr.get("is_primary") or 0),
			"is_shipping": int(addr.get("is_shipping") or 0),
		})

	doc.flags.ignore_mandatory = True  # legacy rows may lack Channel; this API only edits addresses
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return doc.customer_business_name


@frappe.whitelist()
def quick_create_offline_buyer(
	business_name,
	customer_type,
	gst_type,
	payment_term,
	email,
	contact_no,
	contact_person,
	address_line,
	pincode,
	country,
	state,
	city,
	area=None,
	site_name=None,
	level=None,
	is_parent=0,
	parent_buyer=None,
	gst_no=None,
	pan_no=None,
	combine_product_bundles=1,
	channel=None,
	appointment_required=0,
	grn_available=0,
	partial_order_allowed=0,
	gst_exclusive_buyer=0,
):
	"""Create a minimal Buyer Master from the Catalog quick-create dialog."""
	# parent hierarchy: use parent_buyer if given, else find or create a parent by business name

	actual_parent = parent_buyer
	biz_name_stripped = (business_name or "").strip()

	if not actual_parent and biz_name_stripped:
		actual_parent = frappe.db.get_value(
			"Buyer Master",
			{"customer_business_name": biz_name_stripped, "is_parent": 1},
			"name", order_by="name asc"
		)

		if not actual_parent:
			# create a parent record (no address rows; the child holds the real address)
			parent_obm = frappe.new_doc("Buyer Master")
			parent_obm.customer_business_name = biz_name_stripped
			parent_obm.is_parent = 1
			parent_obm.customer_type = customer_type
			parent_obm.channel = channel or ""
			parent_obm.level = level or ""
			parent_obm.gst_type = gst_type
			parent_obm.payment_term = payment_term
			parent_obm.email = email
			parent_obm.contact_no = contact_no
			parent_obm.contact_person = contact_person
			parent_obm.combine_product_bundles = combine_product_bundles
			parent_obm.insert(ignore_permissions=True)
			actual_parent = parent_obm.name

	obm = frappe.new_doc("Buyer Master")
	obm.customer_business_name = biz_name_stripped
	obm.customer_type = customer_type
	obm.channel = channel or ""
	obm.appointment_required = frappe.utils.cint(appointment_required)
	obm.grn_available = frappe.utils.cint(grn_available)
	obm.partial_order_allowed = frappe.utils.cint(partial_order_allowed)
	obm.gst_exclusive_buyer = frappe.utils.cint(gst_exclusive_buyer)
	obm.level = level or ""
	obm.gst_type = gst_type
	# GST No (Registered) / PAN No (Unregistered) distinguish the child Customer name.
	if gst_type == "Registered Business":
		obm.gst_no = (gst_no or "").strip()
	elif gst_type == "Unregistered Business":
		obm.pan_no = (pan_no or "").strip()
	obm.payment_term = payment_term
	obm.email = email
	obm.contact_no = contact_no
	obm.contact_person = contact_person
	obm.combine_product_bundles = combine_product_bundles
	obm.is_parent = 0
	obm.parent_buyer = actual_parent or ""

	obm.append(
		"addresses",
		{
			"is_primary": 1,
			"site_name": (site_name or "").strip(),
			"address_line": address_line,
			"pincode": pincode,
			"country": country,
			"state": state,
			"city": city,
			"area": area,
		},
	)
	obm.insert(ignore_permissions=True)
	# Ensure the customer link is persisted
	if obm.customer:
		frappe.db.set_value("Buyer Master", obm.name, "customer", obm.customer, update_modified=False)
	frappe.db.commit()
	return obm.name


@frappe.whitelist()
def seed_customer_types():
	"""Seed the Alpino Customer Type master with default values and expiry thresholds."""
	# (name, min_expiry_days). None = leave blank, no expiry validation for that type.
	types = [
		("GENERAL TRADE", 30),
		("HORECA TRADE", 30),
		("INSTITUTIONAL TRADE", 30),
		("MODERN TRADE", 30),
		("NUTRITIONAL TRADE", 30),
		("OTHERS", None),
		("Amazon", 190),
		("Flipkart", 190),
		("Reliance", 190),
		("BigBasket", 190),
		("Swiggy", 190),
		("Zepto", 190),
		("Other E-commerce", 190),
	]
	for name, min_days in types:
		if not frappe.db.exists("Alpino Customer Type", name):
			doc = frappe.get_doc(
				{
					"doctype": "Alpino Customer Type",
					"customer_type": name,
					"name": name,
					"min_expiry_days": min_days,
				}
			)
			doc.insert(ignore_permissions=True)
		elif min_days is not None:
			frappe.db.set_value(
				"Alpino Customer Type", name, "min_expiry_days", min_days
			)
	frappe.db.commit()
	return "Seeded"
