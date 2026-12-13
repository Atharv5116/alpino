import os

from alpinos.query_compat import IS_V16

app_name = "alpinos"
app_title = "Alpinos Development"
app_publisher = "Hetvi Patel"
app_description = "All the custom development for Alpinos"
app_email = "hetvipatel2302@gmail.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Frappe 16's desk opens on an apps screen and reaches a workspace only through an app's dock,
# so without an entry here Production, Goods Inward and the alpinos HR home could be found only
# by search. The dock (alpinos/dock/alpinos) lists the four alpinos sidebars; each sidebar shows
# a user only the pages they can open, and the tile lands on the first one they can reach.
# Frappe 15's /apps page is left as it was.
if IS_V16:
	add_to_apps_screen = [
		{
			"name": "alpinos",
			"logo": "/assets/alpinos/images/alpino_logo.jpg",
			"title": "Alpino",
			"sequence_id": 0.5,
		}
	]

# Includes in <head>
# ------------------


def _asset(relative_path):
	"""A desk asset URL stamped with the file own modification time.

	nginx serves /assets with max-age=31536000 (a year) and these paths carry no content
	hash, unlike Frappe bundles, so a browser that loaded one keeps it until the cache is
	emptied by hand: the Item colour fix (Changes(HP) #39) reached the server and no user.
	The stamp changes whenever the file does, which is what makes the browser fetch it
	again. Read when hooks load, so a deploy picks it up on restart or a cache clear.
	"""
	url = "/assets/alpinos/" + relative_path
	try:
		stamp = int(os.path.getmtime(os.path.join(os.path.dirname(__file__), "public", relative_path)))
	except OSError:
		return url
	return url + "?v=" + str(stamp)


# include js, css files in header of desk.html
app_include_css = [_asset("css/alpinos_pages.css")]
if IS_V16:
	# Frappe 16's desk stylesheet no longer bundles Font Awesome 4 (Frappe 15's desk.bundle.scss
	# imported it). alpinos pages draw buttons with `fa fa-*` icons - Pick List split / remove
	# row, Sales Order row delete, the "+" on Add Row - which render empty without it. Frappe 16
	# still ships the file; loaded first so alpinos_pages.css keeps the last word.
	app_include_css.insert(0, "/assets/frappe/css/fonts/fontawesome/font-awesome.min.css")
app_include_js = [
	# Frappe 16 control changes that break page and dialog fields (typed dates wiped, saved
	# link values blanked); restores Frappe 15 behaviour for those controls. See the file.
	_asset("js/alpinos_page_controls.js"),
	# Changes(HP) #143: /desk (the apps page) opens Home for everyone but administrators.
	_asset("js/desk_home.js"),
	# Changes(HP) #142: a Raven shortcut above the avatar in the far-left bar.
	_asset("js/raven_dock.js"),
	# Offline Sales: the Activity / Audit Trail panel and the Create New Buyer modal.
	_asset("js/offline_sales.js"),
	# Offline Sales: the Quotation's action dialogs, shared by its form and the Quotation page.
	_asset("js/quotation_actions.js"),
	# Changes(HP) #105: bulk Reject / Cancel on the Sales Order lists (System Manager).
	_asset("js/so_bulk_actions.js"),
	# Changes(HP) #51: the SI button of the Sales Order lists lists every part's invoice.
	_asset("js/order_invoices.js"),
	# Changes(HP) #111: page numbers / first / last / go to page on the list pages.
	_asset("js/alpinos_pager.js"),
	# Changes(HP) #64: "Name (Buyer ID)" on the Pick List / Delivery Note / Sales Order screens.
	_asset("js/buyer_id.js"),
	# Changes(HP) #71: read-only users see Pick List / Delivery Note pages in view-only mode.
	_asset("js/alpinos_view_only.js"),
	# Changes(HP) #106: the Order Fulfilment Report's Accounts View.
	_asset("js/ofr_accounts_view.js"),
	# SO / PL / DN Change & Cancellation Requests: banner, Raise Request, Change Logs, Accounts view
	_asset("js/order_requests.js"),
	_asset("js/order_requests_accounts.js"),
	_asset("js/sales_order_hub_desk_v3.js"),
	# Changes(HP) #39: Item colour / sequence on configured reports and pages (replaces
	# the hard-coded item_row_colors.js; its reports became a default configuration).
	_asset("js/item_display.js"),
	_asset("js/alpinos_list_prefs.js"),
	# Desk list views of Purchase Inward / QC / Quarantine open the module's list pages.
	_asset("js/purchase_list_redirects.js"),
	# Turns a closed section read-only instead of dimming it; called from the Purchase
	# Order, Inward and QC screens, which each close different cards at different times.
	_asset("js/alpinos_readonly.js"),
	# Digits-only, 10-of-them behaviour for every contact number field; the rule itself is
	# enforced server-side in alpinos/contact_number.py.
	_asset("js/alpinos_contact_input.js"),
	# Keeps a Date control on one side of today: a plan cannot be in the past, an
	# observation cannot be in the future. Shared by the Purchase Order and Inward screens.
	_asset("js/alpinos_date_bound.js"),
	# Breadcrumb and Job Card helpers the Production AND Goods Inward screens call; see
	# the file for why the default module-derived breadcrumb names the wrong workspace.
	#
	# Served as a plain file through _asset(), like everything above, NOT as the bare
	# bundle name "production_desk.bundle.js". The bundle name only resolves through
	# sites/assets/assets.json, i.e. after `bench build`; on a server where the build had
	# not been run since the file was added, Frappe emitted the bare name, the browser
	# got a 404, and every page calling alpinos_goods_inward_breadcrumb /
	# alpinos_production_breadcrumb threw in on_page_show and loaded no data. The file
	# has no imports, so it needs no build, and _asset()'s ?v=<mtime> stamp gives it the
	# same cache-busting the content hash did.
	_asset("js/production_desk.bundle.js"),
	_asset("js/alpinos_desk_links.js"),
	# Company-wise access: the company chip / switcher, the "switch to open" screen and the
	# company of a new document (alpinos.company_scope).
	_asset("js/company_switcher.js"),
]

# include js, css files in header of web template
# web_include_css = "/assets/alpinos/css/alpinos.css"
# web_include_js = "/assets/alpinos/js/alpinos.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "alpinos/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# Role Permissions Manager gets a Company Access button and a "Company-wise role" switch.
page_js = {"permission-manager": "public/js/permission_manager_company.js"}

