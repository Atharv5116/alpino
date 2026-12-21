"""Standalone Offline Sales Orders (Changes(HP) #139, #140).

#139: with Offline Sales Settings "Offline Sales Orders must come from a Finalized Quotation" on,
an Offline Sales Order is created from a Finalized Quotation (its Create Sales Order action,
so_handoff). An order with Only Invoice or RL No Invoice ticked may still be created on its own.

#140: an admin (System Manager) lists where else standalone orders are allowed. Each rule is a
combination of Channel, Customer Type and Buyer; a blank cell matches any, and a Customer Type
covers its child Customer Types (Alpino Customer Type "Parent Customer Type"). An order without a
Quotation is allowed when one rule matches it. The rules live in Offline Sales Settings and are
managed on the Standalone Sales Orders page, as Company Access is for companies.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr

from alpinos.offline_sales import SETTINGS

RULE_DOCTYPE = "Standalone Sales Order Rule"
RULE_FIELD = "standalone_sales_order_rules"
EXEMPT_FLAGS = (("custom_only_invoice", "Only Invoice"), ("custom_rl_no_invoice", "RL No Invoice"))
DEFAULT_CHANNEL = "Offline"  # a blank channel is an old Offline buyer (offline_sales.is_offline)
ADMIN_ROLE = "System Manager"


def _require_admin():
	if frappe.session.user != "Administrator" and ADMIN_ROLE not in frappe.get_roles():
		frappe.throw(_("Only a System Manager can change where standalone Sales Orders are allowed."), frappe.PermissionError)


def quotation_required():
	return bool(cint(frappe.db.get_single_value(SETTINGS, "quotation_required_for_sales_order")))


def rules():
	if not frappe.db.table_exists(RULE_DOCTYPE):
		return []
	return frappe.get_all(
		RULE_DOCTYPE,
		filters={"parenttype": SETTINGS, "parent": SETTINGS, "parentfield": RULE_FIELD},
		fields=["idx", "channel", "customer_type", "buyer", "buyer_name"],
		order_by="idx asc",
	)


def _type_children():
	cache = getattr(frappe.local, "_alp_type_children", None)
	if cache is None:
		cache = {}
		for row in frappe.get_all("Alpino Customer Type", fields=["name", "parent_customer_type"]):
			if row.parent_customer_type:
				cache.setdefault(row.parent_customer_type, []).append(row.name)
		frappe.local._alp_type_children = cache
	return cache


def covered_types(customer_type):
	"""The Customer Type and every Customer Type under it, at any depth."""
	if not customer_type:
		return []
	children, out, todo = _type_children(), [], [customer_type]
	while todo:
		name = todo.pop(0)
		if name in out:
			continue
		out.append(name)
		todo.extend(sorted(children.get(name, [])))
	return out


def order_facts(doc):
	"""Channel, Customer Type and Buyer of an order (from the order, else its Buyer Master)."""
	buyer = doc.get("custom_offline_buyer_master")
	if not buyer and doc.get("customer"):
		buyer = frappe.db.get_value("Buyer Master", {"customer": doc.get("customer")}, "name", order_by="creation asc")
	bm = frappe.db.get_value("Buyer Master", buyer, ["channel", "customer_type"], as_dict=True) if buyer else None
	return frappe._dict(
		channel=doc.get("custom_channel") or (bm and bm.channel) or DEFAULT_CHANNEL,
		customer_type=doc.get("custom_offline_buyer_customer_type") or (bm and bm.customer_type) or "",
		buyer=buyer or "",
	)


def matching_rule(facts):
	for rule in rules():
		if rule.channel and rule.channel != facts.channel:
			continue
		if rule.customer_type and facts.customer_type not in covered_types(rule.customer_type):
			continue
		if rule.buyer and rule.buyer != facts.buyer:
			continue
		return rule
	return None


def exempt_flag(doc):
	"""The label of the ticked Only Invoice / RL No Invoice box, or ""."""
	for field, label in EXEMPT_FLAGS:
		if cint(doc.get(field)):
			return label
	return ""


def standalone_allowed(doc):
	"""Why this Offline order may exist without a Quotation ("" when it may not)."""
	flag = exempt_flag(doc)
	if flag:
		return flag
	rule = matching_rule(order_facts(doc))
	return _("Standalone Sales Orders rule {0}").format(rule.idx) if rule else ""


# ------------------------------------------------------------------------------ settings


def validate_rules(settings_doc):
	"""Every rule names at least one of Channel / Customer Type / Buyer, and no rule repeats."""
	seen = set()
	for row in settings_doc.get(RULE_FIELD) or []:
		key = (cstr(row.channel), cstr(row.customer_type), cstr(row.buyer))
		if not any(key):
			frappe.throw(
				_("Standalone Sales Orders row {0}: choose a Channel, a Customer Type or a Buyer. An empty row would allow every order.").format(row.idx),
				title=_("Standalone Sales Orders"),
			)
		if key in seen:
			frappe.throw(_("Standalone Sales Orders row {0} repeats an earlier row.").format(row.idx), title=_("Standalone Sales Orders"))
		seen.add(key)


def _rule_out(rule):
	return {
		"channel": rule.channel or "",
		"customer_type": rule.customer_type or "",
		"buyer": rule.buyer or "",
		"buyer_name": rule.buyer_name or (frappe.db.get_value("Buyer Master", rule.buyer, "customer_business_name") if rule.buyer else ""),
		"covers": covered_types(rule.customer_type)[1:],
	}


@frappe.whitelist()
def get_config():
	"""For the Standalone Sales Orders page."""
	# company-scope: n/a (global settings, System Manager only)
	_require_admin()
	return {
		"required": quotation_required(),
		"rules": [_rule_out(r) for r in rules()],
		"exempt": [label for _f, label in EXEMPT_FLAGS],
		# for the page to show what a Customer Type covers before it is saved
		"types": frappe.get_all("Alpino Customer Type", fields=["name", "parent_customer_type"], order_by="name asc"),
	}


@frappe.whitelist()
def save_config(rules_json, required=None):
	"""Replace the rules (and, when given, the Quotation-only switch). System Manager only."""
	# company-scope: n/a (global settings, System Manager only)
	_require_admin()
	rows = json.loads(rules_json) if isinstance(rules_json, str) else (rules_json or [])
	settings = frappe.get_doc(SETTINGS)
	settings.set(RULE_FIELD, [])
	for row in rows:
		row = frappe._dict(row)
		settings.append(RULE_FIELD, {
			"channel": cstr(row.channel).strip() or None,
			"customer_type": cstr(row.customer_type).strip() or None,
			"buyer": cstr(row.buyer).strip() or None,
		})
	if required is not None:
		settings.quotation_required_for_sales_order = cint(required)
	settings.save()
	frappe.local._alp_type_children = None
	return get_config()


@frappe.whitelist()
def check_buyer(buyer):
	"""Would a standalone Offline Sales Order for this buyer be allowed, and by which rule."""
	# company-scope: n/a (reads one Buyer Master's channel and type; System Manager only)
	_require_admin()
	bm = frappe.db.get_value("Buyer Master", buyer, ["name", "customer", "channel", "customer_type", "customer_business_name"], as_dict=True)
	if not bm:
		frappe.throw(_("Buyer Master {0} not found.").format(buyer))
	facts = order_facts(frappe._dict(custom_offline_buyer_master=bm.name, customer=bm.customer, custom_channel=bm.channel))
	if (facts.channel or "") == "E-com":
		return {"facts": facts, "allowed": True, "why": _("E-com buyer: the Quotation rule is for Offline orders only.")}
	if not quotation_required():
		return {"facts": facts, "allowed": True, "why": _("The Quotation rule is off: every order may be created on its own.")}
	rule = matching_rule(facts)
	if rule:
		return {"facts": facts, "allowed": True, "rule": rule.idx, "why": _("Allowed by rule {0}.").format(rule.idx)}
	return {
		"facts": facts,
		"allowed": False,
		"why": _("Not allowed: an order for this buyer comes from a Finalized Quotation, unless Only Invoice or RL No Invoice is ticked."),
	}
