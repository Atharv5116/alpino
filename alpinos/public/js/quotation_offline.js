// Quotation, Offline Sales ("Opportunity to Sales Order v1.0.0", Section 5).
//
// The server decides everything that matters (alpinos.offline_sales.quotation and
// quotation_payments): prices, totals, the status, the Finalize lock and every payment rule. This
// file shows them: the Quotation Status and Payment Status badges, the catalogue values of a row
// as soon as its SKU or Quantity is entered, the restricted price fields read only for a Sales
// Officer, the action buttons with their dialogs, and the Activity / Audit Trail.
//
// ERPNext's own Submit / Cancel / Amend, Set as Lost and Update Items are not offered: Finalize
// Quotation and Cancel Quotation replace them, and a Finalized Quotation's lines do not change.

(function () {
	const API = "alpinos.offline_sales.quotation.";
	const PAY = "alpinos.offline_sales.quotation_payments.";
	const EDITABLE = ["Draft", "Negotiation"];
	const RESTRICTED = ["custom_selling_price", "custom_flat_discount", "custom_offer", "custom_additional_discount"];
	const STATUS_COLORS = {
		Draft: "orange",
		Negotiation: "blue",
		Finalized: "green",
		"Sales Order Created": "purple",
		Cancelled: "red",
	};
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const status_of = (frm) =>
		frm.doc.custom_quotation_status || { 1: "Finalized", 2: "Cancelled" }[frm.doc.docstatus] || "Draft";
	const editable = (frm) => frm.is_new() || (frm.doc.docstatus === 0 && EDITABLE.includes(status_of(frm)));
	const money = (frm, v) => format_currency(flt(v), frm.doc.currency || "INR");
	const is_request = (frm) => frm.doc.custom_quotation_source === "Buyer Order Request Form";

	// ------------------------------------------------------------------ rows

	function ask_mrp(item_code, options) {
		return new Promise((resolve) => {
			frappe.prompt(
				[{
					fieldname: "mrp", fieldtype: "Select", label: __("MRP"), reqd: 1,
					options: options.map((m) => ({ value: String(m), label: format_currency(m) })),
				}],
				(v) => resolve(flt(v.mrp)),
				__("Select the MRP for SKU {0}", [item_code]),
				__("Select")
			);
		});
	}

	// ERPNext's own rate / totals follow the Sales Order engine's net rate; the server reprices on save
	function apply_rate(frm, cdt, cdn) {
		const row = locals[cdt] && locals[cdt][cdn];
		if (!row || !row.item_code) return;
		const line = Math.max(flt(row.custom_selling_price) * (1 - flt(row.custom_additional_discount) / 100), 0);
		const net = flt(line / (1 + flt(row.custom_item_tax_percent) / 100), 2);
		frappe.model.set_value(cdt, cdn, "discount_percentage", 0);
		frappe.model.set_value(cdt, cdn, "price_list_rate", net);
		frappe.model.set_value(cdt, cdn, "rate", net);
		// Changes(HP) #126: the Line Amount is GST inclusive (Selling Price is); the preview then
		// brings the exact figure the save stores
		frappe.model.set_value(cdt, cdn, "custom_amount_incl_gst", flt(line * flt(row.qty), 2));
		schedule_preview(frm);
	}

	// Changes(HP) #126: the totals as the save will store them, while the Quotation is edited.
	// ERPNext's own form maths leaves the Cash Discount out until a save (it showed 0.00 and the
	// full Grand Total), and its net amounts differ from the Selling Price based ones by paise.
	const PREVIEW_HEAD = [
		"total", "net_total", "total_taxes_and_charges", "discount_amount", "custom_cash_discount_amount",
		"grand_total", "rounding_adjustment", "rounded_total", "in_words",
	];
	const PREVIEW_LINE = ["amount", "custom_item_tax", "custom_amount_incl_gst"];

	function schedule_preview(frm) {
		if (!editable(frm) || !frm.doc.party_name || !(frm.doc.items || []).some((r) => r.item_code)) return;
		clearTimeout(frm.__preview_timer);
		frm.__preview_timer = setTimeout(() => run_preview(frm), 400);
	}

	function run_preview(frm) {
		const seq = (frm.__preview_seq = (frm.__preview_seq || 0) + 1);
		frappe
			.xcall(API + "preview_totals", { doc: frm.doc })
			.then((r) => {
				if (!r || seq !== frm.__preview_seq || !editable(frm)) return;
				const { taxes, items, ...head } = r;
				Object.assign(frm.doc, head);
				const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
				(items || []).forEach((v) => {
					const row = (frm.doc.items || []).find((x) => x.idx === v.idx);
					if (!row) return;
					Object.keys(v).forEach((k) => k !== "idx" && (row[k] = v[k]));
					const grid_row = grid && grid.grid_rows_by_docname && grid.grid_rows_by_docname[row.name];
					if (grid_row) PREVIEW_LINE.forEach((f) => grid_row.refresh_field(f));
				});
				if ((taxes || []).length === (frm.doc.taxes || []).length) {
					taxes.forEach((v) => {
						const t = frm.doc.taxes.find((x) => x.idx === v.idx);
						if (t) Object.assign(t, { tax_amount: v.tax_amount, tax_amount_after_discount_amount: v.tax_amount, total: v.total });
					});
					frm.refresh_field("taxes");
				}
				PREVIEW_HEAD.forEach((f) => frm.fields_dict[f] && frm.refresh_field(f));
			})
			.catch(() => {});
	}

	// Changes(HP) #126: the full address of the Billing / Shipping Address picked, under the field
	function show_full_address(frm, field) {
		const ctl = frm.fields_dict[field];
		if (!ctl) return;
		const address = frm.doc[field];
		if (!address || !is_obm(frm) || !frm.doc.party_name) {
			frm.set_df_property(field, "description", "");
			return;
		}
		frappe.xcall(OPP + "address_text", { party_name: frm.doc.party_name, address }).then((text) => {
			if (frm.doc[field] !== address) return;
			frm.set_df_property(field, "description", text ? `<span class="alpinos-full-address">${esc(text)}</span>` : "");
		});
	}

	function show_addresses(frm) {
		show_full_address(frm, "customer_address");
		show_full_address(frm, "shipping_address_name");
	}

	function price_row(frm, cdt, cdn, fresh) {
		const row = locals[cdt] && locals[cdt][cdn];
		if (!row || !row.item_code || !frm.doc.party_name) return Promise.resolve();
		const args = {
			party_name: frm.doc.party_name, quotation_to: frm.doc.quotation_to, item_code: row.item_code,
			qty: row.qty || 0, mrp: row.custom_mrp || null, site_name: frm.doc.custom_site_name || "",
			order_type: frm.doc.order_type || "",
		};
		return frappe.xcall(API + "line_values", args).then((v) => {
			const cur = locals[cdt] && locals[cdt][cdn];
			if (!cur || cur.item_code !== args.item_code) return;
			if (fresh && v.needs_mrp && (v.mrp_options || []).length > 1) {
				return ask_mrp(args.item_code, v.mrp_options).then((mrp) => {
					cur.custom_mrp = mrp;
					return price_row(frm, cdt, cdn, true);
				});
			}
			const fields = fresh ? Object.keys(v).filter((k) => k.startsWith("custom_")) : ["custom_boxes"];
			frm.__pricing = true;
			fields.forEach((f) => frappe.model.set_value(cdt, cdn, f, v[f]));
			frm.__pricing = false;
			apply_rate(frm, cdt, cdn);
		});
	}

	function set_row_access(frm) {
		const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
		if (!grid) return;
		const locked = !editable(frm) || frm.__officer;
		RESTRICTED.forEach((f) => grid.update_docfield_property(f, "read_only", locked ? 1 : 0));
		frm.set_df_property("custom_cash_discount", "read_only", locked ? 1 : 0);
		const before_finalize = editable(frm);
		["custom_payment_term", "custom_credit_days"].forEach((f) => frm.set_df_property(f, "read_only", before_finalize ? 0 : 1));
		frm.set_df_property("custom_payment_schedule", "read_only", before_finalize ? 0 : 1);
		// A-28: a Quotation converted from an Opportunity keeps the Opportunity's Customer; a buyer's
		// own request keeps that buyer
		frm.set_df_property("party_name", "read_only", frm.doc.opportunity || is_request(frm) || !editable(frm) ? 1 : 0);
		frm.set_df_property("custom_responsible_sales_officer", "read_only", frm.__manager && status_of(frm) !== "Cancelled" && !frm.doc.custom_force_complete_applied ? 0 : 1);
	}

	// ------------------------------------------------------------------ actions

	// The action dialogs (Finalize, Start Negotiation, Cancel, the payment actions) are shared with the
	// Quotation page: public/js/quotation_actions.js.
	const A = window.alpinos_quotation;

	function render_actions(frm) {
		if (frm.is_new()) return;
		frappe.xcall(API + "form_actions", { name: frm.doc.name }).then((ctx) => {
			if (!ctx || status_of(frm) !== ctx.status) return;
			frm.__officer = !!ctx.is_officer;
			frm.__manager = !!ctx.is_manager;
			set_row_access(frm);
			hide_standard(frm);
			const has = (a) => (ctx.actions || []).includes(a);
			const pay = __("Payment");
			// a Draft saved before the buyer was Approved with its Buyer Catalog set up: the buttons
			// stay, disabled, with the reason (as the Opportunity's Convert to Quotation did)
			const wait = ctx.buyer_not_ready;
			const hold = (btn) => (wait ? btn.prop("disabled", true).attr("title", wait) : btn);
			if (has("finalize")) {
				const btn = frm.add_custom_button(__("Finalize Quotation"), () => A.finalize(frm));
				if (!wait) btn.addClass("btn-primary");
				hold(btn);
			}
			if (has("start_negotiation")) {
				hold(frm.add_custom_button(__("Start Negotiation"), () => A.start_negotiation(frm)));
			}
			if (has("record_payment")) frm.add_custom_button(__("Record Payment"), () => A.record_payment(frm, ctx), pay);
			if (has("change_payment_term")) frm.add_custom_button(__("Change Payment Term"), () => A.change_term(frm, ctx), pay);
			if (has("change_expected_payment_date")) frm.add_custom_button(__("Change Expected Payment Date"), () => A.change_date(frm), pay);
			if (has("revise_schedule")) frm.add_custom_button(__("Revise Payment Schedule"), () => A.revise_schedule(frm, ctx), pay);
			if (has("convert_to_partial")) frm.add_custom_button(__("Convert to Partial"), () => A.convert_to_partial(frm, ctx), pay);
			if (has("force_complete")) frm.add_custom_button(__("Force Complete"), () => A.force_complete(frm, ctx), pay);
			if (has("correct_payment")) frm.add_custom_button(__("Correct Payment"), () => A.correct_payment(frm), pay);
			if (has("cancel")) frm.add_custom_button(__("Cancel Quotation"), () => A.cancel_quotation(frm, ctx), __("Actions"));
			if (ctx.eligibility_note) frm.set_intro(esc(ctx.eligibility_note), "orange");
			if (wait) frm.set_intro(esc(wait), "red");
		});
	}

	// ------------------------------------------------------------------ header

	// Section 4, 2: "+ Create New Buyer" beside the Customer, while the Quotation can still change;
	// the new buyer is selected on this Quotation (the Opportunity, where the document put it, is
	// skipped since 20 Nov 2026)
	function render_create_buyer(frm) {
		const field = frm.get_field("party_name");
		if (!field || !field.$wrapper) return;
		field.$wrapper.find(".alpinos-create-buyer-btn").remove();
		if (!editable(frm) || is_request(frm) || frm.doc.quotation_to !== "Buyer Master" || !window.alpinos_offline) return;
		if (!frappe.model.can_create("Buyer Master")) return;
		const $btn = $(`<button type="button" class="btn btn-xs btn-default alpinos-create-buyer-btn" style="margin-top:6px;">${__("+ Create New Buyer")}</button>`);
		$btn.on("click", () => alpinos_offline.create_buyer({ on_created: (r) => frm.set_value("party_name", r.name) }));
		field.$wrapper.append($btn);
	}

	// Section 5, 5: Site Name from the Buyer's sites, Billing / Shipping Address from the Buyer's own
	// (per site) addresses, defaulted when the Customer or the Site is picked. The Opportunity did
	// this; its server calls take the Buyer Master and are reused as they are.
	const OPP = "alpinos.offline_sales.opportunity.";
	const is_obm = (frm) => frm.doc.quotation_to === "Buyer Master";

	function set_queries(frm) {
		frm.set_query("party_name", () => (is_obm(frm) ? { filters: { customer: ["!=", ""] } } : {}));
		const address_query = (kind) => () =>
			is_obm(frm) ? { query: OPP + "address_query", filters: { party_name: frm.doc.party_name || "", kind } } : {};
		frm.set_query("customer_address", address_query("billing"));
		frm.set_query("shipping_address_name", address_query("shipping"));
	}

	function set_site_options(frm, sites) {
		const options = [""].concat(sites || []);
		if (frm.doc.custom_site_name && !options.includes(frm.doc.custom_site_name)) options.push(frm.doc.custom_site_name);
		frm.set_df_property("custom_site_name", "options", options);
		// mandatory only for a Buyer that has sites (most old buyers have none)
		frm.set_df_property("custom_site_name", "reqd", editable(frm) && (sites || []).length ? 1 : 0);
		frm.refresh_field("custom_site_name");
	}

	function load_buyer(frm, picked) {
		if (!is_obm(frm) || !frm.doc.party_name) {
			set_site_options(frm, []);
			return Promise.resolve();
		}
		return frappe.xcall(OPP + "buyer_context", { party_name: frm.doc.party_name, sync_addresses: picked ? 1 : 0 }).then((ctx) => {
			ctx = ctx || {};
			set_site_options(frm, ctx.sites);
			if (!picked) return;
			if (ctx.customer_type) frm.set_value("order_type", ctx.customer_type);
			return Promise.resolve(frm.set_value("custom_site_name", ctx.default_site || "")).then(() => apply_site_addresses(frm));
		});
	}

	function apply_site_addresses(frm) {
		if (!is_obm(frm) || !frm.doc.party_name) return Promise.resolve();
		return frappe
			.xcall(OPP + "site_addresses", { party_name: frm.doc.party_name, site_name: frm.doc.custom_site_name || "" })
			.then((r) => {
				frm.set_value("customer_address", (r && r.billing) || "");
				frm.set_value("shipping_address_name", (r && r.shipping) || "");
			});
	}

	// ERPNext labels it "<Quotation To> Address" ("Buyer Master Address"); the document calls it
	// the Billing Address
	function set_address_label(frm) {
		const field = frm.fields_dict.customer_address;
		if (field && field.df.label !== __("Billing Address")) field.set_label(__("Billing Address"));
	}

	// Only the document's fields (Hetvi, 20 Nov 2026). The doctype hides the rest; these are the ones
	// ERPNext's own form script shows again (customer name, series, company-currency totals) or
	// hides (Net Total, shown by the document's summary), so they are set after it.
	const ERPNEXT_SHOWN = [
		"customer_name", "naming_series", "base_total", "base_net_total", "base_total_taxes_and_charges",
		"base_grand_total", "base_rounding_adjustment", "base_rounded_total", "base_in_words", "rounding_adjustment",
		"rounded_total", "in_words", "conversion_rate", "plc_conversion_rate",
	];

	function only_document_fields(frm) {
		ERPNEXT_SHOWN.forEach((f) => frm.fields_dict[f] && frm.toggle_display(f, false));
		if (frm.fields_dict.net_total) frm.toggle_display("net_total", true);
		// Frappe's "Submit this document to confirm": Finalize Quotation is the submit here
		const head = frm.layout && frm.layout.wrapper && frm.layout.wrapper.find(".form-message");
		if (head && head.text().trim() === __("Submit this document to confirm")) frm.dashboard.clear_comment();
		// ERPNext's "Get Items From" (Opportunity) is not part of this flow
		frm.page.wrapper.find(".inner-group-button").filter((_, g) => $(g).find("button").first().text().trim() === __("Get Items From")).remove();
	}

	function hide_standard(frm) {
		only_document_fields(frm);
		// A-2 / A-34: Finalize Quotation and Cancel Quotation are the only submit / cancel; no Amend.
		// Save (a changed Draft) and Update (a changed Responsible Sales Officer) stay.
		if (!frm.is_new() && (!frm.is_dirty() || frm.doc.docstatus === 2)) frm.page.clear_actions();
		frm.remove_custom_button(__("Set as Lost"));
		frm.remove_custom_button(__("Update Items"));
		frm.remove_custom_button(__("Opportunity"), __("Get Items From"));
	}

	function show_status(frm) {
		frm.set_intro("");
		if (frm.is_new()) return;
		const status = status_of(frm);
		frm.page.set_indicator(__(status), STATUS_COLORS[status] || "gray");
		if (status === "Cancelled" && frm.doc.custom_cancellation_reason) {
			frm.set_intro(`${__("Cancelled")}: ${esc(frm.doc.custom_cancellation_reason)}`, "red");
		} else if (cint(frm.doc.custom_force_complete_applied)) {
			frm.set_intro(__("Force Complete Applied: the payment process is closed and this Quotation is read only."), "gray");
		}
	}

	// ------------------------------------------------------------------ form events

	frappe.ui.form.on("Quotation", {
		onload(frm) {
			if (frm.is_new()) {
				frm.doc.ignore_pricing_rule = 1;
				// the field is hidden: every Quotation is for a Buyer Master
				if (frm.doc.quotation_to !== "Buyer Master" && !frm.doc.party_name) frm.set_value("quotation_to", "Buyer Master");
			}
		},

		setup(frm) {
			set_queries(frm);
		},

		refresh(frm) {
			show_status(frm);
			set_row_access(frm);
			render_actions(frm);
			render_create_buyer(frm);
			load_buyer(frm, false);
			// after ERPNext's own refresh, which finishes after its server calls
			const tidy = () => {
				hide_standard(frm);
				set_address_label(frm);
			};
			setTimeout(tidy, 0);
			frappe.after_ajax(() => setTimeout(tidy, 150));
			show_addresses(frm);
			const trail = frm.get_field("custom_activity_html");
			if (trail && !frm.is_new() && window.alpinos_offline) {
				alpinos_offline.render_trail(trail.$wrapper, "Quotation", frm.doc.name);
			}
		},

		quotation_to(frm) {
			setTimeout(() => {
				set_address_label(frm);
				render_create_buyer(frm);
			}, 0);
		},

		custom_site_name(frm) {
			if (editable(frm) && frm.doc.party_name) apply_site_addresses(frm);
		},

		// Changes(HP) #126: the Cash Discount shows in the totals as soon as it is entered
		custom_cash_discount(frm) {
			schedule_preview(frm);
		},

		customer_address(frm) {
			show_full_address(frm, "customer_address");
		},

		shipping_address_name(frm) {
			show_full_address(frm, "shipping_address_name");
		},

		items_remove(frm) {
			schedule_preview(frm);
		},

		party_name(frm) {
			if (editable(frm)) load_buyer(frm, true);
			// 9.1: a new Quotation takes the Buyer's Payment Term and Credit Days once
			if (!frm.is_new() || !frm.doc.party_name) return;
			frappe.xcall(API + "buyer_defaults", { party_name: frm.doc.party_name, quotation_to: frm.doc.quotation_to }).then((v) => {
				if (!v) return;
				if (v.custom_payment_term !== undefined) frm.set_value("custom_payment_term", v.custom_payment_term || "");
				if (v.custom_credit_days) frm.set_value("custom_credit_days", v.custom_credit_days);
			});
		},
	});

	frappe.ui.form.on("Quotation Item", {
		item_code(frm, cdt, cdn) {
			const row = locals[cdt][cdn];
			if (!row.item_code) return;
			row.custom_mrp = 0; // a new SKU never keeps the old SKU's MRP
			row.custom_selling_price = null;
			// after ERPNext's own item details, so the catalogue values are the ones kept
			frappe.after_ajax(() => price_row(frm, cdt, cdn, true));
		},

		qty(frm, cdt, cdn) {
			const row = locals[cdt][cdn];
			const whole = Math.round(flt(row.qty));
			if (flt(row.qty) !== whole) {
				frappe.model.set_value(cdt, cdn, "qty", whole);
				return;
			}
			frappe.after_ajax(() => price_row(frm, cdt, cdn, false));
		},

		custom_flat_discount(frm, cdt, cdn) {
			if (frm.__pricing) return;
			const row = locals[cdt][cdn];
			// as the Sales Order entry: the Selling Price follows Flat and Offer Discount
			const sp = flt(flt(row.custom_mrp) * (1 - flt(row.custom_flat_discount) / 100) * (1 - flt(row.custom_offer) / 100), 2);
			frappe.model.set_value(cdt, cdn, "custom_selling_price", sp);
		},

		custom_offer(frm, cdt, cdn) {
			if (frm.__pricing) return;
			frm.script_manager.trigger("custom_flat_discount", cdt, cdn);
		},

		custom_selling_price(frm, cdt, cdn) {
			if (!frm.__pricing) apply_rate(frm, cdt, cdn);
		},

		custom_additional_discount(frm, cdt, cdn) {
			if (!frm.__pricing) apply_rate(frm, cdt, cdn);
		},
	});
})();