# include js in doctype views
# HRMS doctypes (Job Applicant, Interview, Employee Onboarding) use Client Scripts instead.
doctype_js = {
	"User": "public/js/user_override.js",
	"Sales Order": "public/js/sales_order_offline_buyer.js",
	# Offline Sales, Section 5: the Quotation form (status and payment actions, dialogs, trail).
	"Quotation": [
		"public/js/quotation_sales_order_redirect.js",
		"public/js/quotation_create_so.js",
		"public/js/quotation_offline.js",
	],
	# Offline Sales, Section 3: the Opportunity form (status actions, lock, read-only pricing).
	"Opportunity": "public/js/opportunity_offline.js",
	"Purchase Receipt": "public/js/purchase_receipt_grn.js",
	"Purchase Invoice": "public/js/purchase_invoice_debit_note.js",
	# Changes(HP) #20: Half Day is not offered when the reason is On Duty.
	"Attendance Request": "public/js/attendance_request_on_duty.js",
	# HRMS 16 hides the Holiday List field; HR still sets it there (see the file).
	"Employee": "public/js/employee_holiday_list.js",
	# FG / PM sections of the Item form follow the Item Group (production/material_type.py).
	"Item": "public/js/item_material_type.js",
	# One file for all three: the desk form is the one Production surface that neither the
	# module screens nor frappe.re_route can correct the breadcrumb on.
	"Machine": "public/js/production_doctype_breadcrumb.js",
	"Machine Type": "public/js/production_doctype_breadcrumb.js",
	"Process Master": "public/js/production_doctype_breadcrumb.js",
}
doctype_list_js = {
	# Offline Sales: a Sales Admin's Quotation list opens on their Secondary POC buyers (Show All).
	"Quotation": ["public/js/quotation_list_scope.js", "public/js/quotation_list.js"],
	"Opportunity": ["public/js/opportunity_list_scope.js", "public/js/opportunity_list.js"],
	"Purchase Order": "public/js/purchase_order_list.js",
	"Pick List": "public/js/pick_list_list.js",
	"Item": "public/js/item_list_colors.js",
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "alpinos/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# Each entry must be a dotted path to a function; a dict does not expose its members.
jinja = {
	"methods": [
		"alpinos.utils.get_combined_items",
		"alpinos.purchase.print_formats.sticker_kind",
		"alpinos.utils.pack_size",
		"alpinos.utils.available_stock",
		"alpinos.utils.sort_locations_by_sku",
		"alpinos.utils.site_buyer_master",
		"alpinos.utils.buyer_contact",
	],
}

# Installation
# ------------

# before_install = "alpinos.install.before_install"
# after_install = "alpinos.install.after_install"

# Boot Session Hook
# ------------
# Apply patches when session boots (ensures patch is active on every request)
boot_session = [
	"alpinos.overrides.interview_override.setup_interview_override",
	"alpinos.overrides.employee_checkin_override.patch_mark_attendance_and_link_log",
]

# Fixtures
# --------
fixtures = [
	{
		"dt": "Custom Field",
		"filters": [["module", "=", "Alpinos Development"]]
	},
	{
		"dt": "Property Setter",
		"filters": [["module", "=", "Alpinos Development"]]
	}
]

patches = [
	"alpinos.patches.create_attendance_widget",
	"alpinos.patches.create_hr_lifecycle_widget",
	"alpinos.patches.create_missing_checkin_widget",
	"alpinos.patches.create_approvals_widget",
	"alpinos.patches.create_outside_geo_widget",
	"alpinos.patches.v1_0.delete_unused_employee_bank_fields",
	"alpinos.patches.v1_0.remove_pick_list_batch_mandatory",
	"alpinos.patches.v1_0.install_alpinos_removed_pick_list_item",
]

after_migrate = [
	# Role Permissions Manager owns permissions once they are seeded: remember them before
	# the role matrices below run (alpinos.company_scope.perm_seed; finish() is the last step).
	"alpinos.company_scope.perm_seed.start",
	# First: a dead workspace link makes Home unsavable and stops the steps below.
	"alpinos.workspace_links.prune_dead_links",
	"alpinos.permission_compat.grant_account_select",
	"alpinos.core_customizations.keep_hand_made_trees",
	"alpinos.purchase.naming.setup",
	"alpinos.custom_fields.setup_custom_fields",
	# Company-wise access: Role / Company / tag fields and the starting role classification.
	"alpinos.company_scope.setup.setup",
	"alpinos.default_present.setup_default_present_field",
	"alpinos.employee_suspension.setup_suspension_date_field",
	# Employee Policy Management: First ERP Login / Policy Employee Type on Employee, sample categories.
	"alpinos.policy_management.setup.setup",
	"alpinos.employee_onboarding_custom_fields.setup_employee_onboarding_custom_fields",
	"alpinos.employee_field_visibility.execute",
	"alpinos.employee_onboarding_client_scripts.create_employee_onboarding_client_scripts",
	"alpinos.employee_naming_config.setup_employee_manual_naming",
	"alpinos.impersonate.create_impersonate_role",
	"alpinos.workflow_setup.execute",
	"alpinos.employee_onboarding_workflow_setup.execute",
	"alpinos.patches.v1_0.setup_job_applicant_workflow.execute",
	"alpinos.hrms_compat.carry_interview_rounds_over",
	"alpinos.page_setup.create_screening_page",
	"alpinos.overrides.interview_override.setup_interview_override",
	"alpinos.update_job_application_webform.update_web_form_script",
	"alpinos.customize_expense_claim.execute",
	"alpinos.employee_expense_claim_button.execute",
	"alpinos.patches.create_hrms_email_templates.execute",
	"alpinos.job_requisition_automation.create_job_requisition_client_script",
	"alpinos.work_from_home_request_automation.create_work_from_home_client_script",
	"alpinos.attendance_request_automation.create_attendance_request_client_script",
	"alpinos.attendance_request_automation.create_employee_checkin_client_script",
	"alpinos.essl_sync.get_essl_settings",
	"alpinos.attendance_request_custom_fields.setup_attendance_request_custom_fields",
	"alpinos.attendance_request_workflow_setup.execute",
	# Employee.salary_category: the Monthly Attendance Batch picks employees by it. Before
	# salary_visibility below, which moves it to permlevel 1 with the other salary fields.
	"alpinos.employee_custom_fields.setup_employee_custom_fields",
	"alpinos.salary_category_setup.seed_salary_categories",
	"alpinos.buyer_assignment.setup_assignment_roles",
	"alpinos.sales_order_authority.setup_sales_officer_permissions",
	"alpinos.attendance_batch_workflow_setup.execute",
	"alpinos.leave_application_custom_fields.setup_leave_application_custom_fields",
	"alpinos.work_from_home_custom_fields.setup_work_from_home_custom_fields",
	"alpinos.employee_probation_automation.setup_employee_probation",
	"alpinos.salary_visibility.setup_employee_salary_field_permissions",
	"alpinos.raven_notifications.setup_raven_notification_bot",
	"alpinos.designation_branch_policy.setup_designation_branch_policy",
	"alpinos.patches.create_attendance_widget.execute",
	"alpinos.patches.create_hr_lifecycle_widget.execute",
	"alpinos.patches.create_missing_checkin_widget.execute",
	"alpinos.patches.create_approvals_widget.execute",
	"alpinos.approval_access.setup_approvals_access",
	"alpinos.patches.create_outside_geo_widget.execute",
	# after every Home widget above: My Workday goes first and takes the place of the
	# check-in, calendar and birthdays blocks those patches keep adding
	"alpinos.my_workday.place_on_home",
	"alpinos.data_import_shortcuts.ensure_allow_import",
	"alpinos.sales_order_custom_fields.setup_sales_order_custom_fields",
	"alpinos.ecom_sales_order_custom_fields.setup_ecom_sales_order_fields",
	# Changes(HP) #127: the unique Customer's Purchase Order claim on Sales Order
	"alpinos.so_po_guard.setup_fields",
	"alpinos.item_hsn.setup",
	"alpinos.sales_order_offline_buyer.ensure_customer_title_in_link",
	"alpinos.post_delivery_custom_fields.setup_post_delivery_fields",
	"alpinos.forced_close.setup_forced_close_fields",
	"alpinos.opportunity_custom_fields.setup_opportunity_custom_fields",
	"alpinos.quotation_custom_fields.setup_quotation_custom_fields",
	"alpinos.sales_order_scheme_damage_migration.run_sales_order_scheme_damage_split_migration",
	"alpinos.item_custom_fields.setup_item_custom_fields",
	"alpinos.product_bundle_sync.backfill_product_bundles",
	"alpinos.offline_buyer_api.seed_customer_types",
	"alpinos.assigned_visibility.setup_visibility_roles",
	"alpinos.stock_entry_custom_fields.setup_stock_entry_custom_fields",
	"alpinos.pick_list_custom_fields.setup_pick_list_custom_fields",
	"alpinos.sales_order_client_script.create_sales_order_client_script",
	"alpinos.opportunity_client_script.create_opportunity_client_script",
	"alpinos.stock_entry_client_script.create_stock_entry_client_script",
	"alpinos.quotation_client_script.create_quotation_client_script",
	"alpinos.pick_list_client_script.create_pick_list_client_script",
	"alpinos.item_customer_access.create_item_customer_access_client_script",
	"alpinos.item_hide_stock_dashboard.create_item_hide_stock_dashboard_client_script",
	"alpinos.workflow_role_access.execute",
	"alpinos.web_form_update.execute",
	"alpinos.sales_order_print_format_patch.execute",
	"alpinos.pick_list_print_format.execute",
	"alpinos.after_submit_sync.ensure_after_submit_fields",
	# --- Purchase Inward module (BRD "Purchase Inward Part -1") ---------------
	# Order matters: fields before roles (the DocPerm matrix validates against a
	# doctype that must already carry its custom fields), roles before warehouses
	# (which name the excess-override role in Stock Settings).
	"alpinos.purchase.purchase_order_fields.setup_purchase_order_fields",
	# Purchase notes 26 Nov 2026 (point 3): vendor-wise instructions on the Supplier.
	"alpinos.purchase.supplier_terms.setup_supplier_terms_fields",
	"alpinos.purchase.purchase_order_approval.setup_purchase_order_approval",
	# After the approval setup: Force Close anchors its section on custom_approval_status
	# and adds Force Closed to that field's options.
	"alpinos.purchase.purchase_order_force_close.setup_force_close_fields",
	# GST on the order (not a BRD requirement -- GST appears nowhere in it). Fields
	# only; the templates and Tax Rules are created by
	# purchase_gst.create_purchase_gst_masters when an accountant asks for them.
	"alpinos.purchase.purchase_gst.setup_purchase_gst_fields",
	# PI-47: line GST fields and the Input GST accounts the order's tax rows post to.
	"alpinos.purchase.po_gst.setup_po_gst_fields",
	"alpinos.purchase.po_gst.setup_input_gst_accounts",
	"alpinos.purchase.purchase_receipt_fields.setup_purchase_receipt_fields",
	"alpinos.purchase.purchase_invoice_fields.setup_purchase_invoice_fields",
	"alpinos.purchase.roles.setup_purchase_roles",
	"alpinos.purchase.warehouses.setup_purchase_warehouses",
	# Behaviour layer: client scripts, page access and print formats all need the
	# doctypes and roles above to exist first.
	"alpinos.purchase.qc_client.create_purchase_qc_client_script",
	"alpinos.purchase.inward_list_api.setup_inward_list_page_access",
	"alpinos.purchase.po_list_api.setup_po_list_page_access",
	"alpinos.purchase.workspace.setup_entry_page_access",
	"alpinos.purchase.workspace.setup_purchase_workspace",
	"alpinos.purchase.inward_client.execute",
	"alpinos.purchase.purchase_order_approval.create_purchase_order_approval_client_script",
	"alpinos.purchase.qc_list_api.setup_qc_list_page_access",
	"alpinos.purchase.grn_list_api.setup_grn_list_page_access",
	"alpinos.purchase.invoice_list_api.setup_invoice_page_access",
	"alpinos.purchase.quarantine_list_api.setup_quarantine_page_access",
	"alpinos.purchase.print_formats.execute",
	# --- Production masters (Item, BOM, Process, Machine) --------------------
	# Same ordering rule as Purchase: custom fields first, then the roles whose
	# permission matrix validates against doctypes that must already carry them,
	# then the workspace, which only links what by then exists.
	"alpinos.production.item_fields.setup_item_fields",
	"alpinos.production.bom_fields.setup_bom_fields",
	# The Sub PO is a real Work Order, so the only thing it needs added is the link
	# back to its Parent (see alpinos.production.work_order_fields).
	"alpinos.production.work_order_fields.setup_work_order_fields",
	"alpinos.production.roles.setup_production_roles",
	# Starter data last among the masters: it inserts real records, so the doctypes and
	# their permissions must already be settled.
	"alpinos.production.seed.execute",
	"alpinos.production.workspace.execute",
	"alpinos.production.print_formats.execute",
	# --- Store Planning / Material Management (appended) ---------------------
	# Fields first (MR / Stock Entry custom fields, naming series), then Store Planning's
	# Work Order / Process fields, then the store roles and their page access, then the
	# MR / Issue / Return print formats.
	"alpinos.production.material_fields.setup_material_fields",
	"alpinos.production.store_planning_fields.setup_store_planning_fields",
	"alpinos.production.roles.setup_store_roles",
	"alpinos.production.workspace.setup_store_page_access",
	"alpinos.production.material_print_formats.execute",
	# --- Phase 4+ (Execution / QC / Filling / Inventory / Dispatch / Reports) --------
	# Fields first (Work Order / Item / Production Settings defaults), then the builders'
	# own setups (each imported lazily and skipped when not deployed yet -- see
	# alpinos.production.phase4_fields.run_builder_setups), then roles + permissions on
	# whatever doctypes exist by then, then page access and the workspace shortcuts.
	# (The new Execution Status values reach the Select through setup_work_order_fields
	# above, which already re-runs every migrate.)
	"alpinos.production.phase4_fields.setup_phase4_fields",
	"alpinos.production.phase4_fields.run_builder_setups",
	"alpinos.production.phase4_permissions.setup_phase4_permissions",
	"alpinos.production.phase4_fields.setup_phase4_access",
	# Stock by Item, Batch, MRP and Location: the MRP Batch inventory dimension (its fields
	# land on every stock document), after every step that adds the fields it sits beside.
	"alpinos.mrp_batch.setup",
	# The Item's MRPs tab (sales-side Multiple MRP).
	"alpinos.item_mrp.setup",
	# Offline Sales build 1: Sales Officer / Sales Manager rows, settings defaults, Quotation Buyer.
	"alpinos.offline_sales.setup.execute",
	# Buyer Order Request acknowledgement PDF (doc Section 2).
	"alpinos.offline_sales.order_ack_print.execute",
	# Quotation PDF (doc Section 5, 22), the Quotation's default print format.
	"alpinos.offline_sales.quotation_print.execute",
	# Changes(HP) #110: Pick List Submitted On.
	"alpinos.afr_export.setup",
	# Goods Return (FSD Document 1): roles and permissions, inside the perm_seed window.
	"alpinos.goods_return.setup.execute",
	# Read-only Stock / Accounts Settings for the roles whose screens read them; import pages' roles.
	"alpinos.settings_read_access.setup",
	# doc Section 8 list views (columns, filters, newest first) for the Offline Sales doctypes.
	"alpinos.offline_sales.list_views.setup",
	# Last: after the steps that rebuild print formats (core_customizations).
	"alpinos.core_customizations.keep_v15_print_cells",
	"alpinos.core_customizations.keep_v15_hidden_empty_fields",
	"alpinos.core_customizations.keep_v15_silent_notifications",
	"alpinos.core_customizations.keep_v15_optional_expense_payable",
	# SO / PL / DN Change & Cancellation: AFR download fields and the Order Request Bot.
	"alpinos.order_requests.setup.after_migrate",
	# Last: permissions seeded by an earlier migrate go back to what Role Permissions Manager
	# had; only rows seen for the first time keep what the matrices above wrote.
	"alpinos.company_scope.perm_seed.finish",
	# Raven search: queue a catch-up of the messages Frappe's index update skipped (see the file).
	"alpinos.raven_search_sync.after_migrate",
]

# Uninstallation
# ------------

# before_uninstall = "alpinos.uninstall.before_uninstall"
# after_uninstall = "alpinos.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "alpinos.utils.before_app_install"
# after_app_install = "alpinos.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "alpinos.utils.before_app_uninstall"
# after_app_uninstall = "alpinos.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "alpinos.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# Changes(HP) #22: channel by role (alpinos.channel_access) on top of the assigned-only rule.
# Query conditions are ANDed; the channel has_permission hooks only ever deny, so the
# assigned-visibility hooks listed before them still decide everything else.
permission_query_conditions = {
	"Buyer Master": "alpinos.buyer_assignment_visibility.buyer_master_query_conditions",
	"Opportunity": "alpinos.buyer_assignment_visibility.opportunity_query_conditions",
	"Quotation": "alpinos.buyer_assignment_visibility.quotation_query_conditions",
	"Sales Order": [
		"alpinos.channel_access.sales_order_query_conditions",
		"alpinos.buyer_assignment_visibility.sales_order_query_conditions",
	],
	"Pick List": [
		"alpinos.assigned_visibility.pick_list_query_conditions",
		"alpinos.channel_access.pick_list_query_conditions",
		"alpinos.buyer_assignment_visibility.pick_list_query_conditions",
	],
	"Delivery Note": [
		"alpinos.assigned_visibility.delivery_note_query_conditions",
		"alpinos.channel_access.delivery_note_query_conditions",
		"alpinos.buyer_assignment_visibility.delivery_note_query_conditions",
	],
	"Salary Slip": "alpinos.salary_visibility.salary_slip_query_conditions",
	# Goods Return: a Coordinator sees the requests of their channels, an Executive all.
	"Goods Return Request": "alpinos.goods_return.access.query_conditions",
	# Change & Cancellation requests: the channels the user may see (spec Section 2).
	"Order Change and Cancellation Request": "alpinos.order_requests.access.request_query_conditions",
	# Company-wise access: rows of the companies the user may see (alpinos.company_scope).
	"*": "alpinos.company_scope.permissions.query_conditions",
}

has_permission = {
	"Buyer Master": "alpinos.buyer_assignment_visibility.buyer_master_has_permission",
	"Opportunity": "alpinos.buyer_assignment_visibility.opportunity_has_permission",
	"Quotation": "alpinos.buyer_assignment_visibility.quotation_has_permission",
	"Sales Order": [
		"alpinos.channel_access.sales_order_has_permission",
		"alpinos.buyer_assignment_visibility.sales_order_has_permission",
		"alpinos.sales_order_authority.sales_order_has_permission",
	],
	"Pick List": [
		"alpinos.assigned_visibility.pick_list_has_permission",
		"alpinos.channel_access.pick_list_has_permission",
		"alpinos.buyer_assignment_visibility.pick_list_has_permission",
	],
	"Delivery Note": [
		"alpinos.assigned_visibility.delivery_note_has_permission",
		"alpinos.channel_access.delivery_note_has_permission",
		"alpinos.buyer_assignment_visibility.delivery_note_has_permission",
	],
	"Salary Slip": "alpinos.salary_visibility.salary_slip_has_permission",
	"Order Change and Cancellation Request": "alpinos.order_requests.access.request_has_permission",
	"Goods Return Request": "alpinos.goods_return.access.has_permission",
	# Company-wise access: the user's roles in the document's company decide (deny-only).
	"*": "alpinos.company_scope.permissions.has_permission",
}

# Raven permissions (override from Alpinos, without touching raven app)
# Ensures Raven can list channels/messages by membership (helps imports + visibility).


# DocType Class
# ---------------
# Override standard doctype classes

override_whitelisted_methods = {
	# Changes(HP) #116: the Settings dialog reads a user's own preferences back (Doc View etc.).
	"frappe.client.get_value": "alpinos.user_settings_compat.get_value",
	# Changes(HP) #110: the Accounts Format Report's own Export is logged per row.
	"frappe.desk.query_report.export_query": "alpinos.afr_export.export_query",
	# SO / PL / DN Change & Cancellation spec 9.5: a masked invoice number stays masked in the
	# standard list / report view and its Export
	"frappe.desk.reportview.get": "alpinos.order_requests.desk_mask.get",
	"frappe.desk.reportview.get_list": "alpinos.order_requests.desk_mask.get_list",
	"frappe.desk.reportview.export_query": "alpinos.order_requests.desk_mask.export_query",
	# Tolerate broken/unreachable images so one bad item image doesn't fail the
	# whole PDF ("PDF generation failed because of broken image links").
	"frappe.utils.print_format.download_pdf": "alpinos.pdf_tolerant.download_pdf",
	# No "Invalid wkhtmltopdf version" popup in the print view (Purchase Order etc.): the
	# installed wkhtmltopdf prints every PDF here; nothing else is to be installed.
	"frappe.utils.pdf.is_wkhtmltopdf_valid": "alpinos.pdf_tolerant.is_wkhtmltopdf_valid",
	"erpnext.crm.doctype.opportunity.opportunity.make_quotation": (
		"alpinos.opportunity_make_quotation.make_quotation"
	),
	"erpnext.accounts.party.get_party_details": "alpinos.item_details.get_party_details",
	"erpnext.accounts.party.set_taxes": "alpinos.item_details.set_taxes",
	"erpnext.stock.get_item_details.get_item_details": "alpinos.item_details.get_item_details",
	"erpnext.stock.get_item_details.get_item_tax_template": "alpinos.item_details.get_item_tax_template",
	# HRMS 16 Employee form: offer only the assignments the user may read (see hrms_compat).
	"hrms.overrides.employee_master.get_assignable_masters": "alpinos.hrms_compat.get_assignable_masters",
	# Workflow buttons offer only transitions whose role the user holds in the document's company.
	"frappe.model.workflow.get_transitions": "alpinos.company_scope.api.get_transitions",
}

override_doctype_class = {
	# Naming only: ERPNext names a BOM in code, so the FRD's BOM-.#### series cannot be
	# set as a naming rule (see alpinos.production.bom_naming).
	"BOM": "alpinos.production.bom_naming.AlpinosBOM",
	# Naming only, and only for a Sub PO: PO-001-A reads off the Parent, which a naming
	# series cannot do (see alpinos.production.work_order_naming). A Work Order with
	# no Parent keeps its own MFG-WO- name, and nothing else is changed.
	"Work Order": "alpinos.production.work_order_naming.AlpinosWorkOrder",
	"Sales Order": "alpinos.overrides.sales_order_override.CustomSalesOrder",
	"Customer": "alpinos.overrides.customer_override.CustomCustomer",
	"Pick List": "alpinos.overrides.pick_list_override.CustomPickList",
	"Job Applicant": "alpinos.overrides.job_applicant_override.CustomJobApplicant",
	"Expense Claim": "alpinos.customize_expense_claim.ExpenseClaimOverride",
	"Interview": "alpinos.overrides.interview_override.CustomInterview",
	"Employee Onboarding": "alpinos.overrides.employee_onboarding_override.CustomEmployeeOnboarding",
	"Job Opening": "alpinos.overrides.job_opening_override.CustomJobOpening",
	"Attendance Request": "alpinos.overrides.attendance_request_override.CustomAttendanceRequest",
	"Employee Checkin": "alpinos.overrides.employee_checkin_override.CustomEmployeeCheckin",
	"Leave Application": "alpinos.overrides.leave_application_override.CustomLeaveApplication",
	"Shift Request": "alpinos.overrides.shift_request_override.CustomShiftRequest",
	"User": "alpinos.overrides.user_override.CustomUser",
	"Delivery Note": "alpinos.overrides.delivery_note_override.CustomDeliveryNote",
	# Change & Cancellation spec 9.4/9.5: an invoice PDF under a pending request is not served.
	"File": "alpinos.order_requests.guards.GuardedFile",
}

# Document Events
# ---------------
# Hook on document methods and events

# `.FYS.` = short financial year (2026-27 -> 2627) in a naming series (purchase/naming.py).
naming_series_variables = {"FYS": "alpinos.purchase.naming.parse_fys"}

doc_events = {
	# SO / PL / DN Change & Cancellation spec 9.5: Post Dispatch shows a copy of the invoice number
	"Post Dispatch": {
		"onload": "alpinos.order_requests.guards.post_dispatch_onload",
		"validate": "alpinos.order_requests.guards.post_dispatch_validate",
	},
	# Raven search: Frappe's index update stops before Raven's index, so Raven Messages are
	# indexed here while that is so (alpinos/raven_search_sync.py).
	"Raven Message": {
		"on_update": "alpinos.raven_search_sync.on_update",
		"on_trash": "alpinos.raven_search_sync.on_trash",
	},
	# BRD 6 "Purchase Invoice & Payment". The status here is derived from what Accounts
	# recorded in Tally, which is a different fact from ERPNext's ledger status -- so it
	# lives in its own field and recompute_payment_state is its only writer.
	"Purchase Invoice": {
		# Financial-year-wise ID (POR- / INW- / GRN- / PIV- ...).
		"before_insert": "alpinos.purchase.naming.before_insert",
		# PI-86 / PI-91: before ERPNext's own validate, whose due-date check would otherwise
		# answer a future Supplier Invoice Date with "Due Date cannot be before ..." first.
		"before_validate": "alpinos.purchase.purchase_invoice.before_validate",
		"validate": [
			# GST from each line's GST % first: the payable / pending figures the module
			# derives next are read from the grand total this produces.
			"alpinos.purchase.po_gst.apply_invoice_gst",
			"alpinos.purchase.purchase_invoice.validate",
		],
		# Links the Purchase Inward and moves it to Payment Pending.
		"after_insert": ["alpinos.purchase.purchase_invoice.after_insert"],
		"before_submit": ["alpinos.purchase.purchase_invoice.before_submit"],
		# BEFORE, not on_: Frappe runs before_update_after_submit from
		# run_before_save_methods, so the BR-UNF-03 lock and the recomputed pending
		# amounts are written by the same save -- the same reason Purchase Inward uses it.
		"before_update_after_submit": [
			"alpinos.purchase.purchase_invoice.before_update_after_submit"
		],
		# AFTER the row is written: rolls a Completed invoice onto its Purchase Inward.
		"on_update_after_submit": [
			"alpinos.purchase.purchase_invoice.on_update_after_submit"
		],
		"on_cancel": ["alpinos.purchase.purchase_invoice.on_cancel"],
		"on_trash": ["alpinos.purchase.purchase_invoice.on_trash"],
	},
	# A Supplier Payment recorded on a module invoice posts a Payment Entry; cancelling that
	# entry marks the payment row Cancelled and recomputes what is still owed.
	"Payment Entry": {
		"on_cancel": ["alpinos.purchase.purchase_invoice.payment_entry_on_cancel"],
	},
	"Purchase Order": {
		# Financial-year-wise ID (POR- / INW- / GRN- / PIV- ...).
		"before_insert": "alpinos.purchase.naming.before_insert",
		"before_validate": [
			# Changing the supplier on a saved order must not keep the old supplier's
			# address / contact, or ERPNext's party check rejects the save.
			"alpinos.purchase.purchase_order_fields.refresh_supplier_party_fields",
			# Before the controller's own validate(), which computes Grand Total from Rate
			# and Discount and throws its own (confusing) error first if Discount leaves a
			# line negative.
			"alpinos.purchase.purchase_order_fields.validate_rate_and_discount",
			# PO Type is multi-valued now. before_validate, so the reqd check and every
			# rule below sees the one canonical shape whatever the caller sent.
			"alpinos.purchase.purchase_order_fields.normalize_inward_type",
			# GST rows of the wrong kind (CGST/SGST on an inter-state order, or the reverse)
			# go before India Compliance's validate sees them; apply_item_gst rebuilds them.
			"alpinos.purchase.po_gst.drop_mismatched_gst_rows",
		],
		"validate": [
			"alpinos.purchase.purchase_order_fields.normalize_estimated_arrival",
			"alpinos.purchase.purchase_order_fields.validate_driver_contact_no",
			"alpinos.purchase.purchase_order_fields.validate_duplicate_items",
			"alpinos.purchase.purchase_order_fields.validate_no_item_templates",
			"alpinos.purchase.purchase_order_fields.validate_no_past_dates",
			# The PO Type is what every inward against the order is raised as.
			"alpinos.purchase.purchase_order_fields.validate_items_match_po_type",
			# Before the edit guard: stamping the GSTIN and deriving the tax category is
			# part of building the order, not an edit of one awaiting approval.
			"alpinos.purchase.purchase_gst.set_gst_tax_category",
			# PI-47: GST % from the Item on each line, after the GSTINs above are stamped.
			"alpinos.purchase.po_gst.fill_line_hsn",
			"alpinos.purchase.po_gst.apply_item_gst",
			# VAL-PO-08 / BR-PO-12: an order awaiting approval is locked for editing.
			"alpinos.purchase.purchase_order_approval.assert_editable",
		],
		# before_*, not on_*: Frappe runs these from run_before_save_methods, so the
		# status, the stamp and the BRD 3.2 audit row are written by the same save.
		"before_submit": [
			# BR-PO-04 first: submitting IS approving, so the role gate has to sit here
			# and not only on the Approve button.
			"alpinos.purchase.purchase_order_approval.assert_may_approve",
			# Every item needs a GST % in the Item master (desk Submit / API included).
			"alpinos.purchase.po_gst.assert_items_have_gst",
			"alpinos.purchase.purchase_order_approval.stamp_on_submit",
		],
		"before_cancel": "alpinos.purchase.purchase_order_approval.stamp_on_cancel",
	},
	"Purchase QC": {"before_insert": "alpinos.purchase.naming.before_insert"},
	"Purchase Quarantine": {"before_insert": "alpinos.purchase.naming.before_insert"},
	"Purchase Inward": {
		# Financial-year-wise ID (POR- / INW- / GRN- / PIV- ...).
		"before_insert": "alpinos.purchase.naming.before_insert",
		"validate": "alpinos.purchase.inward_api.validate_merge_link",
		"before_submit": [
			"alpinos.purchase.roles.assert_can_submit_inward",
			"alpinos.purchase.inward_api.assert_submit_transition"
		]
	},
	"Purchase Receipt": {
		# Financial-year-wise ID (POR- / INW- / GRN- / PIV- ...).
		"before_insert": "alpinos.purchase.naming.before_insert",
		# A batch-tracked GRN row links the Batch its code names (made when missing), then the
		# Batch / MRP of each GRN row comes from the batch and MRP on it.
		"before_validate": [
			"alpinos.purchase.batches.fill_grn_batches",
			"alpinos.mrp_batch_hooks.purchase_receipt_before_validate",
		],
		"validate": "alpinos.purchase.purchase_receipt_fields.validate_grn_fields",
		"before_update_after_submit": (
			"alpinos.purchase.purchase_receipt_fields.validate_grn_status"
		),
		"before_submit": [
			"alpinos.purchase.roles.assert_can_submit_grn",
			# VAL-GRN-03 / VAL-QC-20: name everything that is missing, in one pass.
			"alpinos.purchase.purchase_receipt_fields.validate_grn_completeness"
		],
		"on_submit": "alpinos.purchase.hooks_glue.purchase_receipt_on_submit",
		# BRD 5.3: the GRN must be cancellable BEFORE its QC and inward. before_cancel puts
		# the QC samples back while the ledger is still intact (otherwise the cancel dies
		# with NegativeStockError on the sample Stock Entry).
		"before_cancel": "alpinos.purchase.hooks_glue.purchase_receipt_before_cancel",
		# BR-GRN-07: a cancelled GRN must stop reading "Completed" on the receipt and on
		# the parent Purchase Inward. Also the only window in which ignore_linked_doctypes
		# survives (PurchaseReceipt.on_cancel reassigns it) and still precedes frappe's
		# check_no_back_links_exist.
		"on_cancel": "alpinos.purchase.hooks_glue.purchase_receipt_on_cancel"
	},
	"Job Requisition": {
		"before_insert": "alpinos.job_requisition_automation.set_requested_by",
		"validate": [
			"alpinos.job_requisition_automation.set_requested_by",
			"alpinos.job_requisition_automation.fetch_designation_details",
			"alpinos.job_requisition_automation.validate_salary_range",
			"alpinos.job_requisition_automation.validate_job_requisition"
		],
		"before_save": [
			"alpinos.job_requisition_automation.update_approval_fields",
			"alpinos.job_requisition_automation.fetch_reporting_manager"
		],
		"on_update": [
			"alpinos.job_requisition_automation.create_published_job_opening_on_live",
			"alpinos.job_requisition_automation.sync_status_with_job_opening",
			"alpinos.raven_notifications.notify_job_requisition"
		]
	},
	"Leave Application": {
		# Alpino works a full Saturday, so it cannot be halved -- the same rule Work From
		# Home Request already carries.
		"validate": [
			"alpinos.leave_application_rules.block_saturday_half_day",
			# HRMS #16: a day is either Leave or Work From Home, never both.
			"alpinos.wfh_leave_exclusion.block_leave_when_wfh_exists",
		],
		# Every step, including the final approval, is a workflow_state change on on_update
		# (a submit runs on_update too); an on_submit hook as well sent "Approved" twice.
		"on_update": "alpinos.raven_notifications.notify_leave_application"
	},
	"Expense Claim": {
		"on_update": "alpinos.raven_notifications.notify_expense_claim",
		"on_submit": "alpinos.raven_notifications.notify_expense_claim",
		"on_update_after_submit": "alpinos.raven_notifications.notify_expense_claim"
	},
	"Job Opening": {
		"before_save": [
			"alpinos.job_opening_automation.set_job_application_route",
			"alpinos.job_opening_automation.set_source_urls"
		],
		"on_update": "alpinos.job_opening_automation.ensure_job_application_route"
	},
	"Job Applicant": {
		"before_insert": "alpinos.job_applicant_automation.auto_populate_from_job_opening",
		"before_save": [
			"alpinos.job_applicant_automation.auto_populate_from_job_opening",
			"alpinos.job_applicant_automation.generate_candidate_id",
			"alpinos.job_applicant_automation.update_screening_status_automatically"
		],
		"after_insert": "alpinos.job_applicant_automation.process_web_form_submission"
	},
	"Interview": {
		"after_insert": "alpinos.job_applicant_automation.update_screening_status_on_interview_created",
		"on_update": [
			"alpinos.job_applicant_automation.update_screening_status_on_interview_status_change",
			"alpinos.job_applicant_automation.send_interview_scheduled_emails",
		]
	},
	"Quotation": {
		"before_validate": [
			"alpinos.quotation_validate.before_validate_quotation_alpinos",
			# Offline Sales, Section 5: status and stamps only through the actions; quantity message.
			"alpinos.offline_sales.quotation.before_validate",
		],
		"validate": [
			"alpinos.quotation_validate.validate_quotation_alpinos",
			"alpinos.qty_flow.quotation_qty_remarks",
			# Offline Sales: the Quotation's Buyer, and a new one needs a ready buyer.
			"alpinos.offline_sales.catalog_gate.quotation_validate",
			# Section 5: defaults, one active Quotation per Opportunity, Sales Order pricing, payments.
			"alpinos.offline_sales.quotation.validate",
		],
		"after_insert": "alpinos.offline_sales.quotation.after_insert",
		"on_update": "alpinos.offline_sales.quotation.on_update",
		# Finalize / Cancel Quotation are the only way to submit / cancel (or discard) one; after
		# Finalize the commercial values are locked and payments change through their actions.
		"before_submit": "alpinos.offline_sales.quotation.before_submit",
		"before_cancel": "alpinos.offline_sales.quotation.before_cancel",
		"before_discard": "alpinos.offline_sales.quotation.before_discard",
		"before_update_after_submit": "alpinos.offline_sales.quotation.before_update_after_submit",
		"on_update_after_submit": "alpinos.offline_sales.quotation.on_update_after_submit",
	},
	# Offline Sales (alpinos.offline_sales): the buyer Activity Trail, and the Buyer Catalog rules.
	"Buyer Master": {
		"after_insert": "alpinos.offline_sales.buyer_rules.after_insert",
		"on_update": "alpinos.offline_sales.buyer_rules.on_update",
	},
	"Buyer Items": {
		"validate": "alpinos.offline_sales.catalog_gate.buyer_items_validate",
		"on_update": "alpinos.offline_sales.catalog_gate.buyer_items_on_update",
	},
	# Offline Sales, Section 3 (alpinos.offline_sales.opportunity): the lock and the document's
	# quantity message before ERPNext's validate; header, prices and totals after it; the trail.
	"Opportunity": {
		"before_validate": "alpinos.offline_sales.opportunity.before_validate",
		"validate": [
			"alpinos.opportunity_validate.validate_opportunity_alpinos",
			"alpinos.offline_sales.opportunity.validate",
		],
		"after_insert": "alpinos.offline_sales.opportunity.after_insert",
		"on_update": "alpinos.offline_sales.opportunity.on_update",
	},
	"Stock Entry": {
		"before_insert": "alpinos.stock_entry_hooks.set_entry_by",
		# Material Issue / Material Return (alpinos.production.material_issue). Every one of
		# these returns at once for a Stock Entry with no custom_entry_kind, so ordinary
		# stock entries are untouched. before_validate so the rules speak before ERPNext's
		# own validation does.
		"before_validate": [
			"alpinos.production.material_issue.se_before_validate",
			# Changes(HP) #82: a typed Batch Code becomes the Batch on receipt
			"alpinos.stock_entry_hooks.apply_batch_codes",
			# Batch / MRP: a receipt makes its lot, an issue or transfer takes lots by itself.
			"alpinos.mrp_batch_hooks.stock_entry_before_validate",
		],
		"on_submit": "alpinos.production.material_issue.se_on_submit",
		"before_cancel": "alpinos.production.material_issue.se_before_cancel",
		"on_cancel": "alpinos.production.material_issue.se_on_cancel",
		"before_update_after_submit": "alpinos.production.material_issue.se_before_update_after_submit",
		# Phase 4+ (appended): Production Transfer / Inventory Adjustment stock checks. The
		# wrapper is a no-op until alpinos.production.inventory_rules exists, and the rule
		# itself returns at once for entries it does not own.
		"validate": "alpinos.production.phase4_hooks.stock_entry_validate",
	},
	# Production Material Requests (alpinos.production.material_request). Only an MR that
	# carries custom_sub_production_order is touched; every other MR returns at once.
	"Material Request": {
		"before_validate": "alpinos.production.material_request.before_validate",
		"before_update_after_submit": "alpinos.production.material_request.before_update_after_submit",
		"before_cancel": "alpinos.production.material_request.before_cancel",
		"on_cancel": "alpinos.production.material_request.on_cancel",
	},
	"Pick List": {
		"before_validate": [
			"alpinos.pick_list_hooks.before_validate_pick_list",
			# Batch / MRP for every row, the Sales Order line's MRP first.
			"alpinos.mrp_batch_hooks.pick_list_before_validate",
		],
		"before_update_after_submit": [
			"alpinos.pick_list_hooks.before_update_after_submit_pick_list",
			# Change & Cancellation spec 9.3: restricted fields need an approved request once locked
			"alpinos.order_requests.guards.pick_list_before_update_after_submit",
		],
		"before_submit": "alpinos.order_requests.guards.pick_list_before_submit",
		"before_cancel": "alpinos.order_requests.guards.before_cancel",
		"onload": "alpinos.order_requests.guards.onload",
		"before_print": "alpinos.order_requests.guards.before_print",
		"validate": [
			"alpinos.order_requests.guards.pick_list_validate",
			"alpinos.pick_list_hooks.validate_pick_list",
			"alpinos.expiry_validation.validate_expiry_on_pick_list",
			"alpinos.qty_flow.pick_list_qty_remarks",
			"alpinos.partial_dispatch.validate_pick_list_partial",
			"alpinos.partial_po_ref.keep_part_invoice_no",
			"alpinos.mrp_batch_hooks.pick_list_validate",
			# Changes(HP) #108: no Pick List for an Only Invoice order
			"alpinos.only_invoice.pick_list_validate",
		],
		"after_insert": [
			"alpinos.workflow_engine.pick_list_after_insert",
			"alpinos.stock_reservation.reserve_for_pick_list",
		],
		"on_update": [
			"alpinos.workflow_engine.pick_list_on_update",
			"alpinos.dispatch_date_sync.pick_list_on_update",
		],
		"on_submit": [
			"alpinos.workflow_engine.pick_list_on_submit",
			# An order with no Delivery Note yet is valued from its pick, so the figure
			# appears when the list is signed off rather than only when stock ships.
			"alpinos.so_invoice_value.refresh_from_pick_list",
			# Changes(HP) #110: when it was submitted (Accounts Format Report)
			"alpinos.afr_export.pick_list_on_submit",
		],
		"on_update_after_submit": [
			"alpinos.after_submit_sync.pick_list_on_update_after_submit",
			"alpinos.dispatch_date_sync.pick_list_on_update_after_submit",
			"alpinos.so_invoice_value.refresh_from_pick_list",
		],
		"on_cancel": [
			"alpinos.workflow_engine.pick_list_on_cancel",
			"alpinos.stock_reservation.release_for_cancelled_pick_list",
			"alpinos.so_invoice_value.refresh_from_pick_list",
			"alpinos.order_requests.guards.on_cancel",
		],
	},
	"Delivery Note": {
		"before_validate": [
			"alpinos.delivery_note_hooks.strip_non_batch_item_batches",
			"alpinos.mrp_batch_hooks.delivery_note_before_validate",
		],
		"validate": [
			# Change & Cancellation spec 9.3, 9.6: restricted fields, LR / batch, DN creation
			"alpinos.order_requests.guards.delivery_note_validate",
			# Changes(HP) #108: no Delivery Note for an Only Invoice order
			"alpinos.only_invoice.delivery_note_validate",
			"alpinos.lr_number.normalise_delivery_note_lr",
			"alpinos.delivery_note_hooks.validate_delivery_note",
			"alpinos.expiry_validation.validate_expiry_on_delivery_note",
			"alpinos.qty_flow.delivery_note_qty_remarks",
			"alpinos.partial_dispatch.validate_delivery_note_partial",
			"alpinos.partial_po_ref.keep_part_invoice_no",
			# Phase 4+ (appended): VAL-DSP-02, only FG-Cleared batches may ship. No-op until
			# alpinos.production.dispatch_rules exists.
			"alpinos.production.phase4_hooks.delivery_note_validate",
		],
		"after_insert": "alpinos.workflow_engine.delivery_note_after_insert",
		"before_submit": "alpinos.order_requests.guards.delivery_note_before_submit",
		"before_update_after_submit": "alpinos.order_requests.guards.delivery_note_before_update_after_submit",
		"before_cancel": "alpinos.order_requests.guards.before_cancel",
		"on_trash": "alpinos.order_requests.guards.delivery_note_on_trash",
		"onload": "alpinos.order_requests.guards.onload",
		"before_print": "alpinos.order_requests.guards.before_print",
		"on_submit": [
			"alpinos.workflow_engine.delivery_note_on_submit",
			"alpinos.stock_reservation.release_leftover_after_delivery_note",
			"alpinos.so_invoice_value.refresh_from_delivery_note",
			# Opportunity to SO doc Section 2, 5.1: the buyer's "Your Order ... has been dispatched" email
			"alpinos.offline_sales.buyer_emails.delivery_note_on_submit",
		],
		"on_update": [
			"alpinos.after_submit_sync.delivery_note_on_update_draft",
			"alpinos.dispatch_date_sync.delivery_note_on_update",
		],
		"on_update_after_submit": [
			"alpinos.after_submit_sync.delivery_note_on_update_after_submit",
			"alpinos.dispatch_date_sync.delivery_note_on_update_after_submit",
			"alpinos.so_invoice_value.refresh_from_delivery_note",
		],
		"on_cancel": [
			"alpinos.workflow_engine.delivery_note_on_cancel",
			"alpinos.so_invoice_value.refresh_from_delivery_note",
			"alpinos.order_requests.guards.on_cancel",
		],
	},
	"Batch": {
		"before_validate": "alpinos.batch_hooks.compute_expiry_from_shelf_life",
	},
	# Stock with no Batch / MRP may leave only from the stock that has none (alpinos.mrp_batch).
	"Stock Ledger Entry": {
		"validate": "alpinos.mrp_batch.validate_outward_sle",
		# Stock received with a new MRP adds it to the Item's MRP table (alpinos.item_mrp).
		"on_submit": "alpinos.item_mrp.stock_ledger_on_submit",
	},
	"Item": {
		"before_insert": "alpinos.item_sequence.reorder_on_insert",
		"before_save": [
			"alpinos.item_sequence.reorder_on_save",
			"alpinos.item_hsn.restore",
		],
		"validate": [
			"alpinos.product_bundle_sync.force_bundle_non_stock",
			# IM-01..IM-10. Server-side because depends_on / mandatory_depends_on are
			# client-only, so the API and imports would otherwise walk straight past them.
			"alpinos.production.item_rules.apply_item_rules",
			"alpinos.item_mrp.item_validate",
			# PI-92: a template (Has Variant) needs no HSN/SAC; before India Compliance's check
			"alpinos.item_hsn.before_ic",
		],
		"on_update": [
			"alpinos.product_bundle_sync.sync_item_product_bundle",
			"alpinos.item_hsn.sync_done",
		],
	},
	"Work Order": {
		# SPO-02: a Sub PO is made by approving a Parent, never by hand. A Work Order with
		# no Parent link is an ordinary ERPNext Work Order and is left alone.
		# before_validate, NOT validate: a doc_events "validate" hook runs AFTER the
		# controller's own validate, and ERPNext's WorkOrder.validate_qty crashes first on
		# a value frappe handed it as a string ("'>' not supported between str and int").
		# The guard has to speak before ERPNext looks at the document at all.
		"before_validate": "alpinos.production.sub_order.block_manual_sub_order",
		"on_trash": "alpinos.production.sub_order.block_manual_sub_order_delete",
		# A Sub PO is submitted by Generate MR and cancelled with its Parent -- never from
		# the standard Work Order form (see alpinos.production.sub_order_view).
		"before_submit": "alpinos.production.sub_order_view.block_manual_sub_order_submit",
		"before_cancel": "alpinos.production.sub_order_view.block_manual_sub_order_cancel",
	},
	# A master that an open sub order points at is frozen while that work is outstanding
	# (see alpinos.production.guards).
	"Machine": {
		"validate": "alpinos.production.guards.guard_machine",
	},
	"Process Master": {
		"validate": "alpinos.production.guards.guard_process",
	},
	"Machine Type": {
		"validate": "alpinos.production.guards.guard_machine_type",
	},
	"BOM": {
		# Every BOM rule lives on the doctype, not on the screen that writes it: the
		# standard desk form, the REST API and an import all went past the versions that
		# used to sit in bom_api.save_bom (see alpinos.production.bom_rules).
		"validate": "alpinos.production.bom_rules.apply_bom_rules",
		# Frappe runs `validate` only for a normal save; a change to a SUBMITTED BOM (the Is
		# Default tick) goes through this hook instead, so the one-default rule rides on it too.
		"before_update_after_submit": "alpinos.production.bom_rules.apply_default_rule_after_submit",
	},
	"File": {
		"after_insert": [
			"alpinos.product_sale_files.make_product_sale_file_public",
			# an invoice PDF attached again ends Invoice Linking Pending (spec 11.6)
			"alpinos.order_requests.invoices.file_after_insert",
		],
		# Offline Sales, Section 5, 19: a Quotation payment proof is never deleted by a business user.
		"on_trash": "alpinos.offline_sales.quotation_payments.protect_proof_file",
	},
	# India Compliance's State spelling on every Indian Address, before it checks it
	"Address": {
		"before_validate": "alpinos.address_state.before_validate",
	},
	"Sales Order": {
		"after_insert": [
			"alpinos.sales_order_trail.record_creation",
			# Opportunity to SO doc Section 6: the Quotation gets "Sales Order Created" + its SO ID
			"alpinos.offline_sales.so_handoff.after_insert",
		],
		"on_update": [
			"alpinos.sales_order_trail.record_changes",
			# reasoned commercial changes of an order from a Quotation
			"alpinos.offline_sales.so_handoff.on_update",
		],
		"before_submit": "alpinos.offline_sales.so_handoff.before_submit",
		"on_trash": "alpinos.offline_sales.so_handoff.on_trash",
		"validate": [
			"alpinos.sales_order_offline_buyer.validate_sales_order_offline_buyer_customer",
			"alpinos.sales_order_offline_buyer.sync_sales_order_offline_buyer_fields",
			# Offline Sales: a new order / a submission needs an Approved buyer with its Buyer Catalog.
			"alpinos.offline_sales.catalog_gate.sales_order_gate",
			# Opportunity to SO doc Section 6: Quotation-only switch, one active order per Quotation,
			# Sales Officer cannot create from a Quotation, Billing GSTIN for Registered buyers.
			"alpinos.offline_sales.so_handoff.sales_order_validate",
			"alpinos.sales_order_api.validate_so_row_quantities",
			"alpinos.sales_order_api.validate_sales_order_pricing",
			# Multiple MRP: one MRP per SKU, and the MRP from the Item's MRP table on submit / import.
			"alpinos.sales_mrp.validate_sales_order_mrps",
			"alpinos.sales_order_api.validate_so_freebies_and_box_multiples",
			"alpinos.ecom_sales_order_api.validate_ecom_sales_order",
			"alpinos.dispatch_date_utils.validate_dispatch_date_on_save",
			"alpinos.workflow_engine.sales_order_validate",
			"alpinos.qty_flow.sales_order_qty_remarks",
			# Changes(HP) #127: one order per Customer's Purchase Order, also when two saves overlap
			"alpinos.so_po_guard.validate",
		],
		"on_submit": [
			"alpinos.workflow_engine.sales_order_on_submit",
			"alpinos.sales_order_trail.record_submission",
			"alpinos.sales_mrp.update_buyer_catalog_on_submit",
			# doc Section 6 8.3: Last Order Date + Linked Sales Order on the synced catalogue rows
			"alpinos.offline_sales.so_handoff.stamp_catalog_on_submit",
			# doc Section 7: "Fulfillment Handoff" in the order's trail
			"alpinos.offline_sales.so_handoff.on_submit",
		],
		"before_cancel": [
			"alpinos.workflow_engine.sales_order_before_cancel",
			"alpinos.order_requests.guards.before_cancel",
		],
		"onload": "alpinos.order_requests.guards.onload",
		"before_print": "alpinos.order_requests.guards.before_print",
		"on_cancel": [
			"alpinos.order_requests.guards.on_cancel",
			"alpinos.workflow_engine.sales_order_on_cancel",
			# the order's Quotation is back to Finalized for a replacement (doc Section 6)
			"alpinos.offline_sales.so_handoff.on_cancel",
			# Changes(HP) #127: a cancelled order gives its Customer's Purchase Order up
			"alpinos.so_po_guard.on_cancel",
		],
		"before_update_after_submit": [
			"alpinos.ecom_sales_order_api.validate_po_expiry_terminal_lock",
			"alpinos.order_requests.guards.sales_order_before_update_after_submit",
		],
	},
	"Employee Onboarding": {
		"before_validate": [
			"alpinos.employee_onboarding_automation.allow_hr_manager_to_save_without_mandatory_fields",
			"alpinos.employee_onboarding_webform.prepare_webform_temp_onboarding",
		],
		"validate": [
			"alpinos.employee_onboarding_automation.populate_from_job_applicant",
			"alpinos.designation_branch_policy.autofill_onboarding_policy",
			"alpinos.employee_onboarding_automation.calculate_probation_end_date",
			"alpinos.employee_onboarding_automation.validate_date_of_birth"
		],
		"before_save": [
			"alpinos.employee_onboarding_automation.populate_from_job_applicant",
			"alpinos.employee_onboarding_automation.handle_pre_onboarding_workflow"
		],
		"after_insert": [
			"alpinos.employee_onboarding_webform.process_webform_submission"
		],
		"on_update": [
			"alpinos.employee_onboarding_automation.handle_workflow_transition"
		]
	},
	"Employee": {
		"validate": [
			"alpinos.employee_probation_automation.calculate_probation_end_date",
			"alpinos.employee_suspension.stamp_suspension_date",
		],
		"on_update": [
			"alpinos.approval_access.grant_rm_role_for_employee",
			# HRMS v16 reads holidays only from Holiday List Assignments; see hrms_compat.
			"alpinos.hrms_compat.bridge_employee_holiday_list",
			# Employee Policy Management: a change of company, department, designation,
			# employment type or status re-evaluates the employee's policies (4.2.7).
			"alpinos.policy_management.engine.on_employee_update",
		]
	},
	"Work From Home Request": {
		"before_insert": "alpinos.work_from_home_request_automation.auto_populate_employee_and_approver",
		"validate": [
			"alpinos.work_from_home_request_automation.auto_populate_employee_and_approver",
			"alpinos.work_from_home_request_automation.enforce_single_day",
			"alpinos.work_from_home_request_automation.block_saturday_half_day",
			"alpinos.wfh_leave_exclusion.block_wfh_when_leave_exists",
		],
		"before_save": [
			"alpinos.work_from_home_request_automation.auto_populate_employee_and_approver",
			"alpinos.work_from_home_request_automation.enforce_single_day",
			"alpinos.work_from_home_request_automation.block_saturday_half_day",
			"alpinos.wfh_leave_exclusion.block_wfh_when_leave_exists",
		],
		"on_update": "alpinos.raven_notifications.notify_work_from_home"
	},
	"Attendance Request": {
		"validate": [
			"alpinos.attendance_request_automation.set_reporting_person",
			# Changes(HP) #6 / #7 / #20 -- regularisation can't point at the future
			# (On Duty excepted, #15), a Saturday can't be halved, and On Duty is
			# always a full day.
			"alpinos.attendance_request_rules.block_future_date_time",
			"alpinos.attendance_request_rules.block_half_day_when_on_duty",
			"alpinos.attendance_request_rules.block_saturday_half_day",
		],
		# Each approval step is a workflow_state change; the notifier keys on that.
		"on_update": "alpinos.raven_notifications.notify_attendance_request"
	},
	"Attendance": {
		"validate": [
			"alpinos.attendance_request_automation.validate_saturday_attendance_threshold",
			"alpinos.attendance_request_automation.mark_half_day_absent_below_threshold"
		],
		"after_insert": "alpinos.attendance_request_automation.populate_attendance_reason_after_insert",
		"after_submit": "alpinos.attendance_request_automation.populate_attendance_reason_after_submit"
	},
	"Employee Checkin": {
		# A punch on an already auto-marked day re-opens and recomputes that day's
		# Attendance, so late or out-of-order punches still fold in.
		"after_insert": "alpinos.attendance_healer.heal_on_checkin"
	},
	# UAT only: "UAT – " before every email subject, from the site's email_subject_prefix
	# config (Live has none).
	"Email Queue": {
		"before_insert": "alpinos.email_subject_prefix.add_subject_prefix"
	}
}

# Company-wise access (alpinos.company_scope): the write guard on every document, numbering
# per company, company tags on masters and the syncs that keep roles and User Permissions in
# step with Company Membership. Added to the entries above rather than replacing them.
from alpinos.company_scope.wiring import add_doc_events as _add_company_scope_events

_add_company_scope_events(doc_events)

# Scheduled Tasks
# ---------------

scheduler_events = {
	"daily": [
		"alpinos.employee_onboarding_automation.send_scheduled_pre_onboarding_emails",
		"alpinos.approval_access.sync_reporting_manager_roles",
		"alpinos.workflow_engine.refresh_todays_dispatch",
		"alpinos.so_notifications.run_daily_so_notifications",
		# Quarantine documents remind the Store / QC teams on their own interval.
		"alpinos.purchase.quarantine.send_quarantine_reminders",
		# Company-wise access: undo ERPNext's Company User Permission drift.
		"alpinos.company_scope.sync.reconcile_all",
		# Order Fulfilment Report: background Club Download ZIPs are removed after 2 days.
		"alpinos.order_bundle_job.cleanup"
	],
	"cron": {
		# Change & Cancellation spec 11.6: records whose invoice is linked again leave Invoice Linking Pending.
		"*/15 * * * *": [
			"alpinos.order_requests.invoices.scheduled_sweep"
		],
		"*/5 * * * *": [
			"alpinos.essl_sync.sync_essl_logs",
			"alpinos.purchase.notifications.run_qc_sla_escalation"
		],
		"*/30 * * * *": [
			"alpinos.attendance_scheduler.process_auto_attendance_periodic"
		],
		# Offline Sales: buyers Pending Approval for 48 hours are escalated to their POCs.
		"7 * * * *": [
			"alpinos.offline_sales.escalation.run"
		],
		# Offline Sales W6: Credit payment reminders, every calendar day at 08:00 (doc Section 5).
		"0 8 * * *": [
			"alpinos.offline_sales.payment_reminders.run"
		],
		"30 11 * * *": [
			"alpinos.attendance_alerts.notify_missing_checkins"
		],
		# Pre-mark Default-Present employees early (before the IST workday) so the punch-based
		# auto-attendance finds an Attendance already there and skips it.
		"15 1 * * *": [
			"alpinos.default_present.run_daily"
		],
		# Employee Policy Management: versions becoming effective today (records, deadlines,
		# announcement emails), then overdue acknowledgements and their emails.
		"10 0 * * *": [
			"alpinos.policy_management.jobs.run_daily"
		],
		# Employee Policy Management: announcement email results and automatic retries.
		"25 * * * *": [
			"alpinos.policy_management.jobs.run_hourly"
		]
	}
}

# Boot Info Extensions
# --------------------

extend_bootinfo = [
	# Frappe 16: alpinos pages open in their own Alpino sidebar, not by module (see the file).
	"alpinos.desk_shells.extend_bootinfo",
	"alpinos.customize_expense_claim.extend_bootinfo",
	"alpinos.item_display_config.extend_bootinfo",
	# Company-wise access: the switcher's companies and the active one (not cached with boot).
	"alpinos.company_scope.api.extend_bootinfo",
]

# Changes(HP) #143: a non-administrator lands on the Home page after logging in.
on_login = ["alpinos.desk_home.on_login"]

# Company-wise access: the `company` default follows the active company after a login.
on_session_creation = [
	"alpinos.company_scope.active.on_session_creation",
	# Employee Policy Management: the first ERP login is recorded and a joiner's policies assigned.
	"alpinos.policy_management.engine.on_session_creation",
]

# Testing
# -------

# before_tests = "alpinos.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "alpinos.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "alpinos.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# Monkey-patch OAuth server on every request to extend token expiry for Raven mobile app
before_request = [
	"alpinos.overrides.oauth_override.patch_oauth_server",
	# Batch No. on the standard Stock Ledger report's ordinary rows (read-only wrapper).
	"alpinos.stock_ledger_batch.patch",
	# Company-wise access: reports refuse other companies and drop their rows; a form opens
	# read-only in a company where the user only reads.
	"alpinos.company_scope.reports.patch",
	"alpinos.company_scope.permissions.patch_docinfo",
]
# A large Stock Ledger runs as a prepared report in a background worker.
before_job = ["alpinos.stock_ledger_batch.patch", "alpinos.company_scope.reports.patch"]
# after_request = ["alpinos.utils.after_request"]

# Job Events
# ----------
# before_job = ["alpinos.utils.before_job"]
# after_job = ["alpinos.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"alpinos.auth.validate"
# ]

# Automatically update python controller files with type annotations in this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }


from alpinos.quotation_obm_patch import apply_quotation_obm_customer_patch

apply_quotation_obm_customer_patch()

# Frappe v16 ships a malformed default print font; see print_compat.
from alpinos.print_compat import apply_print_font_fix, apply_print_style_fix

apply_print_font_fix()
apply_print_style_fix()

# Frappe 16.52 heatmap dashboard charts always fail; see desk_compat.
from alpinos.desk_compat import apply_heatmap_fix, apply_raven_push_fix

apply_heatmap_fix()
# Raven 3 silences every push on a developer-mode site; production opts back in (see desk_compat).
apply_raven_push_fix()
