// Standalone Sales Orders (Changes(HP) #139, #140), System Manager only.
//
// Offline Sales Orders come from a Finalized Quotation (its Create Sales Order action). Orders
// with Only Invoice or RL No Invoice ticked may be created on their own; this page lists where
// else a standalone order is allowed, as combinations of Channel, Customer Type (with its child
// types) and Buyer, the way Company Access lists companies. Server:
// alpinos.offline_sales.standalone_orders.

const SSO_API = "alpinos.offline_sales.standalone_orders.";

frappe.pages["standalone-sales-orders"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Standalone Sales Orders"),
		single_column: true,
	});
	wrapper.sso = new StandaloneSalesOrders(page);
};

class StandaloneSalesOrders {
	constructor(page) {
		this.page = page;
		this.$body = $(`<div class="cam sso"></div>`).appendTo(page.main);
		this.page.set_secondary_action(__("Offline Sales Settings"), () => frappe.set_route("Form", "Offline Sales Settings"));
		this.load();
	}

	load() {
		return frappe.xcall(SSO_API + "get_config").then((cfg) => {
			this.cfg = cfg;
			this.rules = cfg.rules.map((r) => Object.assign({}, r));
			this.children = {};
			(cfg.types || []).forEach((t) => {
				if (t.parent_customer_type) (this.children[t.parent_customer_type] ||= []).push(t.name);
			});
			this.dirty = false;
			this.render();
		});
	}

	covers(type) {
		const out = [];
		const todo = [...(this.children[type] || [])];
		while (todo.length) {
			const t = todo.shift();
			if (out.includes(t)) continue;
			out.push(t);
			todo.push(...(this.children[t] || []));
		}
		return out;
	}

	render() {
		const on = this.cfg.required;
		this.$body.html(`
			<div class="cam-status"><div class="cam-status-card ${on ? "on" : "off"}">
				<div>
					<div class="cam-status-title"></div>
					<div class="cam-status-sub text-muted"></div>
				</div>
				<button class="btn btn-sm ${on ? "btn-default" : "btn-primary"} sso-toggle"></button>
			</div></div>
			<div class="cam-actions cam-actions-top">
				<button class="btn btn-primary btn-sm sso-save">${__("Save")}</button>
				<button class="btn btn-default btn-sm sso-add">${__("+ Add Rule")}</button>
				<span class="cam-unsaved indicator-pill orange" style="display: none;">${__("Unsaved Changes")}</span>
				<span class="cam-saved indicator-pill green" style="display: none;">${__("Saved Successfully")}</span>
			</div>
			<p class="text-muted small sso-help"></p>
			<div class="sso-rules"></div>
			<div class="sso-check">
				<div class="cam-status-title">${__("Check a buyer")}</div>
				<div class="sso-check-control"></div>
				<div class="sso-check-result"></div>
			</div>
		`);
		this.$body.find(".cam-status-title").first().text(
			on ? __("Offline Sales Orders come from a Finalized Quotation") : __("The Quotation rule is off")
		);
		this.$body.find(".cam-status-sub").text(
			on
				? __("Orders with {0} ticked, and the combinations listed here, may still be created without a Quotation.", [
						this.cfg.exempt.join(__(" or ")),
				  ])
				: __("Every Offline Sales Order may be created on its own, as before. Turn it on to require a Finalized Quotation.")
		);
		this.$body.find(".sso-toggle").text(on ? __("Turn off") : __("Turn on")).on("click", () => this.toggle());
		this.$body
			.find(".sso-help")
			.text(
				__(
					"A row allows a standalone Offline Sales Order when the order's Channel, Customer Type and Buyer all match it. A blank cell matches any value, and a Customer Type also covers its child Customer Types."
				)
			);
		this.$body.find(".sso-save").on("click", () => this.save());
		this.$body.find(".sso-add").on("click", () => {
			this.rules.push({ channel: "", customer_type: "", buyer: "", buyer_name: "" });
			this.set_dirty(true);
			this.render_rules();
		});
		this.render_rules();
		this.make_check();
		this.set_dirty(this.dirty);
	}

	set_dirty(on) {
		this.dirty = on;
		this.$body.find(".cam-unsaved").toggle(!!on);
		if (on) this.$body.find(".cam-saved").hide();
	}

