import re

import frappe

from alpinos.tally_pl_name import set_tally_fields
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import getseries
from frappe.utils import cint, cstr, getdate, nowdate

# Buyer IDs read OBM-<financial year>-<number>, e.g. OBM-2627-01027 (Changes(HP) #40), like
# the Sales Order's SOR-2627-. The number is ONE running counter across financial years,
# carried on from the OBM-YYYY- IDs before it; existing IDs are not renamed.
BUYER_ID_PREFIX = "OBM"
BUYER_SERIES_KEY = "OBM-"
BUYER_ID_DIGITS = 5


def _gst_key(value):
	return (value or "").strip().upper()


def _name_key(value):
	return re.sub(r"\s+", " ", value or "").strip().lower()


def financial_year_code(date=None):
	"""'2627' for any date from 1 April 2026 to 31 March 2027."""
	d = getdate(date or nowdate())
	start = d.year if d.month >= 4 else d.year - 1
	return f"{start % 100:02d}{(start + 1) % 100:02d}"


def _seed_buyer_series():
	"""Start the running counter after the highest existing buyer number, once."""
	if frappe.db.sql("SELECT 1 FROM `tabSeries` WHERE name = %s", BUYER_SERIES_KEY):
		return
	highest = frappe.db.sql(
		"""
		SELECT MAX(CAST(SUBSTRING_INDEX(name, '-', -1) AS UNSIGNED))
		FROM `tabBuyer Master` WHERE name LIKE 'OBM-%%'
		"""
	)[0][0]
	frappe.db.sql(
		"INSERT INTO `tabSeries` (`name`, `current`) VALUES (%s, %s)", (BUYER_SERIES_KEY, cint(highest))
	)


def next_buyer_id(date=None):
	_seed_buyer_series()
	fy = financial_year_code(date)
	while True:
		name = f"{BUYER_ID_PREFIX}-{fy}-{getseries(BUYER_SERIES_KEY, BUYER_ID_DIGITS)}"
		# A number already taken (an imported ID, say) is skipped, never reused.
		if not frappe.db.exists("Buyer Master", name):
			return name


def _selling_defaults():
	ss = frappe.get_single("Selling Settings")
	cg = ss.customer_group
	territory = ss.territory
	# ERPNext refuses a group Customer Group on a Customer ("Cannot select a Group type Customer
	# Group", Frappe 16 and later 15s), and the first group by lft is the root, All Customer Groups.
	if not cg or frappe.db.get_value("Customer Group", cg, "is_group"):
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name", order_by="lft asc")
	if not territory:
		territory = frappe.db.get_value("Territory", {}, "name", order_by="lft asc")
	return cg, territory


def _default_company():
	c = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value(
		"Global Defaults", "default_company"
	)
	if c:
		return c
	return frappe.db.get_value("Company", {"name": ("!=", "")}, "name", order_by="creation asc")


def _map_customer_type(obm_customer_type):
	"""Customer type is now a Link field; pass the master name directly."""
	return (obm_customer_type or "").strip()


def _customer_is_free(customer_id, doc):
	"""True when this buyer may own that Customer — it is unused, or already ours."""
	if not frappe.db.exists("Customer", customer_id):
		return True
	return not frappe.db.get_value(
		"Buyer Master", {"customer": customer_id, "name": ("!=", doc.name or "")}, "name"
	)


def _customer_id_for_obm(doc):
	"""The Customer ID this buyer should own: GST-based, then site-scoped, then the buyer's own ID.

	One GST entity trades from many sites and each site is its own Buyer Master,
	so only the first can carry the GST-based ID. Deriving it the same way every
	time keeps a Buyer Master export re-importable.
	"""
	biz_name = (doc.customer_business_name or "").strip()
	tax_id = (doc.gst_no or doc.pan_no or "").strip()

	base = f"{biz_name} - {tax_id}" if tax_id else biz_name
	if _customer_is_free(base, doc):
		return base

	site_name = (doc.site_name or "").strip()
	if site_name:
		scoped = f"{biz_name} - {site_name}"
		if _customer_is_free(scoped, doc):
			return scoped

	return f"{biz_name} - {doc.name}" if doc.name else base


