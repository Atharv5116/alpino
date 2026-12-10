// Changes(HP) #57: entering or correcting a GST No. fetches the party's details. Everything
// fetched is written into the ordinary fields and stays editable -- the user can correct any
// of it afterwards, and correcting the GST No. itself fetches again.
function fetch_gst_details(frm, { silent = false } = {}) {
	const gstin = (frm.doc.gst_no || "").trim().toUpperCase();
	if (!gstin) return;
	if (frm.__gst_fetched_for === gstin) return;   // already fetched for this number
	frm.__gst_fetched_for = gstin;

	frappe.call({
		method: "alpinos.buyer_gst_fetch.fetch_gstin_details",
		args: { gstin },
		freeze: !silent,
		freeze_message: __("Fetching GST details…"),
		callback(r) {
			const res = r.message || {};
			if (!cint(res.ok)) {
				// Every failure says which kind it was, so "invalid number" and "the service
				// is down" do not look like the same problem.
				frm.__gst_fetched_for = null;
				if (!silent) {
					frappe.msgprint({
						title: __("GST Details"),
						message: res.message || __("Could not fetch details for this GST No."),
						indicator: res.reason === "invalid" ? "red" : "orange",
					});
				}
				return;
			}
			const d = res.data || {};
			const set_if = (field, value) => {
				if (value) frm.set_value(field, value);
			};
			set_if("customer_business_name", d.customer_business_name);
			set_if("gst_type", d.gst_type);
			fill_address_from_gst(frm, d);
			const missing = (res.missing || []).length;
			frappe.show_alert({ message: res.message, indicator: missing ? "orange" : "green" }, missing ? 12 : 5);
		},
	});
}

// The fetched address goes into the Addresses table: the form's own Address / City / State /
// Pincode are hidden copies of the primary row, rebuilt from it on every save. A blank primary
// row is filled; one that holds another address is replaced only if the user says so.
function fill_address_from_gst(frm, d) {
	const values = {
		address_line: d.address_line, state: d.state, pincode: d.pincode, country: d.country, city: d.city,
	};
	if (!values.address_line && !values.pincode) return;
	const key = (v) => (v || "").toLowerCase().replace(/[^a-z0-9]/g, "");
	const text = (r) => frappe.utils.escape_html(
		[r.address_line, r.city, r.state, r.pincode].filter(Boolean).join(", "));

	let row = get_primary_address_row(frm);
	if (!row) {
		row = frm.add_child("addresses", { is_primary: 1, site_name: frm.doc.site_name || "" });
		frm.refresh_field("addresses");
		if (!row.site_name) {
			frappe.show_alert({ message: __("Address added from the GST record. Enter its Site Name."), indicator: "blue" });
		}
		return set_address_row(frm, row, values);
	}
	if (!key(row.address_line)) return set_address_row(frm, row, values);
	if (key(row.address_line) === key(values.address_line) && key(row.pincode) === key(values.pincode)) {
		// Same address: only fill what the row is missing.
		const blanks = Object.fromEntries(Object.entries(values).filter(([field]) => !row[field]));
		if (blanks.state) blanks.city = values.city || row.city;   // setting the state clears it
		return set_address_row(frm, row, blanks);
	}
	frappe.confirm(
		__("Replace the primary address{0} with the one on the GST record?", [
			row.site_name ? ` (${frappe.utils.escape_html(row.site_name)})` : "",
		]) + `<br><br><b>${__("Now")}:</b> ${text(row)}<br><b>${__("GST record")}:</b> ${text(values)}`,
		() => set_address_row(frm, row, values)
	);
}

async function set_address_row(frm, row, values) {
	// State before City: changing a row's state clears its city.
	for (const field of ["address_line", "state", "pincode", "country", "city"]) {
		if (values[field]) await frappe.model.set_value(row.doctype, row.name, field, values[field]);
	}
	frm.refresh_field("addresses");
}