	render_rules() {
		const $w = this.$body.find(".sso-rules").empty();
		if (!this.rules.length) {
			$w.html(
				`<p class="text-muted cam-empty">${__(
					"No rules yet: only orders with Only Invoice or RL No Invoice ticked are created without a Quotation."
				)}</p>`
			);
			return;
		}
		const $table = $(`<table class="table table-bordered cam-table sso-table">
			<thead><tr>
				<th style="width: 40px;">#</th>
				<th>${__("Channel")}</th>
				<th>${__("Customer Type")}</th>
				<th>${__("Buyer")}</th>
				<th style="width: 60px;"></th>
			</tr></thead><tbody></tbody></table>`).appendTo($w);
		const $tbody = $table.find("tbody");
		this.rules.forEach((rule, i) => {
			const $tr = $(`<tr>
				<td class="text-muted">${i + 1}</td>
				<td class="sso-channel"></td>
				<td class="sso-type"><div class="sso-type-control"></div><div class="sso-covers small text-muted"></div></td>
				<td class="sso-buyer"><div class="sso-buyer-control"></div><div class="sso-buyer-name small text-muted"></div></td>
				<td><button class="btn btn-xs btn-default sso-remove" title="${__("Remove")}">✕</button></td>
			</tr>`).appendTo($tbody);
			const link = (parent, fieldname, options, get_query, after) => {
				const c = frappe.ui.form.make_control({
					parent,
					df: {
						fieldtype: "Link",
						fieldname,
						options,
						placeholder: __("Any"),
						get_query,
						change: () => {
							const v = c.get_value() || "";
							if (v === (rule[fieldname] || "")) return;
							rule[fieldname] = v;
							this.set_dirty(true);
							after && after(v);
						},
					},
					render_input: true,
				});
				c.set_value(rule[fieldname] || "");
				c.$wrapper.find(".control-label, .help-box").remove();
				c.$wrapper.css("margin-bottom", 0);
				return c;
			};
			const not_ecom = () => ({ filters: [["name", "!=", "E-com"]] });
			link($tr.find(".sso-channel"), "channel", "Channel", not_ecom);
			const show_covers = (type) => {
				const covers = type ? this.covers(type) : [];
				const $c = $tr.find(".sso-covers").empty();
				if (covers.length) {
					$c.append(document.createTextNode(__("Also covers") + ": "));
					covers.forEach((t) => $(`<span class="cam-pill"></span>`).text(t).appendTo($c));
				}
			};
			link($tr.find(".sso-type-control"), "customer_type", "Alpino Customer Type", () => ({
				filters: [["channel", "!=", "E-com"]],
			}), show_covers);
			show_covers(rule.customer_type);
			// the box shows the buyer's name (link title); its ID goes underneath
			const show_buyer = (buyer) => $tr.find(".sso-buyer-name").text(buyer || "");
			link($tr.find(".sso-buyer-control"), "buyer", "Buyer Master", () => ({
				filters: [["channel", "!=", "E-com"]],
			}), (v) => {
				rule.buyer_name = "";
				show_buyer(v);
			});
			if (rule.buyer && rule.buyer_name) frappe.utils.add_link_title("Buyer Master", rule.buyer, rule.buyer_name);
			show_buyer(rule.buyer);
			$tr.find(".sso-remove").on("click", () => {
				this.rules.splice(i, 1);
				this.set_dirty(true);
				this.render_rules();
			});
		});
	}

	save(required) {
		const rows = this.rules.filter((r) => r.channel || r.customer_type || r.buyer);
		if (rows.length < this.rules.length) {
			frappe.msgprint(__("Choose a Channel, a Customer Type or a Buyer on every row, or remove the empty row."));
			return Promise.resolve();
		}
		const args = { rules_json: JSON.stringify(rows) };
		if (required !== undefined) args.required = required ? 1 : 0;
		return frappe.xcall(SSO_API + "save_config", args).then((cfg) => {
			this.cfg = cfg;
			this.rules = cfg.rules.map((r) => Object.assign({}, r));
			this.dirty = false;
			this.render();
			const $saved = this.$body.find(".cam-saved").show();
			setTimeout(() => $saved.fadeOut(400), 5000);
			frappe.show_alert({ message: __("Saved Successfully"), indicator: "green" });
		});
	}

	toggle() {
		const on = this.cfg.required;
		frappe.confirm(
			on
				? __("Turn the Quotation rule off? Every Offline Sales Order may then be created without a Quotation.")
				: __("Turn the Quotation rule on? Offline Sales Orders are then created from a Finalized Quotation, except the ones this page allows."),
			() => this.save(!on)
		);
	}

	make_check() {
		const $r = this.$body.find(".sso-check-result");
		const c = frappe.ui.form.make_control({
			parent: this.$body.find(".sso-check-control"),
			df: {
				fieldtype: "Link",
				options: "Buyer Master",
				fieldname: "check_buyer",
				placeholder: __("Pick a buyer"),
				change: () => {
					const buyer = c.get_value();
					$r.empty();
					if (!buyer) return;
					if (this.dirty) {
						$r.html(`<span class="text-muted">${__("Save first: the check uses the saved rules.")}</span>`);
						return;
					}
					frappe.xcall(SSO_API + "check_buyer", { buyer }).then((res) => {
						const f = res.facts || {};
						$r.html(`
							<div class="indicator-pill ${res.allowed ? "green" : "red"} sso-verdict"></div>
							<div class="small text-muted sso-facts"></div>`);
						$r.find(".sso-verdict").text(res.why);
						$r.find(".sso-facts").text(
							[`${__("Channel")}: ${f.channel || "-"}`, `${__("Customer Type")}: ${f.customer_type || "-"}`].join("  ·  ")
						);
					});
				},
			},
			render_input: true,
		});
		c.$wrapper.css({ "max-width": "360px", "margin-bottom": "6px" });
	}
}
