frappe.pages['sales-order-entry'].on_page_load = function(wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: 'Alpino Sales Order Entry',
		single_column: true
	});

	page.main.html(frappe.render_template('sales_order_entry'));

	wrapper.soe_instance = new SalesOrderEntry(page);
};

// fires on every visit; form always starts blank unless route_options ask for a prefill
frappe.pages['sales-order-entry'].on_page_show = function(wrapper) {
	if (wrapper.soe_instance) wrapper.soe_instance.handle_route_entry();
};

var SalesOrderEntry = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		this.items = [];
		this.freebies = [];
		this.scheme_items = [];
		this.additional_units_items = [];
		this._box_cache = {};
		this._box_round_mode = 'decimal';
		this.setup();
	}

	setup() {
		this.default_company = this._get_default_company();
		// Changes(HP) #72 / #73: what a Sales Officer sees differs (see _officer_layout)
		this._officer = frappe.user.has_role('Sales Officer')
			&& !['Sales Manager', 'Sales Admin', 'System Manager'].some((r) => frappe.user.has_role(r));
		this.make_header_fields();
		this._officer_layout();
		this.make_item_table();
		this.make_other_details();
		this.make_totals();
		this.make_actions();
		this.bind_events();
		this.setup_awesomplete_portal();
		this.load_recent_orders();
		// prefills are handled per-visit by handle_route_entry(), triggered from on_page_show
	}

	_get_default_company() {
		// The active company (company-wise access); the user default when that is off.
		return (
			(window.alpinos && alpinos.company ? alpinos.company.current() : frappe.defaults.get_user_default('Company')) ||
			frappe.defaults.get_user_default('Company') ||
			frappe.defaults.get_user_default('company') ||
			(frappe.boot && frappe.boot.sysdefaults && frappe.boot.sysdefaults.company) ||
			''
		);
	}

	handle_route_entry() {
		const ro = frappe.route_options || {};
		if (ro.from_quotation) {
			const qname = ro.from_quotation;
			delete ro.from_quotation;
			this.clear_form();
			this.prefill_from_quotation(qname);
		} else if (ro.edit_so) {
			const name = ro.edit_so;
			delete ro.edit_so;
			this.clear_form();
			this.load_so_prefill(name, 'edit');
		} else if (ro.duplicate_so) {
			const name = ro.duplicate_so;
			delete ro.duplicate_so;
			this.clear_form();
			this.load_so_prefill(name, 'duplicate');
		} else {
			// plain visit or refresh: always start blank
			this.clear_form();
		}
	}

	// mode 'edit' rewrites the same draft on save; 'duplicate' prefills only — creating
	// gives a fresh doc with its own workflow state, status and Created By
	load_so_prefill(name, mode) {
		let me = this;
		frappe.call({
			method: 'alpinos.sales_order_api.get_so_entry_payload',
			args: { sales_order: name },
			freeze: true,
			freeze_message: mode === 'edit' ? __('Loading Sales Order...') : __('Copying Sales Order...'),
			callback(r) {
				if (!r.message) return;
				const d = r.message;
				if (mode === 'edit') {
					if (cint(d.docstatus) !== 0) {
						frappe.msgprint(__('Only draft Sales Orders can be edited.'));
						return;
					}
					me.editing_so = d.sales_order;
					me.page.set_title(__('Alpino Sales Order Entry — {0}', [d.sales_order]));
					me.page.set_primary_action(__('Update Sales Order'), () => me.create_sales_order(), 'fa fa-check');
					if (me.created_by_field) me.created_by_field.set_value(d.owner_full_name || d.owner);
					d._alert_message = __('Loaded {0} for editing', [d.sales_order]);
				} else {
					d._alert_message = __('Prefilled from {0} — saving creates a new order', [d.sales_order]);
				}
				if (me.customer_po_field) me.customer_po_field.set_value(d.po_no || '');
				if (me.po_expiry_field) me.po_expiry_field.set_value(d.po_expiry_date || '');
				if (me.po_pdf_no_field) me.po_pdf_no_field.set_value(d.po_no_for_pdf || '');
				if (me.rl_no_invoice_field) me.rl_no_invoice_field.set_value(cint(d.rl_no_invoice));
				if (me.only_invoice_field) me.only_invoice_field.set_value(cint(d.only_invoice));
				if (me.site_name_field && d.site_name) {
					// keep the stored (possibly hand-edited) site name — auto-fill must not overwrite it
					me.site_name_field.set_value(d.site_name);
					me._site_name_manual = true;
				}
				if (me.dispatch_date_field && d.dispatch_date) me.dispatch_date_field.set_value(d.dispatch_date);
				// The saved order's own MT values (flags, PO fields, GSTINs) win over the buyer
				// defaults. customer_field is a Link bound through $input events, so setting it
				// programmatically never fires on_customer_change — apply them here instead of
				// waiting for an autofill pass that only a real user change would trigger.
				if (d.ecom) {
					me._mt_saved = d.ecom;
					me.apply_mt_buyer_flags(null);
					me.toggle_mt_ecom();
					me._gstin_locked = true;
				}
				me._apply_quotation_prefill(d);
			}
		});
	}

	prefill_from_quotation(qname) {
		let me = this;
		frappe.call({
			method: 'alpinos.quotation_api.get_sales_order_entry_payload_from_quotation',
			args: { quotation: qname },
			freeze: true,
			freeze_message: __('Loading quotation...'),
			callback(r) {
				if (!r.message) return;
				me._apply_quotation_prefill(r.message);
			},
		});
	}

	_apply_quotation_prefill(d) {
		let me = this;
		// sent on save so SO items keep their prevdoc link
		me._from_quotation = d.quotation || d.from_quotation || null;

		me.customer_field.set_value(d.customer);
		me.order_type_field.set_value(d.order_type || '');
		if (d.quotation && me.site_name_field && d.site_name) {
			// the Quotation's Site Name goes to the order as it is (doc Section 6)
			me.site_name_field.set_value(d.site_name);
			me._site_name_manual = true;
		}
		me.delivery_date_field.set_value(d.delivery_date || '');
		me.cash_discount_field.set_value(flt(d.custom_cash_discount));
		me._refresh_box_round_mode();

		frappe.call({
			method: 'alpinos.sales_order_offline_buyer.sync_offline_buyer_master_addresses',
			args: { customer: d.customer },
			callback(sr) {
				const ad = sr.message || {};
				const billing = d.billing_address || ad.default_billing || '';
				const shipping = d.shipping_address || ad.default_shipping || '';
				me._load_address_options(d.customer, { billing, shipping });
				me._load_family_sites(d.customer);
					me._refresh_tax_template();
				me._prefill_quotation_after_addresses(d);
			},
		});
	}

	_prefill_quotation_after_addresses(d) {
		let me = this;
		const codes = [...new Set((d.items || []).map((x) => x.item_code).filter(Boolean))];
		const hydrate_and_draw = () => {
			me.items = [];
			me.wrapper.find('.items-table tbody').empty();
			const rows = d.items || [];
			if (!rows.length) me.add_item_row();
			else {
				rows.forEach((it) => me.add_item_row(it));
				rows.forEach((it, idx) => {
					// stored `amount`/`rate` are NET of item-GST (ERPNext convention); GST lives in
					// custom_item_tax. The UI model carries incl-GST amount plus a separate taxable_amount,
					// so derive all three here rather than leaving taxable_amount unset (which would
					// read 0 until a price/discount is touched).
					const it_tax = flt(it.custom_item_tax);
					me.items[idx].rate = flt(it.rate);
					me.items[idx].taxable_amount = flt(it.amount);
					me.items[idx].custom_item_tax = it_tax;
					me.items[idx].amount = flt(it.amount) + it_tax;
					me.items[idx].remarks = it.custom_remarks || it.remarks || '';
					me.items[idx].description = it.description || '';
					me.items[idx].warehouse = it.warehouse || '';
					me.items[idx].delivery_date = it.delivery_date || d.delivery_date || '';
					const $r = me.wrapper.find('.items-table tbody tr').eq(idx);
					$r.find('.item-amount').text(format_currency(me.items[idx].amount));
					if (it.item_name) {
						$r.find('.item-name-text').text(it.item_name).removeClass('text-muted');
					}
					if (it.image) {
						let url = it.image;
						if (url.indexOf('http') !== 0 && url.charAt(0) === '/') {
							url = window.location.origin + url;
						}
						me.items[idx].item_image = url;
						me._set_row_image($r, url);
					}
				});
			}

			me.freebies = [];
			me.scheme_items = [];
			me.additional_units_items = [];
			me.wrapper.find('.freebies-table tbody').empty();
			me.wrapper.find('.scheme-table tbody').empty();
			me.wrapper.find('.additional-units-table tbody').empty();

			(d.freebies || []).forEach((f) => me.add_freebie_row(f));
			(d.scheme_items || []).forEach((s) => me.add_scheme_row(s));
			me.additional_units_damage_field.set_value(d.additional_units_damage ? 1 : 0);
			if (d.additional_units_damage) {
				me.wrapper.find('.additional-units-section').toggle(true);
				(d.additional_units_items || []).forEach((u) => me.add_additional_units_row(u));
			} else {
				me.wrapper.find('.additional-units-section').toggle(false);
			}

			me.calc_totals();
			frappe.show_alert({
				message: d._alert_message || __('Loaded from quotation {0}', [d.quotation]),
				indicator: 'green',
			});
			// Opportunity to SO doc Section 6: commercial values as loaded, so a change on an order
			// from a Quotation can ask for its Reason for Change (prices settle after the draw)
			me._commercial_snapshot = null;
			if (me._from_quotation) setTimeout(() => { me._commercial_snapshot = me._commercial_state(); }, 1500);
		};

		if (!codes.length) {
			hydrate_and_draw();
			return;
		}
		let left = codes.length;
		codes.forEach((item_code) => {
			frappe.call({
				method: 'alpinos.sales_order_api.get_box_conversion_factor',
				args: { item_code: item_code, strict: 1 },
				callback(rr) {
					if (rr.message) me._box_cache[item_code] = rr.message;
					left--;
					if (left <= 0) hydrate_and_draw();
				},
			});
		});
	}

	make_header_fields() {
		let me = this;
		let header = this.wrapper.find('.so-header');

		this.customer_field = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				options: 'Customer',
				label: 'Customer',
				fieldname: 'customer',
				reqd: 1,
				// hides "Create a new Customer" / "Advanced Search" — customers are created via Buyer Master
				only_select: 1,
				get_query: () => ({
					query: 'alpinos.sales_order_offline_buyer.sales_order_customer_query',
				}),
			},
			parent: header.find('.field-customer'),
			render_input: true
		});
		// the only supported way to add a customer, since the link's create-new option is removed above
		$('<button type="button" class="btn btn-xs btn-default so-add-buyer-master" '
			+ 'style="margin-top:6px;">+ Add Buyer Master</button>')
			.appendTo(header.find('.field-customer'))
			.on('click', () => frappe.new_doc('Buyer Master'));

		this.company_field = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				options: 'Company',
				label: 'Company',
				fieldname: 'company',
				reqd: 1,
			},
			parent: header.find('.field-company'),
			render_input: true
		});
		this.company_field.set_value(this.default_company || this._get_default_company());
		if (this.company_field.$input) {
			this.company_field.$input.on('change awesomplete-selectcomplete', () => me._refresh_tax_template());
		}
		// company stays on the doc (single-company site) but is hidden — the slot shows the buyer's
		// Site Name instead; once the user types a value it is never overwritten by auto-fill
		this.company_field.$wrapper && this.company_field.$wrapper.hide();
		this._site_name_manual = false;
		this._obm_site_name = '';
		this._from_quotation = null;
		this.site_name_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Autocomplete', label: 'Site Name', fieldname: 'site_name' },
			parent: header.find('.field-company'),
			render_input: true
		});
		this.site_name_field.$input && this.site_name_field.$input.on('input', function() {
			me._site_name_manual = true;
			me._gstin_locked = false;
			// cleared site -> address dropdowns go back to the whole family
			if (!$(this).val()) { me._reload_addresses_for_site(); me._refresh_box_round_mode(); me._refresh_party_gstin(); }
		});
		// awesomplete-selectcomplete only fires on a real user choice, never the programmatic default fill,
		// so narrowing the address dropdowns here doesn't loop
		this.site_name_field.$input && this.site_name_field.$input.on('awesomplete-selectcomplete', function() {
			me._site_name_manual = true;
			me._gstin_locked = false;
			me._reload_addresses_for_site();
			me._refresh_box_round_mode();
			// GST is site-wise, so a site change moves the GSTIN just like a party change does
			me._refresh_party_gstin();
		});
		// every Site Name in the buyer family (parent + children)
		me._load_family_sites = function(customer) {
			if (!customer || !me.site_name_field || !me.site_name_field.set_data) return;
			frappe.call({
				method: 'alpinos.sales_order_offline_buyer.get_customer_family_sites',
				args: { customer },
				callback: (r) => me.site_name_field.set_data((r.message || []).map((s) => ({ value: s, label: s }))),
			});
		};
		me._set_site_name_default = function(value) {
			if (me._site_name_manual) return;
			const before = me.site_name_field ? (me.site_name_field.get_value() || '') : '';
			me.site_name_field && me.site_name_field.set_value(value || '');
			// The site carries the GSTIN, and this default can land asynchronously (the
			// shipping address decides it), after on_customer_change has already run.
			if ((value || '') !== before) me._refresh_party_gstin();
		};
		// Billing / Shipping GSTIN for the party + site currently on screen. Always writes
		// both fields, blank included: leaving the previous buyer's GSTIN visible after a
		// switch is what put a wrong GSTIN on the invoice. The server applies the same rule
		// on save (get_party_gstin mirrors it), so what is shown is what gets saved.
		me._refresh_party_gstin = function() {
			if (!me.billing_gstin_field) return;
			// A loaded order keeps its own GSTINs until the user actually moves the party or
			// the site; the async site default must not overwrite a hand-typed value.
			if (me._gstin_locked) return;
			const customer = me.customer_field.get_value();
			const set = function(billing, shipping) {
				me.billing_gstin_field.set_value(billing || '');
				me.mt && me.mt.shipping_gstin && me.mt.shipping_gstin.set_value(shipping || '');
			};
			if (!customer) { set('', ''); return; }
			frappe.call({
				method: 'alpinos.sales_order_offline_buyer.get_party_gstin',
				args: { customer: customer, site_name: (me.site_name_field && me.site_name_field.get_value()) || '' },
				callback: function(r) {
					const g = r.message || {};
					// Ignore a reply for a party the user has already moved off.
					if (me.customer_field.get_value() !== customer) return;
					set(g.billing_gstin, g.shipping_gstin);
				},
			});
		};
		me._update_site_from_shipping = function() {
			if (me._site_name_manual) return;
			const ship = me._get_actual_address(me.shipping_address_field);
			if (!ship) {
				me._set_site_name_default(me._obm_site_name);
				return;
			}
			frappe.db.get_value('Address', ship, 'custom_site_name', function(r) {
				me._set_site_name_default((r && r.custom_site_name) || me._obm_site_name);
			});
		};
		// sets the address value AND its human-readable label; only set_value if the address is
		// actually in opts — an unlinked address name triggers Frappe's "not found" error
		me._set_address_display = function(field, addr_name, opts) {
			if (!field) return;
			if (!opts || !opts.length) return;
			const opt = opts.find(o => o.value === addr_name);
			let use = opt;
			if (!use) {
				use = opts.find(o => (o.label || '').includes('(Billing)'));
			}
			if (!use) use = opts[0];
			if (!use) return;
			field.set_value(use.value);
			if (field.$input) field.$input.val(use.label);
		};

		// maps an Autocomplete's display label back to its internal Address document name
		me._get_actual_address = function(field) {
			if (!field) return '';
			let val = (field.get_value() || '').trim();
			if (!val) return '';
			if (field._opts) {
				let opt = field._opts.find(o => (o.label || '').trim() === val || (o.value || '').trim() === val);
				if (opt) return opt.value;
			}
			return val;
		};

		// splits addresses into Billing/Shipping option pools by address_type: Primary (or untagged)
		// rows -> Billing, Shipping rows -> Shipping (a row ticked both appears in both); falls back
		// to the full pool if a field's own bucket is empty so it's never blank when addresses exist
		me._split_addr_opts = function(list) {
			const toOpt = (a) => ({ value: a.name, label: a.display });
			const all = (list || []).map(toOpt);
			let billing = (list || []).filter((a) => a.is_primary || (!a.is_primary && !a.is_shipping)).map(toOpt);
			let shipping = (list || []).filter((a) => a.is_shipping).map(toOpt);
			if (!billing.length) billing = all;
			if (!shipping.length) shipping = all;
			return { billing, shipping };
		};

		// site_name (optional) narrows the pool to that site's buyer master; blank shows the whole family
		me._load_address_options = function(customer, defaults, site_name) {
			if (!customer) {
				me.billing_address_field && me.billing_address_field.set_data([]);
				me.shipping_address_field && me.shipping_address_field.set_data([]);
				return;
			}
			frappe.call({
				method: 'alpinos.sales_order_offline_buyer.get_customer_addresses_for_display',
				args: { customer, site_name: site_name || '' },
				callback(r) {
					const split = me._split_addr_opts(r.message || []);
					if (me.billing_address_field) {
						me.billing_address_field._opts = split.billing;
						me.billing_address_field.set_data(split.billing);
					}
					if (me.shipping_address_field) {
						me.shipping_address_field._opts = split.shipping;
						me.shipping_address_field.set_data(split.shipping);
					}
					if (defaults) {
						me._set_address_display(me.billing_address_field, defaults.billing || '', split.billing);
						me._set_address_display(me.shipping_address_field, defaults.shipping || '', split.shipping);
					}
				},
			});
		};

		// Changes(HP) #130: the Shipping address of the Site itself, i.e. the Buyer Address row of
		// that Site Name marked Shipping; '' when the Site has none (the old choice then applies)
		me._site_shipping_address = function(rows, site) {
			site = (site || '').trim();
			if (!site) return '';
			const ship = (rows || []).find((a) => (a.site_name || '').trim() === site && cint(a.is_shipping));
			return ship ? ship.name : '';
		};

		// if the currently-chosen address isn't in the narrowed list, drop to that site's default
		me._reload_addresses_for_site = function() {
			const customer = me.customer_field.get_value();
			if (!customer) return;
			const site = (me.site_name_field && me.site_name_field.get_value()) || '';
			frappe.call({
				method: 'alpinos.sales_order_offline_buyer.get_customer_addresses_for_display',
				args: { customer, site_name: site },
				callback(r) {
					const split = me._split_addr_opts(r.message || []);
					const cur_bill = me._get_actual_address(me.billing_address_field);
					const cur_ship = me._get_actual_address(me.shipping_address_field);
					if (me.billing_address_field) {
						me.billing_address_field._opts = split.billing;
						me.billing_address_field.set_data(split.billing);
					}
					if (me.shipping_address_field) {
						me.shipping_address_field._opts = split.shipping;
						me.shipping_address_field.set_data(split.shipping);
					}
					const in_bill = (name) => split.billing.some((o) => o.value === name);
					const in_ship = (name) => split.shipping.some((o) => o.value === name);
					me._set_address_display(me.billing_address_field, in_bill(cur_bill) ? cur_bill : '', split.billing);
					// Changes(HP) #130: a chosen Site takes its own Shipping address, even when the
					// current one (often a row ticked both Billing and Shipping) is still on offer.
					// Billing is unchanged.
					const site_ship = me._site_shipping_address(r.message || [], site);
					me._set_address_display(
						me.shipping_address_field, site_ship || (in_ship(cur_ship) ? cur_ship : ''), split.shipping
					);
					me._refresh_tax_template();
				},
			});
		};

		let on_customer_change = function() {
			setTimeout(() => {
				let customer = me.customer_field.get_value();
				// a real party change always re-resolves, whatever was loaded before
				me._gstin_locked = false;
				if (customer) {
					frappe.call({
						method: 'alpinos.sales_order_offline_buyer.get_offline_buyer_for_customer',
						args: { customer: customer },
						callback: function(r) {
							if (r.message && r.message.customer_type) {
								me.order_type_field.set_value(r.message.customer_type);
							}
							me._obm_site_name = (r.message && r.message.site_name) || '';
							me._update_site_from_shipping();
							// reveal + default the e-com extra fields for Modern Trade
							me.apply_mt_buyer_flags(r.message);
							me.toggle_mt_ecom();
							me._refresh_box_round_mode();
							// The party moved, so the GSTIN has to move with it — including to
							// blank when the new buyer resolves none.
							me._refresh_party_gstin();
						}
					});
					frappe.call({
						method: 'alpinos.sales_order_offline_buyer.sync_offline_buyer_master_addresses',
						args: { customer: customer },
						callback(r2) {
							const ad = r2.message || {};
							me._load_address_options(customer, {
								billing: ad.default_billing || '',
								shipping: ad.default_shipping || '',
							});
							me._load_family_sites(customer);
							me._refresh_tax_template();
						},
					});
				} else {
					// No customer -> nothing is derived from one. Everything the buyer filled
					// in goes back to blank, because leaving the previous customer's type,
					// flags, site and addresses on screen is exactly how they end up saved
					// against the NEXT order. What the user typed themselves (PO number,
					// dates, item rows) is deliberately left alone.
					me.order_type_field && me.order_type_field.set_value('');
					me.clear_mt_buyer_flags();
					me.toggle_mt_ecom();
					me.billing_address_field && me.billing_address_field.set_value('');
					me.shipping_address_field && me.shipping_address_field.set_value('');
					me._load_address_options(null);
					if (me.tax_template_field) me.tax_template_field.set_value('');
					me._obm_site_name = '';
					// clearing the party also drops "the user picked this site", so the site
					// itself clears instead of surviving into the next customer
					me._site_name_manual = false;
					me._set_site_name_default('');
					me.site_name_field && me.site_name_field.set_data && me.site_name_field.set_data([]);
					me._refresh_party_gstin();
					me._refresh_box_round_mode();
				}
			}, 300);
		};
		this.customer_field.$input.on('change', on_customer_change);
		this.customer_field.$input.on('awesomplete-selectcomplete', on_customer_change);

		this.order_type_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Link', options: 'Alpino Customer Type', label: 'Customer Type', fieldname: 'order_type', reqd: 1,
				onchange: () => { me.toggle_mt_ecom(); me._refresh_box_round_mode(); } },
			parent: header.find('.field-order-type'),
			render_input: true
		});

		// E-Com extra fields surface on the offline order too, only for Modern Trade (channel stays Offline)
		this.make_mt_ecom_fields();

		this.delivery_date_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', label: 'Delivery Date', fieldname: 'delivery_date' },
			parent: header.find('.field-delivery-date'),
			render_input: true
		});

		this.dispatch_date_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', label: 'Dispatch Date', fieldname: 'custom_dispatch_date', reqd: 1 },
			parent: header.find('.field-dispatch-date'),
			render_input: true
		});
		// 2pm cutoff logic for new SOs
		frappe.call({
			method: 'alpinos.dispatch_date_utils.get_default_dispatch_date',
			callback: function(r) {
				if (r.message && me.dispatch_date_field && !me.dispatch_date_field.get_value()) {
					me.dispatch_date_field.set_value(r.message.date);
				}
			}
		});
		this.dispatch_date_field.$input && this.dispatch_date_field.$input.on('change', function() {
			let val = me.dispatch_date_field.get_value();
			if (!val) return;
			frappe.call({
				method: 'alpinos.dispatch_date_utils.validate_dispatch_date',
				args: { date: val },
				callback: function(r) {
					if (r.message && !r.message.valid) {
						frappe.msgprint({ title: __('Invalid Dispatch Date'), message: r.message.message, indicator: 'red' });
						me.dispatch_date_field.set_value('');
					}
				}
			});
		});

		this.customer_po_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', label: 'Customer PO No.', fieldname: 'po_no' },
			parent: header.find('.field-customer-po'),
			render_input: true
		});

		this.po_expiry_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Date', label: 'PO Expiry Date', fieldname: 'custom_po_expiry_date' },
			parent: header.find('.field-po-expiry'),
			render_input: true
		});

		// file name in the Alpino General Settings PO folder; the PDF is fetched and attached after save
		this.po_pdf_no_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', label: 'PO No for PDF', fieldname: 'custom_po_no_for_pdf' },
			parent: header.find('.field-po-pdf-no'),
			render_input: true
		});

		// Changes(HP) #88: picked, delivered and stocked as usual, but kept out of the Accounts Format Report
		this.rl_no_invoice_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Check', label: __('RL No Invoice'), fieldname: 'custom_rl_no_invoice' },
			parent: header.find('.field-rl-no-invoice'),
			render_input: true
		});

		// Changes(HP) #108: no Pick List / Delivery Note / stock; straight to the Accounts Format
		this.only_invoice_field = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Check', label: __('Only Invoice'), fieldname: 'custom_only_invoice',
				description: __('No Pick List or Delivery Note: invoiced from the Accounts Format Report once submitted.'),
			},
			parent: header.find('.field-only-invoice'),
			render_input: true
		});

		this.billing_address_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Autocomplete', label: 'Billing Address', fieldname: 'billing_address' },
			parent: header.find('.field-billing-address'),
			render_input: true
		});

		this.shipping_address_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Autocomplete', label: 'Shipping Address', fieldname: 'shipping_address' },
			parent: header.find('.field-shipping-address'),
			render_input: true
		});

		this.tax_template_field = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Data',
				label: 'Tax Template (Auto)',
				fieldname: 'taxes_and_charges',
				read_only: 1,
			},
			parent: header.find('.field-tax-template'),
			render_input: true
		});
		this.tax_template_field.$input && this.tax_template_field.$input.prop('readonly', true);

		// for every Registered-Business buyer, not just Modern Trade; editable for when it can't be
		// auto-resolved — server fetches it site-wise on save, never using the parent buyer's GST
		this.billing_gstin_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', label: 'Billing GST No.', fieldname: 'billing_gstin', length: 15 },
			parent: header.find('.field-billing-gstin'),
			render_input: true,
		});

		// read-only; session user for new orders (Frappe stores it as the doc owner on insert),
		// the original owner when editing
		this.created_by_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', label: 'Created By', fieldname: 'created_by', read_only: 1 },
			parent: header.find('.field-created-by'),
			render_input: true
		});
		this.created_by_field.$input && this.created_by_field.$input.prop('readonly', true);
		this.created_by_field.set_value(frappe.session.user_fullname || frappe.session.user);

		this._refresh_tax_template = function() {
			const customer = me.customer_field.get_value();
			const billing = me._get_actual_address(me.billing_address_field);
			const shipping = me._get_actual_address(me.shipping_address_field);
			if (!customer || !billing) {
				me.tax_template_field && me.tax_template_field.set_value('');
				return;
			}
			frappe.call({
				method: 'alpinos.sales_order_api.get_tax_template_for_sales_order',
				args: {
					customer: customer,
					company: (me.company_field && me.company_field.get_value()) || me.default_company || me._get_default_company(),
					billing_address: billing,
					shipping_address: shipping,
				},
				callback(r) {
					const x = r.message || {};
					me.tax_template_field && me.tax_template_field.set_value(x.taxes_and_charges || '');
				},
			});
		};

		if (this.billing_address_field && this.billing_address_field.$input) {
			this.billing_address_field.$input.on('change awesomplete-selectcomplete', () => me._refresh_tax_template());
		}
		if (this.shipping_address_field && this.shipping_address_field.$input) {
			this.shipping_address_field.$input.on('change awesomplete-selectcomplete', () => {
				me._refresh_tax_template();
				me._update_site_from_shipping();
			});
		}
	}

	make_item_table() {
		this.add_item_row();
	}

	// item/freebie/scheme/damage tables sit inside .alp-scroll wrappers (overflow-x: auto) so phones
	// scroll the table, not the page — but that overflow would clip awesomplete dropdowns, so while
	// a list is open we pin it to the viewport (position: fixed escapes ancestor clipping) and restore on close
	setup_awesomplete_portal() {
		const me = this;
		me._portal_ul = null;
		me._portal_input = null;
		const place = function(input, ul) {
			const rect = input.getBoundingClientRect();
			const vw = window.innerWidth || document.documentElement.clientWidth;
			const width = Math.min(450, Math.max(240, vw - 16));
			const left = Math.max(8, Math.min(rect.left, vw - width - 8));
			ul.style.setProperty('position', 'fixed', 'important');
			ul.style.setProperty('left', left + 'px', 'important');
			ul.style.setProperty('right', 'auto', 'important');
			ul.style.setProperty('top', (rect.bottom + 2) + 'px', 'important');
			ul.style.setProperty('min-width', Math.min(350, width) + 'px', 'important');
			ul.style.setProperty('max-width', width + 'px', 'important');
			ul.style.setProperty('z-index', '10050', 'important');
		};
		const reset = function(ul) {
			if (!ul) return;
			['position', 'left', 'right', 'top', 'min-width', 'max-width', 'z-index'].forEach(function(p) {
				ul.style.removeProperty(p);
			});
		};
		this.wrapper.on('awesomplete-open', 'input', function() {
			const $input = $(this);
			if (!$input.closest('.alp-scroll').length) return;
			const ul = $input.closest('.awesomplete').children('ul').get(0);
			if (!ul) return;
			me._portal_ul = ul;
			me._portal_input = this;
			place(this, ul);
		});
		this.wrapper.on('awesomplete-close', 'input', function() {
			const ul = $(this).closest('.awesomplete').children('ul').get(0);
			reset(ul);
			if (me._portal_ul === ul) {
				me._portal_ul = null;
				me._portal_input = null;
			}
		});
		// capture phase also catches the .alp-scroll wrappers themselves
		document.addEventListener('scroll', function() {
			if (me._portal_ul && me._portal_input) {
				place(me._portal_input, me._portal_ul);
			}
		}, true);
	}

	// Modern Trade e-com extras (offline channel)
	_is_modern_trade() {
		return (this.order_type_field.get_value() || '').trim().toLowerCase() === 'modern trade';
	}

	make_mt_ecom_fields() {
		const me = this;
		const $card = $(`
			<div class="mt-ecom-card" style="display:none; background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 8px; padding: 16px; margin: 0 0 16px 0;">
				<h6 style="margin-top:0; margin-bottom:12px; font-weight:600;">Modern Trade / E-Com Details</h6>
				<div class="row">
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-appointment"></div></div>
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-grn"></div></div>
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-partial"></div></div>
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-gst-excl"></div></div>
				</div>
				<div class="row mt-gst-excl-note" style="display:none;">
					<div class="col-md-12" style="margin-bottom:8px;">
						<div style="background:#fff3cd; border:1px solid #ffe69c; color:#664d03; border-radius:6px; padding:8px 12px; font-size:12px; font-weight:600;">
							MRP is inclusive of GST. Selling Price, Amount and Grand Total are exclusive of GST.
						</div>
					</div>
				</div>
				<div class="row">
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-po-number"></div></div>
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-po-date"></div></div>
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-shipping-gstin"></div></div>
				</div>
				<div class="row">
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-delivery-by"></div></div>
					<div class="col-md-3 col-sm-6" style="margin-bottom:8px;"><div class="mt-fld-freebie-po"></div></div>
				</div>
				<div class="row">
					<div class="col-md-12" style="margin-bottom:8px;">
						<label class="control-label" style="font-size:12px;">Sticker Attachments</label>
						<div class="mt-stickers-empty text-muted" style="font-size:12px; margin-bottom:6px;">No sticker files uploaded.</div>
						<div class="alp-scroll" style="margin-bottom:8px;">
							<table class="table table-bordered mt-stickers-table" style="font-size:13px; margin-bottom:0; display:none;">
								<thead><tr><th style="min-width:220px;">File</th><th style="min-width:160px;">Remarks</th><th style="width:36px;"></th></tr></thead>
								<tbody></tbody>
							</table>
						</div>
						<button type="button" class="btn btn-sm btn-light btn-mt-add-sticker"><i class="fa fa-upload"></i> Upload Sticker</button>
					</div>
				</div>
			</div>`);
		this.wrapper.find('.so-header').after($card);
		const mk = (sel, df) => frappe.ui.form.make_control({ df, parent: $card.find(sel), render_input: true });
		this.mt = {
			appointment: mk('.mt-fld-appointment', { fieldtype: 'Check', fieldname: 'appointment_required', label: 'Appointment Required' }),
			grn: mk('.mt-fld-grn', { fieldtype: 'Check', fieldname: 'grn_available', label: 'GRN Available' }),
			partial: mk('.mt-fld-partial', { fieldtype: 'Check', fieldname: 'partial_order_allowed', label: 'Partial Order Allowed' }),
			gst_excl: mk('.mt-fld-gst-excl', { fieldtype: 'Check', fieldname: 'gst_exclusive_buyer', label: 'GST-Exclusive Buyer' }),
			po_number: mk('.mt-fld-po-number', { fieldtype: 'Data', fieldname: 'po_number', label: 'PO Number' }),
			po_date: mk('.mt-fld-po-date', { fieldtype: 'Date', fieldname: 'po_date', label: 'PO Date' }),
			// Billing GST No. moved to the general Address & Tax section (this.billing_gstin_field)
			shipping_gstin: mk('.mt-fld-shipping-gstin', { fieldtype: 'Data', fieldname: 'shipping_gstin', label: 'Shipping GSTIN' }),
			delivery_by: mk('.mt-fld-delivery-by', { fieldtype: 'Date', fieldname: 'delivery_by_date', label: 'Delivery By Date' }),
			freebie_po: mk('.mt-fld-freebie-po', { fieldtype: 'Check', fieldname: 'is_freebie_po', label: 'Freebies (Entire PO Free)' }),
		};
		this.mt_stickers = []; // [{attachment, file_name, remarks}]
		$card.find('.btn-mt-add-sticker').on('click', () => this.upload_mt_sticker());
		this.$mt_card = $card;
		this._toggle_gst_excl_note = () => {
			this.$mt_card && this.$mt_card.find('.mt-gst-excl-note').toggle(!!cint(this.mt.gst_excl.get_value()));
		};
		this.mt.gst_excl.$input && this.mt.gst_excl.$input.on('change', () => this._toggle_gst_excl_note());
	}

	upload_mt_sticker() {
		new frappe.ui.FileUploader({
			allow_multiple: true,
			on_success: (file_doc) => {
				this.mt_stickers.push({
					attachment: file_doc.file_url,
					file_name: file_doc.file_name || '',
					remarks: '',
				});
				this.render_mt_stickers();
			},
		});
	}

	render_mt_stickers() {
		if (!this.$mt_card) return;
		const $table = this.$mt_card.find('.mt-stickers-table');
		const $body = $table.find('tbody').empty();
		const $empty = this.$mt_card.find('.mt-stickers-empty');
		if (!this.mt_stickers || !this.mt_stickers.length) {
			$table.hide();
			$empty.show();
			return;
		}
		$empty.hide();
		$table.show();
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		this.mt_stickers.forEach((s, idx) => {
			const $row = $(`<tr>
				<td><a href="${esc(s.attachment)}" target="_blank">${esc(s.file_name || s.attachment)}</a></td>
				<td class="cell-remarks"></td>
				<td class="text-center"><button type="button" class="btn btn-xs btn-danger btn-del-sticker">&times;</button></td>
			</tr>`);
			const $rm = $('<input type="text" class="form-control input-xs">');
			$rm.val(s.remarks || '');
			$row.find('.cell-remarks').append($rm);
			$rm.on('input change', () => { this.mt_stickers[idx].remarks = $rm.val(); });
			$row.find('.btn-del-sticker').on('click', () => {
				this.mt_stickers.splice(idx, 1);
				this.render_mt_stickers();
			});
			$body.append($row);
		});
	}

	toggle_mt_ecom() {
		if (!this.$mt_card) return;
		this.$mt_card.toggle(this._is_modern_trade());
	}

	// on edit-prefill, saved SO values (me._mt_saved) win over buyer defaults; on a fresh
	// pick, the buyer master flags are used
	apply_mt_buyer_flags(buyer) {
		if (!this.mt) return;
		if (this._mt_saved) {
			const s = this._mt_saved, fl = s.flags || {};
			this.mt.appointment.set_value(cint(fl.appointment_required));
			this.mt.grn.set_value(cint(fl.grn_available));
			this.mt.partial.set_value(cint(fl.partial_order_allowed));
			this.mt.gst_excl.set_value(cint(fl.gst_exclusive_buyer));
			this._toggle_gst_excl_note && this._toggle_gst_excl_note();
			this.mt.po_number.set_value(s.po_number || '');
			this.mt.po_date.set_value(s.po_date || '');
			this.mt.delivery_by.set_value(s.delivery_by_date || '');
			this.billing_gstin_field.set_value(s.billing_gstin || '');
			this.mt.shipping_gstin.set_value(s.shipping_gstin || '');
			this.mt.freebie_po.set_value(cint(s.is_freebie_po));
			this.mt_stickers = (s.sticker_attachments || []).map((st) => ({
				attachment: st.attachment || '', file_name: st.file_name || '', remarks: st.remarks || '',
			}));
			this.render_mt_stickers();
			this._mt_saved = null;
			return;
		}
		if (!buyer) return;
		this.mt.appointment.set_value(cint(buyer.appointment_required));
		this.mt.grn.set_value(cint(buyer.grn_available));
		this.mt.partial.set_value(cint(buyer.partial_order_allowed));
		this.mt.gst_excl.set_value(cint(buyer.gst_exclusive_buyer));
		this._toggle_gst_excl_note && this._toggle_gst_excl_note();
		// Billing / Shipping GSTIN are NOT filled here. They are site-wise and must be
		// rewritten on every party change (blank included), which _refresh_party_gstin
		// does; the old blank-only fill left the previous buyer's GSTIN on screen.
	}

	clear_mt_buyer_flags() {
		if (!this.mt) return;
		['appointment', 'grn', 'partial', 'gst_excl'].forEach((k) => {
			this.mt[k] && this.mt[k].set_value(0);
		});
		this._toggle_gst_excl_note && this._toggle_gst_excl_note();
	}

	mt_ecom_payload() {
		if (!this.mt || !this._is_modern_trade()) return null;
		return {
			flags: {
				appointment_required: cint(this.mt.appointment.get_value()),
				grn_available: cint(this.mt.grn.get_value()),
				partial_order_allowed: cint(this.mt.partial.get_value()),
				gst_exclusive_buyer: cint(this.mt.gst_excl.get_value()),
			},
			po_number: this.mt.po_number.get_value() || '',
			po_date: this.mt.po_date.get_value() || '',
			delivery_by_date: this.mt.delivery_by.get_value() || '',
			billing_gstin: this.billing_gstin_field.get_value() || '',
			shipping_gstin: this.mt.shipping_gstin.get_value() || '',
			is_freebie_po: cint(this.mt.freebie_po.get_value()),
			sticker_attachments: (this.mt_stickers || []).filter((s) => s.attachment).map((s) => ({
				attachment: s.attachment, file_name: s.file_name || '', remarks: s.remarks || '',
			})),
		};
	}

	_make_item_link_field(parent, fieldname, filterType) {
		let field = frappe.ui.form.make_control({
			df: {
				fieldtype: 'Link',
				options: 'Item',
				fieldname: fieldname
			},
			parent: parent,
			render_input: true,
			only_input: true
		});
		const me = this;
		// main order lines: saleable variants, gated by Customer Type; other tables accept any item
		if (filterType === 'variants') {
			// variants OR bundles (bundle SKUs have an empty variant_of, so a plain filter would drop them)
			field.get_query = () => {
				const ct = me.order_type_field && me.order_type_field.get_value();
				return {
					query: 'alpinos.offline_buyer_api.sellable_item_link_query',
					filters: ct ? { customer_type: ct } : {},
				};
			};
		} else if (filterType === 'nonTemplates') {
			field.get_query = () => ({
				filters: {
					disabled: 0,
					is_sales_item: 1,
					has_variants: 0,
				},
			});
		}
		if (field.$input) {
			field.$input.css('min-width', '90px');
		}
		return field;
	}

	// link fields often commit on `awesomplete-selectcomplete` without a separate `change` event
	_bind_item_link_change(item_field, handler) {
		if (!item_field || !item_field.$input) {
			return;
		}
		const run = () => {
			setTimeout(handler, 200);
		};
		item_field.$input.on('change', run);
		item_field.$input.on('awesomplete-selectcomplete', run);
	}

	add_item_row(data) {
		let idx = this.items.length;
		let row_data = Object.assign(
			{
				item_code: '',
				item_name: '',
				item_image: '',
				qty: 0,
				box: 0,
				mrp: 0,
				gst_percent: 0,
				flat_discount: 0,
				offer: '',
				additional_discount: 0,
				remarks: '',
				amount: 0,
				rate: 0,
				custom_item_tax: 0,
				description: '',
				warehouse: '',
				delivery_date: '',
			},
			data || {}
		);
		this.items.push(row_data);

		let $tbody = this.wrapper.find('.items-table tbody');
		let $row = $(`
			<tr data-idx="${idx}">
				<td class="text-center" style="vertical-align: middle;">${idx + 1}</td>
				<td class="item-image text-center" style="vertical-align: middle;"><img class="item-image-preview" src="" style="max-height: 32px; max-width: 44px; display: none;" /></td>
				<td class="item-sku"></td>
				<td class="item-name"><span class="item-name-text text-muted" style="font-size: 12px;">-</span></td>
				<td class="item-qty"></td>
				<td class="item-box"></td>
				<td class="item-mrp"></td>
				<td class="item-selling-price"></td>
				<td class="item-gst"></td>
				<td class="item-flat-discount"></td>
				<td class="item-offer"></td>
				<td class="item-additional-discount"></td>
				<td class="item-remarks"></td>
				<td class="item-amount text-right font-weight-bold" style="vertical-align: middle;">0.00</td>
				<td class="text-center" style="vertical-align: middle;"><button class="btn btn-xs btn-danger remove-row"><i class="fa fa-trash"></i></button></td>
			</tr>
		`);
		$tbody.append($row);

		let me = this;

		let sku_field = this._make_item_link_field($row.find('.item-sku'), `item_code_${idx}`, 'variants');
		sku_field.$input.on('change', function() {
			setTimeout(() => {
				let val = sku_field.get_value();
				me.items[idx].item_code = val;
				if (val) {
					me.on_item_select(idx, val, $row);
				}
			}, 200);
		});
		// Also listen for awesomplete select
		if (sku_field.$input) {
			sku_field.$input.on('awesomplete-selectcomplete', function() {
				setTimeout(() => {
					let val = sku_field.get_value();
					me.items[idx].item_code = val;
					if (val) {
						me.on_item_select(idx, val, $row);
					}
				}, 200);
			});
		}
		row_data._sku_field = sku_field;

		let qty_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `qty_${idx}` },
			parent: $row.find('.item-qty'),
			render_input: true,
			only_input: true
		});
		qty_field.$input && qty_field.$input.css('width', '44px');
		qty_field.$input.on('change', function() {
			me.items[idx].qty = flt(qty_field.get_value());
			me.calc_box_from_qty(idx, $row);
			// preserve the unit Selling Price — a qty change must not rederive it from MRP and wipe a manual override
			me.calc_row_amount(idx, $row, true);
		});
		row_data._qty_field = qty_field;

		let box_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `box_${idx}` },
			parent: $row.find('.item-box'),
			render_input: true,
			only_input: true
		});
		box_field.$input && box_field.$input.css('width', '44px');
		box_field.$input.on('change', function() {
			// freely editable after the one-time qty conversion; does NOT drive qty back
			me.items[idx].box = flt(box_field.get_value());
		});
		row_data._box_field = box_field;

		let mrp_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Currency', fieldname: `mrp_${idx}`, read_only: 1 },
			parent: $row.find('.item-mrp'),
			render_input: true,
			only_input: true
		});
		mrp_field.$input && mrp_field.$input.css('width', '56px');
		mrp_field.$input && mrp_field.$input.prop('readonly', true);
		row_data._mrp_field = mrp_field;

		let selling_price_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Currency', fieldname: `selling_price_${idx}` },
			parent: $row.find('.item-selling-price'),
			render_input: true,
			only_input: true
		});
		selling_price_field.$input && selling_price_field.$input.css('width', '60px');
		selling_price_field.$input.on('change', function() {
			me.items[idx].custom_selling_price = flt(selling_price_field.get_value());
			me.calc_row_amount(idx, $row, true);
		});
		row_data._selling_price_field = selling_price_field;

		let gst_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `gst_${idx}`, read_only: 1 },
			parent: $row.find('.item-gst'),
			render_input: true,
			only_input: true
		});
		gst_field.$input && gst_field.$input.css('width', '40px');
		gst_field.$input && gst_field.$input.prop('readonly', true);
		if (row_data.gst_percent) gst_field.set_value(row_data.gst_percent);
		row_data._gst_field = gst_field;

		let flat_disc_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `flat_discount_${idx}`, description: '%' },
			parent: $row.find('.item-flat-discount'),
			render_input: true,
			only_input: true
		});
		flat_disc_field.$input && flat_disc_field.$input.css('width', '46px');
		flat_disc_field.$input.on('change', function() {
			me.items[idx].flat_discount = flt(flat_disc_field.get_value());
			me.calc_row_amount(idx, $row);
		});
		row_data._flat_disc_field = flat_disc_field;

		let offer_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `offer_${idx}`, description: '%' },
			parent: $row.find('.item-offer'),
			render_input: true,
			only_input: true
		});
		offer_field.$input && offer_field.$input.css('width', '46px');
		offer_field.$input.on('change', function() {
			me.items[idx].offer = flt(offer_field.get_value());
			me.calc_row_amount(idx, $row);
		});
		row_data._offer_field = offer_field;

		let add_disc_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `additional_discount_${idx}`, description: '%' },
			parent: $row.find('.item-additional-discount'),
			render_input: true,
			only_input: true
		});
		add_disc_field.$input && add_disc_field.$input.css('width', '46px');
		add_disc_field.$input.on('change', function() {
			me.items[idx].additional_discount = flt(add_disc_field.get_value());
			// applies on top of the current Selling Price; must not rederive (and reset) it from MRP
			me.calc_row_amount(idx, $row, true);
		});
		row_data._add_disc_field = add_disc_field;

		// mandatory (server-enforced) when this item's qty is reduced vs the source Quotation
		let remarks_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', fieldname: `remarks_${idx}` },
			parent: $row.find('.item-remarks'),
			render_input: true,
			only_input: true
		});
		remarks_field.$input && remarks_field.$input.css('min-width', '74px');
		remarks_field.$input.on('change', function() {
			me.items[idx].remarks = remarks_field.get_value();
		});
		row_data._remarks_field = remarks_field;

		if (data && data.item_code) {
			sku_field.set_value(data.item_code);
			if (data.qty !== undefined && data.qty !== null) qty_field.set_value(data.qty);
			if (data.box !== undefined && data.box !== null) box_field.set_value(data.box);
			if (data.mrp !== undefined && data.mrp !== null && data.mrp !== '') {
				mrp_field.set_value(data.mrp);
			}
			// custom_selling_price is the source of truth — a stored 0 (e.g. Flat 100% = free) is
			// valid and must NOT fall back to the MRP-based selling_price
			if (data.custom_selling_price !== undefined && data.custom_selling_price !== null) {
				selling_price_field.set_value(flt(data.custom_selling_price));
			} else if (data.selling_price !== undefined && data.selling_price !== null) {
				selling_price_field.set_value(flt(data.selling_price));
			}
			if (data.flat_discount !== undefined && data.flat_discount !== null && data.flat_discount !== '') {
				flat_disc_field.set_value(data.flat_discount);
			}
			if (data.offer !== undefined && data.offer !== null) {
				offer_field.set_value(data.offer);
			}
			if (
				data.additional_discount !== undefined &&
				data.additional_discount !== null &&
				data.additional_discount !== ''
			) {
				add_disc_field.set_value(data.additional_discount);
			}
			if (data.remarks || data.custom_remarks) {
				remarks_field.set_value(data.remarks || data.custom_remarks);
			}
			if (data.item_name) {
				$row.find('.item-name-text').text(data.item_name).removeClass('text-muted');
			}
			if (data.item_image) {
				this._set_row_image($row, data.item_image);
			}
			// recompute from the loaded price fields so a stale stored amount (e.g. an old MRP-based
			// value on a Flat 100% line) is corrected on load instead of painted over
			this.calc_row_amount(idx, $row, true);
			// Multiple MRP: show the saved MRP in the SKU's MRP list, prices as saved
			row_data.item_code = data.item_code;
			this._load_mrp_options(idx, $row, flt(data.mrp) || null, null);
		}
	}

	on_item_select(idx, item_code, $row) {
		let me = this;

		// the same SKU must not appear on more than one line
		const dup = me.items.some((it, i) => i !== idx && it && it.item_code === item_code);
		if (dup) {
			frappe.msgprint({
				title: __('Duplicate SKU'),
				message: __('SKU {0} is already in the item table. Update its quantity on the existing row instead of adding it again.', [item_code]),
				indicator: 'orange',
			});
			me.items[idx].item_code = '';
			if (me.items[idx]._sku_field) me.items[idx]._sku_field.set_value('');
			$row.find('.item-name-text').text('-').addClass('text-muted');
			me._set_row_image($row, '');
			me.items[idx].item_name = '';
			return;
		}

		let customer = this.customer_field.get_value();

		frappe.db.get_value('Item', item_code, ['item_name', 'image', 'custom_gst_percent'], function(r) {
			if (r) {
				if (r.item_name) {
					me.items[idx].item_name = r.item_name;
					$row.find('.item-name-text').text(r.item_name).removeClass('text-muted');
				}
				me.items[idx].item_image = r.image || '';
				me._set_row_image($row, r.image || '');
				me.items[idx].gst_percent = flt(r.custom_gst_percent);
				if (me.items[idx]._gst_field) me.items[idx]._gst_field.set_value(me.items[idx].gst_percent);
				me.calc_row_amount(idx, $row);
			}
		});

		// pricing waterfall: Buyer Master (MRP + margin) -> Customer Item MRP -> Item standard rate
		const apply_obm_pricing = (msg) => {
			me.items[idx].mrp = flt(msg.mrp);
			me.items[idx]._mrp_field.set_value(msg.mrp);
			const m = flt(msg.margin_percent || 0);
			me.items[idx].flat_discount = m;
			me.items[idx]._flat_disc_field.set_value(m > 0 ? m : '');
			me.items[idx].offer = '';
			me.items[idx]._offer_field.set_value('');
			me.items[idx].additional_discount = 0;
			me.items[idx]._add_disc_field.set_value('');

			if (msg.source === 'offline_buyer_items' && msg.rate) {
				me.items[idx].custom_selling_price = flt(msg.rate);
			} else {
				me.items[idx].custom_selling_price = flt(msg.mrp * (1 - m / 100));
			}
			if (me.items[idx]._selling_price_field) {
				me.items[idx]._selling_price_field.set_value(me.items[idx].custom_selling_price);
			}

			me.calc_row_amount(idx, $row);
		};
		const clear_extra_discounts_and_recalc = () => {
			me.items[idx].offer = '';
			me.items[idx]._offer_field.set_value('');
			me.items[idx].additional_discount = 0;
			me.items[idx]._add_disc_field.set_value('');
			me.calc_row_amount(idx, $row);
		};
		const apply_mrp_only = (mrp_val) => {
			const m = flt(mrp_val);
			if (m > 0) {
				me.items[idx].mrp = m;
				me.items[idx]._mrp_field.set_value(m);
			} else {
				me.items[idx].mrp = 0;
				me.items[idx]._mrp_field.set_value('');
			}
			me.items[idx].flat_discount = 0;
			me.items[idx]._flat_disc_field.set_value('');
			clear_extra_discounts_and_recalc();
		};

		const legacy_pricing = () => {
		if (customer) {
			frappe.call({
				method: 'alpinos.sales_order_offline_buyer.get_offline_buyer_item_rate',
				args: { customer: customer, item_code: item_code },
				callback: function(r) {
					const msg = r.message;
					if (msg && (flt(msg.mrp) > 0 || flt(msg.margin_percent) > 0)) {
						apply_obm_pricing(msg);
						return;
					}
					frappe.call({
						method: 'alpinos.sales_order_api.get_customer_item_mrp',
						args: { customer: customer, item_code: item_code },
						callback: function(r2) {
							if (r2.message) {
								apply_mrp_only(r2.message);
								return;
							}
							frappe.db.get_value('Item', item_code, 'valuation_rate', function(ir) {
								apply_mrp_only(ir && ir.valuation_rate);
							});
						},
					});
				},
			});
		} else {
			frappe.db.get_value('Item', item_code, 'valuation_rate', function(ir) {
				apply_mrp_only(ir && ir.valuation_rate);
			});
		}
		};

		// Multiple MRP: a SKU in the Item MRP table takes its MRP only from there, never the
		// Item valuation rate; an SKU not set up yet keeps the pricing above.
		me._load_mrp_options(idx, $row, null, legacy_pricing);

		frappe.call({
			method: 'alpinos.sales_order_api.get_box_conversion_factor',
			args: { item_code: item_code, strict: 1 },
			callback: function(r) {
				if (r.message) {
					me._box_cache[item_code] = r.message;
					if (me.items[idx].qty) {
						me.calc_box_from_qty(idx, $row);
					}
				}
			}
		});
	}

	/** Multiple MRP (FRD 4): the SKU's MRPs from its Item MRP table. `keep_mrp` is the MRP a
	 * saved line already has (edit / duplicate): kept with its prices, never re-fetched. */
	_load_mrp_options(idx, $row, keep_mrp, untracked) {
		const me = this;
		const it = me.items[idx];
		if (!it || !it.item_code) return;
		const item_code = it.item_code;
		frappe.call({
			method: 'alpinos.item_mrp.get_sales_mrp_options',
			args: { item_code: item_code },
			callback: function(r) {
				if (!me.items[idx] || me.items[idx].item_code !== item_code) return;
				const opts = r.message || {};
				me._remove_mrp_select(idx, $row);
				if (!cint(opts.tracked)) {
					me.items[idx]._mrp_options = null;
					if (untracked) untracked();
					return;
				}
				me.items[idx]._mrp_options = opts;
				// a saved draft at an MRP that no longer applies gets the list, so it can be changed
				const stale = keep_mrp && flt(keep_mrp) !== flt(opts.default);
				if (!cint(opts.multiple) && !stale) {
					// one MRP: filled in and locked (the MRP field is read-only)
					if (keep_mrp) return;
					me._price_for_mrp(idx, $row, flt(opts.default));
					return;
				}
				me._render_mrp_select(idx, $row, opts, keep_mrp);
				if (!keep_mrp) {
					me._set_line_mrp(idx, 0);
					me._blank_line_price(idx, $row);
				}
			},
		});
	}

	_remove_mrp_select(idx, $row) {
		$row.find('.item-mrp .mrp-select').remove();
		const f = this.items[idx] && this.items[idx]._mrp_field;
		if (f && f.$wrapper) f.$wrapper.show();
	}

	_render_mrp_select(idx, $row, opts, keep_mrp) {
		const me = this;
		const f = me.items[idx]._mrp_field;
		if (f && f.$wrapper) f.$wrapper.hide();
		const $sel = $('<select class="form-control input-xs mrp-select" title="' + __('MRP from the Item MRP table') + '" style="min-width: 112px; font-size: 12px; padding-left: 4px; padding-right: 4px;"></select>');
		$sel.append(`<option value="">${__('Select')}</option>`);
		const listed = (opts.mrps || []).map((o) => flt(o.mrp));
		(opts.mrps || []).forEach((o) => {
			// Changes(HP) #112: the MRP alone, no stock count in brackets
			$sel.append(`<option value="${flt(o.mrp)}">${format_currency(o.mrp)}</option>`);
		});
		if (keep_mrp && !listed.includes(flt(keep_mrp))) {
			$sel.append(`<option value="${flt(keep_mrp)}">${format_currency(keep_mrp)} (${__('not active')})</option>`);
		}
		if (keep_mrp) $sel.val(String(flt(keep_mrp)));
		$row.find('.item-mrp').append($sel);
		$sel.on('change', function() {
			const v = flt($sel.val());
			if (!v) {
				me._set_line_mrp(idx, 0);
				me._blank_line_price(idx, $row);
				return;
			}
			me._price_for_mrp(idx, $row, v);
		});
	}

	_set_line_mrp(idx, mrp) {
		const it = this.items[idx];
		it.mrp = flt(mrp);
		if (it._mrp_field) it._mrp_field.set_value(it.mrp || '');
	}

	/** FRD 4.1: the Buyer Catalog price of exactly this SKU + MRP; none = blank for entry. */
	_price_for_mrp(idx, $row, mrp) {
		const me = this;
		const it = me.items[idx];
		me._set_line_mrp(idx, mrp);
		const customer = me.customer_field.get_value();
		if (!customer) {
			me._blank_line_price(idx, $row);
			return;
		}
		frappe.call({
			method: 'alpinos.sales_order_offline_buyer.get_offline_buyer_item_rate',
			args: { customer: customer, item_code: it.item_code, mrp: mrp },
			callback: function(r) {
				if (!me.items[idx] || flt(me.items[idx].mrp) !== flt(mrp)) return;
				const msg = r.message;
				if (!msg || msg.rate === null || msg.rate === undefined) {
					me._blank_line_price(idx, $row);
					return;
				}
				const m = flt(msg.margin_percent || 0);
				it.flat_discount = m;
				it._flat_disc_field.set_value(m > 0 ? m : '');
				it.offer = '';
				it._offer_field.set_value('');
				it.additional_discount = 0;
				it._add_disc_field.set_value('');
				it.custom_selling_price = flt(msg.rate);
				if (it._selling_price_field) it._selling_price_field.set_value(it.custom_selling_price);
				me.calc_row_amount(idx, $row, true);
			},
		});
	}

	/** No Buyer Catalog price for this MRP (FRD 4.1 Scenario B). Changes(HP) #113: no error;
	 * Flat Discount stays blank (0%) and the Selling Price is the MRP, which the Buyer Catalog
	 * keeps when the order is submitted. Without an MRP there is nothing to price yet. */
	_blank_line_price(idx, $row) {
		const it = this.items[idx];
		it.flat_discount = 0;
		it._flat_disc_field.set_value('');
		it.offer = '';
		it._offer_field.set_value('');
		it.additional_discount = 0;
		it._add_disc_field.set_value('');
		if (flt(it.mrp) > 0) {
			// selling price = MRP x (1 - 0%) x (1 - 0%)
			this.calc_row_amount(idx, $row, false);
			return;
		}
		it.custom_selling_price = 0;
		if (it._selling_price_field) it._selling_price_field.set_value('');
		this.calc_row_amount(idx, $row, true);
	}

	/** Lines the MRP table rules stop before saving: no MRP chosen. A line with no price takes the MRP. */
	_mrp_line_problems(items) {
		const out = [];
		items.forEach((it) => {
			const opts = it._mrp_options;
			if (!opts) return;
			if (!flt(it.mrp)) {
				out.push(__('Select the MRP for SKU {0}.', [it.item_code]));
				return;
			}
			// Changes(HP) #113: a line left without a price is not an error; it sells at the MRP
			// with 0% Flat Discount (the other MRP rules above still apply)
			const sp = flt((it._selling_price_field && it._selling_price_field.get_value()) || it.custom_selling_price);
			if (!sp && flt(it.flat_discount) !== 100) {
				it.flat_discount = 0;
				it.custom_selling_price = flt(it.mrp, 2);
				if (it._selling_price_field) it._selling_price_field.set_value(it.custom_selling_price);
			}
		});
		return out;
	}

	// mode comes from the Alpino Customer Type (Round Up / Round Down), unless the Buyer Master excludes it
	_round_box(qty, factor) {
		let cf = flt(factor);
		if (!cf) return 0;
		let raw = flt(qty) / cf;
		let mode = this._box_round_mode || 'decimal';
		if (mode === 'up') return Math.ceil(raw);
		if (mode === 'down') return Math.floor(raw);
		return flt(raw, 2);
	}

	_refresh_box_round_mode() {
		let me = this;
		let customer = this.customer_field ? this.customer_field.get_value() : '';
		let site = this.site_name_field ? this.site_name_field.get_value() : '';
		let ctype = this.order_type_field ? this.order_type_field.get_value() : '';
		if (!customer && !ctype && !site) { me._box_round_mode = 'decimal'; return; }
		frappe.call({
			method: 'alpinos.sales_order_api.get_box_rounding_mode',
			args: { customer: customer || '', site_name: site || '', customer_type: ctype || '' },
			callback: function(r) { me._box_round_mode = r.message || 'decimal'; }
		});
	}

	calc_box_from_qty(idx, $row) {
		// one-time fill; once set the box is freely editable and does NOT drive qty back
		let item = this.items[idx];
		let cf = this._box_cache[item.item_code];
		if (cf) {
			item.box = this._round_box(item.qty, cf);
			item._box_field.set_value(item.box);
		}
	}

	calc_qty_from_box(idx, $row) {
		let item = this.items[idx];
		let cf = this._box_cache[item.item_code];
		if (cf) {
			item.box = Math.ceil(flt(item.box));
			item.qty = flt(item.box * cf, 2);
			item._box_field.set_value(item.box);
			item._qty_field.set_value(item.qty);
		}
	}

	// freebies / scheme / additional units: one-time box auto-fill, fetching the conversion factor
	// on demand; after that the box is freely editable and does NOT drive qty back
	_sample_autofill_box(rows, idx) {
		let row = rows[idx];
		if (!row || !row.item_code) return;
		let me = this;
		let apply = function(cf) {
			if (!cf) return;
			row.box = me._round_box(row.qty, cf);
			if (row._box_field) row._box_field.set_value(row.box);
		};
		let cf = this._box_cache[row.item_code];
		if (cf) { apply(cf); return; }
		frappe.call({
			method: 'alpinos.sales_order_api.get_box_conversion_factor',
			args: { item_code: row.item_code, strict: 1 },
			callback: function(r) { if (r.message) { me._box_cache[row.item_code] = r.message; apply(r.message); } }
		});
	}

	calc_row_amount(idx, $row, selling_price_edited) {
		let item = this.items[idx];
		let qty = flt(item.qty);
		const gst_pct = flt(item.gst_percent);

		let selling_price = flt(item.custom_selling_price);

		if (!selling_price_edited) {
			// unit price after flat and offer discounts
			const unit_mrp = flt(item.mrp);
			const flat_disc = flt(item.flat_discount);
			const offer = flt(item.offer);
			selling_price = unit_mrp * (1 - flat_disc / 100) * (1 - offer / 100);
			item.custom_selling_price = flt(selling_price, 2);
			if (item._selling_price_field) {
				item._selling_price_field.set_value(item.custom_selling_price);
			}
		}

		const gross_incl = selling_price * qty;
		const additional_disc_amt = gross_incl * flt(item.additional_discount) / 100;
		const final_incl = Math.max(gross_incl - additional_disc_amt, 0);

		const div = 1 + (gst_pct / 100);
		const taxable = div > 0 ? (final_incl / div) : final_incl;
		const gst_amt = Math.max(final_incl - taxable, 0);

		item.taxable_amount = flt(taxable, 2);
		item.custom_item_tax = flt(gst_amt, 2);
		item.amount = flt(final_incl, 2); // UI shows incl-GST line total
		item.rate = qty ? flt(item.taxable_amount / qty, 2) : 0; // net rate (excl GST)

		$row.find('.item-amount').text(format_currency(item.amount));
		this.calc_totals();
	}

	_set_row_image($row, image_url) {
		const $img = $row.find('.item-image-preview');
		if (image_url) {
			$img.attr('src', image_url).show();
		} else {
			$img.hide();
		}
	}

	calc_totals() {
		let total_qty = 0, total_taxable = 0, total_gst = 0, total_incl = 0;
		this.items.forEach(item => {
			total_qty += flt(item.qty);
			total_taxable += flt(item.taxable_amount);
			total_gst += flt(item.custom_item_tax);
			total_incl += flt(item.amount);
		});

		let cash_disc_pct = flt(this.cash_discount_field ? this.cash_discount_field.get_value() : 0);
		let cash_disc_amt = total_incl * cash_disc_pct / 100;
		let grand_total = total_incl - cash_disc_amt;

		this.wrapper.find('.total-qty').text(total_qty);
		this.wrapper.find('.total-amount').text(format_currency(total_taxable));
		this.wrapper.find('.gst-amount').text(format_currency(total_gst));
		this.wrapper.find('.total-incl-gst').text(format_currency(total_incl));
		this.wrapper.find('.cash-disc-amount').text(format_currency(cash_disc_amt));
		this.wrapper.find('.grand-total').text(format_currency(grand_total));
	}

	make_other_details() {
		let section = this.wrapper.find('.other-details-section');

		this.cash_discount_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Percent', label: 'Cash Discount (%)', fieldname: 'cash_discount', default: 0 },
			parent: section.find('.field-cash-discount'),
			render_input: true
		});
		this.cash_discount_field.$input.on('change', () => this.calc_totals());

		this.additional_units_damage_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Check', label: 'Additional Units - Damage', fieldname: 'additional_units_damage' },
			parent: section.find('.field-additional-units-damage'),
			render_input: true
		});
		this.additional_units_damage_field.$input.on('change', () => {
			let checked = this.additional_units_damage_field.get_value();
			this.wrapper.find('.additional-units-section').toggle(!!checked);
		});
	}

	make_totals() {
		// Already rendered in template
	}

	make_actions() {
		let me = this;

		this.page.set_primary_action('Create Sales Order', function() {
			me.create_sales_order();
		}, 'fa fa-check');

		this.page.set_secondary_action('Clear', function() {
			me.clear_form();
		});

		this.page.add_inner_button(__('Sales Order List'), function() {
			frappe.set_route('sales-order-entry-list');
		});
	}

	bind_events() {
		let me = this;

		this.wrapper.find('.btn-add-row').on('click', function() {
			me.add_item_row();
		});

		this.wrapper.on('click', '.order-row', function () {
			const name = $(this).data('name');
			if (!name) return;
			frappe.set_route('sales-order-entry-view', name);
		});

		this.wrapper.on('click', '.remove-row', function() {
			let idx = $(this).closest('tr').data('idx');
			me.items.splice(idx, 1);
			me.redraw_items_table();
		});

		this.wrapper.find('.btn-add-freebie').on('click', function() {
			me.add_freebie_row();
		});

		this.wrapper.on('click', '.remove-freebie', function() {
			let idx = $(this).closest('tr').data('idx');
			me.freebies.splice(idx, 1);
			me.redraw_freebies_table();
		});

		this.wrapper.find('.btn-add-scheme').on('click', function() {
			me.add_scheme_row();
		});

		this.wrapper.on('click', '.remove-scheme', function() {
			let idx = $(this).closest('tr').data('idx');
			me.scheme_items.splice(idx, 1);
			me.redraw_scheme_table();
		});

		this.wrapper.find('.btn-add-additional-units').on('click', function() {
			me.add_additional_units_row();
		});

		this.wrapper.on('click', '.remove-additional-unit', function() {
			let idx = $(this).closest('tr').data('idx');
			me.additional_units_items.splice(idx, 1);
			me.redraw_additional_units_table();
		});
	}

	add_freebie_row(data) {
		let idx = this.freebies.length;
		let row_data = data || { item_code: '', item_name: '', qty: 0, remarks: '' };
		this.freebies.push(row_data);

		let $tbody = this.wrapper.find('.freebies-table tbody');
		let $row = $(`
			<tr data-idx="${idx}">
				<td class="freebie-item"></td>
				<td class="freebie-name"><span class="text-muted">-</span></td>
				<td class="freebie-qty"></td>
				<td class="freebie-box"></td>
				<td class="freebie-remarks"></td>
				<td class="text-center"><button class="btn btn-xs btn-danger remove-freebie"><i class="fa fa-trash"></i></button></td>
			</tr>
		`);
		$tbody.append($row);
		let me = this;

		let item_field = this._make_item_link_field($row.find('.freebie-item'), `freebie_item_${idx}`, 'nonTemplates');

		this._bind_item_link_change(item_field, function() {
			let val = item_field.get_value();
			if (!val) {
				me.freebies[idx].item_code = '';
				me.freebies[idx].item_name = '';
				$row.find('.freebie-name span').text('-').addClass('text-muted');
				return;
			}
			// freebies can only be given for items already in the order Items table — EXCEPT
			// Marketing Material items, which are standalone giveaways
			frappe.db.get_value('Item', val, ['item_name', 'item_group'], function (r) {
				const info = r || {};
				const isMarketing = info.item_group === 'Marketing Material';
				if (!isMarketing && !me.items.some(it => it.item_code === val)) {
					frappe.msgprint({
						title: __('Not an ordered item'),
						message: __('Marketing Freebie {0} is not in the Items table. Add it to the order items first.', [val.bold()]),
						indicator: 'orange'
					});
					item_field.set_value('');
					me.freebies[idx].item_code = '';
					me.freebies[idx].item_name = '';
					me.freebies[idx].item_group = '';
					$row.find('.freebie-name span').text('-').addClass('text-muted');
					return;
				}
				me.freebies[idx].item_code = val;
				me.freebies[idx].item_name = info.item_name || '';
				me.freebies[idx].item_group = info.item_group || '';
				$row.find('.freebie-name span').text(info.item_name || '-').removeClass('text-muted');
			});
		});

		let qty_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `freebie_qty_${idx}` },
			parent: $row.find('.freebie-qty'),
			render_input: true,
			only_input: true
		});
		qty_field.$input && qty_field.$input.css('width', '70px');
		qty_field.$input.on('change', function() {
			me.freebies[idx].qty = flt(qty_field.get_value());
			me._sample_autofill_box(me.freebies, idx);
		});

		let box_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `freebie_box_${idx}` },
			parent: $row.find('.freebie-box'),
			render_input: true,
			only_input: true
		});
		box_field.$input && box_field.$input.css('width', '60px');
		box_field.$input.on('change', function() { me.freebies[idx].box = flt(box_field.get_value()); });
		row_data._box_field = box_field;

		let remarks_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', fieldname: `freebie_remarks_${idx}` },
			parent: $row.find('.freebie-remarks'),
			render_input: true,
			only_input: true
		});
		remarks_field.$input.on('change', function() { me.freebies[idx].remarks = remarks_field.get_value(); });

		if (data && data.item_code) {
			item_field.set_value(data.item_code);
			if (data.qty) qty_field.set_value(data.qty);
			if (data.box) box_field.set_value(data.box);
			if (data.remarks) remarks_field.set_value(data.remarks);
			if (data.item_name) {
				$row.find('.freebie-name span').text(data.item_name).removeClass('text-muted');
			} else {
				frappe.db.get_value('Item', data.item_code, 'item_name', function (r) {
					const nm = r && r.item_name;
					if (nm) {
						me.freebies[idx].item_name = nm;
						$row.find('.freebie-name span').text(nm).removeClass('text-muted');
					}
				});
			}
		}
	}

	add_scheme_row(data) {
		let idx = this.scheme_items.length;
		let row_data = data || { item_code: '', item_name: '', qty: 0, scheme: '' };
		this.scheme_items.push(row_data);

		let $tbody = this.wrapper.find('.scheme-table tbody');
		let $row = $(`
			<tr data-idx="${idx}">
				<td class="scheme-item"></td>
				<td class="scheme-name"><span class="text-muted">-</span></td>
				<td class="scheme-qty"></td>
				<td class="scheme-box"></td>
				<td class="scheme-scheme"></td>
				<td class="text-center"><button class="btn btn-xs btn-danger remove-scheme"><i class="fa fa-trash"></i></button></td>
			</tr>
		`);
		$tbody.append($row);
		let me = this;

		let item_field = this._make_item_link_field($row.find('.scheme-item'), `scheme_item_${idx}`, 'nonTemplates');

		this._bind_item_link_change(item_field, function() {
			let val = item_field.get_value();
			me.scheme_items[idx].item_code = val || '';
			if (!val) {
				me.scheme_items[idx].item_name = '';
				$row.find('.scheme-name span').text('-').addClass('text-muted');
				return;
			}
			frappe.db.get_value('Item', val, 'item_name', function (r) {
				let nm = r && r.item_name;
				if (nm) {
					me.scheme_items[idx].item_name = nm;
					$row.find('.scheme-name span').text(nm).removeClass('text-muted');
				}
			});
		});

		let qty_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `scheme_qty_${idx}` },
			parent: $row.find('.scheme-qty'),
			render_input: true,
			only_input: true
		});
		qty_field.$input && qty_field.$input.css('width', '70px');
		qty_field.$input.on('change', function() {
			me.scheme_items[idx].qty = flt(qty_field.get_value());
			me._sample_autofill_box(me.scheme_items, idx);
		});

		let box_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `scheme_box_${idx}` },
			parent: $row.find('.scheme-box'),
			render_input: true,
			only_input: true
		});
		box_field.$input && box_field.$input.css('width', '60px');
		box_field.$input.on('change', function() { me.scheme_items[idx].box = flt(box_field.get_value()); });
		row_data._box_field = box_field;

		let scheme_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', fieldname: `scheme_val_${idx}` },
			parent: $row.find('.scheme-scheme'),
			render_input: true,
			only_input: true
		});
		scheme_field.$input.on('change', function() { me.scheme_items[idx].scheme = scheme_field.get_value(); });

		if (data && data.item_code) {
			item_field.set_value(data.item_code);
			if (data.qty) qty_field.set_value(data.qty);
			if (data.box) box_field.set_value(data.box);
			if (data.scheme) scheme_field.set_value(data.scheme);
			if (data.item_name) {
				$row.find('.scheme-name span').text(data.item_name).removeClass('text-muted');
			} else {
				frappe.db.get_value('Item', data.item_code, 'item_name', function (r) {
					const nm = r && r.item_name;
					if (nm) {
						me.scheme_items[idx].item_name = nm;
						$row.find('.scheme-name span').text(nm).removeClass('text-muted');
					}
				});
			}
		}
	}

	add_additional_units_row(data) {
		let idx = this.additional_units_items.length;
		let row_data = Object.assign(
			{
				item_code: '',
				item_name: '',
				qty: 0,
				previous_order_id: '',
				remarks: ''
			},
			data || {}
		);
		this.additional_units_items.push(row_data);

		let $tbody = this.wrapper.find('.additional-units-table tbody');
		let $row = $(`
			<tr data-idx="${idx}">
				<td class="au-item"></td>
				<td class="au-name"><span class="text-muted">-</span></td>
				<td class="au-qty"></td>
				<td class="au-box"></td>
				<td class="au-prev-order"></td>
				<td class="au-remarks"></td>
				<td class="text-center"><button class="btn btn-xs btn-danger remove-additional-unit"><i class="fa fa-trash"></i></button></td>
			</tr>
		`);
		$tbody.append($row);
		let me = this;

		let item_field = this._make_item_link_field($row.find('.au-item'), `au_item_${idx}`, 'variants');

		this._bind_item_link_change(item_field, function() {
			let val = item_field.get_value();
			me.additional_units_items[idx].item_code = val || '';
			if (!val) {
				me.additional_units_items[idx].item_name = '';
				$row.find('.au-name span').text('-').addClass('text-muted');
				return;
			}
			frappe.db.get_value('Item', val, 'item_name', function (r) {
				let nm = r && r.item_name;
				if (nm) {
					me.additional_units_items[idx].item_name = nm;
					$row.find('.au-name span').text(nm).removeClass('text-muted');
				}
			});
		});

		let qty_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `au_qty_${idx}` },
			parent: $row.find('.au-qty'),
			render_input: true,
			only_input: true
		});
		qty_field.$input && qty_field.$input.css('width', '70px');
		qty_field.$input.on('change', function() {
			me.additional_units_items[idx].qty = flt(qty_field.get_value());
			me._sample_autofill_box(me.additional_units_items, idx);
		});

		let box_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Float', fieldname: `au_box_${idx}` },
			parent: $row.find('.au-box'),
			render_input: true,
			only_input: true
		});
		box_field.$input && box_field.$input.css('width', '60px');
		box_field.$input.on('change', function() { me.additional_units_items[idx].box = flt(box_field.get_value()); });
		row_data._box_field = box_field;

		let prev_order_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Data', fieldname: `au_prev_order_${idx}` },
			parent: $row.find('.au-prev-order'),
			render_input: true,
			only_input: true
		});
		prev_order_field.$input.on('change', function() { me.additional_units_items[idx].previous_order_id = prev_order_field.get_value(); });

		let remarks_field = frappe.ui.form.make_control({
			df: { fieldtype: 'Small Text', fieldname: `au_remarks_${idx}`, label: 'Remark' },
			parent: $row.find('.au-remarks'),
			render_input: true
		});
		if (remarks_field.$input) remarks_field.$input.css('min-width', '120px');
		remarks_field.$input.on('change', function() { me.additional_units_items[idx].remarks = remarks_field.get_value(); });

		if (data && data.item_code) {
			item_field.set_value(data.item_code);
			if (data.qty) qty_field.set_value(data.qty);
			if (data.box) box_field.set_value(data.box);
			if (data.previous_order_id) prev_order_field.set_value(data.previous_order_id);
			if (data.remarks) remarks_field.set_value(data.remarks);
			if (data.item_name) {
				$row.find('.au-name span').text(data.item_name).removeClass('text-muted');
			} else {
				frappe.db.get_value('Item', data.item_code, 'item_name', function (r) {
					const nm = r && r.item_name;
					if (nm) {
						me.additional_units_items[idx].item_name = nm;
						$row.find('.au-name span').text(nm).removeClass('text-muted');
					}
				});
			}
		}
	}

	redraw_items_table() {
		this.wrapper.find('.items-table tbody').empty();
		let old_items = this.items.slice();
		this.items = [];
		old_items.forEach(item => this.add_item_row(item));
		this.calc_totals();
	}

	redraw_freebies_table() {
		this.wrapper.find('.freebies-table tbody').empty();
		let old = this.freebies.slice();
		this.freebies = [];
		old.forEach(f => this.add_freebie_row(f));
	}

	redraw_scheme_table() {
		this.wrapper.find('.scheme-table tbody').empty();
		let old = this.scheme_items.slice();
		this.scheme_items = [];
		old.forEach(s => this.add_scheme_row(s));
	}

	redraw_additional_units_table() {
		this.wrapper.find('.additional-units-table tbody').empty();
		let old = this.additional_units_items.slice();
		this.additional_units_items = [];
		old.forEach(s => this.add_additional_units_row(s));
	}

	_sync_other_detail_rows_from_ui() {
		const w = this.wrapper;
		w.find('.freebies-table tbody tr').each((i, tr) => {
			const row = this.freebies[i];
			if (!row) return;
			row.item_code = ($(tr).find('.freebie-item input').val() || '').trim();
			row.qty = flt($(tr).find('.freebie-qty input').val());
			row.remarks = ($(tr).find('.freebie-remarks input').val() || '').trim();
		});
		w.find('.scheme-table tbody tr').each((i, tr) => {
			const row = this.scheme_items[i];
			if (!row) return;
			row.item_code = ($(tr).find('.scheme-item input').val() || '').trim();
			row.qty = flt($(tr).find('.scheme-qty input').val());
			row.scheme = ($(tr).find('.scheme-scheme input').val() || '').trim();
		});
		w.find('.additional-units-table tbody tr').each((i, tr) => {
			const row = this.additional_units_items[i];
			if (!row) return;
			row.item_code = ($(tr).find('.au-item input').val() || '').trim();
			row.qty = flt($(tr).find('.au-qty input').val());
			row.previous_order_id = ($(tr).find('.au-prev-order input').val() || '').trim();
			row.remarks = ($(tr).find('.au-remarks textarea, .au-remarks input').val() || '').trim();
		});
	}

	/** Changes(HP) #72: a Sales Officer does not see PO & Dispatch, only the Dispatch Date.
	 * Changes(HP) #73: the Billing / Shipping Address fields get a clear button that empties
	 * the field and opens its list straight away. */
	_officer_layout() {
		if (!this._officer) return;
		const header = this.wrapper.find('.so-header');
		header.find('.so-po-dispatch-title').text(__('Dispatch'));
		['.field-customer-po', '.field-po-expiry', '.field-po-pdf-no', '.field-delivery-date', '.field-rl-no-invoice']
			.forEach((sel) => header.find(sel).hide());
		[this.billing_address_field, this.shipping_address_field].forEach((field) => {
			if (!field || !field.$input) return;
			const $wrap = field.$input.parent();
			$wrap.css('position', 'relative');
			field.$input.css('padding-right', '28px');
			$(`<button type="button" class="btn btn-link btn-xs so-address-clear" title="${__('Clear and choose another address')}"
					style="position:absolute; right:4px; top:50%; transform:translateY(-50%); padding:0 6px; font-size:16px; line-height:1; color: var(--text-muted);">&times;</button>`)
				.appendTo($wrap)
				.on('click', (e) => {
					e.preventDefault();
					field.set_value('');
					field.$input.val('').trigger('input').focus();
					if (field.awesomplete) {
						field.awesomplete.evaluate && field.awesomplete.evaluate();
						field.awesomplete.open && field.awesomplete.open();
					}
				});
		});
	}

	create_sales_order() {
		let me = this;
		let customer = this.customer_field.get_value();
		let order_type = this.order_type_field.get_value();
		// Changes(HP) #72: a Sales Officer does not see Delivery Date; it follows the Dispatch Date
		let delivery_date = this.delivery_date_field.get_value()
			|| (this._officer ? this.dispatch_date_field.get_value() : '');
		let billing_address = me._get_actual_address(this.billing_address_field);
		let shipping_address = me._get_actual_address(this.shipping_address_field);

		if (!customer) return frappe.throw('Please select a Customer');
		if (!order_type) return frappe.throw('Please select Customer Type');

		// captures latest values even if the user clicks create immediately after an awesomplete select
		this._sync_other_detail_rows_from_ui();

		// every row with an item needs a quantity above 0; an item row at 0 used to be dropped
		// without a word, and a freebie / scheme / additional unit row saved at 0 (Changes(HP) #93)
		const zero_qty = [];
		const check_qty = (rows, label) => rows.forEach((r, i) => {
			if (r.item_code && !(flt(r.qty) > 0)) {
				zero_qty.push(__('{0} row #{1}: {2}', [label, i + 1, frappe.utils.escape_html(r.item_code).bold()]));
			}
		});
		check_qty(this.items, __('Sales Order Items'));
		check_qty(this.freebies, __('Marketing Freebies'));
		check_qty(this.scheme_items, __('Scheme Items'));
		if (me.additional_units_damage_field.get_value()) {
			check_qty(this.additional_units_items, __('Additional Units Items'));
		}
		if (zero_qty.length) {
			return frappe.throw({
				title: __('Item Quantity Must Be Greater Than 0'),
				message: __('Quantity must be greater than 0:') + '<br>' + zero_qty.join('<br>'),
			});
		}

		let valid_items = this.items.filter(i => i.item_code && flt(i.qty) > 0);
		if (!valid_items.length) return frappe.throw('Please add at least one item');
		const mrp_problems = this._mrp_line_problems(valid_items);
		if (mrp_problems.length) {
			return frappe.throw({ title: __('MRP'), message: mrp_problems.join('<br>') });
		}

		let items = valid_items.map(item => ({
			item_code: item.item_code,
			qty: item.qty,
			rate: item.rate || 0,
			delivery_date: item.delivery_date || delivery_date,
			description: item.description || '',
			warehouse: item.warehouse || '',
			custom_box: item.box,
			custom_customer_mrp: item.mrp,
			// send the entered Selling Price so a direct edit persists — without it the server
			// recomputes it from MRP minus discounts and drops the typed value; read the live
			// input in case the change event hasn't fired yet
			custom_selling_price: flt((item._selling_price_field && item._selling_price_field.get_value()) || item.custom_selling_price || 0),
			custom_gst_percent: flt(item.gst_percent),
			custom_flat_discount: item.flat_discount,
			buyer_margin_percent: item.buyer_margin_percent || item.custom_buyer_margin_percent || 0,
			custom_offer: item.offer,
			custom_additional_discount: item.additional_discount,
			custom_item_tax: flt(item.custom_item_tax),
			// live input, since the change event may not have fired if the user saves straight after typing
			custom_remarks: (item._remarks_field && item._remarks_field.get_value()) || item.remarks || ''
		}));

		let freebies = this.freebies.filter(f => f.item_code).map(f => ({
			item_code: f.item_code,
			item_name: f.item_name || '',
			qty: f.qty,
			box: flt(f.box),
			remarks: f.remarks || '',
			item_group: f.item_group || ''
		}));

		// freebies must reference ordered items (a row can go stale if its item was later removed);
		// mirrors the server-side validate hook — EXCEPT Marketing Material items, exempt from the rule
		let ordered_codes = new Set(valid_items.map(i => i.item_code));
		let stale_freebie = freebies.find(f => !ordered_codes.has(f.item_code) && f.item_group !== 'Marketing Material');
		if (stale_freebie) {
			return frappe.throw(__('Marketing Freebie {0} is not in the Items table. Add it to the order items or remove the freebie row.', [stale_freebie.item_code.bold()]));
		}
		let order_qty_by_code = {};
		valid_items.forEach(i => {
			order_qty_by_code[i.item_code] = (order_qty_by_code[i.item_code] || 0) + flt(i.qty);
		});
		// the whole-box qty-multiple rule is enforced SERVER-SIDE only (validate_so_freebies_and_box_multiples,
		// which resolves Box Conversion Exclusion at save time) — the old client check relied on a cached box
		// mode that went stale when EDITING an existing order, producing false "must be a multiple" errors
		void order_qty_by_code;

		let scheme_items = this.scheme_items.filter(s => s.item_code).map(s => ({
			item_code: s.item_code,
			item_name: s.item_name || '',
			qty: s.qty,
			box: flt(s.box),
			scheme: s.scheme || ''
		}));

		let additional_units_items = this.additional_units_items.filter(s => s.item_code).map(s => ({
			item_code: s.item_code,
			item_name: s.item_name || '',
			qty: s.qty,
			box: flt(s.box),
			previous_order_id: s.previous_order_id || '',
			remarks: s.remarks || ''
		}));

		const is_edit = !!me.editing_so;
		let args = {
			customer: customer,
			order_type: order_type,
			company: (me.company_field && me.company_field.get_value()) || me.default_company || me._get_default_company(),
			delivery_date: delivery_date,
			po_no: me.customer_po_field ? me.customer_po_field.get_value() : '',
			po_expiry_date: me.po_expiry_field ? me.po_expiry_field.get_value() : '',
			po_no_for_pdf: me.po_pdf_no_field ? me.po_pdf_no_field.get_value() : '',
			rl_no_invoice: me.rl_no_invoice_field ? cint(me.rl_no_invoice_field.get_value()) : 0,
			only_invoice: me.only_invoice_field ? cint(me.only_invoice_field.get_value()) : 0,
			site_name: me.site_name_field ? me.site_name_field.get_value() : '',
			from_quotation: me._from_quotation || '',
			dispatch_date: me.dispatch_date_field ? me.dispatch_date_field.get_value() : '',
			billing_address: billing_address,
			shipping_address: shipping_address,
			taxes_and_charges: me.tax_template_field ? me.tax_template_field.get_value() : '',
			// for every buyer; server refines it site-wise on save
			billing_gstin: me.billing_gstin_field ? (me.billing_gstin_field.get_value() || '') : '',
			items: items,
			cash_discount: flt(me.cash_discount_field.get_value()),
			freebies: freebies,
			scheme_items: scheme_items,
			additional_units_items: additional_units_items,
			additional_units_damage: me.additional_units_damage_field.get_value() ? 1 : 0
		};
		if (is_edit) {
			args.name = me.editing_so;
		} else {
			args.submit_now = 0;
		}
		// Modern Trade offline orders carry the e-com extra fields (channel stays Offline)
		const mt_payload = me.mt_ecom_payload();
		if (mt_payload) args.ecom_fields = JSON.stringify(mt_payload);

		const send = (reason) => {
			if (reason) args.change_reason = reason;
			// Changes(HP) #127: a second click while the first save is still running sends nothing
			if (me._saving) return;
			me._saving = true;
			frappe.call({
				method: is_edit ? 'alpinos.sales_order_api.update_sales_order' : 'alpinos.sales_order_api.create_sales_order',
				args: args,
				freeze: true,
				freeze_message: is_edit ? 'Updating Sales Order...' : 'Creating Sales Order...',
				always: function() { me._saving = false; },
				error: function(r) {
					// the server found a commercial change without a reason: ask and send again
					const msg = JSON.stringify((r && r._server_messages) || '');
					if (!reason && me._from_quotation && msg.indexOf('Reason for Change') !== -1) {
						me._ask_change_reason(send);
					}
				},
				callback: done,
			});
		};
		const changed = me._from_quotation && me._commercial_snapshot && me._commercial_state() !== me._commercial_snapshot;
		if (changed) me._ask_change_reason(send);
		else send(null);

		function done(r) {
				if (r.message && r.message.name) {
					// Changes(HP) #117: the view's button is "Submit Order" for an Only Invoice order
					const submit_label = me.only_invoice_field && cint(me.only_invoice_field.get_value())
						? 'Submit Order' : 'Send for Warehouse Approval';
					frappe.show_alert({
						message: is_edit
							? `Sales Order <b>${r.message.name}</b> updated.`
							: `Sales Order <b>${r.message.name}</b> saved as Draft. Review it, then click "${submit_label}".`,
						indicator: 'green'
					}, 6);
					frappe.set_route('sales-order-entry-view', r.message.name);
				}
		}
	}

	/** The commercial values of the lines and the cash discount, for the Reason for Change rule. */
	_commercial_state() {
		const rows = (this.items || []).filter((it) => it.item_code).map((it) => [
			it.item_code, flt(it.qty), flt(it.custom_selling_price, 2), flt(it.flat_discount, 2),
			flt(it.offer, 2), flt(it.additional_discount, 2),
		]);
		rows.sort((a, b) => (a[0] > b[0] ? 1 : a[0] < b[0] ? -1 : a[1] - b[1]));
		return JSON.stringify([rows, flt(this.cash_discount_field && this.cash_discount_field.get_value(), 2)]);
	}

	_ask_change_reason(send) {
		frappe.prompt(
			[{ fieldtype: 'Small Text', fieldname: 'reason', label: __('Reason for Change'), reqd: 1 }],
			(v) => send(v.reason),
			__('This order differs from its Quotation'),
			__('Save')
		);
	}

	load_recent_orders() {
		let me = this;
		frappe.call({
			method: 'frappe.client.get_list',
			args: {
				doctype: 'Sales Order',
				fields: ['name', 'customer', 'customer_name', 'order_type', 'grand_total', 'status', 'transaction_date', 'delivery_date'],
				order_by: 'creation desc',
				limit_page_length: 20
			},
			callback: function(r) {
				if (r.message) {
					me.render_orders_list(r.message);
				}
			}
		});
	}

	render_orders_list(orders) {
		let $container = this.wrapper.find('.recent-orders-list');
		$container.empty();

		if (!orders || !orders.length) {
			$container.html('<p class="text-muted text-center">No sales orders yet</p>');
			return;
		}

		let status_colors = {
			'Draft': 'orange',
			'To Deliver and Bill': 'blue',
			'To Bill': 'blue',
			'To Deliver': 'blue',
			'Completed': 'green',
			'Cancelled': 'red',
			'Closed': 'grey',
			'On Hold': 'orange',
			'Overdue': 'red'
		};

		let rows = orders.map(o => {
			let color = status_colors[o.status] || 'grey';
			const nm = frappe.utils.escape_html(o.name || '');
			return `
				<tr class="order-row" data-name="${nm}" style="cursor: pointer;">
					<td><span class="text-primary" style="font-weight: 500;">${nm}</span></td>
					<td>${frappe.utils.escape_html(o.customer_name || o.customer || '')}</td>
					<td>${frappe.utils.escape_html(o.order_type || '-')}</td>
					<td>${frappe.datetime.str_to_user(o.transaction_date)}</td>
					<td>${o.delivery_date ? frappe.datetime.str_to_user(o.delivery_date) : '-'}</td>
					<td class="text-right">${format_currency(o.grand_total)}</td>
					<td><span class="indicator-pill ${color}">${frappe.utils.escape_html(o.status || '')}</span></td>
				</tr>
			`;
		}).join('');

		$container.html(`
			<div class="alp-scroll">
				<table class="table table-hover" style="font-size: 13px;">
					<thead>
						<tr>
							<th>Order #</th>
							<th>Customer</th>
							<th>Type</th>
							<th>Date</th>
							<th>Delivery</th>
							<th class="text-right">Grand Total</th>
							<th>Status</th>
						</tr>
					</thead>
					<tbody>${rows}</tbody>
				</table>
			</div>
		`);
	}

	clear_form() {
		let me = this;
		// leave edit mode: back to a fresh "create" form
		this.editing_so = null;
		this.page.set_title(__('Alpino Sales Order Entry'));
		this.page.set_primary_action(__('Create Sales Order'), () => me.create_sales_order(), 'fa fa-check');

		this.customer_field.set_value('');
		this.order_type_field.set_value('');
		this.delivery_date_field.set_value('');
		this.dispatch_date_field && this.dispatch_date_field.set_value('');
		this.customer_po_field && this.customer_po_field.set_value('');
		this.po_expiry_field && this.po_expiry_field.set_value('');
		this.po_pdf_no_field && this.po_pdf_no_field.set_value('');
		this.rl_no_invoice_field && this.rl_no_invoice_field.set_value(0);
		this.only_invoice_field && this.only_invoice_field.set_value(0);
		this._site_name_manual = false;
		this._obm_site_name = '';
		this.site_name_field && this.site_name_field.set_value('');
		this.billing_address_field && this.billing_address_field.set_value('');
		this.shipping_address_field && this.shipping_address_field.set_value('');
		this.tax_template_field && this.tax_template_field.set_value('');
		// Billing GST No. was moved out of this.mt into its own field, so the mt sweep
		// below no longer reaches it — clear it explicitly or it survives the reset.
		this.billing_gstin_field && this.billing_gstin_field.set_value('');
		this.cash_discount_field && this.cash_discount_field.set_value(0);
		this.created_by_field && this.created_by_field.set_value(frappe.session.user_fullname || frappe.session.user);
		this.additional_units_damage_field && this.additional_units_damage_field.set_value(0);
		this.wrapper.find('.additional-units-section').toggle(false);
		this._mt_saved = null;
		this._gstin_locked = false;
		if (this.mt) {
			Object.values(this.mt).forEach((f) => f && f.set_value(''));
		}
		this.toggle_mt_ecom();
		this.items = [];
		this.freebies = [];
		this.scheme_items = [];
		this.additional_units_items = [];
		this.wrapper.find('.items-table tbody').empty();
		this.wrapper.find('.freebies-table tbody').empty();
		this.wrapper.find('.scheme-table tbody').empty();
		this.wrapper.find('.additional-units-table tbody').empty();
		this.add_item_row();
		this.calc_totals();
		// re-apply the 2pm-cutoff default dispatch date for a fresh order
		frappe.call({
			method: 'alpinos.dispatch_date_utils.get_default_dispatch_date',
			callback: function(r) {
				if (r.message && me.dispatch_date_field && !me.dispatch_date_field.get_value()) {
					me.dispatch_date_field.set_value(r.message.date);
				}
			}
		});
	}
}