frappe.ui.form.on("Buyer Master", {
	gst_no(frm) {
		// A pasted number often brings spaces or invisible characters; a GST No. is letters
		// and digits only. Setting the cleaned value fires this handler again.
		const clean = (frm.doc.gst_no || "").toUpperCase().replace(/[^0-9A-Z]/g, "");
		if (clean !== (frm.doc.gst_no || "")) {
			frm.set_value("gst_no", clean);
			return;
		}
		// Fires on every correction, which is what the ticket asks for.
		frm.__gst_fetched_for = null;
		// Changes(HP) #118: Frappe runs this half a second after each pause in typing, so the
		// number is checked only once it is complete. At 15 characters it is checked (and its
		// details fetched) at once; one still short of 15 is not checked here at all and Save
		// reports it. A number longer than 15 is checked when the user leaves the field
		// (bind_gst_no_blur), not while they are still typing or correcting it.
		frm.__gst_deferred = null;
		if (clean.length < 15) return;
		if (clean.length > 15 && gst_no_being_typed(frm)) {
			frm.__gst_deferred = clean;
			return;
		}
		fetch_gst_details(frm);
	},

	refresh(frm) {
		frm.__gst_type_prev = frm.doc.gst_type || "";
		toggle_tax_fields(frm);
		bind_gst_no_blur(frm);
		set_city_state_queries(frm);
		set_margin_queries(frm);
		toggle_shipping_editability(frm);
		if (frm.doc.shipping_same_as_profile && (frm.doc.addresses || []).length) {
			copy_shipping_address(frm);
		} else if ((frm.doc.addresses || []).some((r) => cint(r.is_shipping))) {
			sync_shipping_from_table(frm);
		}
		frm.set_query("party_owner", () => ({
			query: "alpinos.offline_buyer_api.party_owner_user_query",
		}));
		// POC is scoped to Channel: E-com -> E-Commerce role holders; Offline -> Sales User/Manager.
		frm.set_query("poc_employee", () => ({
			query: "alpinos.offline_buyer_api.poc_employee_query",
			filters: { channel: frm.doc.channel || "" },
		}));
		// Changes(HP) #57: a button for the case where the number was already saved
		// before the fetch existed.
		if (frm.doc.gst_no) {
			frm.add_custom_button(__("Fetch GST Details"), () => {
				frm.__gst_fetched_for = null;
				fetch_gst_details(frm);
			});
		}
		frm.set_query("parent_buyer", () => ({
			filters: {
				is_parent: 1,
				name: ["!=", frm.doc.name || ""],
			},
		}));
		// Customer Type is scoped to the selected Channel; no channel yet -> show all.
		frm.set_query("customer_type", () => ({
			filters: frm.doc.channel ? { channel: frm.doc.channel } : {},
		}));

		// Administrator-only: refresh the Customer's Address + Contact from this record.
		if (!frm.is_new() && frm.doc.customer && frappe.session.user === "Administrator") {
			frm.add_custom_button(__("Sync to Customer"), () => {
				frappe.call({
					method: "alpinos.sales_order_offline_buyer.sync_single_offline_buyer_master",
					args: { offline_buyer_master: frm.doc.name },
					freeze: true,
					freeze_message: __("Syncing Address & Contact to Customer..."),
					callback(r) {
						if (!r.exc) {
							frappe.show_alert({ message: __("Synced to Customer."), indicator: "green" });
						}
					},
				});
			});
		}
	},

	payment_term(frm) {
		if (frm.doc.payment_term === "Advance") {
			frm.set_value("payment_term_days", null);
		}
		frm.refresh_field("payment_term_days");
	},

	gst_type(frm) {
		toggle_tax_fields(frm);
		// Changes(HP) #119 / #141: a GST Type change clears every detail entered for the earlier
		// type (GST No, GST Certificate, PAN No, PAN Attachment), so none of them or their checks
		// stay behind; the new type's details are entered fresh (the server does the same on save).
		const prev = frm.__gst_type_prev || "";
		const now = frm.doc.gst_type || "";
		frm.__gst_type_prev = now;
		if (prev && prev !== now) {
			frm.__gst_fetched_for = null;
			frm.__gst_deferred = null;
			GST_TYPE_DETAILS.forEach((f) => {
				if (frm.doc[f]) frm.set_value(f, "");
			});
		} else if (now && now !== "Registered Business" && frm.doc.gst_no) {
			frm.__gst_fetched_for = null;
			frm.set_value("gst_no", "");
		}
	},

	shipping_same_as_profile(frm) {
		copy_shipping_address(frm);
	},

	channel(frm) {
		// A customer type belongs to one channel — clear a stale value on channel change.
		if (frm.doc.customer_type) {
			frappe.db.get_value("Alpino Customer Type", frm.doc.customer_type, "channel", (r) => {
				if (r && r.channel !== frm.doc.channel) {
					frm.set_value("customer_type", "");
				}
			});
		}
	},

	parent_buyer(frm) {
		if (frm.doc.parent_buyer) {
			frappe.db.get_value("Buyer Master", frm.doc.parent_buyer, "customer_business_name", (r) => {
				if (r && r.customer_business_name) {
					frm.set_value("parent_business_name", r.customer_business_name);
					// Auto-fill only if blank
					if (!frm.doc.customer_business_name) {
						frm.set_value("customer_business_name", r.customer_business_name);
					}
				}
			});
		} else {
			frm.set_value("parent_business_name", "");
		}
	},

	is_parent(frm) {
		if (frm.doc.is_parent && frm.doc.parent_buyer) {
			frappe.msgprint(__("A record cannot be both a parent and a child."));
			frm.set_value("is_parent", 0);
		}
	},
});