def _ensure_customer_for_obm(doc):
	"""Create or refresh ERPNext Customer from business name (no manual Customer pick list)."""
	biz_name = (doc.customer_business_name or "").strip()
	# tax id disambiguates the Customer ID (docname) only; customer_name stays the
	# plain business name shown on Sales Orders, Pick Lists and stickers.
	tax_id = (doc.gst_no or doc.pan_no or "").strip()

	if not biz_name:
		frappe.throw(_("Customer (Business Name) is required."), title=_("Missing business name"))

	unique_id = _customer_id_for_obm(doc)

	# Adopt an existing customer for this GST entity, unless another buyer owns it.
	if not doc.customer and frappe.db.exists("Customer", unique_id) and _customer_is_free(unique_id, doc):
		doc.customer = unique_id

	cg, territory = _selling_defaults()
	if not cg or not territory:
		frappe.throw(
			_("Set Customer Group and Territory in Selling Settings before saving Buyer Master."),
			title=_("Selling Settings"),
		)

	company = _default_company()
	mapped_order_type = _map_customer_type(doc.customer_type)

	parent_customer = None
	if doc.parent_buyer:
		parent_customer = frappe.db.get_value("Buyer Master", doc.parent_buyer, "customer")

	if doc.customer and frappe.db.exists("Customer", doc.customer):
		cust = frappe.get_doc("Customer", doc.customer)
		if cust.customer_name != biz_name:
			cust.customer_name = biz_name
		# A customer filed under a group (the root, which ERPNext 15.95 still allowed) can no
		# longer be saved at all, so this buyer could not be saved either: move it as it syncs.
		if not cust.customer_group or frappe.db.get_value("Customer Group", cust.customer_group, "is_group"):
			cust.customer_group = cg
		if mapped_order_type:
			cust.custom_order_type = mapped_order_type
		if doc.gst_type == "Registered Business" and doc.gst_no:
			cust.tax_id = doc.gst_no
		elif doc.gst_type == "Unregistered Business" and doc.pan_no:
			cust.tax_id = doc.pan_no
		if parent_customer:
			cust.parent_customer = parent_customer
		cust.flags.ignore_mandatory = True
		cust.save(ignore_permissions=True)
		# Already-linked customer: keep syncing its fields, but never auto-rename
		# the Customer ID — it stays whatever it was created as.
		return

	cust = frappe.new_doc("Customer")
	cust.customer_name = biz_name
	cust.customer_type = "Company"
	cust.customer_group = cg
	cust.territory = territory
	if mapped_order_type:
		cust.custom_order_type = mapped_order_type
	if doc.gst_type == "Registered Business" and doc.gst_no:
		cust.tax_id = doc.gst_no
	elif doc.gst_type == "Unregistered Business" and doc.pan_no:
		cust.tax_id = doc.pan_no
	if parent_customer:
		cust.parent_customer = parent_customer
	if company:
		cust.append("companies", {"company": company})
	# Docname = "business - GST/PAN" (or the site-scoped fallback); display name
	# stays plain. With no tax id and no collision, leave naming to the site setting.
	force_name = unique_id if (tax_id or unique_id != biz_name) else None
	cust.insert(ignore_permissions=True, set_name=force_name)
	doc.customer = cust.name


