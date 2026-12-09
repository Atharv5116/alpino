"""Purchase Flow PI-92 (Item Master): with Has Variant ticked, HSN/SAC is not mandatory.

A template item is never bought or sold itself (its variants are), so it needs no HSN/SAC
of its own; each variant still needs one. India Compliance makes HSN/SAC mandatory for
every sales item in two places, and both now leave a template alone:

- the form: the field's mandatory rule (a Property Setter adds "and not Has Variant");
- the server: India Compliance's Item validate (validate_hsn_code) checks only sales items.
  Alpino's Item validate hooks run before India Compliance's (installed apps order), so
  `before_ic` marks a template without HSN/SAC as not-a-sales-item for that one check and
  `restore` puts the tick back in before_save, before anything is written.

Variants copy HSN/SAC from their template (Item Variant Settings), and ERPNext re-saves every
variant when the template is saved, copying even a blank HSN/SAC over the variant's own. While
a template without HSN/SAC is being saved, the variants it re-saves keep their own HSN/SAC, and
one that has none is not blocked (it had none before). A variant saved on its own still needs
HSN/SAC as before.
"""

import frappe
from frappe.utils import cint

MANDATORY_RULE = "eval:gst_settings.validate_hsn_code && doc.is_sales_item && !doc.has_variants"


def setup():
	"""after_migrate: the form-side rule (India Compliance owns the field itself)."""
	if not frappe.db.exists("Custom Field", {"dt": "Item", "fieldname": "gst_hsn_code"}):
		return
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	make_property_setter(
		"Item", "gst_hsn_code", "mandatory_depends_on", MANDATORY_RULE, "Code",
		validate_fields_for_doctype=False,
	)


def _blank(value):
	return not (value or "").strip()


def _skip_ic_check(doc):
	if cint(doc.get("is_sales_item")):
		doc.flags.alp_restore_sales_item = 1
		doc.is_sales_item = 0


def before_ic(doc, method=None):
	"""Item validate (an Alpino hook, so it runs before India Compliance's)."""
	if not _blank(doc.get("gst_hsn_code")):
		return
	if cint(doc.get("has_variants")):
		_skip_ic_check(doc)
		# the variants this save re-saves (ERPNext Item.on_update -> update_variants)
		frappe.flags.setdefault("alp_hsn_sync", set()).add(doc.name)
		return
	template = doc.get("variant_of")
	if not template or doc.is_new() or template not in (frappe.flags.get("alp_hsn_sync") or ()):
		return
	own = frappe.db.get_value("Item", doc.name, "gst_hsn_code")
	if not _blank(own):
		doc.gst_hsn_code = own  # a blank template HSN/SAC does not wipe the variant's own
	else:
		_skip_ic_check(doc)


def sync_done(doc, method=None):
	"""Item on_update (runs after ERPNext's, so after its variants are re-saved)."""
	if frappe.flags.get("alp_hsn_sync"):
		frappe.flags.alp_hsn_sync.discard(doc.name)


def restore(doc, method=None):
	"""Item before_save: put Is Sales Item back after India Compliance's check."""
	if doc.flags.get("alp_restore_sales_item"):
		doc.is_sales_item = 1
		doc.flags.alp_restore_sales_item = 0