function get_primary_address_row(frm) {
	const rows = frm.doc.addresses || [];
	const p = rows.find((r) => cint(r.is_primary));
	return p || rows[0];
}

function copy_shipping_address(frm) {
	if (frm.doc.shipping_same_as_profile) {
		const pr = get_primary_address_row(frm);
		if (pr) {
			frm.set_value("shipping_address", pr.address_line || "");
			frm.set_value("shipping_state", pr.state || "");
			frm.set_value("shipping_city", pr.city || "");
		}
	}
	toggle_shipping_editability(frm);
}

function get_shipping_address_row(frm) {
	const rows = frm.doc.addresses || [];
	return rows.find((r) => cint(r.is_shipping)) || null;
}

function sync_shipping_from_table(frm) {
	if (frm.doc.shipping_same_as_profile) {
		copy_shipping_address(frm);
		return;
	}
	const sh = get_shipping_address_row(frm);
	if (sh) {
		frm.set_value("shipping_address", sh.address_line || "");
		frm.set_value("shipping_state", sh.state || "");
		frm.set_value("shipping_city", sh.city || "");
		toggle_shipping_editability(frm);
	}
}

frappe.ui.form.on("Buyer Address", {
	is_primary(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.is_primary) {
			// One Primary (billing) PER SITE — a Buyer Master can host several sites,
			// so multiple primaries are fine as long as they're on different sites.
			// Only clear other primaries sharing THIS row's Site Name.
			const site = (row.site_name || "").trim().toLowerCase();
			(frm.doc.addresses || []).forEach((r) => {
				if (
					r.name && r.name !== row.name && cint(r.is_primary) &&
					(r.site_name || "").trim().toLowerCase() === site
				) {
					frappe.model.set_value(r.doctype, r.name, "is_primary", 0);
				}
			});
		}
		if (frm.doc.shipping_same_as_profile) {
			copy_shipping_address(frm);
		}
	},

	is_shipping(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.is_shipping && !frm.doc.shipping_same_as_profile) {
			sync_shipping_from_table(frm);
		}
	},

	address_line(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (frm.doc.shipping_same_as_profile) {
			copy_shipping_address(frm);
		} else if (cint(row.is_shipping)) {
			sync_shipping_from_table(frm);
		}
	},

	state(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "city", "");
		const row = locals[cdt][cdn];
		if (frm.doc.shipping_same_as_profile) {
			copy_shipping_address(frm);
		} else if (cint(row.is_shipping)) {
			sync_shipping_from_table(frm);
		}
	},

	city(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (frm.doc.shipping_same_as_profile) {
			copy_shipping_address(frm);
		} else if (cint(row.is_shipping)) {
			sync_shipping_from_table(frm);
		}
	},
});

// Changes(HP) #118: is the user typing in GST No. right now?
function gst_no_being_typed(frm) {
	const $input = frm.fields_dict.gst_no && frm.fields_dict.gst_no.$input;
	return !!($input && $input.is(":focus"));
}