class BuyerMaster(Document):
	def autoname(self):
		# Runs before the doctype's own OBM-.YYYY.-.##### rule, which is left in place only
		# as the fallback Frappe uses when a controller sets no name.
		self.name = next_buyer_id()

	def validate(self):
		self._set_search_alias()
		set_tally_fields(self)              # Changes(HP) #56: Offline P&L name + warehouse
		self._migrate_legacy_address_if_empty()
		self._normalize_addresses()
		self._validate_primary_address()
		self._sync_primary_to_flat_fields()
		self._validate_gstin_and_pincodes()

		if self.is_parent and self.parent_buyer:
			frappe.throw(_("A record cannot be both a Parent and a Child."), title=_("Relationship Error"))

		if self.parent_buyer == self.name:
			frappe.throw(_("A record cannot be its own Parent."), title=_("Relationship Error"))

		if self.parent_buyer and frappe.db.exists("Buyer Master", {"parent_buyer": self.name}):
			frappe.throw(
				_("This record is already a Parent to other records and cannot be assigned a Parent."),
				title=_("Relationship Error"),
			)

		# A Sales Order writing back a margin must not save the Customer either: that re-saves
		# its primary Address, which India Compliance refuses when it has no State.
		if not self.flags.skip_party_sync:
			_ensure_customer_for_obm(self)

	def _set_search_alias(self):
		"""The business name in the spellings people type (Changes(HP) #50).

		The desk list filters a name with a plain LIKE, so "U.S Supplements" answered to
		"U.S" and to nothing else -- a Sales Admin typing "US Supplements", which is how
		anybody writes it, found the party missing. The alias carries the name as it is, the
		name without its punctuation, and the letters and digits alone, so all three spellings
		match. It is hidden on the form and filled here, never typed.
		"""
		name = (self.get("customer_business_name") or "").strip()
		if not name:
			self.custom_search_alias = ""
			return
		spaced = re.sub(r"[^0-9A-Za-z ]+", "", name)
		spaced = re.sub(r"\s+", " ", spaced).strip()
		bare = re.sub(r"[^0-9A-Za-z]+", "", name)
		parts = [name]
		for variant in (spaced, bare):
			if variant and variant.lower() not in (p.lower() for p in parts):
				parts.append(variant)
		self.custom_search_alias = " | ".join(parts)

	# Changes(HP) #141: the details each GST Type carries. A Registered Business keeps the PAN taken
	# from its GSTIN (Create New Buyer fills it); an Overseas buyer has none of them.
	GST_TYPE_DETAILS = {
		"Registered Business": ("gst_no", "gst_certificate", "pan_no"),
		"Unregistered Business": ("pan_no", "pan_attachment"),
	}

	def _drop_other_gst_type_details(self, before):
		"""Changes(HP) #141: when a buyer is first saved, or its GST Type changes, the details of any
		other GST Type are removed, and so are the earlier type's details left as they were (a PAN
		entered for an Unregistered Business does not stay on it once it is a Registered Business),
		so their checks no longer apply. A buyer whose GST Type did not change keeps what it has."""
		old_type = (before.get("gst_type") if before else None) or ""
		if before is not None and old_type == (self.gst_type or ""):
			return
		keep = self.GST_TYPE_DETAILS.get(self.gst_type, ())
		for field in ("gst_no", "gst_certificate", "pan_no", "pan_attachment"):
			value = self.get(field)
			if not value:
				continue
			left_over = bool(old_type) and cstr(value).strip().upper() == cstr(before.get(field)).strip().upper()
			if field not in keep or left_over:
				self.set(field, None)

	def _validate_gstin_and_pincodes(self):
		"""GSTIN + PIN format checks, only on new/changed values so legacy bad data doesn't block saves."""
		import re

		gstin_re = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
		before = self.get_doc_before_save()

		new_gst = (self.gst_no or "").strip().upper()
		old_gst = ((before.get("gst_no") if before else "") or "").strip().upper()
		# Changes(HP) #119: only a Registered Business has a GST No. A buyer saved as another GST
		# Type for the first time (new, or its GST Type just changed) drops the number entered
		# before, so no GST No. check stands in the way of saving it with its PAN No. Older
		# buyers whose GST Type did not change keep what they have.
		if self.gst_type != "Registered Business":
			if new_gst and (before is None or before.get("gst_type") != self.gst_type):
				self.gst_no = None
			new_gst = ""
		self._drop_other_gst_type_details(before)
		if new_gst and new_gst != old_gst:
			if not gstin_re.match(new_gst):
				frappe.throw(_("Invalid GSTIN format: {0}").format(new_gst), title=_("GST"))
			self.gst_no = new_gst

		old_pins = {}
		if before:
			for r in before.get("addresses") or []:
				old_pins[r.get("name")] = (r.get("pincode") or "").strip()
		for r in self.get("addresses") or []:
			pin = (r.pincode or "").strip()
			if not pin:
				continue
			if r.name and old_pins.get(r.name) == pin:
				continue  # unchanged legacy value
			if not re.fullmatch(r"[1-9][0-9]{5}", pin):
				frappe.throw(
					_("Address row #{0}: invalid PIN Code {1} — must be a 6-digit Indian PIN.").format(r.idx, pin),
					title=_("Address"),
				)

		if self.payment_term in ("Credit", "Partial"):
			self.payment_term_days = (self.payment_term_days or "").strip()
			if not self.payment_term_days:
				frappe.throw(
					_("Days is required when Payment Term is Credit or Partial."),
					title=_("Payment Term"),
				)
		else:
			self.payment_term_days = None

		# Changes(HP) #131: the same GST No AND Customer Name is refused, with no family
		# exception (checked on create, or when either value changes)
		self._validate_same_gst_and_name(before)

		# GST No must be unique across Buyer Masters (a shared GSTIN spawns the
		# duplicate customer that breaks SO selection). Parent/child sites in one
		# family may share it. Only checked when the GST is set or changed.
		gst = (self.gst_no or "").strip().upper()
		old_gst = ""
		if not self.is_new():
			old_gst = (frappe.db.get_value("Buyer Master", self.name, "gst_no") or "").strip().upper()
		if self.gst_type == "Registered Business" and gst and gst != old_gst:
			my_root = self.parent_buyer or (self.name if self.is_parent else None)
			for other in frappe.get_all(
				"Buyer Master",
				filters={"gst_no": gst, "name": ["!=", self.name or ""]},
				fields=["name", "parent_buyer", "is_parent"],
			):
				other_root = other.parent_buyer or (other.name if other.is_parent else None)
				if my_root and other_root and my_root == other_root:
					continue  # same family, shared GSTIN is fine
				frappe.throw(
					_(
						"GST No {0} is already used by Buyer Master {1}. A GSTIN can belong "
						"to only one buyer (its parent/child sites aside)."
					).format(frappe.bold(gst), frappe.bold(other.name)),
					title=_("Duplicate GST"),
				)

		# Only meaningful once a Customer is linked; a blank one would match every
		# unlinked buyer and raise a bogus duplicate warning.
		filters = {"customer": self.customer}
		if not self.is_new():
			filters["name"] = ["!=", self.name]
		if self.customer and frappe.db.count("Buyer Master", filters):
			frappe.throw(
				_("Only one Buyer Master is allowed per Customer. Another record already uses {0}.").format(
					frappe.bold(self.customer)
				),
				title=_("Duplicate Buyer Master"),
			)

	def _validate_same_gst_and_name(self, before=None):
		"""Changes(HP) #131: an existing buyer with the same GST Number AND the same Customer Name.

		Unlike the GSTIN rule below there is no family exception: a parent's site is not created
		as a second Buyer Master with the parent's GSTIN and name. Case and repeated spaces in
		the name are ignored. An old pair saved before this rule is left as it is until someone
		changes its GST No or Customer Name."""
		gst, name = _gst_key(self.get("gst_no")), _name_key(self.get("customer_business_name"))
		if not gst or not name:
			return
		if before is not None and _gst_key(before.get("gst_no")) == gst and _name_key(before.get("customer_business_name")) == name:
			return
		rows = frappe.db.sql(
			"""
			SELECT bm.name
			FROM `tabBuyer Master` bm
			WHERE UPPER(TRIM(IFNULL(bm.gst_no, ''))) = %(g)s
				AND LOWER(TRIM(REGEXP_REPLACE(IFNULL(bm.customer_business_name, ''), '[[:space:]]+', ' '))) = %(n)s
				AND bm.name != %(ex)s
			ORDER BY bm.creation ASC
			LIMIT 1
			""",
			{"g": gst, "n": name, "ex": "" if self.is_new() else self.name},
		)
		if rows:
			from frappe.utils import get_link_to_form

			frappe.throw(
				_("Buyer already exists with the same GST Number and Customer Name. Existing Buyer Master: {0}.").format(
					get_link_to_form("Buyer Master", rows[0][0])
				),
				title=_("Duplicate Buyer"),
			)

	def before_insert(self):
		if not self.customer_id:
			self.customer_id = self.name

	def after_insert(self):
		# read_only fields can drop out of the INSERT; force the customer link in now.
		if self.customer:
			frappe.db.set_value(
				"Buyer Master", self.name, "customer", self.customer, update_modified=False
			)
			frappe.db.commit()

	def on_update(self):
		# Create/refresh the Customer's Address + Contact on every save (idempotent), except
		# when a Sales Order only writes back a margin (update_offline_buyer_margin_if_changed).
		if self.flags.skip_party_sync:
			return
		from alpinos.sales_order_offline_buyer import sync_obm_to_customer_party

		sync_obm_to_customer_party(self)

	def _migrate_legacy_address_if_empty(self):
		if self.get("addresses"):
			return
		if not (self.get("address") or self.get("pincode") or self.get("country")):
			return
		self.append(
			"addresses",
			{
				"is_primary": 1,
				"address_line": self.get("address") or "",
				"pincode": self.get("pincode") or "",
				"country": self.get("country") or "",
				"state": self.get("state") or "",
				"city": self.get("city") or "",
				"area": self.get("area") or "",
				"sub_area": self.get("sub_area") or "",
			},
		)

	def _is_hierarchy_obm(self):
		"""Parent (group) or child (site under a parent) — address rules are relaxed."""
		return bool(self.get("is_parent") or self.get("parent_buyer"))

	def _normalize_addresses(self):
		rows = list(self.get("addresses") or [])
		if not rows:
			if not self._is_hierarchy_obm():
				frappe.throw(_("Add at least one address in the Addresses table."), title=_("Address"))
			return
		prim = [r for r in rows if r.get("is_primary")]
		if len(prim) > 1:
			frappe.throw(_("Mark only one address as Primary."), title=_("Primary address"))
		if not prim:
			rows[0].is_primary = 1

		# If shipping_same_as_profile is checked, clear all is_shipping flags (primary handles it)
		if self.get("shipping_same_as_profile"):
			for r in rows:
				r.is_shipping = 0

	def _validate_primary_address(self):
		if self._is_hierarchy_obm():
			return
		if not self.get("addresses"):
			return

		def nonempty(val):
			if val is None:
				return False
			return bool(str(val).strip())

		row = next((r for r in self.addresses if r.get("is_primary")), self.addresses[0])
		for fname, label in (
			("address_line", _("Address")),
			("pincode", _("Pincode")),
			("country", _("Country")),
			("state", _("State")),
			("city", _("City")),
		):
			if not nonempty(row.get(fname)):
				frappe.throw(
					_("{0} is required on the primary address row.").format(label),
					title=_("Primary address"),
				)

	def _sync_primary_to_flat_fields(self):
		rows = list(self.get("addresses") or [])
		if not rows:
			self.address = ""
			self.pincode = ""
			self.country = ""
			self.state = ""
			self.city = ""
			self.area = ""
			self.sub_area = ""
			self.shipping_address = ""
			self.shipping_state = ""
			self.shipping_city = ""
			return

		row = next((r for r in rows if r.get("is_primary")), rows[0])
		self.address = row.address_line or ""
		self.pincode = row.pincode or ""
		self.country = row.country or ""
		self.state = row.state or ""
		self.city = row.city or ""
		self.area = row.area or ""
		self.sub_area = row.sub_area or ""

		# Sync the first is_shipping row into the shipping flat fields when not same-as-primary
		if not self.get("shipping_same_as_profile"):
			sh_row = next((r for r in rows if r.get("is_shipping")), None)
			if sh_row:
				self.shipping_address = sh_row.address_line or ""
				self.shipping_state = sh_row.state or ""
				self.shipping_city = sh_row.city or ""
			else:
				self.shipping_address = ""
				self.shipping_state = ""
				self.shipping_city = ""


