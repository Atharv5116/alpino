"""Changes(HP) #139: Offline Sales Orders are created only from a Finalized Quotation.

Turns on Offline Sales Settings "Offline Sales Orders must come from a Finalized Quotation" once
(it was off since 13 Nov 2026). Only Invoice / RL No Invoice orders and the Standalone Sales
Orders rules (#140) still allow an order without a Quotation. A System Manager can turn it off
again on the Standalone Sales Orders page; this patch never runs a second time.
"""

import frappe


def execute():
	if not frappe.db.exists("DocType", "Offline Sales Settings"):
		return
	frappe.reload_doc("alpinos_development", "doctype", "standalone_sales_order_rule")
	frappe.reload_doc("alpinos_development", "doctype", "offline_sales_settings")
	frappe.db.set_single_value("Offline Sales Settings", "quotation_required_for_sales_order", 1)
