frappe.pages['ecom-sales-order-entry'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __('E-Com Sales Order Entry'),
		single_column: true,
	});
	page.main.html(frappe.render_template('ecom_sales_order_entry'));
	wrapper.eso_instance = new EcomSalesOrderEntry(page);
};

// Re-run per visit so navigating away and back starts blank unless edit is asked.
frappe.pages['ecom-sales-order-entry'].on_page_show = function (wrapper) {
	if (wrapper.eso_instance) wrapper.eso_instance.handle_route_entry();
};

var EcomSalesOrderEntry = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		this.items = [];
		this.freebies = [];
		this.stickers = []; // [{attachment, file_name, remarks}]
		this.editing = null; // SO name when editing a draft
		this._site_manual = false;
		this._box_round_mode = 'decimal';
		this.make_fields();
		this.setup_header_actions();
		this.bind_events();
		this.toggle_freebie_po();
		this.add_item_row();
		this.render_total();
		this.load_recent_orders();
	}

	// Header buttons, matching the offline Sales Order entry page.
	setup_header_actions() {
		this.page.set_primary_action(__('Save Sales Order'), () => this.save(), 'fa fa-check');
		this.page.set_secondary_action(__('Clear'), () => this.clear_form());
		this.page.add_inner_button(__('E-Com Sales Order List'), () => {
			frappe.set_route('ecom-sales-order-entry-list');
		});
	}

	// field construction
	make_fields() {
		const w = this.wrapper;
		const mk = (sel, df) =>
			frappe.ui.form.make_control({ df, parent: w.find(sel), render_input: true });

		this.f_channel = mk('.fld-channel', {
			fieldtype: 'Data', fieldname: 'channel', label: __('Channel'), read_only: 1,
		});
		this.f_channel.set_value('E-com');

		this.f_customer = mk('.fld-customer', {
			fieldtype: 'Link', options: 'Customer', fieldname: 'customer', reqd: 1,
			label: __('Customer Name'),
			// only_select hides "Create a new Customer" / "Advanced Search" — customers
			// are added through Buyer Master (button below), not from here.
			only_select: 1,
			get_query: () => ({ query: 'alpinos.sales_order_offline_buyer.ecom_sales_order_customer_query' }),
			onchange: () => this.on_customer_change(),
		});
		$('<button type="button" class="btn btn-xs btn-default eso-add-buyer-master" '
			+ 'style="margin-top:6px;">+ Add Buyer Master</button>')
			.appendTo(w.find('.fld-customer'))
			.on('click', () => frappe.new_doc('Buyer Master'));
		this.f_customer_type = mk('.fld-customer-type', {
			fieldtype: 'Link', options: 'Alpino Customer Type', fieldname: 'customer_type',
			label: __('Customer Type'), reqd: 1,
			onchange: () => this._refresh_box_round_mode(),
		});

		this.f_appointment = mk('.fld-appointment-required', {
			fieldtype: 'Check', fieldname: 'appointment_required', label: __('Appointment Required'),
		});
		this.f_grn = mk('.fld-grn-available', {
			fieldtype: 'Check', fieldname: 'grn_available', label: __('GRN Available'),
		});
		this.f_partial = mk('.fld-partial-order-allowed', {
			fieldtype: 'Check', fieldname: 'partial_order_allowed', label: __('Partial Order Allowed'),
		});
		this.f_gst_excl = mk('.fld-gst-exclusive-buyer', {
			fieldtype: 'Check', fieldname: 'gst_exclusive_buyer', label: __('GST-Exclusive Buyer'),
		});

		// Address
		this.f_site = mk('.fld-site-name', {
			fieldtype: 'Autocomplete', fieldname: 'site_name', label: __('Site Name'),
		});
		// Picking a site narrows the address dropdowns to that site's buyer master;
		// clearing it restores the whole family. awesomplete-selectcomplete only
		// fires on a real user choice, never on the programmatic default fill.
		if (this.f_site.$input) {
			this.f_site.$input.on('awesomplete-selectcomplete', () => {
				this._site_manual = true;
				this._reload_ecom_addresses_for_site();
				this._refresh_box_round_mode();
				// GST is site-wise, so a site change moves the GSTIN just like a party change
				this._refresh_party_gstin();
			});
			this.f_site.$input.on('input', (e) => {
				// typing here is a real user edit — that, not the auto-fill, pins the site
				this._site_manual = true;
				if (!$(e.target).val()) {
					this._reload_ecom_addresses_for_site();
					this._refresh_box_round_mode();
					this._refresh_party_gstin();
				}
			});
		}
		this.f_bill_gstin = mk('.fld-billing-gstin', {
			fieldtype: 'Data', fieldname: 'billing_gstin', label: __('Billing GSTIN'), length: 15,
		});
		this.f_ship_gstin = mk('.fld-shipping-gstin', {
			fieldtype: 'Data', fieldname: 'shipping_gstin', label: __('Shipping GSTIN'), length: 15,
		});
		// Address dropdowns — pooled across the whole buyer family (parent + all
		// child sites), so any site under the parent can be billed/shipped to.
		// Autocomplete keeps a typed value too, so a one-off address still works.
		this.f_bill_addr = mk('.fld-billing-address', {
			fieldtype: 'Autocomplete', fieldname: 'billing_address', label: __('Billing Address'), reqd: 1,
		});
		this.f_ship_addr = mk('.fld-shipping-address', {
			fieldtype: 'Autocomplete', fieldname: 'shipping_address', label: __('Shipping Address'), reqd: 1,
		});

		// PO details
		this.f_po_no = mk('.fld-po-number', {
			fieldtype: 'Data', fieldname: 'po_number', label: __('PO Number'), reqd: 1,
		});
		this.f_po_date = mk('.fld-po-date', {
			fieldtype: 'Date', fieldname: 'po_date', label: __('PO Date'), reqd: 1,
		});
		this.f_po_expiry = mk('.fld-po-expiry-date', {
			fieldtype: 'Date', fieldname: 'po_expiry_date', label: __('PO Expiry Date'),
		});
		this.f_delivery_by = mk('.fld-delivery-by-date', {
			fieldtype: 'Date', fieldname: 'delivery_by_date', label: __('Delivery By Date'),
		});
		this.f_dispatch = mk('.fld-dispatch-date', {
			fieldtype: 'Date', fieldname: 'dispatch_date', label: __('Dispatch Date'), reqd: 1,
		});
		this.set_default_dispatch_date();

		// Freebies flag
		this.f_freebie_po = mk('.fld-is-freebie-po', {
			fieldtype: 'Check', fieldname: 'is_freebie_po', label: __('Freebies (Entire PO Free)'),
			onchange: () => this.toggle_freebie_po(),
		});
		// Changes(HP) #88: picked, delivered and stocked as usual, but kept out of the Accounts Format Report
		this.f_rl_no_invoice = mk('.fld-rl-no-invoice', {
			fieldtype: 'Check', fieldname: 'rl_no_invoice', label: __('RL No Invoice'),
		});
		// Changes(HP) #108: no Pick List / Delivery Note / stock; straight to the Accounts Format
		this.f_only_invoice = mk('.fld-only-invoice', {
			fieldtype: 'Check', fieldname: 'only_invoice', label: __('Only Invoice'),
		});
	}

	// The server's default (alpinos.dispatch_date_utils): today before the 2 PM cutoff, the
	// next working day after it. A plain "today" was refused by the Sales Order validate hook
	// every afternoon. Fills only an empty field, so a date loaded or typed meanwhile stays.
	set_default_dispatch_date() {
		frappe.call({
			method: 'alpinos.dispatch_date_utils.get_default_dispatch_date',
			callback: (r) => {
				if (r.message && !this.f_dispatch.get_value()) this.f_dispatch.set_value(r.message.date);
			},
		});
	}

	// events
	bind_events() {
		const w = this.wrapper;
		w.find('.btn-add-item').on('click', () => this.add_item_row());
		w.find('.btn-add-freebie').on('click', () => this.add_freebie_row());
		w.find('.btn-eso-add-sticker').on('click', () => this.upload_sticker());
		// Save / Clear now live in the page header (setup_header_actions).
		w.on('click', '.recent-orders-list .order-row', (e) => {
			const name = $(e.currentTarget).data('name');
			// Open the shared Sales Order view (workflow action bar), same as the list.
			if (name) frappe.set_route('sales-order-entry-view', name);
		});
		// The items/freebies tables live inside .alp-scroll wrappers (overflow-x:
		// auto), which would clip the absolutely-positioned awesomplete list. While
		// a dropdown inside .eso-table-scroll is open, pin it to the viewport with
		// position: fixed and keep it glued to its input on scroll/resize.
		w.on('awesomplete-open', 'input', (e) => {
			if ($(e.target).closest('.eso-table-scroll').length) this._position_open_dropdowns();
		});
		w.find('.eso-table-scroll').on('scroll', () => this._position_open_dropdowns());
		$(window).on('scroll.eso_dropdown resize.eso_dropdown', () => this._position_open_dropdowns());
	}

	_position_open_dropdowns() {
		this.wrapper.find('.eso-table-scroll .awesomplete > ul').each(function () {
			if (this.hasAttribute('hidden')) return;
			const input = this.parentElement.querySelector('input');
			if (!input) return;
			const r = input.getBoundingClientRect();
			// Inline !important beats the absolute-positioning fallback in the
			// page <style> block (kept for safety if this handler never runs).
			this.style.setProperty('position', 'fixed', 'important');
			this.style.setProperty('top', (r.bottom + 2) + 'px', 'important');
			this.style.setProperty('left', r.left + 'px', 'important');
			this.style.setProperty('right', 'auto', 'important');
			// Pull the list back on-screen if it spills past the right edge
			// (min-width 320px is nearly a full phone viewport).
			const spill = this.getBoundingClientRect().right - (window.innerWidth - 8);
			if (spill > 0) this.style.setProperty('left', Math.max(8, r.left - spill) + 'px', 'important');
		});
	}

	handle_route_entry() {
		const ro = frappe.route_options || {};
		if (ro.edit_eso) {
			const name = ro.edit_eso;
			delete ro.edit_eso;
			this.clear_form();
			this.load_prefill(name, 'edit');
		} else if (ro.duplicate_eso) {
			const name = ro.duplicate_eso;
			delete ro.duplicate_eso;
			this.clear_form();
			this.load_prefill(name, 'duplicate');
		} else {
			// Plain "New" visit — page instance is reused, so clear stale data
			// and refresh the recent-orders list.
			this.clear_form();
			this.load_recent_orders();
		}
	}

	// customer / buyer autofill
	_load_family_sites(customer) {
		if (!customer || !this.f_site || !this.f_site.set_data) return;
		frappe.call({
			method: 'alpinos.sales_order_offline_buyer.get_customer_family_sites',
			args: { customer },
			callback: (r) => this.f_site.set_data((r.message || []).map((s) => ({ value: s, label: s }))),
		});
	}

	// site_name blank -> whole buyer family; site_name set -> only that site's
	// buyer master addresses. narrow=true also re-picks the bill/ship value when
	// the current one falls outside the narrowed list (so it matches the site).
	_load_ecom_address_options(customer, site_name, narrow) {
		// Fallback composer (server already returns a.value, deduped + no "N/A").
		const clean = (a) => [a.address_line1, a.address_line2, a.city, a.state, a.pincode]
			.map((p) => (p ? String(p).replace(/[\r\n]+/g, ' ').trim() : ''))
			.filter((p) => p && p.toUpperCase() !== 'N/A').join(', ');
		const set = (opts) => {
			this.f_bill_addr.set_data && this.f_bill_addr.set_data(opts);
			this.f_ship_addr.set_data && this.f_ship_addr.set_data(opts);
		};
		if (!customer) { set([]); return; }
		frappe.call({
			method: 'alpinos.sales_order_offline_buyer.get_customer_addresses_for_display',
			args: { customer, site_name: site_name || '' },
			callback: (r) => {
				const opts = (r.message || []).map((a) => ({ value: a.value || clean(a), label: a.display }));
				set(opts);
				if (narrow) {
					const vals = opts.map((o) => o.value);
					if (!vals.includes(this.f_bill_addr.get_value())) {
						this.f_bill_addr.set_value(opts.length ? opts[0].value : '');
					}
					if (!vals.includes(this.f_ship_addr.get_value())) {
						this.f_ship_addr.set_value(opts.length ? opts[0].value : '');
					}
				}
			},
		});
	}

	_reload_ecom_addresses_for_site() {
		const customer = this.f_customer.get_value();
		if (!customer) return;
		const site = (this.f_site && this.f_site.get_value()) || '';
		this._load_ecom_address_options(customer, site, true);
	}

	// Billing / Shipping GSTIN for the party + site on screen. Always writes both fields,
	// blank included: leaving the previous buyer's GSTIN visible after a switch is what put
	// a wrong GSTIN on the invoice. get_party_gstin applies the same site-wise rule the
	// save does, so what is shown is what gets saved.
	_refresh_party_gstin() {
		const customer = this.f_customer.get_value();
		const set = (billing, shipping) => {
			this.f_bill_gstin.set_value(billing || '');
			this.f_ship_gstin.set_value(shipping || '');
		};
		if (!customer) { set('', ''); return; }
		frappe.call({
			method: 'alpinos.sales_order_offline_buyer.get_party_gstin',
			args: { customer, site_name: (this.f_site && this.f_site.get_value()) || '' },
			callback: (r) => {
				const g = r.message || {};
				// Ignore a reply for a party the user has already moved off.
				if (this.f_customer.get_value() !== customer) return;
				set(g.billing_gstin, g.shipping_gstin);
			},
		});
	}

	// No customer -> nothing is derived from one. Everything the buyer filled in goes back
	// to blank, because leaving the previous customer's type, flags, site, addresses and
	// GSTINs on screen is exactly how they end up saved against the NEXT order. What the
	// user typed themselves (PO number, dates, item rows) is deliberately left alone.
	_clear_party_fields() {
		this._prefill_customer = null;
		this.f_customer_type.set_value('');
		this.f_appointment.set_value(0);
		this.f_grn.set_value(0);
		this.f_partial.set_value(0);
		this.f_gst_excl.set_value(0);
		// clearing the party also drops "the user picked this site", so the site itself
		// clears instead of surviving into the next customer
		this._site_manual = false;
		this.f_site.set_value('');
		this.f_site.set_data && this.f_site.set_data([]);
		this.f_bill_addr.set_value('');
		this.f_ship_addr.set_value('');
		this._load_ecom_address_options(null);
		this._refresh_party_gstin();
		this._refresh_box_round_mode();
	}

	on_customer_change() {
		const customer = this.f_customer.get_value();
		if (!customer) { this._clear_party_fields(); return; }
		this._load_ecom_address_options(customer);
		this._load_family_sites(customer);
		// f_customer carries onchange in its df, so the edit-prefill's set_value lands here
		// too. Its async reply used to overwrite the loaded order's own type, addresses and
		// GSTINs with the buyer defaults; the loader sets those itself, so stand down once.
		const from_prefill = this._prefill_customer === customer;
		this._prefill_customer = null;
		if (from_prefill) return;
		frappe.call({
			method: 'alpinos.ecom_sales_order_api.get_ecom_buyer_for_customer',
			args: { customer },
			callback: (r) => {
				const d = r.message || {};
				this.f_customer_type.set_value(d.customer_type || '');
				this.f_appointment.set_value(cint(d.appointment_required));
				this.f_grn.set_value(cint(d.grn_available));
				this.f_partial.set_value(cint(d.partial_order_allowed));
				this.f_gst_excl.set_value(cint(d.gst_exclusive_buyer));
				if (!this._site_manual) this.f_site.set_value(d.site_name || '');
				const b = d.billing || {}, s = d.shipping || {};
				this.f_bill_addr.set_value(b.address || '');
				this.f_ship_addr.set_value(s.address || '');
				// after the site above, so the GSTIN follows the new site
				this._refresh_party_gstin();
				this._refresh_box_round_mode();
			},
		});
	}

	// per-row SKU link (awesomplete, mirrors the offline page)
	_make_item_link_field(parent, fieldname, filterType) {
		const me = this;
		const field = frappe.ui.form.make_control({
			df: { fieldtype: 'Link', options: 'Item', fieldname },
			parent, render_input: true, only_input: true,
		});
		// Same filters as the offline Sales Order: order lines show saleable
		// variants/bundles gated by the selected Customer Type; freebies show
		// non-template sales items.
		if (filterType === 'nonTemplates') {
			field.get_query = () => ({ filters: { disabled: 0, is_sales_item: 1, has_variants: 0 } });
		} else {
			field.get_query = () => {
				const ct = me.f_customer_type && me.f_customer_type.get_value();
				return {
					query: 'alpinos.offline_buyer_api.sellable_item_link_query',
					filters: ct ? { customer_type: ct } : {},
				};
			};
		}
		if (field.$input) field.$input.css('min-width', '120px');
		return field;
	}

	// ordered products (inline Add Row)
	add_item_row(data) {
		const me = this;
		const row = Object.assign({
			item_code: '', item_name: '', qty: 0, box: 0, box_factor: 0,
			mrp: 0, margin_percent: 0, gst_percent: 0, selling_price: 0,
		}, data || {});
		this.items.push(row);

		const $row = $(`<tr>
			<td class="cell-sku"></td>
			<td class="cell-name"><span class="text-muted" style="font-size:12px;">-</span></td>
			<td class="cell-qty"></td>
			<td class="cell-box"></td>
			<td class="cell-mrp"></td>
			<td class="cell-margin"></td>
			<td class="cell-selling"></td>
			<td class="cell-amount text-right readonly-cell">0.00</td>
			<td class="text-center"><button type="button" class="btn btn-xs btn-danger btn-del-row">&times;</button></td>
		</tr>`);
		this.wrapper.find('.eso-items-table tbody').append($row);
		row._$row = $row;

		const sku_field = this._make_item_link_field($row.find('.cell-sku'), 'eso_item', 'variants');
		const commit = () => setTimeout(() => {
			const val = sku_field.get_value();
			row.item_code = val;
			if (val) me.on_item_select(row, val);
		}, 200);
		sku_field.$input.on('change', commit);
		sku_field.$input.on('awesomplete-selectcomplete', commit);
		row._sku_field = sku_field;

		const mk_input = (cell, field, extra) => {
			const $i = $('<input type="number" class="form-control input-xs eso-cell-input" min="0" ' + (extra || '') + '>');
			if (flt(row[field])) $i.val(flt(row[field]));
			$row.find(cell).append($i);
			$i.on('input change', () => { row[field] = flt($i.val()); me.recalc_row(row); });
			return $i;
		};
		// Qty auto-fills Box (Qty ÷ conversion factor, in decimals) once the item
		// is chosen — a one-time convert. Box stays editable afterwards and edits
		// do NOT flow back into Qty.
		row._qty = $('<input type="number" class="form-control input-xs eso-cell-input" min="0">');
		if (flt(row.qty)) row._qty.val(flt(row.qty));
		$row.find('.cell-qty').append(row._qty);
		row._qty.on('input change', () => {
			row.qty = flt(row._qty.val());
			me._recalc_box(row);
			me.recalc_row(row);
		});
		row._mrp = mk_input('.cell-mrp', 'mrp');
		row._margin = mk_input('.cell-margin', 'margin_percent', 'max="90"');
		row._box = $('<input type="number" class="form-control input-xs eso-cell-input" min="0" step="0.01">');
		if (flt(row.box)) row._box.val(flt(row.box));
		$row.find('.cell-box').append(row._box);
		row._box.on('input change', () => { row.box = flt(row._box.val()); });

		// Selling Price is editable (like the offline Sales Order): typing MRP or
		// Flat Discount % recomputes it, but the user can override it directly — and the
		// override back-fills Flat Discount % so the two stay consistent. (Changes(HP) #121:
		// the column was Margin %, the same figure; the row keeps it as margin_percent.)
		row._selling = $('<input type="number" class="form-control input-xs eso-cell-input" min="0" step="0.01">');
		if (flt(row.selling_price)) row._selling.val(flt(row.selling_price));
		$row.find('.cell-selling').append(row._selling);
		row._selling.on('input change', () => { row.selling_price = flt(row._selling.val()); me.on_selling_edited(row); });

		$row.find('.btn-del-row').on('click', () => {
			const i = me.items.indexOf(row);
			if (i > -1) me.items.splice(i, 1);
			$row.remove();
			me.render_total();
		});

		if (data) {
			if (data.item_name) $row.find('.cell-name').html(frappe.utils.escape_html(data.item_name)).removeClass('text-muted');
			if (data.item_code) sku_field.set_value(data.item_code);
			// Multiple MRP: a saved line keeps its MRP and prices; the list just shows it.
			if (data.item_code) me._load_mrp_ui(row, flt(data.mrp) || null);
		}
		this._paint_row(row);
		return row;
	}

	on_item_select(row, item_code) {
		const me = this;
		frappe.call({
			method: 'alpinos.ecom_sales_order_api.get_ecom_item_defaults',
			args: { customer: this.f_customer.get_value() || '', item_code },
			callback: (r) => {
				const d = r.message || {};
				row.item_name = d.item_name || '';
				row.box_factor = flt(d.box_factor);
				row.mrp = flt(d.mrp);
				row.margin_percent = flt(d.margin_percent);
				row.gst_percent = flt(d.gst_percent);
				row.selling_price = flt(d.selling_price);
				row._$row.find('.cell-name').html(frappe.utils.escape_html(row.item_name)).removeClass('text-muted');
				row._mrp.val(flt(row.mrp) || '');
				row._margin.val(flt(row.margin_percent) || '');
				// Only auto-convert when Box is still empty — never clobber a Box
				// already typed by the user or loaded from a saved order.
				if (!flt(row.box)) me._recalc_box(row);
				// Multiple MRP: the MRP only from the SKU's MRP table; no price for it = blank.
				me._apply_mrp_ui(row, d.mrp_options, null);
				row._price_blank = !!d.mrp_options && !cint(d.price_found);
				if (row._price_blank) {
					row.selling_price = 0;
					row._selling.val('');
					me._paint_row(row);
					me.render_total();
					return;
				}
				me.recalc_row(row);
			},
		});
	}

	// Rounding mode: 'up' -> ceil, 'down' -> floor, else decimals. Mode from the
	// Alpino Customer Type unless the site's Buyer Master excludes box conversion.
	_round_box(qty, factor) {
		const cf = flt(factor);
		if (!cf) return 0;
		const raw = flt(qty) / cf;
		const mode = this._box_round_mode || 'decimal';
		if (mode === 'up') return Math.ceil(raw);
		if (mode === 'down') return Math.floor(raw);
		return flt(raw, 2);
	}

	_refresh_box_round_mode() {
		const me = this;
		const customer = this.f_customer ? this.f_customer.get_value() : '';
		const site = this.f_site ? this.f_site.get_value() : '';
		const ctype = this.f_customer_type ? this.f_customer_type.get_value() : '';
		if (!customer && !ctype && !site) { me._box_round_mode = 'decimal'; return; }
		frappe.call({
			method: 'alpinos.sales_order_api.get_box_rounding_mode',
			args: { customer: customer || '', site_name: site || '', customer_type: ctype || '' },
			callback: (r) => { me._box_round_mode = r.message || 'decimal'; },
		});
	}

	_recalc_box(row) {
		if (row.box_factor && flt(row.qty)) {
			row.box = this._round_box(row.qty, row.box_factor);
			if (row._box) row._box.val(flt(row.box) || '');
		}
	}

	/** Multiple MRP (FRD 4): one MRP = filled and locked; several = a list, blank until
	 * chosen; untracked SKU = the MRP stays typed by hand. `keep_mrp`: a saved line's MRP. */
	_apply_mrp_ui(row, opts, keep_mrp) {
		const me = this;
		row._mrp_opts = opts && cint(opts.tracked) ? opts : null;
		row._$row.find('.cell-mrp .eso-mrp-select').remove();
		row._mrp.show().prop('readonly', false);
		if (!row._mrp_opts) return;
		// a saved draft at an MRP that no longer applies gets the list, so it can be changed
		const stale = keep_mrp && flt(keep_mrp) !== flt(opts.default);
		if (!cint(opts.multiple) && !stale) {
			row._mrp.prop('readonly', true);
			return;
		}
		row._mrp.hide();
		const $sel = $('<select class="form-control input-xs eso-mrp-select" title="' + __('MRP from the Item MRP table') + '" style="min-width: 112px; font-size: 12px; padding-left: 4px; padding-right: 4px;"></select>');
		$sel.append(`<option value="">${__('Select')}</option>`);
		const listed = (opts.mrps || []).map((o) => flt(o.mrp));
		(opts.mrps || []).forEach((o) => {
			// Changes(HP) #112: the MRP alone, no stock count in brackets
			$sel.append(`<option value="${flt(o.mrp)}">${format_currency(o.mrp)}</option>`);
		});
		if (keep_mrp && !listed.includes(flt(keep_mrp))) {
			$sel.append(`<option value="${flt(keep_mrp)}">${format_currency(keep_mrp)} (${__('not active')})</option>`);
		}
		$sel.val(keep_mrp ? String(flt(keep_mrp)) : '');
		row._$row.find('.cell-mrp').append($sel);
		$sel.on('change', () => me._reprice_for_mrp(row, flt($sel.val())));
	}

	_reprice_for_mrp(row, mrp) {
		const me = this;
		row.mrp = flt(mrp);
		row._mrp.val(row.mrp || '');
		if (!row.mrp) {
			row._price_blank = true;
			row.margin_percent = 0;
			row._margin.val('');
			me.recalc_row(row);
			return;
		}
		frappe.call({
			method: 'alpinos.ecom_sales_order_api.get_ecom_item_defaults',
			args: { customer: this.f_customer.get_value() || '', item_code: row.item_code, mrp: row.mrp },
			callback: (r) => {
				const d = r.message || {};
				if (flt(row.mrp) !== flt(mrp)) return;
				row._price_blank = !cint(d.price_found);
				row.margin_percent = flt(d.margin_percent);
				row._margin.val(row._price_blank ? '' : (flt(row.margin_percent) || ''));
				if (row._price_blank) {
					me.recalc_row(row);
					return;
				}
				row.selling_price = flt(d.selling_price);
				row._selling.val(flt(row.selling_price) || '');
				me._paint_row(row);
				me.render_total();
			},
		});
	}

	_load_mrp_ui(row, keep_mrp) {
		const me = this;
		if (!row.item_code) return;
		frappe.call({
			method: 'alpinos.item_mrp.get_sales_mrp_options',
			args: { item_code: row.item_code },
			callback: (r) => me._apply_mrp_ui(row, r.message || null, keep_mrp),
		});
	}

	_mrp_problems() {
		const out = [];
		this._valid_items().forEach((r) => {
			if (!r._mrp_opts) return;
			if (!flt(r.mrp)) {
				out.push(__('Select the MRP for SKU {0}', [r.item_code]));
			} else if (!flt(r.selling_price) && flt(r.margin_percent) !== 100) {
				out.push(__('Enter the Flat Discount % or Selling Price for SKU {0} at MRP {1}: the Buyer Catalog has no price for this MRP yet', [r.item_code, format_currency(r.mrp)]));
			}
		});
		return out;
	}

	// Driven by MRP / Flat Discount % / Qty edits: recompute selling price from the
	// Flat Discount % and reflect it into the (editable) selling-price input.
	recalc_row(row) {
		if (row._price_blank && row._margin && row._margin.val() === '') {
			// FRD 4.1 Scenario B: no price for this MRP yet, so the price stays blank until
			// the user types a Flat Discount % or a selling price.
			row.selling_price = 0;
			if (row._selling) row._selling.val('');
			this._paint_row(row);
			this.render_total();
			return;
		}
		row._price_blank = false;
		row.selling_price = flt(flt(row.mrp) * (1 - flt(row.margin_percent) / 100), 2);
		if (row._selling) row._selling.val(flt(row.selling_price) || '');
		this._paint_row(row);
		this.render_total();
	}

	// Driven by a direct Selling Price edit: keep the typed price and back-fill
	// Flat Discount % from it so it stays truthful (no recompute of selling here).
	on_selling_edited(row) {
		row._price_blank = false;
		const mrp = flt(row.mrp);
		if (mrp > 0) {
			row.margin_percent = flt((1 - flt(row.selling_price) / mrp) * 100, 2);
			if (row._margin) row._margin.val(row.margin_percent || '');
		}
		this._paint_row(row);
		this.render_total();
	}

	_paint_row(row) {
		if (!row._$row) return;
		const amount = flt(row.qty) * flt(row.selling_price);
		row._$row.find('.cell-amount').text(format_number(amount, null, 2));
	}

	render_total() {
		let total = 0;
		this.items.forEach((r) => { total += flt(r.qty) * flt(r.selling_price); });
		this.wrapper.find('.eso-total').text(__('Order Value (incl. GST): {0}', [format_number(total, null, 2)]));
	}

	// freebies (inline Add Freebie)
	add_freebie_row(data) {
		const me = this;
		const row = Object.assign({ item_code: '', item_name: '', qty: 0, box: 0 }, data || {});
		this.freebies.push(row);

		const $row = $(`<tr>
			<td class="cell-sku"></td>
			<td class="cell-name"><span class="text-muted" style="font-size:12px;">-</span></td>
			<td class="cell-qty"></td>
			<td class="cell-box"></td>
			<td class="text-center"><button type="button" class="btn btn-xs btn-danger btn-del-row">&times;</button></td>
		</tr>`);
		this.wrapper.find('.eso-freebies-table tbody').append($row);
		row._$row = $row;

		const sku_field = this._make_item_link_field($row.find('.cell-sku'), 'eso_free', 'nonTemplates');
		const commit = () => setTimeout(() => {
			const val = sku_field.get_value();
			row.item_code = val;
			if (val) {
				frappe.db.get_value('Item', val, 'item_name').then((r) => {
					row.item_name = (r.message || {}).item_name || '';
					$row.find('.cell-name').html(frappe.utils.escape_html(row.item_name)).removeClass('text-muted');
				});
			}
		}, 200);
		sku_field.$input.on('change', commit);
		sku_field.$input.on('awesomplete-selectcomplete', commit);
		row._sku_field = sku_field;

		const $q = $('<input type="number" class="form-control input-xs eso-cell-input" min="0">');
		if (flt(row.qty)) $q.val(flt(row.qty));
		$row.find('.cell-qty').append($q);
		$q.on('input change', () => { row.qty = flt($q.val()); me._freebie_autofill_box(row); });

		// Editable Box, auto-filled once from Qty ÷ conversion factor.
		const $b = $('<input type="number" class="form-control input-xs eso-cell-input" min="0" step="0.01">');
		if (flt(row.box)) $b.val(flt(row.box));
		$row.find('.cell-box').append($b);
		$b.on('input change', () => { row.box = flt($b.val()); });
		row._box = $b;

		$row.find('.btn-del-row').on('click', () => {
			const i = me.freebies.indexOf(row);
			if (i > -1) me.freebies.splice(i, 1);
			$row.remove();
		});

		if (data) {
			if (data.item_name) $row.find('.cell-name').html(frappe.utils.escape_html(data.item_name)).removeClass('text-muted');
			if (data.item_code) sku_field.set_value(data.item_code);
		}
		return row;
	}

	// Freebies have no MRP/margin lookup, so fetch the item's box conversion
	// factor on demand (cached) and fill Box = Qty ÷ factor. Box stays editable.
	_freebie_autofill_box(row) {
		if (!row.item_code) return;
		const me = this;
		const apply = (cf) => {
			if (!cf) return;
			row.box = me._round_box(row.qty, cf);
			if (row._box) row._box.val(flt(row.box) || '');
		};
		if (!this._box_cache) this._box_cache = {};
		const cf = this._box_cache[row.item_code];
		if (cf) { apply(cf); return; }
		frappe.call({
			method: 'alpinos.sales_order_api.get_box_conversion_factor',
			args: { item_code: row.item_code },
			callback: (r) => { if (r.message) { me._box_cache[row.item_code] = r.message; apply(r.message); } },
		});
	}

	toggle_freebie_po() {
		const on = cint(this.f_freebie_po.get_value());
		this.wrapper.find('.eso-ordered-products').toggle(!on);
		this.wrapper.find('.eso-freebies-title').text(on ? __('Freebie Items (Entire PO)') : __('Freebies'));
	}

	// sticker attachments (multiple uploads)
	upload_sticker() {
		new frappe.ui.FileUploader({
			allow_multiple: true,
			on_success: (file_doc) => {
				this.stickers.push({
					attachment: file_doc.file_url,
					file_name: file_doc.file_name || '',
					remarks: '',
				});
				this.render_stickers();
			},
		});
	}

	render_stickers() {
		const $table = this.wrapper.find('.eso-stickers-table');
		const $body = $table.find('tbody').empty();
		const $empty = this.wrapper.find('.eso-stickers-empty');
		if (!this.stickers.length) {
			$table.hide();
			$empty.show();
			return;
		}
		$empty.hide();
		$table.show();
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		this.stickers.forEach((s, idx) => {
			const $row = $(`<tr>
				<td><a href="${esc(s.attachment)}" target="_blank">${esc(s.file_name || s.attachment)}</a></td>
				<td class="cell-remarks"></td>
				<td class="text-center"><button type="button" class="btn btn-xs btn-danger btn-del-sticker">&times;</button></td>
			</tr>`);
			const $rm = $('<input type="text" class="form-control input-xs eso-cell-input">');
			$rm.val(s.remarks || '');
			$row.find('.cell-remarks').append($rm);
			$rm.on('input change', () => { this.stickers[idx].remarks = $rm.val(); });
			$row.find('.btn-del-sticker').on('click', () => {
				this.stickers.splice(idx, 1);
				this.render_stickers();
			});
			$body.append($row);
		});
	}

	// recent orders (mirrors the offline entry page)
	load_recent_orders() {
		const me = this;
		frappe.call({
			method: 'frappe.client.get_list',
			args: {
				doctype: 'Sales Order',
				filters: { custom_channel: 'E-com' },
				fields: ['name', 'customer', 'customer_name', 'custom_po_number', 'po_no',
					'grand_total', 'custom_workflow_status', 'transaction_date', 'custom_dispatch_date'],
				order_by: 'creation desc',
				limit_page_length: 15,
			},
			callback: (r) => me.render_orders_list(r.message || []),
		});
	}

	render_orders_list(orders) {
		const $c = this.wrapper.find('.recent-orders-list').empty();
		if (!orders.length) {
			$c.html('<p class="text-muted text-center">No e-com sales orders yet</p>');
			return;
		}
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		const rows = orders.map((o) => `
			<tr class="order-row" data-name="${esc(o.name)}" style="cursor: pointer;">
				<td><span class="text-primary" style="font-weight: 500;">${esc(o.name)}</span></td>
				<td>${esc(o.customer_name || o.customer || '')}</td>
				<td>${esc(o.custom_po_number || o.po_no || '—')}</td>
				<td>${o.transaction_date ? frappe.datetime.str_to_user(o.transaction_date) : '—'}</td>
				<td>${o.custom_dispatch_date ? frappe.datetime.str_to_user(o.custom_dispatch_date) : '—'}</td>
				<td class="text-right">${format_currency(o.grand_total)}</td>
				<td>${esc(o.custom_workflow_status || '—')}</td>
			</tr>`).join('');
		// .alp-scroll keeps the 7-column table scrolling inside its own wrapper on
		// phones; header background/typography comes from the central stylesheet.
		$c.html(`
			<div class="alp-scroll">
				<table class="table table-hover" style="font-size: 13px;">
					<thead>
						<tr>
							<th>Order #</th><th>Customer</th><th>PO No</th><th>Date</th>
							<th>Dispatch</th><th class="text-right">Grand Total</th><th>Status</th>
						</tr>
					</thead>
					<tbody>${rows}</tbody>
				</table>
			</div>`);
	}

	// save
	_valid_items() {
		return this.items.filter((r) => r.item_code && flt(r.qty) > 0);
	}
	_valid_freebies() {
		return this.freebies.filter((f) => f.item_code && flt(f.qty) > 0);
	}

	build_payload() {
		const freebie_po = cint(this.f_freebie_po.get_value());
		const valid_items = this._valid_items();
		const valid_freebies = this._valid_freebies();
		let items, freebies;
		if (freebie_po) {
			items = valid_freebies.map((f) => ({
				item_code: f.item_code, qty: flt(f.qty),
				custom_box: flt(f.box), custom_customer_mrp: 0, custom_selling_price: 0,
				margin_percent: 0, custom_gst_percent: 0,
			}));
			freebies = [];
		} else {
			items = valid_items.map((r) => ({
				item_code: r.item_code, qty: flt(r.qty), custom_box: flt(r.box),
				custom_customer_mrp: flt(r.mrp), custom_selling_price: flt(r.selling_price),
				// Changes(HP) #121: saved as the line's Flat Discount % (and its Margin %)
				margin_percent: flt(r.margin_percent), flat_discount: flt(r.margin_percent),
				custom_gst_percent: flt(r.gst_percent),
			}));
			freebies = valid_freebies.map((f) => ({ item_code: f.item_code, item_name: f.item_name, qty: flt(f.qty), box: flt(f.box) }));
		}
		return {
			customer: this.f_customer.get_value(),
			order_type: this.f_customer_type.get_value(),
			company: '',
			items: JSON.stringify(items),
			freebies: JSON.stringify(freebies),
			flags: JSON.stringify({
				appointment_required: cint(this.f_appointment.get_value()),
				grn_available: cint(this.f_grn.get_value()),
				partial_order_allowed: cint(this.f_partial.get_value()),
				gst_exclusive_buyer: cint(this.f_gst_excl.get_value()),
			}),
			po_number: this.f_po_no.get_value(),
			po_date: this.f_po_date.get_value(),
			po_expiry_date: this.f_po_expiry.get_value(),
			delivery_by_date: this.f_delivery_by.get_value(),
			dispatch_date: this.f_dispatch.get_value(),
			billing_gstin: this.f_bill_gstin.get_value(),
			shipping_gstin: this.f_ship_gstin.get_value(),
			billing_address: this.f_bill_addr.get_value(),
			shipping_address: this.f_ship_addr.get_value(),
			site_name: this.f_site.get_value(),
			is_freebie_po: freebie_po,
			rl_no_invoice: cint(this.f_rl_no_invoice.get_value()),
			only_invoice: cint(this.f_only_invoice.get_value()),
			sticker_attachments: JSON.stringify(
				(this.stickers || []).filter((s) => s.attachment).map((s) => ({
					attachment: s.attachment, file_name: s.file_name || '', remarks: s.remarks || '',
				}))
			),
		};
	}

	validate_form() {
		const errs = [];
		if (!this.f_customer.get_value()) errs.push(__('Customer is required'));
		if (!this.f_customer_type.get_value()) errs.push(__('Customer Type is required'));
		if (!this.f_po_no.get_value()) errs.push(__('PO Number is required'));
		if (!this.f_po_date.get_value()) errs.push(__('PO Date is required'));
		if (!this.f_dispatch.get_value()) errs.push(__('Dispatch Date is required'));
		if (!this.f_bill_addr.get_value()) errs.push(__('Billing Address is required'));
		if (!this.f_ship_addr.get_value()) errs.push(__('Shipping Address is required'));
		const freebie_po = cint(this.f_freebie_po.get_value());
		if (freebie_po && !this._valid_freebies().length) errs.push(__('Add at least one freebie item'));
		if (!freebie_po && !this._valid_items().length) errs.push(__('Add at least one SKU'));
		if (!freebie_po) errs.push(...this._mrp_problems());
		return errs;
	}

	save() {
		const errs = this.validate_form();
		if (errs.length) {
			frappe.msgprint({ title: __('Cannot Save'), message: errs.join('<br>'), indicator: 'red' });
			return;
		}
		const method = this.editing
			? 'alpinos.ecom_sales_order_api.update_ecom_sales_order'
			: 'alpinos.ecom_sales_order_api.create_ecom_sales_order';
		const args = this.build_payload();
		if (this.editing) {
			args.name = this.editing;
		} else {
			// Save as a DRAFT (like the offline Sales Order) so everything stays
			// editable; the order only moves to "Warehouse Approval Pending" when
			// the user clicks "Send for Warehouse Approval" on the order view.
			args.submit_now = 0;
		}
		// Changes(HP) #127: a second click while the first save is still running sends nothing
		if (this._saving) return;
		this._saving = true;
		frappe.call({
			method, args, freeze: true, freeze_message: __('Saving...'),
			always: () => { this._saving = false; },
			callback: (r) => {
				if (!r.message) return;
				frappe.show_alert({ message: __('Saved {0} as Draft', [r.message.name]), indicator: 'green' });
				// Open the order view — it has Edit plus the "Send for Warehouse
				// Approval" action for E-com orders.
				frappe.set_route('sales-order-entry-view', r.message.name);
			},
		});
	}

	// prefill / clear
	load_prefill(name, mode) {
		mode = mode || 'edit';
		frappe.call({
			method: 'alpinos.ecom_sales_order_api.get_ecom_so_entry_payload',
			args: { sales_order: name },
			freeze: true, freeze_message: __('Loading...'),
			callback: (r) => {
				const d = r.message;
				if (!d) return;
				// Duplicate: prefill only — leave editing null so save creates a NEW order.
				if (mode === 'duplicate') {
					this.editing = null;
					this.page.set_title(__('E-Com Sales Order Entry — Copy of {0}', [d.name]));
				} else {
					this.editing = d.name;
					this.page.set_title(__('E-Com Sales Order Entry — {0}', [d.name]));
				}
				this._prefill_customer = d.customer;
				this.f_customer.set_value(d.customer);
				this._load_ecom_address_options(d.customer);
				this._load_family_sites(d.customer);
				this.f_customer_type.set_value(d.order_type);
				const fl = d.flags || {};
				this.f_appointment.set_value(cint(fl.appointment_required));
				this.f_grn.set_value(cint(fl.grn_available));
				this.f_partial.set_value(cint(fl.partial_order_allowed));
				this.f_gst_excl.set_value(cint(fl.gst_exclusive_buyer));
				this.f_site.set_value(d.site_name || '');
				this._site_manual = true;
				this._refresh_box_round_mode();
				this.f_bill_gstin.set_value(d.billing_gstin || '');
				this.f_ship_gstin.set_value(d.shipping_gstin || '');
				this.f_bill_addr.set_value(d.billing_address || '');
				this.f_ship_addr.set_value(d.shipping_address || '');
				this.f_po_no.set_value(d.po_number || '');
				this.f_po_date.set_value(d.po_date || '');
				this.f_po_expiry.set_value(d.po_expiry_date || '');
				this.f_delivery_by.set_value(d.delivery_by_date || '');
				// No saved date: keep the default clear_form() already asked the server for.
				if (d.dispatch_date) this.f_dispatch.set_value(d.dispatch_date);
				this.f_freebie_po.set_value(cint(d.is_freebie_po));
				this.f_rl_no_invoice.set_value(cint(d.rl_no_invoice));
				this.f_only_invoice.set_value(cint(d.only_invoice));

				this.items = [];
				this.freebies = [];
				this.wrapper.find('.eso-items-table tbody').empty();
				this.wrapper.find('.eso-freebies-table tbody').empty();
				(d.items || []).forEach((it) => this.add_item_row({
					item_code: it.item_code, item_name: it.item_name, qty: flt(it.qty),
					box: flt(it.box), box_factor: 0, mrp: flt(it.mrp),
					margin_percent: flt(it.margin_percent), gst_percent: flt(it.gst_percent),
					selling_price: flt(it.custom_selling_price),
				}));
				(d.freebies || []).forEach((f) => this.add_freebie_row({
					item_code: f.item_code, item_name: f.item_name, qty: flt(f.qty), box: flt(f.box),
				}));
				this.stickers = (d.sticker_attachments || []).map((s) => ({
					attachment: s.attachment || '', file_name: s.file_name || '', remarks: s.remarks || '',
				}));
				this.render_stickers();
				if (!this.items.length) this.add_item_row();
				this.render_total();
				this.toggle_freebie_po();
			},
		});
	}

	clear_form() {
		this.editing = null;
		this._site_manual = false;
		this._prefill_customer = null;
		this.items = [];
		this.freebies = [];
		this.stickers = [];
		this.wrapper.find('.eso-items-table tbody').empty();
		this.wrapper.find('.eso-freebies-table tbody').empty();
		this.render_stickers();
		this.page.set_title(__('E-Com Sales Order Entry'));
		[
			this.f_customer, this.f_customer_type, this.f_appointment, this.f_grn, this.f_partial,
			this.f_gst_excl, this.f_site, this.f_bill_gstin, this.f_ship_gstin, this.f_bill_addr,
			this.f_ship_addr, this.f_po_no, this.f_po_date, this.f_po_expiry, this.f_delivery_by,
			this.f_freebie_po, this.f_dispatch, this.f_rl_no_invoice, this.f_only_invoice,
		].forEach((f) => f && f.set_value(''));
		this.set_default_dispatch_date();
		this.add_item_row();
		this.render_total();
		this.toggle_freebie_po();
	}
}