@frappe.whitelist()
def backfill_search_alias(apply=0, sample=10):
	"""Fill Search (any spelling) on the buyers already on record (Changes(HP) #50).

	The alias is written on save, so existing buyers carry none until they are next edited
	and stay unfindable by any spelling but their own. This fills them in place, writing
	only that field and leaving the modified time alone.

	  bench --site SITE execute alpinos.alpinos_development.doctype.buyer_master.buyer_master.backfill_search_alias
	  bench --site SITE execute alpinos.alpinos_development.doctype.buyer_master.buyer_master.backfill_search_alias --kwargs "{'apply':1}"
	"""
	apply = int(apply)
	sample = int(sample)
	rows = frappe.get_all(
		"Buyer Master", fields=["name", "customer_business_name", "custom_search_alias"]
	)
	changed, samples = 0, []
	for row in rows:
		name = (row.customer_business_name or "").strip()
		if not name:
			continue
		spaced = re.sub(r"\s+", " ", re.sub(r"[^0-9A-Za-z ]+", "", name)).strip()
		bare = re.sub(r"[^0-9A-Za-z]+", "", name)
		parts = [name]
		for variant in (spaced, bare):
			if variant and variant.lower() not in (p.lower() for p in parts):
				parts.append(variant)
		alias = " | ".join(parts)
		if (row.custom_search_alias or "") == alias:
			continue
		changed += 1
		if len(samples) < sample:
			samples.append({"buyer": row.name, "alias": alias})
		if apply:
			frappe.db.set_value(
				"Buyer Master", row.name, "custom_search_alias", alias, update_modified=False
			)
	if apply:
		frappe.db.commit()
	return {
		"mode": "APPLY" if apply else "DRY-RUN",
		"buyers": len(rows),
		"to_fill": changed,
		"filled": changed if apply else 0,
		"sample": samples,
	}
