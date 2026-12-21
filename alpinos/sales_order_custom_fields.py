"""Custom fields and property setters for Sales Order and Customer."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def _drop_company_default():
	"""No fixed default on the hidden Sales Order Company field (company-wise access).

	A docfield default outranks the user's Company default on the desk form, which now
	follows the active company; a blank company is filled on validate
	(sales_order_api.validate_sales_order_pricing -> current company)."""
	if frappe.db.exists(
		"Property Setter", {"doc_type": "Sales Order", "field_name": "company", "property": "default"}
	):
		frappe.db.delete(
			"Property Setter", {"doc_type": "Sales Order", "field_name": "company", "property": "default"}
		)
		frappe.clear_cache(doctype="Sales Order")


def setup_sales_order_custom_fields():
	"""Create all custom fields for Sales Order customization"""
	# Force field type changes in DB to bypass Select -> Link validation
	_force_fieldtype_sync()
	# Delete obsolete fields
	_delete_obsolete_sales_order_custom_fields()
	# Company is hidden + mandatory on the SO form and no longer has a fixed default, so the
	# fields below are created without the doctype-wide re-validation that would refuse that
	# (HiddenAndMandatoryWithoutDefaultError; a migrate skips that check anyway).
	_drop_company_default()

	custom_fields = {
		# Item: GST % (stored on item master)
		"Item": [
			dict(
				fieldname="custom_gst_percent",
				label="GST %",
				fieldtype="Percent",
				insert_after="standard_rate",
				default="0",
				description="GST percentage applicable on this item. Used when MRP is GST-inclusive.",
			),
		],

		# Customer: Order Type + Item MRP table
		"Customer": [
			dict(
				fieldname="custom_order_type",
				label="Order Type",
				fieldtype="Link",
				options="Alpino Customer Type",
				insert_after="customer_group",
				description="Auto-fetched into Sales Order",
			),
			dict(
				fieldname="custom_item_mrp_section",
				label="Item MRP",
				fieldtype="Section Break",
				insert_after="companies",
				collapsible=1,
			),
			dict(
				fieldname="custom_item_mrp",
				label="Item MRP",
				fieldtype="Table",
				options="Customer Item MRP",
				insert_after="custom_item_mrp_section",
				description="Customer-specific MRP for items. This will be auto-fetched into Sales Order.",
			),
		],

		# Sales Order: main form fields
		"Sales Order": [
			# Dispatch Date, default set via client script (before/after 2 PM)
			dict(
				fieldname="custom_dispatch_date",
				label="Dispatch Date",
				fieldtype="Date",
				insert_after="transaction_date",
				reqd=1,
				in_list_view=1,
				description="Auto-set: today if before 2 PM, next working day if after 2 PM.",
			),
			dict(
				fieldname="custom_po_expiry_date",
				label="PO Expiry Date",
				fieldtype="Date",
				insert_after="po_date",
				# editable until terminal status, enforced by validate_po_expiry_terminal_lock
				allow_on_submit=1,
			),
			dict(
				fieldname="custom_po_no_for_pdf",
				label="PO No for PDF",
				fieldtype="Data",
				insert_after="custom_po_expiry_date",
				allow_on_submit=1,
				description="File name (without .pdf) of the customer PO in the folder set in Alpino General Settings. Leaving this field fetches and attaches the PDF.",
			),
			dict(
				fieldname="custom_po_pdf",
				label="PO PDF",
				fieldtype="Attach",
				insert_after="custom_po_no_for_pdf",
				read_only=1,
				allow_on_submit=1,
				description="Fetched from the PO PDF folder by 'PO No for PDF'.",
			),
			dict(
				fieldname="custom_po_drive_url",
				label="PO Drive Link",
				fieldtype="Data",
				options="URL",
				insert_after="custom_po_pdf",
				read_only=1,
				allow_on_submit=1,
				description="Google Drive link to the PO file, resolved from Channel / Customer / 'PO <Customer>' / <PO No for PDF>. Built by 'Fetch PO Drive Link'.",
			),
			dict(
				fieldname="custom_site_name",
				label="Site Name",
				fieldtype="Data",
				insert_after="customer_name",
				read_only=0,
				description="Defaults from the customer's Buyer Master (site_name) when blank; editable per order. Shown on the entry page instead of Company.",
			),
			# Billing GST No. fetched site-wise from the Buyer Master; editable
			dict(
				fieldname="custom_billing_gstin",
				label="Billing GST No.",
				fieldtype="Data",
				insert_after="custom_site_name",
				read_only=0,
				description="Billing GST No. Auto-fetched site-wise from the Buyer Master when a Site is selected; otherwise the buyer's own GST — never the Parent Buyer's. Enter it manually when it can't be auto-fetched. Mandatory for Registered Business buyers.",
			),
			# Opportunity to SO doc Section 6: the order's Quotation and Opportunity (clickable)
			dict(
				fieldname="custom_quotation",
				label="Linked Quotation ID",
				fieldtype="Link",
				options="Quotation",
				insert_after="custom_billing_gstin",
				read_only=1,
				search_index=1,
				in_standard_filter=1,
				description="The Quotation this Sales Order was created from (doc Section 6).",
			),
			dict(
				fieldname="custom_opportunity",
				label="Linked Opportunity ID",
				fieldtype="Link",
				options="Opportunity",
				insert_after="custom_quotation",
				read_only=1,
				description="The Opportunity of that Quotation; blank for a Standalone Quotation.",
			),
			dict(
				fieldname="custom_order_remarks",
				label="Remarks",
				fieldtype="Small Text",
				insert_after="custom_opportunity",
				description="Carried from the Quotation's remarks; editable while the order is a Draft.",
			),
			# Invoice fields, populated by the Invoice PDF sync; shown once Dispatched
			dict(
				fieldname="custom_invoice_section",
				label="Invoice",
				fieldtype="Section Break",
				insert_after="custom_dispatch_date",
				depends_on="eval:doc.custom_workflow_status=='Dispatched'",
				collapsible=0,
			),
			dict(
				fieldname="custom_invoice_no",
				label="Invoice No",
				fieldtype="Data",
				insert_after="custom_invoice_section",
				read_only=1,
				description="Invoice number mapped from the accounts Google Sheet.",
			),
			dict(
				fieldname="custom_total_invoice_value",
				label="Total Invoice Value",
				fieldtype="Currency",
				insert_after="custom_invoice_no",
				read_only=1,
				description="Total of the dispatched (picked) products including GST — the sum of this order's Delivery Notes. Blank until something is dispatched.",
			),
			dict(
				fieldname="custom_invoice_pdf",
				label="Invoice PDF",
				fieldtype="Attach",
				insert_after="custom_total_invoice_value",
				read_only=1,
				description="External invoice PDF fetched from the Drive folder (filename = Invoice No).",
			),
			dict(
				# Changes(HP) #51: a partially dispatched order can carry one invoice per
				# dispatch. The single custom_invoice_no above is untouched, so the whole
				# history still reads correctly without a migration.
				fieldname="custom_invoices",
				label="Invoices",
				fieldtype="Table",
				options="Sales Order Invoice",
				insert_after="custom_invoice_pdf",
				description="One row per invoice raised against this order, with the dispatch part it belongs to.",
			),
			dict(
				fieldname="custom_invoice_downloaded",
				label="Invoice Downloaded",
				fieldtype="Check",
				insert_after="custom_invoice_pdf",
				read_only=1,
				description="Set once anyone has downloaded the invoice PDF (bulk export or the per-row SI button). Who downloaded it is tracked per user in Alpino Invoice Download — that, not this flag, decides whose Pending Invoice Downloads list the order drops off.",
			),
			dict(
				fieldname="custom_invoice_downloaded_legacy",
				label="Invoice Downloaded (Pre Per-User)",
				fieldtype="Check",
				insert_after="custom_invoice_downloaded",
				read_only=1,
				hidden=1,
				description="Set by a one-time patch on invoices already downloaded before download tracking became per-user. There is no record of who took those, so they stay off everyone's pending list instead of reappearing for the whole team.",
			),
			# Cash Discount section (visible in Totals area)
			dict(
				fieldname="custom_cash_discount_section",
				label="Cash Discount",
				fieldtype="Section Break",
				insert_after="grand_total",
			),
			dict(
				fieldname="custom_cash_discount",
				label="Cash Discount (%)",
				fieldtype="Percent",
				insert_after="custom_cash_discount_section",
				default="0",
				description="Cash discount percentage applied on the order",
			),
			dict(
				fieldname="custom_cash_discount_col",
				fieldtype="Column Break",
				insert_after="custom_cash_discount",
			),
			dict(
				fieldname="custom_cash_discount_amount",
				label="Cash Discount Amount",
				fieldtype="Currency",
				insert_after="custom_cash_discount_col",
				read_only=1,
				description="Auto-calculated cash discount amount",
			),

			# Other Details Section (after packing_list on Details tab)
			dict(
				fieldname="custom_other_details_section",
				label="Other Details",
				fieldtype="Section Break",
				insert_after="packing_list",
				collapsible=0,
			),
			dict(
				fieldname="custom_marketing_freebies",
				label="Marketing Freebies",
				fieldtype="Table",
				options="Sales Order Marketing Freebie",
				insert_after="custom_other_details_section",
			),
			dict(
				fieldname="custom_scheme_item_table",
				label="Scheme Items",
				fieldtype="Table",
				options="Sales Order Scheme Item",
				insert_after="custom_marketing_freebies",
				depends_on=None,
				mandatory_depends_on=None,
			),
			dict(
				fieldname="custom_additional_units_damage",
				label="Additional Units - Damage",
				fieldtype="Check",
				insert_after="custom_scheme_item_table",
			),
			dict(
				fieldname="custom_additional_units_damage_items",
				label="Additional Units - Damage Items",
				fieldtype="Table",
				options="Sales Order Additional Units Item",
				insert_after="custom_additional_units_damage",
				depends_on="eval:doc.custom_additional_units_damage",
				mandatory_depends_on="eval:doc.custom_additional_units_damage",
			),
		],

		# Sales Order Item: additional fields
		"Sales Order Item": [
			dict(
				fieldname="custom_remarks",
				label="Remarks",
				fieldtype="Data",
				insert_after="qty",
				description="Mandatory when this order qty is less than the Quotation qty.",
			),
			dict(
				fieldname="custom_product_image",
				label="Product Image",
				fieldtype="Attach Image",
				insert_after="idx",
				fetch_from="item_code.image",
				read_only=1,
			),
			dict(
				fieldname="custom_box",
				label="Box",
				fieldtype="Float",
				insert_after="qty",
				description="Number of boxes. Auto-calculated from Qty using Item UOM conversion.",
			),
			dict(
				fieldname="custom_customer_mrp",
				label="MRP",
				fieldtype="Currency",
				insert_after="price_list_rate",
				read_only=1,
				description="MRP (Incl. GST). Read-only.",
			),
			dict(
				fieldname="custom_gst_percent",
				label="GST %",
				fieldtype="Percent",
				insert_after="custom_customer_mrp",
				fetch_from="item_code.custom_gst_percent",
				read_only=1,
				description="GST percentage pulled from Item master.",
			),
			dict(
				fieldname="custom_selling_price",
				label="Selling Price",
				fieldtype="Currency",
				insert_after="custom_customer_mrp",
				read_only=0,
			),
			dict(
				fieldname="custom_flat_discount",
				label="Flat Discount %",
				fieldtype="Percent",
				insert_after="discount_amount",
				description="Flat discount percentage. If set, rate is calculated as MRP - (MRP * Flat Discount % / 100).",
			),
			dict(
				fieldname="custom_offer",
				label="Offer %",
				fieldtype="Data",
				insert_after="custom_flat_discount",
			),
			dict(
				fieldname="custom_additional_discount",
				label="Additional Discount %",
				fieldtype="Percent",
				insert_after="custom_offer",
				description="Additional discount percentage applied after flat discount.",
			),
			dict(
				fieldname="custom_item_tax",
				label="Tax",
				fieldtype="Currency",
				insert_after="custom_additional_discount",
				description="Auto-calculated or editable tax amount per item.",
			),
		],
		# Selling Price stays on Order Items; removed from the child tables in _delete_obsolete_sales_order_custom_fields.
	}

	create_custom_fields(custom_fields, ignore_validate=True, update=True)
	print("✅ Sales Order custom fields created")

	# Set Property Setters for label changes and Order Type options
	_setup_property_setters()

	print("✅ Sales Order setup complete")


def _setup_property_setters():
	"""Set property setters for label overrides and field options"""

	property_setters = [
		# Relabel Item Code to SKU in Sales Order Item
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order Item",
			"field_name": "item_code",
			"property": "label",
			"value": "SKU",
			"property_type": "Data",
		},
		# Naming Series for Sales Order
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "naming_series",
			"property": "options",
			"value": "SOR-2627-.#####",
			"property_type": "Text",
		},
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "naming_series",
			"property": "default",
			"value": "SOR-2627-.#####",
			"property_type": "Text",
		},
		# Relabel item_name to SKU Name
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order Item",
			"field_name": "item_name",
			"property": "label",
			"value": "SKU Name",
			"property_type": "Data",
		},
		# Show item table as "Order Items" in Sales Order form
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "items",
			"property": "label",
			"value": "Order Items",
			"property_type": "Data",
		},

		# Rename order_type label to Customer Type
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "order_type",
			"property": "label",
			"value": "Customer Type",
			"property_type": "Data",
		},
		# Update Sales Order order_type options
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "order_type",
			"property": "options",
			"value": "Alpino Customer Type",
			"property_type": "Text",
		},
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "order_type",
			"property": "fieldtype",
			"value": "Link",
			"property_type": "Data",
		},
		# Make order_type mandatory
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "order_type",
			"property": "reqd",
			"value": "1",
			"property_type": "Check",
		},
		# Remove ERPNext default "Sales" because options are overridden.
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "order_type",
			"property": "default",
			"value": "",
			"property_type": "Text",
		},
		# Company is no longer hidden: with company-wise access an order says whose it is
		# (company_scope.setup.show_sales_order_company).
		# Hide Total Quantity on standard Sales Order form.
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order",
			"field_name": "total_qty",
			"property": "hidden",
			"value": "1",
			"property_type": "Check",
		},
		# Hide custom tax column in Sales Order Item form grid.
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order Item",
			"field_name": "custom_item_tax",
			"property": "hidden",
			"value": "1",
			"property_type": "Check",
		},
		# Make item_name (SKU No.) visible in grid
		{
			"doctype_or_field": "DocField",
			"doc_type": "Sales Order Item",
			"field_name": "item_name",
			"property": "in_list_view",
			"value": "1",
			"property_type": "Check",
		},
	]

	for ps_data in property_setters:
		existing = frappe.db.exists(
			"Property Setter",
			{
				"doc_type": ps_data["doc_type"],
				"field_name": ps_data.get("field_name"),
				"property": ps_data["property"],
			}
		)

		if existing:
			ps = frappe.get_doc("Property Setter", existing)
			ps.value = ps_data["value"]
			ps.save(ignore_permissions=True)
		else:
			ps = frappe.get_doc({
				"doctype": "Property Setter",
				**ps_data,
			})
			ps.insert(ignore_permissions=True)

	frappe.db.commit()
	print("✅ Property setters applied (SKU labels, Order Type options)")


def _force_fieldtype_sync():
	"""Manually sync field types in the database to bypass Frappe validation errors."""
	# 1. Standard field order_type on Sales Order (via Property Setter)
	ps_name = frappe.db.get_value("Property Setter", {
		"doc_type": "Sales Order",
		"field_name": "order_type",
		"property": "fieldtype"
	}, "name")
	if ps_name:
		frappe.db.set_value("Property Setter", ps_name, "value", "Link", update_modified=False)

	ps_opts = frappe.db.get_value("Property Setter", {
		"doc_type": "Sales Order",
		"field_name": "order_type",
		"property": "options"
	}, "name")
	if ps_opts:
		frappe.db.set_value("Property Setter", ps_opts, "value", "Alpino Customer Type", update_modified=False)

	# 2. Custom field custom_order_type on Customer
	cf_name = frappe.db.get_value("Custom Field", {"dt": "Customer", "fieldname": "custom_order_type"}, "name")
	if cf_name:
		frappe.db.set_value("Custom Field", cf_name, {
			"fieldtype": "Link",
			"options": "Alpino Customer Type"
		}, update_modified=False)

	frappe.db.commit()


def _delete_obsolete_sales_order_custom_fields():
	"""Drop legacy fields that duplicated standard behaviour (safe if missing)."""
	obsolete = [
		("Sales Order Item", "custom_item_mrp"),
		# Selling Price removed from these three child tables (kept on Order Items).
		("Sales Order Marketing Freebie", "custom_selling_price"),
		("Sales Order Scheme Item", "custom_selling_price"),
		("Sales Order Additional Units Item", "custom_selling_price"),
	]
	for doctype, fieldname in obsolete:
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname}, "name")
		if name:
			frappe.delete_doc("Custom Field", name, force=1, ignore_permissions=True)
	frappe.db.commit()
	print("✅ Sales Order: obsolete fields deleted")

