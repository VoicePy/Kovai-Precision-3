(() => {
	const pos_page = frappe.pages["point-of-sale"];
	if (!pos_page || pos_page._kovaiprecision_patched) {
		return;
	}
	pos_page._kovaiprecision_patched = true;

	pos_page.on_page_load = function (wrapper) {
		frappe.ui.make_app_page({
			parent: wrapper,
			title: __("Point of Sale"),
			single_column: true,
			hide_sidebar: true,
		});

		frappe.require(
			[
				"point-of-sale.bundle.js",
				"/assets/kovaiprecision/css/pos_component_visibility.css",
			],
			function () {
				patch_erpnext_pos();
				wrapper.pos = new erpnext.PointOfSale.Controller(wrapper);
				window.cur_pos = wrapper.pos;
			}
		);
	};

	function escape_html(value) {
		return frappe.utils.escape_html(value == null ? "" : String(value));
	}

	function format_qty(qty) {
		const num = flt(qty);
		if (Number.isInteger(num)) return String(num);
		return String(flt(num, 3));
	}

	function get_thumb_html(spare) {
		const abbr = escape_html(frappe.get_abbr(spare.item_name || spare.item_code));
		if (spare.item_image) {
			return `<div class="pos-spare-thumb">
				<img src="${escape_html(spare.item_image)}" alt="${abbr}"
					onerror="this.parentElement.textContent=this.alt">
			</div>`;
		}
		return `<div class="pos-spare-thumb">${abbr}</div>`;
	}

	function build_ref_pills_html(data) {
		const pills = [];
		if (data?.product_bundle) {
			pills.push(
				`<span class="pos-spares-ref-pill" title="${__("Product Bundle")}">${escape_html(
					`${__("Bundle")}: ${data.product_bundle}`
				)}</span>`
			);
		}
		if (data?.bom_no) {
			pills.push(
				`<span class="pos-spares-ref-pill" title="${__("Bill of Materials")}">${escape_html(
					`${__("BOM")}: ${data.bom_no}`
				)}</span>`
			);
		}
		return pills.join("");
	}

	function build_spares_list_html(spares, total_components_count) {
		if (!spares || !spares.length) {
			const detail =
				total_components_count > 0
					? __("No spares allowed for sales in BOM / Product Bundle ({0} internal component(s)).", [
							total_components_count,
					  ])
					: __("No BOM or Product Bundle components found for this item.");
			return `<div class="pos-spares-empty"><span>${escape_html(detail)}</span></div>`;
		}

		const rows_html = spares
			.map((spare, idx) => {
				const stock_qty = flt(spare.actual_qty);
				let stock_pill_html = `<span class="indicator-pill whitespace-nowrap gray">${__(
					"Non-stock"
				)}</span>`;
				if (spare.is_stock_item) {
					const color = stock_qty > 10 ? "green" : stock_qty <= 0 ? "red" : "orange";
					const formatted =
						stock_qty > 999 ? (stock_qty / 1000).toFixed(1) + "K" : format_qty(stock_qty);
					const label = stock_qty > 0 ? `${formatted} ${__("in stock")}` : __("Out of stock");
					stock_pill_html = `<span class="indicator-pill whitespace-nowrap ${color}" title="${__(
						"Available Stock"
					)}">${escape_html(label)}</span>`;
				}

				const rate_html =
					spare.price_list_rate != null
						? escape_html(format_currency(spare.price_list_rate, spare.currency))
						: `<span class="text-muted">${__("No price")}</span>`;

				const source_badges = (spare.source_types || [])
					.map((src_type) => {
						const refs = (spare.sources || [])
							.filter((s) => s.type === src_type)
							.map((s) => `${s.ref} (${s.parent_item})`)
							.join(", ");
						const cls = src_type === "Product Bundle" ? "is-bundle" : "";
						return `<span class="pos-spare-source-badge ${cls}" title="${escape_html(
							refs
						)}">${escape_html(__(src_type))}</span>`;
					})
					.join("");

				const req_qty_text = `${__("Req")}: ${format_qty(spare.required_qty)} ${escape_html(
					spare.stock_uom || spare.uom || ""
				)}`;

				return `<div class="pos-spare-row" data-item-code="${escape_html(spare.item_code)}">
					${get_thumb_html(spare)}
					<div class="pos-spare-info">
						<div class="pos-spare-name" title="${escape_html(spare.item_name)}">${escape_html(
					spare.item_name
				)}</div>
						<div class="pos-spare-meta">
							<span>${escape_html(spare.item_code)}</span>
							${spare.item_group ? `<span>• ${escape_html(spare.item_group)}</span>` : ""}
							${source_badges}
						</div>
					</div>
					<div class="pos-spare-req-qty">${req_qty_text}</div>
					<div>${stock_pill_html}</div>
					<div class="pos-spare-rate">${rate_html}</div>
					<button type="button" class="btn btn-xs btn-default pos-spare-add-btn" data-spare-index="${idx}">
						+ ${__("Add")}
					</button>
				</div>`;
			})
			.join("");

		return `<div class="pos-spares-list">${rows_html}</div>`;
	}

	function patch_erpnext_pos() {
		if (erpnext.PointOfSale._kovaiprecision_patched) {
			return;
		}
		erpnext.PointOfSale._kovaiprecision_patched = true;

		const ItemSelectorProto = erpnext.PointOfSale.ItemSelector.prototype;
		const ItemDetailsProto = erpnext.PointOfSale.ItemDetails.prototype;
		const ControllerProto = erpnext.PointOfSale.Controller.prototype;

		// --- Patch ItemSelector ---
		const orig_selector_prepare_dom = ItemSelectorProto.prepare_dom;
		ItemSelectorProto.prepare_dom = function () {
			orig_selector_prepare_dom.apply(this, arguments);
			this.$component.append(`<div class="pos-spares-panel" style="display: none;"></div>`);
			this.$spares_panel = this.$component.find(".pos-spares-panel");
		};

		const orig_selector_bind_events = ItemSelectorProto.bind_events;
		ItemSelectorProto.bind_events = function () {
			orig_selector_bind_events.apply(this, arguments);
			const me = this;

			this.$items_container.on("click", ".item-wrapper", function () {
				const $item = $(this);
				const item_code = $item.attr("data-item-code");
				const item_name = $item.attr("title") || item_code;

				me.$items_container.find(".item-wrapper").removeClass("pos-selected-product");
				$item.addClass("pos-selected-product");

				if (item_code && me.events.product_inspected) {
					me.events.product_inspected({ item_code, item_name });
				}
			});

			this.$spares_panel.on("click", ".pos-spares-toggle", () => {
				this.$spares_panel.toggleClass("is-collapsed");
				const collapsed = this.$spares_panel.hasClass("is-collapsed");
				this.$spares_panel
					.find(".pos-spares-toggle")
					.text(collapsed ? __("Expand") : __("Collapse"));
			});

			this.$spares_panel.on("click", ".pos-spares-close", () => {
				this.clear_spares_panel();
			});

			this.$spares_panel.on("click", ".pos-spare-add-btn", function (e) {
				e.stopPropagation();
				const idx = cint($(this).attr("data-spare-index"));
				const spare = (me._current_spares || [])[idx];
				if (spare && me.events.add_spare_to_cart) {
					me.events.add_spare_to_cart(spare);
				}
			});
		};

		ItemSelectorProto.render_spares_panel = function (data, { loading = false } = {}) {
			if (!this.$spares_panel) return;

			if (loading) {
				this._current_spares = [];
				this.$spares_panel.removeClass("is-collapsed is-empty-notice").show().html(`
					<div class="pos-spares-header">
						<div class="pos-spares-title-wrap">
							<span class="pos-spares-title">${__("Spares Allowed for Sales")}</span>
							<span class="pos-spares-product-badge">${escape_html(
								data?.item_name || data?.item_code || ""
							)}</span>
						</div>
					</div>
					<div class="pos-spares-body">
						<div class="pos-spares-empty">${__("Loading components...")}</div>
					</div>
				`);
				return;
			}

			if (!data || !data.item_code) {
				this.clear_spares_panel({ keep_selection: true });
				return;
			}

			const spares = data.spares || [];
			this._current_spares = spares;

			if (!data.has_structure) {
				this.$spares_panel.removeClass("is-collapsed").addClass("is-empty-notice").show().html(`
					<div class="pos-spares-body">
						<div class="pos-spares-empty">
							<span>${escape_html(
								__("No active BOM or Product Bundle found for {0} ({1}).", [
									data.item_name || data.item_code,
									data.item_code,
								])
							)}</span>
							<button type="button" class="pos-spares-icon-btn pos-spares-close" title="${__(
								"Dismiss"
							)}">&times;</button>
						</div>
					</div>
				`);
				return;
			}

			const count_label =
				spares.length === 1 ? __("1 spare") : __("{0} spares", [spares.length]);

			this.$spares_panel.removeClass("is-collapsed is-empty-notice").show().html(`
				<div class="pos-spares-header">
					<div class="pos-spares-title-wrap">
						<span class="pos-spares-title">${__("Spares Allowed for Sales")}</span>
						<span class="pos-spares-product-badge" title="${escape_html(
							data.item_code
						)}">${escape_html(data.item_name || data.item_code)}</span>
						${build_ref_pills_html(data)}
						<span class="pos-spares-count-pill">${escape_html(count_label)}</span>
					</div>
					<div class="pos-spares-actions">
						<button type="button" class="pos-spares-icon-btn pos-spares-toggle">${__(
							"Collapse"
						)}</button>
						<button type="button" class="pos-spares-icon-btn pos-spares-close" title="${__(
							"Close"
						)}">&times;</button>
					</div>
				</div>
				<div class="pos-spares-body">
					${build_spares_list_html(spares, data.total_components_count || 0)}
				</div>
			`);
		};

		ItemSelectorProto.clear_spares_panel = function ({ keep_selection = false } = {}) {
			this._current_spares = [];
			if (!keep_selection && this.$items_container) {
				this.$items_container.find(".item-wrapper").removeClass("pos-selected-product");
			}
			if (this.$spares_panel) {
				this.$spares_panel.removeClass("is-collapsed is-empty-notice").hide().html("");
			}
		};

		// --- Patch ItemDetails ---
		const orig_details_init_children = ItemDetailsProto.init_child_components;
		ItemDetailsProto.init_child_components = function () {
			orig_details_init_children.apply(this, arguments);
			this.$component.append(`<div class="pos-item-spares-container"></div>`);
			this.$spares_container = this.$component.find(".pos-item-spares-container");
		};

		const orig_details_bind_events = ItemDetailsProto.bind_events;
		ItemDetailsProto.bind_events = function () {
			orig_details_bind_events.apply(this, arguments);
			const me = this;
			this.$spares_container.on("click", ".pos-spare-add-btn", function (e) {
				e.stopPropagation();
				const idx = cint($(this).attr("data-spare-index"));
				const spare = (me._current_spares || [])[idx];
				if (spare && me.events.add_spare_to_cart) {
					me.events.add_spare_to_cart(spare);
				}
			});
		};

		const orig_details_toggle = ItemDetailsProto.toggle_item_details_section;
		ItemDetailsProto.toggle_item_details_section = async function (item) {
			await orig_details_toggle.apply(this, arguments);
			if (item && this.compare_with_current_item(item) && this.$component.is(":visible")) {
				this.events.load_item_details_spares && this.events.load_item_details_spares(item);
			} else if (this.$spares_container) {
				this._current_spares = [];
				this.$spares_container.html("");
			}
		};

		ItemDetailsProto.render_spares_section = function (data, { loading = false } = {}) {
			if (!this.$spares_container) return;

			if (loading) {
				this._current_spares = [];
				this.$spares_container.html(`
					<div class="pos-spares-header">
						<div class="pos-spares-title-wrap">
							<span class="pos-spares-title">${__("Spares Allowed for Sales")}</span>
						</div>
					</div>
					<div class="pos-spares-body">
						<div class="pos-spares-empty">${__("Loading components...")}</div>
					</div>
				`);
				return;
			}

			if (!data || !data.has_structure) {
				this._current_spares = [];
				this.$spares_container.html("");
				return;
			}

			const spares = data.spares || [];
			this._current_spares = spares;
			const count_label =
				spares.length === 1 ? __("1 spare") : __("{0} spares", [spares.length]);

			this.$spares_container.html(`
				<div class="pos-spares-header">
					<div class="pos-spares-title-wrap">
						<span class="pos-spares-title">${__("Spares Allowed for Sales")}</span>
						${build_ref_pills_html(data)}
						<span class="pos-spares-count-pill">${escape_html(count_label)}</span>
					</div>
				</div>
				<div class="pos-spares-body">
					${build_spares_list_html(spares, data.total_components_count || 0)}
				</div>
			`);
		};

		// --- Patch Controller ---
		const orig_init_item_selector = ControllerProto.init_item_selector;
		ControllerProto.init_item_selector = function () {
			orig_init_item_selector.apply(this, arguments);
			this.item_selector.events.product_inspected = (item) => this.show_product_spares(item);
			this.item_selector.events.add_spare_to_cart = (spare) => this.add_spare_to_cart(spare);
		};

		const orig_init_item_details = ControllerProto.init_item_details;
		ControllerProto.init_item_details = function () {
			orig_init_item_details.apply(this, arguments);
			this.item_details.events.load_item_details_spares = (item) =>
				this.load_item_details_spares(item);
			this.item_details.events.add_spare_to_cart = (spare) => this.add_spare_to_cart(spare);
		};

		const orig_make_new_invoice = ControllerProto.make_new_invoice;
		ControllerProto.make_new_invoice = function () {
			this.item_selector && this.item_selector.clear_spares_panel();
			return orig_make_new_invoice.apply(this, arguments);
		};

		ControllerProto.fetch_product_sellable_spares = function (item_code) {
			const doc = this.frm && this.frm.doc ? this.frm.doc : {};
			return frappe.call({
				method: "kovaiprecision.api.get_product_sellable_spares",
				args: {
					item_code,
					price_list: doc.selling_price_list || this.settings?.selling_price_list,
					pos_profile: this.pos_profile,
					warehouse: doc.set_warehouse || this.settings?.warehouse,
				},
			});
		};

		ControllerProto.show_product_spares = async function ({ item_code, item_name }) {
			if (!item_code || !this.item_selector) return;

			this._selector_spares_req_id = (this._selector_spares_req_id || 0) + 1;
			const req_id = this._selector_spares_req_id;

			try {
				const res = await this.fetch_product_sellable_spares(item_code);
				if (req_id !== this._selector_spares_req_id) return;
				this.item_selector.render_spares_panel(
					res.message || { item_code, item_name, has_structure: false }
				);
			} catch (err) {
				if (req_id === this._selector_spares_req_id) {
					this.item_selector.clear_spares_panel({ keep_selection: true });
				}
			}
		};

		ControllerProto.load_item_details_spares = async function (item) {
			if (!item || !item.item_code || !this.item_details) return;

			this._details_spares_req_id = (this._details_spares_req_id || 0) + 1;
			const req_id = this._details_spares_req_id;

			this.item_details.render_spares_section(item, { loading: true });
			try {
				const res = await this.fetch_product_sellable_spares(item.item_code);
				if (req_id !== this._details_spares_req_id) return;
				if (this.item_details.current_item?.item_code !== item.item_code) return;
				this.item_details.render_spares_section(res.message || { has_structure: false });
			} catch (err) {
				if (req_id === this._details_spares_req_id) {
					this.item_details.render_spares_section({ has_structure: false });
				}
			}
		};

		ControllerProto.add_spare_to_cart = function (spare) {
			if (!spare || !spare.item_code) return;
			this.on_cart_update({
				field: "qty",
				value: "+1",
				item: {
					item_code: spare.item_code,
					batch_no: spare.batch_no || null,
					serial_no: undefined,
					uom: spare.uom,
					rate: spare.price_list_rate,
					stock_uom: spare.stock_uom,
				},
			});
		};
	}
})();
