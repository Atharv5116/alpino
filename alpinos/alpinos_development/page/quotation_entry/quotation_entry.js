// Quotation page ("Quotation" v1.0.1, UI/UX Redesign & Functional Enhancements, 30 Nov 2026).
//
// Another screen over the same Quotation. It holds the document the way the form does (loaded
// with frappe.model.with_doc, saved with frappe.desk.form.save.savedocs) and never prices or
// decides anything itself:
//
//   * line values and box rounding      alpinos.offline_sales.quotation_page.entry_line
//                                        (quotation.line_values + the buyer's box rule)
//   * totals while editing               alpinos.offline_sales.quotation.preview_totals
//   * prices, totals, status, payment    the save (quotation.validate), as from the form
//   * Finalize, Cancel, payment actions  public/js/quotation_actions.js, the form's own dialogs
//
// Tabs: Customer Details, Order Items, Marketing Freebies, Scheme Products, Additional Units -
// Damage, Quotation Summary, Payment, Activity. Products are entered through a form and listed in
// a summary with Edit / Remove; the same SKU twice in one tab is refused (4.1).

(function () {
	const DT = "Quotation";
	const API = "alpinos.offline_sales.quotation.";
	const PG = "alpinos.offline_sales.quotation_page.";
	const OPP = "alpinos.offline_sales.opportunity.";
	const PRINT_FORMAT = "Offline Quotation";
	const EDITABLE = ["Draft", "Negotiation"];
	const STATUS_COLORS = { Draft: "orange", Negotiation: "blue", Finalized: "green", "Sales Order Created": "purple", Cancelled: "red" };
	const PAY_COLORS = { Pending: "red", "Partially Received": "yellow", "Fully Received": "green" };
	const M_DUP = __("This SKU has already been added. Please edit the existing entry to update the quantity or other details.");

	const TABS = [
		{ key: "customer", label: __("Customer Details") },
		{ key: "items", label: __("Order Items"), table: "items" },
		{ key: "freebies", label: __("Marketing Freebies"), table: "custom_marketing_freebies" },
		{ key: "scheme", label: __("Scheme Products"), table: "custom_scheme_item_table" },
		{ key: "damage", label: __("Additional Units - Damage"), table: "custom_additional_units_damage_items" },
		{ key: "summary", label: __("Quotation Summary") },
		{ key: "payment", label: __("Payment") },
		{ key: "activity", label: __("Activity") },
	];

	// the three non-chargeable tabs: same entry form, own extra fields (3.3-3.5)
	const SIDE = {
		freebies: {
			table: "custom_marketing_freebies", cdt: "Sales Order Marketing Freebie", title: __("Marketing Freebies"),
			add: __("Add Freebie"), total: __("Total Marketing Freebies Quantity"), query: "plain",
			extra: [{ fieldname: "remarks", label: __("Remarks"), fieldtype: "Data" }],
		},
		scheme: {
			table: "custom_scheme_item_table", cdt: "Sales Order Scheme Item", title: __("Scheme Products"),
			add: __("Add Scheme Product"), total: __("Total Scheme Products Quantity"), query: "plain",
			// the Scheme is required by Finalize Quotation (existing rule); asked here already
			extra: [{ fieldname: "scheme", label: __("Scheme Name"), fieldtype: "Data", reqd: 1 }],
		},
		damage: {
			table: "custom_additional_units_damage_items", cdt: "Sales Order Additional Units Item", title: __("Additional Units - Damage"),
			add: __("Add Damage Units"), total: __("Total Additional Units - Damage Quantity"), query: "sellable",
			extra: [
				{ fieldname: "remarks", label: __("Remarks"), fieldtype: "Small Text" },
				{ fieldname: "previous_order_id", label: __("Old Order ID"), fieldtype: "Data" },
			],
		},
	};

	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const is_mobile = () => window.matchMedia("(max-width: 767px)").matches;
	const qty_text = (v) => format_number(flt(v), null, flt(v) % 1 ? 2 : 0);
	const ICON = {
		plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
		eye: '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
		down: '<svg viewBox="0 0 24 24"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>',
		edit: '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>',
		trash: '<svg viewBox="0 0 24 24"><path d="M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13"/></svg>',
		left: '<svg viewBox="0 0 24 24"><path d="m14 6-6 6 6 6"/></svg>',
		right: '<svg viewBox="0 0 24 24"><path d="m10 6 6 6-6 6"/></svg>',
	};

	frappe.pages["quotation-entry"].on_page_load = function (wrapper) {
		const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Quotation"), single_column: true });
		wrapper.quotation_page = new QuotationPage(page, wrapper);
	};

	frappe.pages["quotation-entry"].on_page_show = function (wrapper) {
		if (wrapper.quotation_page) wrapper.quotation_page.show();
	};

	class QuotationPage {
		constructor(page, wrapper) {
			this.page = page;
			this.wrapper = wrapper;
			this.tab = 0;
			this.doc = null;
			this.dirty = false;
			add_style();
			this.$body = $('<div class="qe"></div>').appendTo(page.main);
			this.make_layout();
			window.addEventListener("beforeunload", (e) => {
				if (this.dirty && frappe.get_route()[0] === "quotation-entry") {
					e.preventDefault();
					e.returnValue = "";
				}
			});
		}

		// ------------------------------------------------------------------ state

		get status() {
			const d = this.doc;
			return d.custom_quotation_status || { 1: "Finalized", 2: "Cancelled" }[d.docstatus] || "Draft";
		}
		get is_new() {
			return !!this.doc.__islocal;
		}
		get editable() {
			return this.is_new || (this.doc.docstatus === 0 && EDITABLE.includes(this.status));
		}
		get officer() {
			return !!(this.actions ? this.actions.is_officer : this.ctx.is_officer);
		}
		get manager() {
			return !!(this.actions ? this.actions.is_manager : this.ctx.is_manager);
		}
		get is_request() {
			return this.doc.custom_quotation_source === "Buyer Order Request Form";
		}
		get party_locked() {
			// A-28: a converted Quotation keeps its Opportunity's Customer, a buyer's request its buyer
			return !this.editable || !!this.doc.opportunity || this.is_request;
		}
		get price_locked() {
			return !this.editable || this.officer;
		}
		get rso_editable() {
			return this.manager && this.status !== "Cancelled" && !cint(this.doc.custom_force_complete_applied) && this.doc.docstatus < 2;
		}
		get can_save() {
			return this.editable || (this.doc.docstatus === 1 && this.rso_editable && this.dirty);
		}

		set(field, value) {
			if (this.doc[field] === value) return;
			this.doc[field] = value;
			this.mark_dirty();
		}

		mark_dirty() {
			if (!this.doc) return;
			this.dirty = true;
			this.doc.__unsaved = 1;
			this.render_head();
		}

		rows(table) {
			return (this.doc[table] || []).filter((r) => r.item_code);
		}

		// what the shared action dialogs take for a form (public/js/quotation_actions.js)
		adapter() {
			const me = this;
			return {
				get doc() {
					return me.doc;
				},
				is_dirty: () => me.dirty,
				save: () => me.save(),
				reload_doc: () => me.load(me.doc.name),
			};
		}

		// ------------------------------------------------------------------ loading

		show() {
			const route = frappe.get_route();
			const name = route[1] && route[1] !== "new" ? decodeURIComponent(route[1]) : null;
			if (this.doc && this.dirty && (name ? this.doc.name === name : this.is_new)) return;
			this.load(name);
		}

		async load(name) {
			this.$body.addClass("qe-busy");
			try {
				await frappe.model.with_doctype(DT);
				if (!this.ctx) this.ctx = await frappe.xcall(PG + "context");
				this.actions = null;
				this.so = null;
				if (name) {
					if (locals[DT] && locals[DT][name]) frappe.model.remove_from_locals(DT, name);
					await frappe.model.with_doc(DT, name);
					const doc = locals[DT] && locals[DT][name];
					if (!doc) {
						this.$panes.html(`<div class="qe-empty">${__("Quotation {0} could not be opened.", [esc(name)])}</div>`);
						return;
					}
					this.doc = doc;
					this.actions = await frappe.xcall(API + "form_actions", { name });
					if (this.doc.docstatus === 1 && this.manager) {
						this.so = await frappe.xcall("alpinos.offline_sales.so_handoff.can_create_sales_order", { quotation: name }).catch(() => null);
					}
				} else {
					this.doc = frappe.model.get_new_doc(DT);
					// as the form's onload and its client script: every Quotation is for a Buyer Master
					Object.assign(this.doc, { quotation_to: "Buyer Master", ignore_pricing_rule: 1, disable_rounded_total: 1 });
				}
				this.dirty = false;
				this.buyer = null;
				this.sites = [];
				this.addr_text = {};
				this.gstin = this.doc.custom_billing_gstin || "";
				this.entries = {};
				this.render();
				if (this.doc.party_name) await this.load_buyer(false);
				this.render_totals();
			} finally {
				this.$body.removeClass("qe-busy");
			}
		}

		// ------------------------------------------------------------------ layout

		make_layout() {
			this.$body.html(`
				<div class="qe-banners"></div>
				<div class="qe-toolbar">
					<div class="qe-meta"></div>
					<div class="qe-tools">
						<button class="btn btn-default btn-sm qe-tool" data-act="buyer">${ICON.plus}<span class="full">${__("Create New Buyer")}</span><span class="short">${__("New Buyer")}</span></button>
						<button class="btn btn-default btn-sm qe-tool" data-act="preview">${ICON.eye}<span class="full">${__("Preview Quotation PDF")}</span><span class="short">${__("Preview")}</span></button>
						<button class="btn btn-default btn-sm qe-tool" data-act="download">${ICON.down}<span class="full">${__("Download Quotation (PDF)")}</span><span class="short">${__("PDF")}</span></button>
					</div>
				</div>
				<div class="qe-flow"></div>
				<div class="qe-tabs" role="tablist"></div>
				<div class="qe-panes"></div>
				<div class="qe-nav">
					<button class="btn btn-default qe-prev">${ICON.left}<span>${__("Previous")}</span></button>
					<span class="qe-step"></span>
					<button class="btn btn-default qe-next"><span>${__("Next")}</span>${ICON.right}</button>
				</div>`);
			this.$banners = this.$body.find(".qe-banners");
			this.$meta = this.$body.find(".qe-meta");
			this.$flow = this.$body.find(".qe-flow");
			this.$tabs = this.$body.find(".qe-tabs");
			this.$panes = this.$body.find(".qe-panes");
			this.$body.on("click", ".qe-tool", (e) => {
				const act = $(e.currentTarget).attr("data-act");
				if (act === "buyer") this.create_buyer();
				if (act === "preview") this.preview_pdf();
				if (act === "download") this.download_pdf();
			});
			this.$body.on("click", ".qe-prev", () => this.go(this.tab - 1));
			this.$body.on("click", ".qe-next", () => this.go(this.tab + 1));
			this.$tabs.on("click", ".qe-tab", (e) => this.go(cint($(e.currentTarget).attr("data-i"))));
		}

		render() {
			this.$tabs.html(
				TABS.map((t, i) => `<button class="qe-tab" role="tab" data-i="${i}" data-key="${t.key}">${esc(t.label)}<span class="qe-count"></span></button>`).join("")
			);
			this.$panes.html(TABS.map((t) => `<section class="qe-pane" data-key="${t.key}" role="tabpanel"></section>`).join(""));
			this.render_head();
			this.render_customer();
			this.render_items();
			Object.keys(SIDE).forEach((k) => this.render_side(k));
			this.go(this.is_new ? 0 : Math.min(this.tab, TABS.length - 1), true);
		}

		pane(key) {
			return this.$panes.find(`.qe-pane[data-key="${key}"]`);
		}

		go(i, quiet) {
			if (i < 0 || i >= TABS.length) return;
			this.tab = i;
			const key = TABS[i].key;
			this.$tabs.find(".qe-tab").removeClass("active").attr("aria-selected", "false");
			const $t = this.$tabs.find(`.qe-tab[data-i="${i}"]`).addClass("active").attr("aria-selected", "true");
			this.$panes.find(".qe-pane").removeClass("active");
			this.pane(key).addClass("active");
			// the read-only views always show what is on the page now
			if (key === "summary") this.render_summary();
			if (key === "payment") this.render_payment();
			if (key === "activity") this.render_activity();
			this.$body.find(".qe-prev").prop("disabled", i === 0);
			this.$body.find(".qe-next").prop("disabled", i === TABS.length - 1);
			this.$body.find(".qe-step").text(`${i + 1} / ${TABS.length}  ${TABS[i].label}`);
			const el = $t.get(0);
			if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest", inline: "center", behavior: quiet ? "auto" : "smooth" });
			if (!quiet) {
				const top = this.$tabs.offset().top - 70;
				if (window.scrollY > top) window.scrollTo({ top, behavior: "smooth" });
			}
		}

		refresh_counts() {
			TABS.forEach((t, i) => {
				if (!t.table) return;
				const n = this.rows(t.table).length;
				this.$tabs.find(`.qe-tab[data-i="${i}"] .qe-count`).text(n ? n : "");
			});
		}

		render_head() {
			if (!this.doc) return;
			const d = this.doc;
			this.page.set_title(this.is_new ? __("New Quotation") : d.name);
			if (this.dirty) this.page.set_indicator(__("Not Saved"), "orange");
			else if (this.is_new) this.page.set_indicator(__("Not Saved"), "orange");
			else this.page.set_indicator(__(this.status), STATUS_COLORS[this.status] || "gray");
			if (this.can_save) this.page.set_primary_action(this.doc.docstatus === 1 ? __("Update") : __("Save"), () => this.save());
			else this.page.clear_primary_action();

			const pills = [`<span class="indicator-pill ${STATUS_COLORS[this.status] || "gray"}">${esc(__(this.status))}</span>`];
			if (!this.is_new && d.custom_payment_status) {
				pills.push(`<span class="indicator-pill ${PAY_COLORS[d.custom_payment_status] || "gray"}">${esc(__("Payment"))}: ${esc(__(d.custom_payment_status))}</span>`);
			}
			this.$meta.html(pills.join(""));

			const can_buyer = this.editable && !this.party_locked && this.ctx.can_create_buyer && window.alpinos_offline;
			this.$body.find('.qe-tool[data-act="buyer"]').toggle(!!can_buyer);
			this.$body.find('.qe-tool[data-act="download"]').prop("disabled", this.is_new).attr("title", this.is_new ? __("Save the Quotation to download its PDF.") : "");

			this.render_flow();
			this.render_banners();
			this.refresh_counts();
		}

		render_banners() {
			const d = this.doc, out = [];
			const a = this.actions || {};
			if (this.status === "Cancelled" && d.custom_cancellation_reason) out.push(["red", `${__("Cancelled")}: ${esc(d.custom_cancellation_reason)}`]);
			else if (cint(d.custom_force_complete_applied)) out.push(["gray", __("Force Complete Applied: the payment process is closed and this Quotation is read only.")]);
			else if (!this.is_new && !this.editable) out.push(["gray", __("This Quotation is {0}. Its commercial values are locked.", [esc(__(this.status))])]);
			if (a.buyer_not_ready) out.push(["red", esc(a.buyer_not_ready)]);
			if (a.eligibility_note) out.push(["orange", esc(a.eligibility_note)]);
			this.$banners.html(out.map(([c, t]) => `<div class="qe-banner ${c}">${t}</div>`).join(""));
		}

		// Start Negotiation, Finalize Quotation, Create Sales Order and Cancel Quotation, as the form
		// offers them (form_actions); the payment actions are on the Payment tab
		render_flow() {
			const $f = this.$flow.empty();
			const a = this.actions;
			if (!a) return;
			const has = (x) => (a.actions || []).includes(x);
			const wait = a.buyer_not_ready;
			const A = window.alpinos_quotation;
			const add = (label, cls, fn, disabled) => {
				const $b = $(`<button class="btn btn-sm ${cls}">${esc(label)}</button>`).appendTo($f);
				if (disabled) $b.prop("disabled", true).attr("title", disabled);
				else $b.on("click", fn);
				return $b;
			};
			if (has("start_negotiation")) add(__("Start Negotiation"), "btn-default", () => A.start_negotiation(this.adapter()), wait);
			if (has("finalize")) add(__("Finalize Quotation"), "btn-primary", () => A.finalize(this.adapter()), wait);
			if (this.so) {
				if (this.so.allowed) {
					add(__("Create Sales Order"), "btn-primary", () => {
						frappe.route_options = { from_quotation: this.doc.name };
						frappe.set_route("sales-order-entry");
					});
				} else if (["Finalized", "Sales Order Created"].includes(this.status) && this.so.reason) {
					add(__("Create Sales Order"), "btn-default", () =>
						frappe.msgprint({ title: __("Create Sales Order"), message: this.so.reason, indicator: "orange" })
					);
				}
			}
			if (has("cancel")) add(__("Cancel Quotation"), "btn-default qe-danger", () => A.cancel_quotation(this.adapter(), a));
			$f.toggle($f.children().length > 0);
		}

		// ------------------------------------------------------------------ controls

		control($parent, df, change) {
			const me = this;
			const c = frappe.ui.form.make_control({
				parent: $parent,
				df: Object.assign({}, df, {
					change() {
						if (c.__quiet > 0) return;
						change && change.call(me, c.get_value());
					},
				}),
				render_input: true,
			});
			c.refresh();
			if (["Float", "Int", "Currency", "Percent"].includes(df.fieldtype) && c.$input) {
				c.$input.attr("inputmode", df.fieldtype === "Int" ? "numeric" : "decimal");
			}
			return c;
		}

		// set a control from the document without running its change handler (a count, so two
		// quick updates of one control cannot release each other early)
		put(c, value) {
			if (!c) return Promise.resolve();
			c.__quiet = (c.__quiet || 0) + 1;
			return Promise.resolve(c.set_value(value == null ? "" : value)).finally(() => {
				c.__quiet = Math.max((c.__quiet || 1) - 1, 0);
			});
		}

		// mandatory fields of an empty entry form keep their asterisk without the error outline
		calm(controls) {
			setTimeout(() => Object.values(controls || {}).forEach((c) => c && c.$wrapper && c.$wrapper.removeClass("has-error")), 0);
		}

		lock(c, read_only) {
			if (!c) return;
			c.df.read_only = read_only ? 1 : 0;
			c.refresh();
		}

		auto_field(label, value, note) {
			return `<div class="qe-auto"><div class="qe-auto-l">${esc(label)}<span class="qe-auto-tag">${__("Auto")}</span></div>
				<div class="qe-auto-v">${value === "" || value == null ? '<span class="qe-muted">&mdash;</span>' : value}</div>
				${note ? `<div class="qe-auto-n">${note}</div>` : ""}</div>`;
		}

		// ------------------------------------------------------------------ Customer Details (3.1)

		render_customer() {
			const $p = this.pane("customer").html(`
				<div class="qe-card">
					<div class="qe-cust">
						<div class="qe-slot" data-s="date"></div>
						<div class="qe-slot" data-s="status"></div>
						<div class="qe-slot" data-s="source"></div>
						<div class="qe-slot" data-s="customer"></div>
						<div class="qe-slot" data-s="ctype"></div>
						<div class="qe-slot" data-s="rso"></div>
						<div class="qe-slot" data-s="site"></div>
						<div class="qe-slot" data-s="gstin"></div>
						<div class="qe-slot" data-s="remarks"></div>
						<div class="qe-slot" data-s="billing"></div>
						<div class="qe-slot" data-s="shipping"></div>
					</div>
				</div>`);
			const slot = (s) => $p.find(`.qe-slot[data-s="${s}"]`);
			const address_query = (kind) => () => ({ query: OPP + "address_query", filters: { party_name: this.doc.party_name || "", kind } });
			this.c = {};
			this.c.date = this.control(slot("date"), { fieldtype: "Date", fieldname: "transaction_date", label: __("Quotation Date"), reqd: 1 }, (v) =>
				this.set("transaction_date", v)
			);
			this.c.customer = this.control(
				slot("customer"),
				{
					fieldtype: "Link", fieldname: "party_name", label: __("Customer"), options: "Buyer Master", reqd: 1,
					get_query: () => ({ filters: { customer: ["!=", ""] } }),
				},
				(v) => this.on_party(v)
			);
			this.c.rso = this.control(slot("rso"), { fieldtype: "Link", fieldname: "custom_responsible_sales_officer", label: __("Responsible Sales Officer"), options: "User" }, (v) =>
				this.set("custom_responsible_sales_officer", v || "")
			);
			this.c.site = this.control(slot("site"), { fieldtype: "Select", fieldname: "custom_site_name", label: __("Site Name"), options: [""] }, (v) => this.on_site(v));
			this.c.billing = this.control(
				slot("billing"),
				{ fieldtype: "Link", fieldname: "customer_address", label: __("Billing Address"), options: "Address", reqd: 1, get_query: address_query("billing") },
				(v) => this.on_address("customer_address", v)
			);
			this.c.shipping = this.control(
				slot("shipping"),
				{ fieldtype: "Link", fieldname: "shipping_address_name", label: __("Shipping Address"), options: "Address", reqd: 1, get_query: address_query("shipping") },
				(v) => this.on_address("shipping_address_name", v)
			);
			this.c.remarks = this.control(slot("remarks"), { fieldtype: "Small Text", fieldname: "custom_quotation_remarks", label: __("Quotation Remarks") }, (v) =>
				this.set("custom_quotation_remarks", v || "")
			);
			this.render_customer_values();
		}

		render_customer_values() {
			const d = this.doc, $p = this.pane("customer");
			const slot = (s) => $p.find(`.qe-slot[data-s="${s}"]`);
			this.put(this.c.date, d.transaction_date);
			this.put(this.c.customer, d.party_name);
			this.put(this.c.rso, d.custom_responsible_sales_officer);
			const sites = [""].concat(this.sites || []);
			if (d.custom_site_name && !sites.includes(d.custom_site_name)) sites.push(d.custom_site_name);
			this.c.site.df.options = sites;
			// mandatory only for a Buyer that has sites (most old buyers have none), as on the form
			this.c.site.df.reqd = this.editable && (this.sites || []).length ? 1 : 0;
			this.c.site.refresh();
			this.put(this.c.site, d.custom_site_name);
			this.put(this.c.billing, d.customer_address);
			this.put(this.c.shipping, d.shipping_address_name);
			this.put(this.c.remarks, d.custom_quotation_remarks);

			this.lock(this.c.date, !this.editable);
			this.lock(this.c.customer, this.party_locked);
			this.lock(this.c.rso, !this.rso_editable);
			this.lock(this.c.site, !this.editable);
			this.lock(this.c.billing, !this.editable);
			this.lock(this.c.shipping, !this.editable);
			this.lock(this.c.remarks, !this.editable);

			slot("status").html(this.auto_field(__("Quotation Status"), `<span class="indicator-pill ${STATUS_COLORS[this.status] || "gray"}">${esc(__(this.status))}</span>`));
			slot("source").html(this.auto_field(__("Source"), esc(__(d.custom_quotation_source || (this.is_new ? "Direct Quotation" : "")))));
			slot("ctype").html(this.auto_field(__("Customer Type"), esc(d.order_type || "")));
			slot("gstin").html(this.auto_field(__("Billing GSTIN"), esc(this.gstin || d.custom_billing_gstin || "")));
			this.set_note(this.c.billing, esc(this.addr_text[d.customer_address] || ""));
			this.set_note(this.c.shipping, esc(this.addr_text[d.shipping_address_name] || ""));
		}

		set_note(c, html) {
			if (!c || !c.$wrapper) return;
			let $n = c.$wrapper.find(".qe-field-note");
			if (!$n.length) $n = $('<div class="qe-field-note"></div>').appendTo(c.$wrapper);
			$n.html(html || "").toggle(!!html);
		}

		async on_party(value) {
			value = value || "";
			if ((this.doc.party_name || "") === value) return;
			this.set("party_name", value);
			["customer_address", "shipping_address_name", "custom_site_name"].forEach((f) => this.set(f, ""));
			this.addr_text = {};
			this.gstin = "";
			if (!value) {
				this.buyer = null;
				this.sites = [];
				this.set("order_type", "");
				this.set("customer_name", "");
				this.set("custom_resolved_customer", "");
				this.render_customer_values();
				return;
			}
			await this.load_buyer(true);
			// 9.1: a new Quotation takes the Buyer's Payment Term and Credit Days once
			if (this.is_new) {
				const v = await frappe.xcall(API + "buyer_defaults", { party_name: value, quotation_to: "Buyer Master" });
				if (v && v.custom_payment_term !== undefined) this.set("custom_payment_term", v.custom_payment_term || "");
				if (v && v.custom_credit_days) this.set("custom_credit_days", v.custom_credit_days);
			}
		}

		// the Buyer's sites and, when the Customer was just picked, its Customer Type, default Site
		// and that Site's addresses (opportunity.buyer_context / site_addresses, as the form)
		async load_buyer(picked) {
			const ctx = (await frappe.xcall(OPP + "buyer_context", { party_name: this.doc.party_name, sync_addresses: picked ? 1 : 0 }).catch(() => null)) || {};
			this.buyer = ctx;
			this.sites = ctx.sites || [];
			if (picked) {
				this.set("customer_name", ctx.customer_name || "");
				this.set("custom_resolved_customer", ctx.customer || "");
				if (ctx.customer_type) this.set("order_type", ctx.customer_type);
				this.set("custom_site_name", ctx.default_site || "");
				await this.apply_site_addresses();
			}
			await Promise.all([this.refresh_gstin(), this.load_address_text()]);
			this.render_customer_values();
		}

		async on_site(value) {
			if ((this.doc.custom_site_name || "") === (value || "")) return;
			this.set("custom_site_name", value || "");
			if (this.editable && this.doc.party_name) await this.apply_site_addresses();
			await Promise.all([this.refresh_gstin(), this.load_address_text()]);
			this.render_customer_values();
		}

		async apply_site_addresses() {
			if (!this.doc.party_name) return;
			const r = await frappe.xcall(OPP + "site_addresses", { party_name: this.doc.party_name, site_name: this.doc.custom_site_name || "" }).catch(() => null);
			this.set("customer_address", (r && r.billing) || "");
			this.set("shipping_address_name", (r && r.shipping) || "");
		}

		async on_address(field, value) {
			this.set(field, value || "");
			await this.load_address_text();
			this.render_customer_values();
		}

		async refresh_gstin() {
			if (!this.doc.party_name) {
				this.gstin = "";
				return;
			}
			if (!this.editable) {
				this.gstin = this.doc.custom_billing_gstin || "";
				return;
			}
			this.gstin = (await frappe.xcall(PG + "billing_gstin", { party_name: this.doc.party_name, site_name: this.doc.custom_site_name || "" }).catch(() => "")) || "";
		}

		async load_address_text() {
			const d = this.doc;
			const want = [d.customer_address, d.shipping_address_name].filter((a) => a && this.addr_text[a] === undefined);
			await Promise.all(
				want.map((a) =>
					frappe.xcall(OPP + "address_text", { party_name: d.party_name, address: a }).then((t) => (this.addr_text[a] = t || "")).catch(() => {})
				)
			);
		}

		// ------------------------------------------------------------------ Order Items (3.2)

		render_items() {
			this.c_cash = null; // rebuilt with the tab
			const $p = this.pane("items").html(`
				<div class="qe-card qe-entry" data-entry="items">
					<div class="qe-card-h"><h4 class="qe-entry-title">${__("Add Item")}</h4></div>
					<div class="qe-grid qe-grid-items">
						<div class="qe-slot wide" data-s="sku"></div>
						<div class="qe-slot wide" data-s="sku_name"></div>
						<div class="qe-slot" data-s="mrp"></div>
						<div class="qe-slot" data-s="qty"></div>
						<div class="qe-slot" data-s="flat"></div>
						<div class="qe-slot" data-s="sp"></div>
						<div class="qe-slot" data-s="total"></div>
					</div>
					<div class="qe-entry-btns">
						<button class="btn btn-primary btn-sm qe-add">${__("Add Item")}</button>
						<button class="btn btn-default btn-sm qe-cancel-edit">${__("Cancel")}</button>
					</div>
					<div class="qe-box-note"></div>
					<div class="qe-msg"></div>
				</div>
				<div class="qe-card">
					<div class="qe-card-h"><h4>${__("Order Items Summary")}</h4></div>
					<div class="qe-list" data-list="items"></div>
					<div class="qe-cash"></div>
					<div class="qe-totals"></div>
				</div>`);
			const slot = (s) => $p.find(`.qe-entry .qe-slot[data-s="${s}"]`);
			const e = (this.entries.items = { row: null, data: {}, seq: 0 });
			e.c = {};
			e.c.sku = this.control(
				slot("sku"),
				{
					fieldtype: "Link", fieldname: "item_code", label: __("SKU"), options: "Item", reqd: 1,
					// as the form's Order Items: variants and bundles allowed for the Customer Type
					get_query: () => ({ query: "alpinos.offline_buyer_api.sellable_item_link_query", filters: this.doc.order_type ? { customer_type: this.doc.order_type } : {} }),
				},
				(v) => this.on_item_sku(v)
			);
			this.with_thumbs(e.c.sku);
			e.c.mrp = this.control(slot("mrp"), { fieldtype: "Select", fieldname: "custom_mrp", label: __("MRP"), options: [""] }, (v) => this.on_item_mrp(v));
			e.c.qty = this.control(slot("qty"), { fieldtype: "Float", fieldname: "qty", label: __("Quantity"), reqd: 1, precision: 0 }, (v) => this.on_item_qty(v));
			e.c.flat = this.control(slot("flat"), { fieldtype: "Percent", fieldname: "custom_flat_discount", label: __("Flat Discount %") }, (v) => this.on_item_flat(v));
			e.c.sp = this.control(slot("sp"), { fieldtype: "Currency", fieldname: "custom_selling_price", label: __("Selling Price"), options: "currency" }, (v) =>
				this.on_item_sp(v)
			);
			$p.find(".qe-add").on("click", () => this.add_item());
			$p.find(".qe-cancel-edit").on("click", () => this.reset_item_entry());
			this.reset_item_entry();
			this.render_item_list();
		}

		item_entry_values() {
			const e = this.entries.items, d = e.data, $p = this.pane("items");
			const slot = (s) => $p.find(`.qe-entry .qe-slot[data-s="${s}"]`);
			slot("sku_name").html(this.auto_field(__("SKU Name"), esc(d.item_name || "")));
			const options = (d.mrp_options || []).map((m) => String(flt(m)));
			const choose = d.item_code && options.length > 1;
			if (choose) {
				slot("mrp").find(".qe-auto").remove();
				$(e.c.mrp.wrapper).show();
				e.c.mrp.df.options = [""].concat(options);
				e.c.mrp.df.reqd = 1;
				e.c.mrp.refresh();
				this.put(e.c.mrp, flt(d.custom_mrp) ? String(flt(d.custom_mrp)) : "");
				this.lock(e.c.mrp, false);
			} else {
				$(e.c.mrp.wrapper).hide();
				slot("mrp").find(".qe-auto").remove();
				slot("mrp").append(this.auto_field(__("MRP"), flt(d.custom_mrp) ? esc(format_currency(d.custom_mrp, this.doc.currency || "INR")) : ""));
			}
			this.put(e.c.qty, d.qty || "");
			this.put(e.c.flat, d.custom_flat_discount == null ? "" : d.custom_flat_discount);
			this.put(e.c.sp, d.custom_selling_price == null ? "" : d.custom_selling_price);
			this.lock(e.c.flat, this.price_locked || !d.item_code);
			this.lock(e.c.sp, this.price_locked || !d.item_code);
			slot("total").html(this.auto_field(__("Line Total"), d.item_code && flt(d.qty) ? esc(format_currency(this.entry_total(d), this.doc.currency || "INR")) : ""));
			$p.find(".qe-entry-title").text(e.row ? __("Edit Item") : __("Add Item"));
			$p.find(".qe-add").text(e.row ? __("Update Item") : __("Add Item"));
			$p.find(".qe-cancel-edit").toggle(!!e.row || !!d.item_code);
			$p.find(".qe-box-note").html(e.box_note ? `<span class="qe-info">${e.box_note}</span>` : "");
			$p.find(".qe-entry").toggle(this.editable);
		}

		// what the line will show before the save prices it: Selling Price x Quantity, GST
		// inclusive, as the form shows a line as soon as it is entered (Changes(HP) #126)
		entry_total(d) {
			const line = Math.max(flt(d.custom_selling_price) * (1 - flt(d.custom_additional_discount) / 100), 0);
			return flt(line * flt(d.qty), 2);
		}

		reset_item_entry() {
			const e = this.entries.items;
			e.row = null;
			e.data = {};
			e.box_note = "";
			e.seq++;
			this.msg("items", "");
			this.put(e.c.sku, "").then(() => this.calm(e.c));
			this.lock(e.c.sku, !this.editable);
			this.item_entry_values();
		}

		async on_item_sku(value) {
			const e = this.entries.items;
			// leaving the SKU box checks the same SKU again; that must not wipe the message just shown
			const keep = e.data && e.data.item_code === value;
			if (keep) return;
			this.msg("items", "");
			e.data = { item_code: value || "", qty: e.data ? e.data.qty : 0 };
			e.box_note = "";
			if (!value) {
				this.item_entry_values();
				return;
			}
			if (!this.doc.party_name) {
				this.msg("items", __("Select the Customer on the Customer Details tab first."));
				e.data = {};
				this.put(e.c.sku, "");
				this.item_entry_values();
				return;
			}
			await this.fetch_line(true);
		}

		// entry_line: line_values (the catalogue's MRP, Flat Discount %, Selling Price, GST) and the
		// quantity after the buyer's box rule. `fresh` takes the catalogue values; otherwise only the
		// box rule and the MRP choices are read (an existing line keeps its prices, as on the form).
		fetch_line(fresh) {
			const e = this.entries.items;
			const p = this.read_line(fresh);
			e.busy = p;
			return p.finally(() => {
				if (e.busy === p) e.busy = null;
			});
		}

		async read_line(fresh) {
			const e = this.entries.items, d = e.data, seq = ++e.seq;
			const entered = flt(d.qty);
			const r = await frappe
				.xcall(PG + "entry_line", {
					party_name: this.doc.party_name, item_code: d.item_code, qty: entered, mrp: flt(d.custom_mrp) || null,
					site_name: this.doc.custom_site_name || "", order_type: this.doc.order_type || "",
				})
				.catch(() => null);
			if (!r || seq !== e.seq || e.data !== d) return;
			d.item_name = r.item_name;
			d.mrp_options = r.mrp_options || [];
			d.needs_mrp = r.needs_mrp;
			if (fresh) {
				const pick = d.needs_mrp && d.mrp_options.length > 1 && !flt(d.custom_mrp);
				d.custom_mrp = pick ? 0 : r.custom_mrp;
				d.custom_flat_discount = r.custom_flat_discount;
				d.custom_selling_price = r.custom_selling_price;
				d.custom_offer = 0;
				d.custom_additional_discount = 0;
				d.custom_item_tax_percent = r.custom_item_tax_percent;
			}
			d.box_factor = flt(r.box_factor);
			d.box_mode = r.box_mode;
			d.custom_boxes = r.custom_boxes;
			e.box_note = "";
			if (entered > 0 && flt(r.qty) !== entered) {
				d.qty = flt(r.qty);
				const boxes = d.box_factor ? flt(d.qty / d.box_factor) : 0;
				e.box_note =
					d.qty > 0
						? __("{0} rounded {1} to {2} ({3} boxes of {4}).", [
							qty_text(entered), d.box_mode === "up" ? __("up") : __("down"), qty_text(d.qty), qty_text(boxes), qty_text(d.box_factor),
						])
						: "";
				if (d.qty <= 0) this.msg("items", __("Quantity {0} is less than one box of {1} units, so rounding down leaves nothing. Enter at least {1}.", [qty_text(entered), qty_text(d.box_factor)]));
			}
			this.item_entry_values();
		}

		async on_item_mrp(value) {
			const d = this.entries.items.data;
			if (!d.item_code || flt(value) === flt(d.custom_mrp)) return;
			d.custom_mrp = flt(value);
			await this.fetch_line(true);
		}

		async on_item_qty(value) {
			const e = this.entries.items, d = e.data;
			// whole units, as on the form
			let q = Math.round(flt(value));
			if (q < 0) q = 0;
			d.qty = q;
			this.msg("items", "");
			e.box_note = "";
			if (d.item_code && q > 0) await this.fetch_line(false);
			else this.item_entry_values();
		}

		on_item_flat(value) {
			const d = this.entries.items.data;
			if (!d.item_code) return;
			d.custom_flat_discount = flt(value);
			// as the form: the Selling Price follows Flat and Offer Discount
			d.custom_selling_price = flt(flt(d.custom_mrp) * (1 - flt(d.custom_flat_discount) / 100) * (1 - flt(d.custom_offer) / 100), 2);
			this.item_entry_values();
		}

		on_item_sp(value) {
			const d = this.entries.items.data;
			if (!d.item_code) return;
			d.custom_selling_price = flt(value);
			this.item_entry_values();
		}

		// the value showing in a control, even when its change event has not run yet (Add clicked
		// straight after typing)
		typed(c) {
			if (!c || !c.$input) return c ? c.get_value() : null;
			const raw = c.get_input_value ? c.get_input_value() : c.$input.val();
			return c.parse ? c.parse(raw) : raw;
		}

		async add_item() {
			const e = this.entries.items;
			if (e.adding) return;
			e.adding = true;
			try {
				if (e.data.item_code) {
					const q = Math.max(Math.round(flt(this.typed(e.c.qty))), 0);
					if (q !== flt(e.data.qty)) await this.on_item_qty(q);
					if (!this.price_locked) {
						const f = this.typed(e.c.flat), sp = this.typed(e.c.sp);
						if (f !== "" && f != null && flt(f) !== flt(e.data.custom_flat_discount)) this.on_item_flat(f);
						if (sp !== "" && sp != null && flt(sp) !== flt(e.data.custom_selling_price)) this.on_item_sp(sp);
					}
				}
				// the catalogue / box lookup still on its way decides the quantity and prices
				while (e.busy) await e.busy;
				this.add_item_now();
			} finally {
				e.adding = false;
			}
		}

		add_item_now() {
			const e = this.entries.items, d = e.data;
			const fail = (m) => this.msg("items", m);
			if (!this.doc.party_name) return fail(__("Select the Customer on the Customer Details tab first."));
			if (!d.item_code) return fail(__("Select the SKU."));
			if ((d.mrp_options || []).length > 1 && !flt(d.custom_mrp)) return fail(__("Select the MRP for SKU {0}.", [esc(d.item_code)]));
			if (flt(d.qty) <= 0) return fail(__("Quantity for SKU [{0}] must be greater than zero.", [esc(d.item_code)]));
			if (this.rows("items").some((r) => r.item_code === d.item_code && r.name !== e.row)) return fail(M_DUP);

			let row = e.row ? (this.doc.items || []).find((r) => r.name === e.row) : null;
			const fresh = !row || row.item_code !== d.item_code;
			if (!row) row = frappe.model.add_child(this.doc, "Quotation Item", "items");
			Object.assign(row, {
				item_code: d.item_code, item_name: d.item_name, qty: flt(d.qty), custom_mrp: flt(d.custom_mrp),
				custom_flat_discount: flt(d.custom_flat_discount), custom_selling_price: flt(d.custom_selling_price),
				custom_boxes: d.custom_boxes, custom_item_tax_percent: flt(d.custom_item_tax_percent),
			});
			if (fresh) {
				row.custom_offer = 0;
				row.custom_additional_discount = 0;
			}
			apply_rate(row);
			this.mark_dirty();
			this.reset_item_entry();
			this.render_item_list();
			this.schedule_preview();
			frappe.show_alert({ message: fresh ? __("Item added") : __("Item updated"), indicator: "green" }, 2);
		}

		edit_item(name) {
			const e = this.entries.items;
			const row = (this.doc.items || []).find((r) => r.name === name);
			if (!row) return;
			e.row = name;
			e.data = {
				item_code: row.item_code, item_name: row.item_name, qty: flt(row.qty), custom_mrp: flt(row.custom_mrp),
				custom_flat_discount: row.custom_flat_discount, custom_selling_price: row.custom_selling_price,
				custom_offer: row.custom_offer, custom_additional_discount: row.custom_additional_discount,
				custom_item_tax_percent: row.custom_item_tax_percent, custom_boxes: row.custom_boxes,
			};
			e.box_note = "";
			this.msg("items", "");
			this.put(e.c.sku, row.item_code);
			this.item_entry_values();
			this.fetch_line(false);
			this.scroll_to(this.pane("items").find(".qe-entry"));
		}

		render_item_list() {
			const $l = this.pane("items").find('.qe-list[data-list="items"]');
			const cur = this.doc.currency || "INR";
			const rows = this.rows("items");
			const cols = [
				[__("Image"), (r) => this.thumb(r.item_code), "img"],
				[__("SKU"), (r) => `<b>${esc(r.item_code)}</b>`],
				[__("SKU Name"), (r) => esc(r.item_name || "")],
				[__("MRP"), (r) => esc(format_currency(r.custom_mrp, cur)), "num"],
				[__("Quantity"), (r) => esc(qty_text(r.qty)), "num"],
				[__("Flat Discount %"), (r) => esc(format_number(flt(r.custom_flat_discount), null, 2)), "num"],
				[__("Line Total"), (r) => esc(format_currency(r.custom_amount_incl_gst, cur)), "num"],
			];
			$l.html(this.table(rows, cols, this.editable ? "items" : null, __("No items added yet.")));
			this.bind_row_actions($l, "items");
			this.refresh_counts();
			this.render_totals();
		}

		// Grand Total below the Order Items Summary (3.2.5): the existing totals of the Order Items
		// (freebies, scheme and damage units never priced), with the Cash Discount as the form has it
		render_totals() {
			if (!this.doc) return;
			const $p = this.pane("items"), d = this.doc, cur = d.currency || "INR";
			const rows = this.rows("items");
			const lines = rows.reduce((s, r) => s + flt(r.custom_amount_incl_gst), 0);
			const cash = flt(d.custom_cash_discount_amount);
			const grand = rows.length ? flt(d.grand_total) || lines - cash : 0;
			const $cash = $p.find(".qe-cash");
			const show_cash = this.editable ? !!rows.length : flt(d.custom_cash_discount) > 0;
			if (show_cash && !this.c_cash) {
				this.c_cash = this.control($('<div class="qe-cash-field"></div>').appendTo($cash), {
					fieldtype: "Percent", fieldname: "custom_cash_discount", label: __("Cash Discount %"),
				}, (v) => {
					this.set("custom_cash_discount", flt(v));
					this.schedule_preview();
				});
			}
			if (this.c_cash) {
				$cash.toggle(show_cash);
				this.put(this.c_cash, d.custom_cash_discount || 0);
				this.lock(this.c_cash, this.price_locked);
			}
			$p.find(".qe-totals").html(
				rows.length
					? `<div class="qe-tot-row"><span>${__("Order Items Total")}</span><b>${esc(format_currency(lines, cur))}</b></div>
						${cash ? `<div class="qe-tot-row"><span>${__("Cash Discount")} (${esc(format_number(flt(d.custom_cash_discount), null, 2))}%)</span><b>- ${esc(format_currency(cash, cur))}</b></div>` : ""}
						<div class="qe-grand"><span>${__("Grand Total")}</span><b>${esc(format_currency(grand, cur))}</b></div>`
					: ""
			);
		}

		schedule_preview() {
			if (!this.editable || !this.doc.party_name || !this.rows("items").length) {
				this.render_totals();
				return;
			}
			clearTimeout(this._preview_timer);
			this._preview_timer = setTimeout(() => this.run_preview(), 350);
		}

		// the totals the save will store, for the unsaved Quotation (quotation.preview_totals)
		run_preview() {
			const seq = (this._preview_seq = (this._preview_seq || 0) + 1);
			frappe
				.xcall(API + "preview_totals", { doc: this.doc })
				.then((r) => {
					if (!r || seq !== this._preview_seq || !this.editable) return;
					const { taxes, items, ...head } = r;
					Object.assign(this.doc, head);
					(items || []).forEach((v) => {
						const row = (this.doc.items || []).find((x) => x.idx === v.idx);
						if (row) Object.keys(v).forEach((k) => k !== "idx" && (row[k] = v[k]));
					});
					if ((taxes || []).length === (this.doc.taxes || []).length) {
						taxes.forEach((v) => {
							const t = this.doc.taxes.find((x) => x.idx === v.idx);
							if (t) Object.assign(t, { tax_amount: v.tax_amount, tax_amount_after_discount_amount: v.tax_amount, total: v.total });
						});
					}
					this.render_item_list();
				})
				.catch(() => {});
		}

		// ------------------------------------------------------------------ Freebies, Scheme, Damage (3.3-3.5)

		render_side(key) {
			const cfg = SIDE[key];
			const $p = this.pane(key).empty();
			if (key === "damage") {
				const $chk = $('<div class="qe-card qe-damage-check"></div>').appendTo($p);
				this.c_damage = this.control($chk, { fieldtype: "Check", fieldname: "custom_additional_units_damage", label: __("Additional Units - Damage") }, (v) => {
					this.set("custom_additional_units_damage", cint(v));
					this.side_values(key);
				});
			}
			$p.append(`
				<div class="qe-card qe-entry" data-entry="${key}">
					<div class="qe-card-h"><h4 class="qe-entry-title">${esc(cfg.add)}</h4></div>
					<div class="qe-grid qe-grid-side">
						<div class="qe-slot wide" data-s="sku"></div>
						<div class="qe-slot wide" data-s="sku_name"></div>
						<div class="qe-slot" data-s="qty"></div>
						${cfg.extra.map((f) => `<div class="qe-slot ${f.fieldtype === "Small Text" ? "wide" : ""}" data-s="${f.fieldname}"></div>`).join("")}
					</div>
					<div class="qe-entry-btns">
						<button class="btn btn-primary btn-sm qe-add">${esc(cfg.add)}</button>
						<button class="btn btn-default btn-sm qe-cancel-edit">${__("Cancel")}</button>
					</div>
					<div class="qe-msg"></div>
				</div>
				<div class="qe-card qe-side-list">
					<div class="qe-card-h"><h4>${esc(__("{0} Summary", [cfg.title]))}</h4></div>
					<div class="qe-list" data-list="${key}"></div>
					<div class="qe-qty-total"></div>
				</div>`);
			const slot = (s) => $p.find(`.qe-entry .qe-slot[data-s="${s}"]`);
			const e = (this.entries[key] = { row: null, data: {}, c: {} });
			const query =
				cfg.query === "sellable"
					? () => ({ query: "alpinos.offline_buyer_api.sellable_item_link_query", filters: this.doc.order_type ? { customer_type: this.doc.order_type } : {} })
					: () => ({ filters: { disabled: 0, is_sales_item: 1, has_variants: 0 } });
			e.c.sku = this.control(slot("sku"), { fieldtype: "Link", fieldname: "item_code", label: __("SKU"), options: "Item", reqd: 1, get_query: query }, (v) =>
				this.on_side_sku(key, v)
			);
			e.c.qty = this.control(slot("qty"), { fieldtype: "Float", fieldname: "qty", label: __("Quantity"), reqd: 1 }, (v) => {
				e.data.qty = flt(v);
			});
			cfg.extra.forEach((f) => {
				e.c[f.fieldname] = this.control(slot(f.fieldname), Object.assign({}, f), (v) => {
					e.data[f.fieldname] = v || "";
				});
			});
			$p.find(".qe-add").on("click", () => this.add_side(key));
			$p.find(".qe-cancel-edit").on("click", () => this.reset_side(key));
			this.reset_side(key);
			this.render_side_list(key);
		}

		side_values(key) {
			const cfg = SIDE[key], e = this.entries[key], d = e.data, $p = this.pane(key);
			$p.find('.qe-entry .qe-slot[data-s="sku_name"]').html(this.auto_field(__("SKU Name"), esc(d.item_name || "")));
			this.put(e.c.qty, d.qty || "");
			cfg.extra.forEach((f) => this.put(e.c[f.fieldname], d[f.fieldname] || ""));
			$p.find(".qe-entry-title").text(e.row ? __("Edit") : cfg.add);
			$p.find(".qe-add").text(e.row ? __("Update") : cfg.add);
			$p.find(".qe-cancel-edit").toggle(!!e.row || !!d.item_code);
			// 3.5.2: the Damage entry shows only while Additional Units - Damage is ticked
			const on = key !== "damage" || cint(this.doc.custom_additional_units_damage);
			if (key === "damage") {
				this.put(this.c_damage, cint(this.doc.custom_additional_units_damage));
				this.lock(this.c_damage, !this.editable);
				$p.find(".qe-side-list").toggle(!!on);
			}
			$p.find(".qe-entry").toggle(this.editable && !!on);
		}

		reset_side(key) {
			const e = this.entries[key];
			e.row = null;
			e.data = {};
			this.msg(key, "");
			this.put(e.c.sku, "").then(() => this.calm(e.c));
			this.lock(e.c.sku, !this.editable);
			this.side_values(key);
		}

		async on_side_sku(key, value) {
			const e = this.entries[key];
			if (e.data.item_code === value) return;
			this.msg(key, "");
			e.data.item_code = value || "";
			const d = e.data;
			const p = value ? frappe.db.get_value("Item", value, "item_name") : Promise.resolve(null);
			e.busy = p;
			const r = await p.catch(() => null);
			if (e.busy === p) e.busy = null;
			if (e.data !== d) return;
			d.item_name = r && r.message ? r.message.item_name : "";
			this.side_values(key);
		}

		async add_side(key) {
			const cfg = SIDE[key], e = this.entries[key];
			if (e.adding) return;
			e.adding = true;
			try {
				// what is typed, even before the boxes' change events have run
				const q = this.typed(e.c.qty);
				e.data.qty = flt(q);
				cfg.extra.forEach((f) => {
					const v = this.typed(e.c[f.fieldname]);
					if (v != null) e.data[f.fieldname] = v || "";
				});
				while (e.busy) await e.busy;
				this.add_side_now(key);
			} finally {
				e.adding = false;
			}
		}

		add_side_now(key) {
			const cfg = SIDE[key], e = this.entries[key], d = e.data;
			const fail = (m) => this.msg(key, m);
			if (!d.item_code) return fail(__("Select the SKU."));
			if (flt(d.qty) <= 0) return fail(__("Quantity for SKU [{0}] in {1} must be greater than zero.", [esc(d.item_code), esc(cfg.title)]));
			for (const f of cfg.extra) {
				if (f.reqd && !String(d[f.fieldname] || "").trim()) return fail(__("Enter the {0}.", [esc(f.label)]));
			}
			if (this.rows(cfg.table).some((r) => r.item_code === d.item_code && r.name !== e.row)) return fail(M_DUP);
			let row = e.row ? (this.doc[cfg.table] || []).find((r) => r.name === e.row) : null;
			const added = !row;
			if (!row) row = frappe.model.add_child(this.doc, cfg.cdt, cfg.table);
			// 3.3.3 / 3.4.3 / 3.5.5: the exact quantity entered, no box rule
			Object.assign(row, { item_code: d.item_code, item_name: d.item_name, qty: flt(d.qty) });
			cfg.extra.forEach((f) => (row[f.fieldname] = d[f.fieldname] || ""));
			this.mark_dirty();
			this.reset_side(key);
			this.render_side_list(key);
			frappe.show_alert({ message: added ? __("Added") : __("Updated"), indicator: "green" }, 2);
		}

		edit_side(key, name) {
			const cfg = SIDE[key], e = this.entries[key];
			const row = (this.doc[cfg.table] || []).find((r) => r.name === name);
			if (!row) return;
			e.row = name;
			e.data = { item_code: row.item_code, item_name: row.item_name, qty: flt(row.qty) };
			cfg.extra.forEach((f) => (e.data[f.fieldname] = row[f.fieldname] || ""));
			this.msg(key, "");
			this.put(e.c.sku, row.item_code);
			this.side_values(key);
			this.scroll_to(this.pane(key).find(".qe-entry"));
		}

		render_side_list(key) {
			const cfg = SIDE[key], $p = this.pane(key);
			const rows = this.rows(cfg.table);
			const cols = [
				[__("SKU"), (r) => `<b>${esc(r.item_code)}</b>`],
				[__("SKU Name"), (r) => esc(r.item_name || "")],
				[__("Quantity"), (r) => esc(qty_text(r.qty)), "num"],
			].concat(cfg.extra.map((f) => [f.label, (r) => esc(r[f.fieldname] || "")]));
			const $l = $p.find(`.qe-list[data-list="${key}"]`);
			$l.html(this.table(rows, cols, this.editable ? key : null, __("Nothing added yet.")));
			this.bind_row_actions($l, key);
			const total = rows.reduce((s, r) => s + flt(r.qty), 0);
			$p.find(".qe-qty-total").html(`<span>${esc(cfg.total)}</span><b>${esc(qty_text(total))}</b>`);
			this.side_values(key);
			this.refresh_counts();
		}

		remove_row(key, name) {
			const table = key === "items" ? "items" : SIDE[key].table;
			const row = (this.doc[table] || []).find((r) => r.name === name);
			if (!row) return;
			frappe.confirm(__("Remove SKU {0}?", [`<b>${esc(row.item_code)}</b>`]), () => {
				this.doc[table] = (this.doc[table] || []).filter((r) => r.name !== name);
				this.doc[table].forEach((r, i) => (r.idx = i + 1));
				if (locals[row.doctype]) delete locals[row.doctype][name];
				const e = this.entries[key];
				if (e && e.row === name) key === "items" ? this.reset_item_entry() : this.reset_side(key);
				this.mark_dirty();
				if (key === "items") {
					this.render_item_list();
					this.schedule_preview();
				} else this.render_side_list(key);
			});
		}

		// ------------------------------------------------------------------ shared list rendering

		// a table on a wide screen, one card per row on a phone (the CSS turns rows into cards)
		// ------------------------------------------------------------------ item images (#133)
		// Changes(HP) #133: the Item Master's Image beside the SKU, in the Order Items SKU list and
		// the Order Items Summary (the PDF has it in its own template). Looked up once per SKU.

		thumb(code) {
			if (!code) return "";
			this.images = this.images || {};
			const src = this.images[code];
			if (src === undefined) this.load_images([code]);
			return `<span class="qe-thumb" data-img-code="${esc(code)}">${src ? this.img_tag(src) : ""}</span>`;
		}

		// a file missing on the server leaves the empty frame, not a broken-image icon
		img_tag(src) {
			return `<img src="${esc(src)}" alt="" loading="lazy" onerror="this.remove()">`;
		}

		load_images(codes) {
			this.images = this.images || {};
			this._img_wait = this._img_wait || new Set();
			codes.forEach((c) => {
				if (c && this.images[c] === undefined) {
					this.images[c] = null; // asked for, not back yet
					this._img_wait.add(c);
				}
			});
			clearTimeout(this._img_timer);
			this._img_timer = setTimeout(() => {
				const want = [...this._img_wait];
				this._img_wait.clear();
				if (!want.length) return;
				frappe
					.xcall(PG + "item_images", { item_codes: want })
					.then((found) => {
						want.forEach((c) => {
							this.images[c] = (found && found[c]) || "";
							if (!this.images[c]) return;
							const html = this.img_tag(this.images[c]);
							document.querySelectorAll(`.qe-thumb[data-img-code="${CSS.escape(c)}"]`).forEach((el) => (el.innerHTML = html));
						});
					})
					.catch(() => want.forEach((c) => (this.images[c] = "")));
			}, 60);
		}

		with_thumbs(control) {
			const aw = control && control.awesomplete;
			if (!aw) return;
			const me = this, item = aw.item;
			aw.item = function (it) {
				const el = item.call(this, it);
				const d = this.get_item(it.value) || {};
				if (d.value && !d.action && d.value !== "filter_description__link_option") {
					const $p = $(el).find("p");
					$p.html(`<span class="qe-opt">${me.thumb(d.value)}<span class="qe-opt-t">${$p.html()}</span></span>`);
				}
				return el;
			};
		}

		table(rows, cols, actions_key, empty) {
			if (!rows.length) return `<div class="qe-empty">${esc(empty)}</div>`;
			const head = `<tr><th class="idx">#</th>${cols.map((c) => `<th class="${c[2] || ""}">${esc(c[0])}</th>`).join("")}${
				actions_key ? `<th class="act">${__("Actions")}</th>` : ""
			}</tr>`;
			const body = rows
				.map(
					(r, i) => `<tr>
						<td class="idx" data-label="#">${i + 1}</td>
						${cols.map((c) => `<td class="${c[2] || ""}" data-label="${esc(c[0])}">${c[1](r)}</td>`).join("")}
						${
							actions_key
								? `<td class="act"><button class="btn btn-default btn-xs qe-edit" data-name="${esc(r.name)}" title="${__("Edit Item")}">${ICON.edit}<span>${__("Edit")}</span></button>
									<button class="btn btn-default btn-xs qe-remove" data-name="${esc(r.name)}" title="${__("Remove Item")}">${ICON.trash}<span>${__("Remove")}</span></button></td>`
								: ""
						}
					</tr>`
				)
				.join("");
			return `<div class="qe-table-wrap"><table class="qe-tbl"><thead>${head}</thead><tbody>${body}</tbody></table></div>`;
		}

		bind_row_actions($l, key) {
			$l.find(".qe-edit").on("click", (ev) => {
				const name = $(ev.currentTarget).attr("data-name");
				key === "items" ? this.edit_item(name) : this.edit_side(key, name);
			});
			$l.find(".qe-remove").on("click", (ev) => this.remove_row(key, $(ev.currentTarget).attr("data-name")));
		}

		msg(key, text) {
			const $m = this.pane(key).find(".qe-entry .qe-msg");
			$m.html(text ? `<div class="qe-alert">${text}</div>` : "");
		}

		scroll_to($el) {
			const el = $el && $el.get(0);
			if (el) window.scrollTo({ top: $(el).offset().top - 80, behavior: "smooth" });
		}

		// ------------------------------------------------------------------ Quotation Summary (3.6)

		render_summary() {
			const d = this.doc, cur = d.currency || "INR";
			const items = this.rows("items"), fr = this.rows("custom_marketing_freebies"), sc = this.rows("custom_scheme_item_table");
			const damage_on = cint(d.custom_additional_units_damage);
			const dm = damage_on ? this.rows("custom_additional_units_damage_items") : [];
			const sum = (rows) => rows.reduce((s, r) => s + flt(r.qty), 0);
			const q = { items: sum(items), fr: sum(fr), sc: sum(sc), dm: sum(dm) };
			const lines = items.reduce((s, r) => s + flt(r.custom_amount_incl_gst), 0);
			const cash = flt(d.custom_cash_discount_amount);
			const grand = items.length ? flt(d.grand_total) || lines - cash : 0;
			const rso = d.custom_responsible_sales_officer;
			const kv = (label, value) => `<div class="qe-kv"><span>${esc(label)}</span><div>${value || '<span class="qe-muted">&mdash;</span>'}</div></div>`;
			const section = (title, rows, cols) =>
				`<div class="qe-sum-sec"><h5>${esc(title)}</h5>${this.table(rows, cols, null, __("None"))}</div>`;
			const sku = [[__("SKU"), (r) => `<b>${esc(r.item_code)}</b>`], [__("SKU Name"), (r) => esc(r.item_name || "")]];
			const qcol = [__("Quantity"), (r) => esc(qty_text(r.qty)), "num"];
			const money = (v) => esc(format_currency(v, cur));

			this.pane("summary").html(`
				<div class="qe-card">
					<div class="qe-card-h"><h4>${__("Customer & Quotation Details")}</h4></div>
					<div class="qe-kvs">
						${kv(__("Quotation ID"), this.is_new ? `<span class="qe-muted">${__("Not saved yet")}</span>` : esc(d.name))}
						${kv(__("Quotation Date"), esc(frappe.datetime.str_to_user(d.transaction_date || "")))}
						${kv(__("Quotation Status"), `<span class="indicator-pill ${STATUS_COLORS[this.status] || "gray"}">${esc(__(this.status))}</span>`)}
						${kv(__("Source"), esc(__(d.custom_quotation_source || (this.is_new ? "Direct Quotation" : ""))))}
						${kv(__("Customer"), d.party_name ? `${esc(d.customer_name || d.party_name)}<div class="qe-muted">${esc(d.party_name)}</div>` : "")}
						${kv(__("Customer Type"), esc(d.order_type || ""))}
						${kv(__("Responsible Sales Officer"), rso ? esc(frappe.user.full_name(rso)) : "")}
						${kv(__("Site Name"), esc(d.custom_site_name || ""))}
						${kv(__("Billing Address"), esc(this.addr_text[d.customer_address] || d.customer_address || ""))}
						${kv(__("Shipping Address"), esc(this.addr_text[d.shipping_address_name] || d.shipping_address_name || ""))}
						${kv(__("Quotation Remarks"), esc(d.custom_quotation_remarks || ""))}
					</div>
				</div>
				<div class="qe-card">
					<div class="qe-card-h"><h4>${__("Product Details")}</h4></div>
					${section(__("Order Items"), items, sku.concat([
						[__("MRP"), (r) => money(r.custom_mrp), "num"], qcol,
						[__("Flat Discount %"), (r) => esc(format_number(flt(r.custom_flat_discount), null, 2)), "num"],
						[__("Line Total"), (r) => money(r.custom_amount_incl_gst), "num"],
					]))}
					${section(__("Marketing Freebies"), fr, sku.concat([qcol, [__("Remarks"), (r) => esc(r.remarks || "")]]))}
					${section(__("Scheme Products"), sc, sku.concat([qcol, [__("Scheme Name"), (r) => esc(r.scheme || "")]]))}
					${section(__("Additional Units - Damage"), dm, sku.concat([qcol, [__("Remarks"), (r) => esc(r.remarks || "")], [__("Old Order ID"), (r) => esc(r.previous_order_id || "")]]))}
				</div>
				<div class="qe-sum-two">
					<div class="qe-card">
						<div class="qe-card-h"><h4>${__("Quantity Summary")}</h4></div>
						<div class="qe-sumrows">
							<div><span>${__("Total Order Items Quantity")}</span><b>${esc(qty_text(q.items))}</b></div>
							<div><span>${__("Total Marketing Freebies Quantity")}</span><b>${esc(qty_text(q.fr))}</b></div>
							<div><span>${__("Total Scheme Products Quantity")}</span><b>${esc(qty_text(q.sc))}</b></div>
							<div><span>${__("Total Additional Units - Damage Quantity")}</span><b>${esc(qty_text(q.dm))}</b></div>
							<div class="sub"><span>${__("Total Non-Chargeable Quantity")}</span><b>${esc(qty_text(q.fr + q.sc + q.dm))}</b></div>
							<div class="sub"><span>${__("Total Quotation Quantity")}</span><b>${esc(qty_text(q.items + q.fr + q.sc + q.dm))}</b></div>
						</div>
					</div>
					<div class="qe-card">
						<div class="qe-card-h"><h4>${__("Amount Summary")}</h4></div>
						<div class="qe-sumrows">
							<div><span>${__("Order Items")}</span><b>${money(lines)}</b></div>
							<div><span>${__("Marketing Freebies")}</span><b>${money(0)}</b></div>
							<div><span>${__("Scheme Products")}</span><b>${money(0)}</b></div>
							<div><span>${__("Additional Units - Damage")}</span><b>${money(0)}</b></div>
							${cash ? `<div><span>${__("Cash Discount")} (${esc(format_number(flt(d.custom_cash_discount), null, 2))}%)</span><b>- ${money(cash)}</b></div>` : ""}
						</div>
						<div class="qe-grand"><span>${__("Grand Total")}</span><b>${money(grand)}</b></div>
					</div>
				</div>`);
		}

		// ------------------------------------------------------------------ Payment (3.7)

		render_payment() {
			const d = this.doc, cur = d.currency || "INR", $p = this.pane("payment").empty();
			const before_finalize = this.editable;
			const money = (v) => esc(format_currency(v, cur));
			const a = this.actions || {};
			const has = (x) => (a.actions || []).includes(x);

			const $terms = $(`<div class="qe-card"><div class="qe-card-h"><h4>${__("Payment Terms")}</h4></div><div class="qe-grid qe-grid-pay"></div><div class="qe-sched"></div></div>`).appendTo($p);
			const $g = $terms.find(".qe-grid-pay");
			const term = this.control($('<div class="qe-slot"></div>').appendTo($g), {
				fieldtype: "Select", fieldname: "custom_payment_term", label: __("Payment Term"), options: ["", "Advance", "Credit", "Partial"], reqd: 1,
			}, (v) => {
				this.set("custom_payment_term", v || "");
				this.render_payment();
			});
			this.put(term, d.custom_payment_term);
			this.lock(term, !before_finalize);
			if (d.custom_payment_term === "Credit") {
				const days = this.control($('<div class="qe-slot"></div>').appendTo($g), { fieldtype: "Int", fieldname: "custom_credit_days", label: __("Credit Days") }, (v) =>
					this.set("custom_credit_days", cint(v))
				);
				this.put(days, d.custom_credit_days);
				this.lock(days, !before_finalize);
			}
			if (d.custom_expected_payment_date || d.custom_payment_term === "Credit") {
				$g.append(`<div class="qe-slot">${this.auto_field(__("Expected Payment Date"), esc(frappe.datetime.str_to_user(d.custom_expected_payment_date || "")))}</div>`);
			}
			if (d.custom_payment_term === "Partial") this.render_schedule($terms.find(".qe-sched"), before_finalize);

			const pay_buttons = [
				["record_payment", __("Record Payment"), (A, ad) => A.record_payment(ad, a)],
				["change_payment_term", __("Change Payment Term"), (A, ad) => A.change_term(ad, a)],
				["change_expected_payment_date", __("Change Expected Payment Date"), (A, ad) => A.change_date(ad)],
				["revise_schedule", __("Revise Payment Schedule"), (A, ad) => A.revise_schedule(ad, a)],
				["convert_to_partial", __("Convert to Partial"), (A, ad) => A.convert_to_partial(ad, a)],
				["force_complete", __("Force Complete"), (A, ad) => A.force_complete(ad, a)],
				["correct_payment", __("Correct Payment"), (A, ad) => A.correct_payment(ad)],
			].filter(([k]) => has(k));

			const summary = `
				<div class="qe-card">
					<div class="qe-card-h"><h4>${__("Payment Summary")}</h4></div>
					<div class="qe-sumrows">
						<div><span>${__("Quotation Grand Total")}</span><b>${money(this.rows("items").length ? flt(d.grand_total) : 0)}</b></div>
						<div><span>${__("Total Received")}</span><b>${money(d.custom_total_received)}</b></div>
						<div><span>${__("Total Pending")}</span><b>${money(
							// the server works this out on save; until then show what the save will give
							this.is_new || this.dirty
								? Math.max((this.rows("items").length ? flt(d.grand_total) : 0) - flt(d.custom_total_received), 0)
								: d.custom_total_pending
						)}</b></div>
						<div><span>${__("Payment Status")}</span><b>${d.custom_payment_status ? `<span class="indicator-pill ${PAY_COLORS[d.custom_payment_status] || "gray"}">${esc(__(d.custom_payment_status))}</span>` : "&mdash;"}</b></div>
						<div><span>${__("SO Eligibility")}</span><b>${esc(__(d.custom_so_eligibility || "")) || "&mdash;"}</b></div>
						<div><span>${__("Payment Process")}</span><b>${esc(__(d.custom_payment_process || "")) || "&mdash;"}</b></div>
					</div>
					${
						cint(d.custom_force_complete_applied)
							? `<div class="qe-kvs one">
								<div class="qe-kv"><span>${__("Force Complete Applied")}</span><div>${__("Yes")}</div></div>
								<div class="qe-kv"><span>${__("Unpaid at Force Complete")}</span><div>${money(d.custom_force_complete_unpaid)}</div></div>
								<div class="qe-kv"><span>${__("Force Complete Reason")}</span><div>${esc(d.custom_force_complete_reason || "")}</div></div>
								<div class="qe-kv"><span>${__("Force Completed By")}</span><div>${esc(d.custom_force_completed_by || "")} ${esc(d.custom_force_completed_role ? "(" + d.custom_force_completed_role + ")" : "")}</div></div>
								<div class="qe-kv"><span>${__("Force Completed On")}</span><div>${esc(frappe.datetime.str_to_user(d.custom_force_completed_on || ""))}</div></div>
							</div>`
							: ""
					}
					<div class="qe-pay-acts"></div>
				</div>`;
			const $sum = $(summary).appendTo($p);
			const $acts = $sum.find(".qe-pay-acts");
			pay_buttons.forEach(([k, label, fn], i) => {
				$(`<button class="btn btn-sm ${i === 0 && k === "record_payment" ? "btn-primary" : "btn-default"}">${esc(label)}</button>`)
					.appendTo($acts)
					.on("click", () => fn(window.alpinos_quotation, this.adapter()));
			});
			$acts.toggle(pay_buttons.length > 0);

			const receipts = d.custom_payment_receipts || [];
			const rcols = [
				[__("Schedule Row"), (r) => esc(r.schedule_row_no || "")],
				[__("Payment Term"), (r) => esc(__(r.payment_term || ""))],
				[__("Received Amount"), (r) => money(r.received_amount), "num"],
				[__("Received Date"), (r) => esc(frappe.datetime.str_to_user(r.received_date || ""))],
				[__("Payment Proof"), (r) => (r.payment_proof ? `<a href="${esc(r.payment_proof)}" target="_blank" rel="noopener">${__("View")}</a>` : "")],
				[__("UTR / Reference"), (r) => esc(r.reference_utr || "")],
				[__("Remarks"), (r) => esc(r.remarks || "")],
				[__("Submitted By"), (r) => esc(r.submitted_by || "") + (cint(r.corrected) ? ` <span class="indicator-pill orange">${__("Corrected")}</span>` : "")],
			];
			$p.append(`<div class="qe-card"><div class="qe-card-h"><h4>${__("Payments Received")}</h4></div>${this.table(receipts, rcols, null, __("No payment recorded yet."))}</div>`);

			const legacy = [
				[__("Payment Mode"), d.custom_payment_mode],
				[__("Advance Amount"), flt(d.custom_advance_amount) ? format_currency(d.custom_advance_amount, cur) : ""],
				[__("Attachment (Proof)"), d.custom_attachment_proof],
				[__("Transaction ID"), d.custom_transaction_id],
			].filter(([, v]) => v);
			if (legacy.length) {
				$p.append(`<div class="qe-card"><div class="qe-card-h"><h4>${__("Earlier Payment Details")}</h4></div><div class="qe-kvs">${legacy
					.map(([l, v]) => `<div class="qe-kv"><span>${esc(l)}</span><div>${esc(v)}</div></div>`)
					.join("")}</div></div>`);
			}
		}

		// the Partial schedule: rows editable before Finalize (the payment actions revise it after)
		render_schedule($el, editable) {
			const d = this.doc, cur = d.currency || "INR";
			const rows = d.custom_payment_schedule || [];
			const grand = this.rows("items").length ? flt(d.grand_total) : 0;
			const total = rows.reduce((s, r) => s + flt(r.expected_amount), 0);
			if (!editable) {
				const cols = [
					[__("Payment Term"), (r) => esc(__(r.payment_term || ""))],
					[__("Expected Payment Date"), (r) => esc(frappe.datetime.str_to_user(r.expected_payment_date || ""))],
					[__("Expected Amount"), (r) => esc(format_currency(r.expected_amount, cur)), "num"],
					[__("Received Amount"), (r) => esc(format_currency(r.received_amount, cur)), "num"],
					[__("Pending Amount"), (r) => esc(format_currency(r.pending_amount, cur)), "num"],
					[__("Row Status"), (r) => esc(__(r.row_status || ""))],
				];
				$el.html(`<h5 class="qe-sub-h">${__("Payment Schedule")}</h5>${this.table(rows, cols, null, __("No schedule rows."))}`);
				return;
			}
			const line = (r, i) => `
				<div class="qe-sched-row" data-name="${esc(r.name)}">
					<span class="qe-sched-no">${i + 1}</span>
					<label><span>${__("Payment Term")}</span><select class="form-control input-sm" data-f="payment_term">
						${["", "Advance", "Credit"].map((t) => `<option value="${t}" ${r.payment_term === t ? "selected" : ""}>${esc(__(t))}</option>`).join("")}
					</select></label>
					<label><span>${__("Expected Payment Date")}</span><input type="date" class="form-control input-sm" data-f="expected_payment_date" value="${esc(r.expected_payment_date || "")}"></label>
					<label><span>${__("Expected Amount")}</span><input type="number" step="0.01" min="0" inputmode="decimal" class="form-control input-sm" data-f="expected_amount" value="${flt(r.expected_amount) || ""}"></label>
					<button class="btn btn-default btn-xs qe-sched-del" title="${__("Remove Row")}">${ICON.trash}</button>
				</div>`;
			$el.html(`
				<h5 class="qe-sub-h">${__("Payment Schedule")}</h5>
				<div class="qe-sched-rows">${rows.map(line).join("") || `<div class="qe-empty">${__("Add the schedule rows. They must add up to the Grand Total.")}</div>`}</div>
				<div class="qe-sched-foot">
					<button class="btn btn-default btn-sm qe-sched-add">${ICON.plus}<span>${__("Add Row")}</span></button>
					<span class="qe-sched-sum ${grand && Math.abs(total - grand) > 0.01 ? "off" : ""}">${__("Schedule total {0} of Grand Total {1}", [
						esc(format_currency(total, cur)), esc(format_currency(grand, cur)),
					])}</span>
				</div>`);
			$el.find(".qe-sched-add").on("click", () => {
				frappe.model.add_child(this.doc, "Quotation Payment Schedule", "custom_payment_schedule");
				this.mark_dirty();
				this.render_schedule($el, editable);
			});
			$el.on("change", "[data-f]", (ev) => {
				const $i = $(ev.currentTarget), name = $i.closest(".qe-sched-row").attr("data-name");
				const r = (this.doc.custom_payment_schedule || []).find((x) => x.name === name);
				if (!r) return;
				const f = $i.attr("data-f");
				r[f] = f === "expected_amount" ? flt($i.val()) : $i.val();
				this.mark_dirty();
				if (f === "expected_amount") this.render_schedule($el, editable);
			});
			$el.find(".qe-sched-del").on("click", (ev) => {
				const name = $(ev.currentTarget).closest(".qe-sched-row").attr("data-name");
				this.doc.custom_payment_schedule = (this.doc.custom_payment_schedule || []).filter((x) => x.name !== name);
				this.doc.custom_payment_schedule.forEach((x, i) => (x.idx = i + 1));
				this.mark_dirty();
				this.render_schedule($el, editable);
			});
		}

		// ------------------------------------------------------------------ Activity (3.8)

		render_activity() {
			const $p = this.pane("activity").html(`<div class="qe-card"><div class="qe-card-h"><h4>${__("Activity / Audit Trail")}</h4></div><div class="qe-trail"></div></div>`);
			const $t = $p.find(".qe-trail");
			if (this.is_new) {
				$t.html(`<div class="qe-empty">${__("The activity shows once the Quotation is saved.")}</div>`);
				return;
			}
			if (window.alpinos_offline) alpinos_offline.render_trail($t, DT, this.doc.name);
		}

		// ------------------------------------------------------------------ header actions

		create_buyer() {
			if (!window.alpinos_offline) return;
			// the existing Create New Buyer modal; the new buyer is picked on this Quotation, whose
			// other entries stay as they are
			alpinos_offline.create_buyer({
				on_created: (r) => {
					this.go(0);
					this.put(this.c.customer, r.name);
					this.on_party(r.name);
				},
			});
		}

		// 5.1: the PDF of what is on the page now, saved or not; nothing is saved
		async preview_pdf() {
			const r = await frappe.xcall(PG + "preview_pdf", { doc: this.doc }, "POST", { freeze: true, freeze_message: __("Preparing the Quotation PDF...") });
			if (!r || !r.pdf) return;
			const bytes = Uint8Array.from(atob(r.pdf), (ch) => ch.charCodeAt(0));
			const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
			const mobile = is_mobile();
			const d = new frappe.ui.Dialog({
				title: __("Quotation PDF Preview"),
				size: "extra-large",
				fields: [{ fieldtype: "HTML", fieldname: "body" }],
				primary_action_label: mobile ? __("Open PDF") : __("Open in New Tab"),
				primary_action: () => window.open(url, "_blank"),
			});
			d.$wrapper.addClass("qe-pdf-dialog");
			d.fields_dict.body.$wrapper.html(
				mobile
					? `<p class="qe-muted">${__("The preview includes the changes not saved yet. Open it to read it; close it to go on editing.")}</p>`
					: `<iframe class="qe-pdf-frame" src="${url}" title="${__("Quotation PDF Preview")}"></iframe>`
			);
			d.onhide = () => setTimeout(() => URL.revokeObjectURL(url), 60000);
			d.show();
		}

		// 5.2: after the save, the saved Quotation's PDF
		download_pdf() {
			if (this.is_new) {
				frappe.msgprint(__("Save the Quotation to download its PDF."));
				return;
			}
			const url =
				"/api/method/frappe.utils.print_format.download_pdf?" +
				$.param({ doctype: DT, name: this.doc.name, format: PRINT_FORMAT, no_letterhead: 0 });
			if (!this.dirty) {
				window.open(url);
				return;
			}
			frappe.confirm(__("Save the changes first, so the PDF has them?"), () => this.save().then(() => (window.location.href = url)));
		}

		// ------------------------------------------------------------------ save

		save() {
			if (this._saving) return this._saving;
			const was_new = this.is_new;
			const action = this.doc.docstatus === 1 ? "Update" : "Save";
			this._saving = new Promise((resolve, reject) => {
				frappe.call({
					method: "frappe.desk.form.save.savedocs",
					args: { doc: this.doc, action },
					freeze: true,
					freeze_message: __("Saving the Quotation..."),
					callback: (r) => (r.exc ? reject(r) : resolve(r)),
					error: (r) => reject(r),
				});
			})
				.then((r) => {
					const name = (r.docs && r.docs[0] && r.docs[0].name) || this.doc.name;
					this.dirty = false;
					if (was_new) {
						frappe.set_route("quotation-entry", name);
						return;
					}
					return this.load(name);
				})
				.finally(() => {
					this._saving = null;
				});
			this._saving.catch(() => {});
			return this._saving;
		}
	}

	// the line's ERPNext rate and the GST inclusive Line Total, as the form sets them (the server
	// reprices on save)
	function apply_rate(row) {
		const line = Math.max(flt(row.custom_selling_price) * (1 - flt(row.custom_additional_discount) / 100), 0);
		const net = flt(line / (1 + flt(row.custom_item_tax_percent) / 100), 2);
		row.discount_percentage = 0;
		row.price_list_rate = net;
		row.rate = net;
		row.custom_amount_incl_gst = flt(line * flt(row.qty), 2);
	}

	let style_added = false;
	function add_style() {
		if (style_added) return;
		style_added = true;
		$(`<style>
.qe { padding: 12px 20px 24px; }
.qe .indicator-pill { display: inline-flex; width: auto; }
.qe svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; flex: none; }
.qe.qe-busy { opacity: .55; pointer-events: none; }
.qe-banner { padding: 8px 12px; border-radius: var(--border-radius-md, 8px); margin-bottom: 8px; font-size: var(--text-sm, 13px); }
.qe-banner.red { background: var(--red-50, #fff5f5); color: var(--red-700, #c53030); }
.qe-banner.orange { background: var(--orange-50, #fff8f0); color: var(--orange-700, #c05621); }
.qe-banner.gray { background: var(--gray-100, #f4f5f6); color: var(--text-muted); }
.qe-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.qe-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.qe-id { font-weight: 600; font-size: var(--text-lg, 16px); color: var(--heading-color, var(--text-color)); }
.qe-tools { display: flex; gap: 8px; flex-wrap: wrap; }
.qe-tool { display: inline-flex; align-items: center; gap: 6px; }
.qe-tool .short { display: none; }
.qe-flow { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.qe-danger { color: var(--red-600, #e24c4c) !important; }
.qe-tabs { display: flex; flex-wrap: wrap; gap: 2px; overflow-x: auto; scrollbar-width: thin; border-bottom: 1px solid var(--border-color); margin-bottom: 14px; position: sticky; top: var(--navbar-height, 48px); z-index: 4; background: var(--bg-color); }
.qe-tab { flex: none; border: 0; background: transparent; padding: 10px 9px; font-size: var(--text-md, 13px); color: var(--text-muted); border-bottom: 2px solid transparent; margin-bottom: -1px; white-space: nowrap; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
.qe-tab:hover { color: var(--text-color); }
.qe-tab.active { color: var(--text-color); font-weight: 600; border-bottom-color: var(--primary, #2490ef); }
.qe-count:empty { display: none; }
.qe-count { min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; font-size: 11px; line-height: 18px; text-align: center; background: var(--gray-200, #ebeef0); color: var(--text-color); font-weight: 600; }
.qe-pane { display: none; }
.qe-pane.active { display: block; }
.qe-card { background: var(--card-bg, #fff); border: 1px solid var(--border-color); border-radius: var(--border-radius-lg, 10px); padding: 16px; margin-bottom: 14px; }
.qe-card-h { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.qe-card-h h4 { margin: 0; font-size: var(--text-base, 14px); font-weight: 600; }
.qe-sub-h { font-size: var(--text-sm, 13px); font-weight: 600; margin: 14px 0 8px; }
.qe-cust { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px 20px;
	grid-template-areas: "date status source" "customer ctype rso" "site gstin remarks" "billing shipping remarks"; }
.qe-cust .qe-slot[data-s="date"] { grid-area: date; } .qe-cust .qe-slot[data-s="status"] { grid-area: status; }
.qe-cust .qe-slot[data-s="source"] { grid-area: source; } .qe-cust .qe-slot[data-s="customer"] { grid-area: customer; }
.qe-cust .qe-slot[data-s="ctype"] { grid-area: ctype; } .qe-cust .qe-slot[data-s="rso"] { grid-area: rso; }
.qe-cust .qe-slot[data-s="site"] { grid-area: site; } .qe-cust .qe-slot[data-s="gstin"] { grid-area: gstin; }
.qe-cust .qe-slot[data-s="remarks"] { grid-area: remarks; } .qe-cust .qe-slot[data-s="billing"] { grid-area: billing; }
.qe-cust .qe-slot[data-s="shipping"] { grid-area: shipping; }
.qe-slot { min-width: 0; }
.qe-slot .frappe-control { margin-bottom: 10px; }
.qe-cust .qe-slot[data-s="remarks"] textarea { min-height: 112px; }
.qe-auto { margin-bottom: 10px; }
.qe-auto-l { font-size: var(--text-sm, 12px); color: var(--text-muted); margin-bottom: 4px; display: flex; align-items: center; gap: 6px; }
.qe-auto-tag { font-size: 10px; padding: 0 5px; border-radius: 4px; background: var(--gray-200, #ebeef0); color: var(--text-muted); line-height: 16px; }
.qe-auto-v { min-height: var(--input-height, 32px); padding: 6px 10px; border-radius: var(--border-radius, 6px); background: var(--gray-100, #f4f5f6); border: 1px dashed var(--border-color); font-size: var(--text-md, 13px); color: var(--text-color); display: flex; align-items: center; flex-wrap: wrap; gap: 4px; overflow-wrap: anywhere; }
.qe-auto-n, .qe-field-note { font-size: var(--text-xs, 11px); color: var(--text-muted); margin-top: -6px; margin-bottom: 8px; overflow-wrap: anywhere; }
.qe-muted { color: var(--text-muted); }
.qe-grid { display: grid; gap: 4px 14px; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
.qe-grid .wide { grid-column: span 2; }
.qe-grid-items { grid-template-columns: 2fr 2fr 1fr 1fr 1fr 1fr 1.2fr; }
.qe-grid-items .wide { grid-column: auto; }
.qe-grid-side { grid-template-columns: 2fr 2fr 1fr 2fr 2fr; }
.qe-grid-side .wide { grid-column: auto; }
.qe-grid-pay { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.qe-entry { border-left: 3px solid var(--primary, #2490ef); }
.qe-entry-btns { display: flex; gap: 8px; margin-top: 4px; }
.qe-alert { padding: 8px 12px; border-radius: var(--border-radius, 6px); background: var(--red-50, #fff5f5); color: var(--red-700, #c53030); font-size: var(--text-sm, 13px); margin-bottom: 10px; }
.qe-box-note:empty { display: none; }
.qe-entry .qe-box-note .qe-info { margin: 10px 0 0; }
.qe-entry .qe-msg .qe-alert { margin: 10px 0 0; }
.qe-info { display: inline-block; padding: 6px 10px; border-radius: var(--border-radius, 6px); background: var(--blue-50, #f0f8ff); color: var(--blue-700, #2b6cb0); font-size: var(--text-sm, 12px); margin-bottom: 8px; }
.qe-table-wrap { overflow-x: auto; }
.qe-tbl { width: 100%; border-collapse: collapse; font-size: var(--text-md, 13px); }
.qe-thumb { display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 36px; flex: 0 0 36px; border-radius: 6px; background: var(--subtle-fg, #f3f4f6); overflow: hidden; vertical-align: middle; }
.qe-thumb img { width: 100%; height: 100%; object-fit: contain; }
.qe-tbl td.img { width: 52px; }
.qe-opt { display: flex; align-items: center; gap: 10px; }
.qe-opt .qe-thumb { width: 32px; height: 32px; flex-basis: 32px; }
.qe-opt-t { min-width: 0; }
.qe-tbl th { text-align: left; font-weight: 500; color: var(--text-muted); font-size: var(--text-sm, 12px); padding: 8px 10px; border-bottom: 1px solid var(--border-color); background: var(--subtle-fg, var(--gray-50, #f9fafa)); white-space: nowrap; }
.qe-tbl td { padding: 8px 10px; border-bottom: 1px solid var(--border-color); vertical-align: middle; overflow-wrap: anywhere; }
.qe-tbl .num { text-align: right; white-space: nowrap; }
.qe-tbl .idx { width: 36px; color: var(--text-muted); }
.qe-tbl .act { white-space: nowrap; text-align: right; width: 1%; }
.qe-tbl .act .btn { display: inline-flex; align-items: center; gap: 4px; }
.qe-empty { color: var(--text-muted); font-size: var(--text-sm, 13px); padding: 14px 4px; }
.qe-cash { max-width: 220px; margin-top: 12px; }
.qe-totals { margin-top: 10px; display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
.qe-tot-row { display: flex; gap: 24px; justify-content: space-between; min-width: 280px; font-size: var(--text-md, 13px); color: var(--text-muted); }
.qe-tot-row b { color: var(--text-color); }
.qe-grand { display: flex; justify-content: space-between; align-items: baseline; gap: 24px; min-width: 280px; margin-top: 6px; padding: 10px 14px; border-radius: var(--border-radius-md, 8px); background: var(--gray-100, #f4f5f6); }
.qe-grand span { font-weight: 600; }
.qe-grand b { font-size: 20px; font-weight: 700; color: var(--heading-color, var(--text-color)); }
.qe-qty-total { display: flex; justify-content: flex-end; gap: 24px; margin-top: 10px; font-size: var(--text-md, 13px); }
.qe-kvs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px 20px; }
.qe-kvs.one { grid-template-columns: repeat(2, minmax(0, 1fr)); margin-top: 12px; }
.qe-kv span { display: block; font-size: var(--text-sm, 12px); color: var(--text-muted); margin-bottom: 2px; }
.qe-kv div { font-size: var(--text-md, 13px); overflow-wrap: anywhere; }
.qe-sum-sec { margin-bottom: 14px; }
.qe-sum-sec h5 { font-size: var(--text-sm, 13px); font-weight: 600; margin: 0 0 6px; }
.qe-sum-two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.qe-sumrows > div { display: flex; justify-content: space-between; gap: 12px; padding: 7px 0; border-bottom: 1px solid var(--border-color); font-size: var(--text-md, 13px); }
.qe-sumrows > div span { color: var(--text-muted); }
.qe-sumrows > div.sub span { color: var(--text-color); font-weight: 600; }
.qe-sum-two .qe-grand { min-width: 0; }
.qe-pay-acts { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.qe-sched-row { display: grid; grid-template-columns: 28px 1fr 1fr 1fr auto; gap: 10px; align-items: end; padding: 8px 0; border-bottom: 1px solid var(--border-color); }
.qe-sched-row label { margin: 0; font-weight: 400; }
.qe-sched-row label span { display: block; font-size: var(--text-sm, 12px); color: var(--text-muted); margin-bottom: 4px; }
.qe-sched-no { color: var(--text-muted); padding-bottom: 8px; }
.qe-sched-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-top: 10px; }
.qe-sched-add { display: inline-flex; align-items: center; gap: 6px; }
.qe-sched-sum { font-size: var(--text-sm, 12px); color: var(--text-muted); }
.qe-sched-sum.off { color: var(--red-600, #e24c4c); font-weight: 600; }
.qe-nav { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 6px; }
.qe-nav .btn { display: inline-flex; align-items: center; gap: 6px; }
.qe-step { font-size: var(--text-sm, 12px); color: var(--text-muted); text-align: center; white-space: pre; overflow: hidden; text-overflow: ellipsis; }
.qe-pdf-dialog .modal-body { padding: 0; }
.qe-pdf-dialog .qe-pdf-frame { width: 100%; height: 75vh; border: 0; display: block; }
.qe-pdf-dialog .qe-muted { padding: 16px; margin: 0; }
@media (max-width: 991px) {
	.qe-cust { grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-areas: "date status" "source customer" "ctype rso" "site gstin" "billing shipping" "remarks remarks"; }
	.qe-grid-items { grid-template-columns: repeat(3, minmax(0, 1fr)); }
	.qe-grid-side { grid-template-columns: repeat(2, minmax(0, 1fr)); }
	.qe-kvs { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 767px) {
	.qe { padding: 8px 12px 0; }
	.qe-tabs { flex-wrap: nowrap; }
	.qe-tool .full { display: none; } .qe-tool .short { display: inline; }
	.qe-tools { width: 100%; display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); }
	.qe-tab { padding: 12px 12px; }
	.qe-tools .qe-tool { justify-content: center; min-height: 40px; white-space: nowrap; padding-left: 6px; padding-right: 6px; gap: 4px; }
	.qe input.form-control, .qe select.form-control, .qe .qe-sched-row input { height: 40px; }
	.qe input[type="checkbox"] { width: 20px; height: 20px; }
	.qe-flow .btn { flex: 1 1 calc(50% - 8px); min-height: 40px; }
	.qe-card { padding: 12px; border-radius: var(--border-radius-md, 8px); }
	.qe-cust { grid-template-columns: 1fr; grid-template-areas: "date" "status" "source" "customer" "ctype" "rso" "site" "gstin" "billing" "shipping" "remarks"; }
	.qe-grid-items, .qe-grid-side, .qe-grid-pay { grid-template-columns: repeat(2, minmax(0, 1fr)); }
	.qe-grid-items .qe-slot[data-s="sku"], .qe-grid-items .qe-slot[data-s="sku_name"], .qe-grid-side .qe-slot[data-s="sku"],
	.qe-grid-side .qe-slot[data-s="sku_name"], .qe-grid-side .qe-slot.wide { grid-column: 1 / -1; }
	.qe .form-control, .qe input, .qe select, .qe textarea { font-size: 16px; }
	.qe-entry-btns .btn { flex: 1; min-height: 40px; }
	.qe-tbl thead { display: none; }
	.qe-tbl, .qe-tbl tbody { display: block; width: 100%; }
	.qe-tbl tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 12px; border: 1px solid var(--border-color); border-radius: var(--border-radius-md, 8px); padding: 10px 12px; margin-bottom: 10px; background: var(--card-bg, #fff); }
	.qe-tbl td { display: flex; flex-direction: column; gap: 1px; border: 0; padding: 0; text-align: left !important; min-width: 0; }
	.qe-tbl td::before { content: attr(data-label); color: var(--text-muted); font-size: var(--text-xs, 11px); }
	.qe-tbl td:nth-child(2), .qe-tbl td:nth-child(3) { grid-column: 1 / -1; }
	.qe-tbl td.idx { display: none; }
	.qe-tbl td.act { grid-column: 1 / -1; width: auto; flex-direction: row; justify-content: flex-end; gap: 8px; padding-top: 8px; border-top: 1px solid var(--border-color); margin-top: 2px; }
	.qe-tbl td.act::before { content: none; }
	.qe-tbl td.act .btn { min-height: 36px; padding: 4px 12px; }
	.qe-totals { align-items: stretch; }
	.qe-tot-row, .qe-grand { min-width: 0; }
	.qe-cash { max-width: none; }
	.qe-kvs, .qe-kvs.one, .qe-sum-two { grid-template-columns: 1fr; }
	.qe-sched-row { grid-template-columns: 1fr 1fr; }
	.qe-sched-no { display: none; }
	.qe-sched-row .qe-sched-del { justify-self: end; min-height: 36px; }
	.qe-nav { position: sticky; bottom: 0; z-index: 5; background: var(--bg-color); padding: 10px 0; margin: 0; border-top: 1px solid var(--border-color); }
	.qe-nav .btn { min-height: 40px; }
	.qe-pdf-dialog .modal-body { padding: 0; }
}
</style>`).appendTo("head");
	}
})();