// Changes(HP) #118: leaving GST No. ends the entry, so a number longer than 15 that was skipped
// while it was being typed is checked now. Frappe has usually stored the value already (its
// typing pause), and then leaving the field changes nothing and runs no field event of its own.
// Only that skipped number is checked: clicking in and out of a saved GST No. fetches nothing.
function bind_gst_no_blur(frm) {
	const $input = frm.fields_dict.gst_no && frm.fields_dict.gst_no.$input;
	if (!$input || $input.data("alp-gst-blur")) return;
	$input.data("alp-gst-blur", 1);
	$input.on("blur", () => {
		// after Frappe's own change handling for the same blur
		setTimeout(() => {
			const gstin = (frm.doc.gst_no || "").trim().toUpperCase();
			if (!frm.__gst_deferred || frm.__gst_deferred !== gstin || gst_no_being_typed(frm)) return;
			frm.__gst_deferred = null;
			if (frm.doc.gst_type === "Registered Business") fetch_gst_details(frm);
		}, 600);
	});
}

// Changes(HP) #141: the details that belong to a GST Type, cleared when the type changes
const GST_TYPE_DETAILS = ["gst_no", "gst_certificate", "pan_no", "pan_attachment"];

function toggle_tax_fields(frm) {
	const gst_type = frm.doc.gst_type;
	const is_registered = gst_type === "Registered Business";
	const is_unregistered = gst_type === "Unregistered Business";

	frm.toggle_display("gst_no", is_registered);
	frm.toggle_display("gst_certificate", is_registered);
	frm.toggle_reqd("gst_no", is_registered);
	frm.toggle_reqd("gst_certificate", is_registered);

	frm.toggle_display("pan_no", is_unregistered);
	frm.toggle_display("pan_attachment", is_unregistered);
	frm.toggle_reqd("pan_no", is_unregistered);
	frm.toggle_reqd("pan_attachment", is_unregistered);
}

function set_city_state_queries(frm) {
	frm.set_query("city", "addresses", (doc, cdt, cdn) => {
		const row = locals[cdt][cdn];
		return { filters: { state: row.state || "" } };
	});
	frm.set_query("shipping_city", () => {
		const pr = get_primary_address_row(frm);
		const st = frm.doc.shipping_same_as_profile
			? pr?.state || frm.doc.shipping_state
			: frm.doc.shipping_state;
		return { filters: { state: st || "" } };
	});
}

function toggle_shipping_editability(frm) {
	const has_shipping_row = !frm.doc.shipping_same_as_profile &&
		(frm.doc.addresses || []).some((r) => cint(r.is_shipping));
	const lock = !!frm.doc.shipping_same_as_profile || has_shipping_row;
	["shipping_address", "shipping_state", "shipping_city"].forEach((fieldname) => {
		frm.set_df_property(fieldname, "read_only", lock ? 1 : 0);
	});
}

function set_margin_queries(frm) {
	const allowed_groups = [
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
	];

	frm.set_query("item_group", "margins", () => ({
		filters: {
			name: ["in", allowed_groups],
		},
	}));

	frm.set_query("sku", "margins", () => ({
		// Variants or bundles only; templates stay hidden.
		query: "alpinos.offline_buyer_api.sellable_item_link_query",
	}));
}

frappe.ui.form.on("Buyer Margin", {
	item_group(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_group) return;

		frappe.call({
			method: "alpinos.offline_buyer_api.get_variant_items_for_group",
			args: {
				item_group: row.item_group,
			},
			callback(r) {
				const items = r.message || [];
				if (!items.length) return;

				const margin = row.margin_percent || 0;
				const existing = new Set((frm.doc.margins || []).map((d) => d.sku).filter(Boolean));

				items.forEach((it) => {
					if (existing.has(it.name)) return;
					const child = frm.add_child("margins");
					child.sku = it.name;
					child.product_name = it.item_name || "";
					child.margin_percent = margin;
				});

				frappe.model.clear_doc(cdt, cdn);
				frm.refresh_field("margins");
			},
		});
	},

	sku(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.sku) return;

		frappe.db.get_value("Item", row.sku, ["variant_of", "item_name", "custom_is_bundle"], (r) => {
			if (!r) return;
			if (!r.variant_of && !r.custom_is_bundle) {
				frappe.msgprint("Only variant or bundle items are allowed in SKU.");
				frappe.model.set_value(cdt, cdn, "sku", "");
				frappe.model.set_value(cdt, cdn, "product_name", "");
				return;
			}

			if (!row.product_name) {
				frappe.model.set_value(cdt, cdn, "product_name", r.item_name || "");
			}
		});
	},
});
