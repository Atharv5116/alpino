"""Employee Policy Management: after_migrate setup (fields on Employee, sample categories)."""

import frappe

#: 3.2: the sample categories HR starts with; HR adds, renames or deactivates them freely.
SAMPLE_CATEGORIES = (
	"HR Policy", "Leave Policy", "Attendance Policy", "IT & Information Security Policy", "Finance Policy",
	"Travel & Expense Policy", "Code of Conduct", "Workplace Safety Policy", "General Policy",
)


def setup():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields(
		{
			"Employee": [
				dict(
					fieldname="custom_first_erp_login",
					label="First ERP Login",
					fieldtype="Datetime",
					insert_after="user_id",
					read_only=1,
					no_copy=1,
					description="Recorded once, at the employee's first successful ERP login (policy onboarding).",
				),
				dict(
					fieldname="custom_policy_employee_type",
					label="Policy Employee Type",
					fieldtype="Select",
					options="\nNew Joiner\nExisting Employee",
					insert_after="custom_first_erp_login",
					read_only=1,
					no_copy=1,
				),
			]
		},
		ignore_validate=True,
	)
	if frappe.db.table_exists("Policy Category") and not frappe.db.count("Policy Category"):
		for name in SAMPLE_CATEGORIES:
			frappe.get_doc({"doctype": "Policy Category", "policy_category_name": name, "is_active": 1}).insert(
				ignore_permissions=True
			)
