import frappe
from frappe import _
from frappe.query_builder import DocType, Order
from frappe.utils import cint, flt, today

from erpnext.accounts.doctype.pos_invoice.pos_invoice import (
	get_bin_qty,
	get_pos_reserved_qty,
	get_stock_availability as erpnext_get_stock_availability,
)
from erpnext.selling.page.point_of_sale.point_of_sale import get_items as erpnext_pos_get_items
from erpnext.stock.get_item_details import get_conversion_factor


@frappe.whitelist()
def show_item_list(name = None):

    if not name:
        return "Pass parameter ?name=<value> to get result."

    items = frappe.get_list("Item",filters=[["item_name", "like", f"%{name}%"]], fields=["name","item_code","is_sales_item","is_purchase_item"])

    return items


def _resolve_component_warehouse(
	item_code: str,
	preferred_warehouse: str | None,
	company: str | None = None,
	required_qty: float = 0.0,
) -> tuple[str | None, float]:
	"""Return (warehouse, available_qty) checking `preferred_warehouse` first,
	then Item Default.default_warehouse for `company`, then any stocked company warehouse."""
	best_wh = preferred_warehouse
	best_avail = 0.0

	if preferred_warehouse:
		best_avail = flt(get_bin_qty(item_code, preferred_warehouse)) - flt(
			get_pos_reserved_qty(item_code, preferred_warehouse)
		)
		if best_avail > 0 and (not required_qty or best_avail >= required_qty):
			return preferred_warehouse, best_avail

	if not company and preferred_warehouse:
		company = frappe.db.get_value("Warehouse", preferred_warehouse, "company")

	if company:
		default_wh = frappe.db.get_value(
			"Item Default",
			{"parent": item_code, "parenttype": "Item", "company": company},
			"default_warehouse",
		)
		if default_wh and default_wh != preferred_warehouse:
			def_avail = flt(get_bin_qty(item_code, default_wh)) - flt(
				get_pos_reserved_qty(item_code, default_wh)
			)
			if def_avail > best_avail:
				best_wh, best_avail = default_wh, def_avail
			if best_avail > 0 and (not required_qty or best_avail >= required_qty):
				return best_wh, best_avail

		if best_avail <= 0 or (required_qty and best_avail < required_qty):
			Bin = DocType("Bin")
			Warehouse = DocType("Warehouse")
			candidate_bins = (
				frappe.qb.from_(Bin)
				.join(Warehouse)
				.on(Warehouse.name == Bin.warehouse)
				.select(Bin.warehouse, Bin.actual_qty)
				.where(
					(Bin.item_code == item_code)
					& (Warehouse.company == company)
					& (Warehouse.is_group == 0)
					& (Bin.actual_qty > 0)
				)
				.orderby(Bin.actual_qty, order=Order.desc)
			).run(as_dict=True)

			for row in candidate_bins:
				cand_wh = row.warehouse
				cand_avail = flt(row.actual_qty) - flt(get_pos_reserved_qty(item_code, cand_wh))
				if cand_avail > best_avail:
					best_wh, best_avail = cand_wh, cand_avail
				if required_qty and best_avail >= required_qty:
					break

	return best_wh, best_avail


def _get_bundle_availability_multi_warehouse(bundle_item_code: str, warehouse: str) -> float:
	product_bundle = frappe.get_cached_doc("Product Bundle", bundle_item_code)
	company = frappe.db.get_value("Warehouse", warehouse, "company") if warehouse else None

	bundle_qty = None
	for item in product_bundle.items:
		if not frappe.db.get_value("Item", item.item_code, "is_stock_item"):
			continue
		_, item_avail = _resolve_component_warehouse(item.item_code, warehouse, company=company)
		req_qty = flt(item.qty) or 1.0
		max_bundles = item_avail / req_qty
		bundle_qty = max_bundles if bundle_qty is None else min(bundle_qty, max_bundles)

	if bundle_qty is None:
		bundle_qty = 0.0

	pos_sales_qty = flt(get_pos_reserved_qty(bundle_item_code, warehouse)) if warehouse else 0.0
	return bundle_qty - pos_sales_qty


@frappe.whitelist()
def get_stock_availability(item_code: str, warehouse: str):
	"""Override POS stock availability so Product Bundles resolve component stock from each
	component's configured warehouse when not stocked in the POS warehouse."""
	if frappe.db.get_value("Item", item_code, "is_stock_item"):
		return erpnext_get_stock_availability(item_code, warehouse)

	if frappe.db.exists("Product Bundle", {"name": item_code, "disabled": 0}):
		return _get_bundle_availability_multi_warehouse(item_code, warehouse), True, False

	return 0, False, False


@frappe.whitelist()
def pos_get_items(start, page_length, price_list, item_group, pos_profile, search_term=""):
	"""Wrap POS get_items so Product Bundle items display their resolved availability."""
	result = erpnext_pos_get_items(start, page_length, price_list, item_group, pos_profile, search_term)
	if not isinstance(result, dict) or not result.get("items"):
		return result

	warehouse = frappe.db.get_value("POS Profile", pos_profile, "warehouse")
	for item in result["items"]:
		item_code = item.get("item_code")
		if not item_code:
			continue
		if not item.get("is_stock_item") and frappe.db.exists(
			"Product Bundle", {"new_item_code": item_code, "disabled": 0}
		):
			avail, is_stock, _ = get_stock_availability(item_code, warehouse)
			uom = item.get("uom")
			stock_uom = item.get("stock_uom")
			if uom and stock_uom and uom != stock_uom:
				cf = flt(get_conversion_factor(item_code, uom).get("conversion_factor")) or 1.0
				avail = avail // cf
			item["actual_qty"] = avail
			item["is_stock_item"] = 1 if is_stock else 0

	return result


def assign_pos_packed_item_warehouses(doc, method=None):
	"""For POS Invoices / Sales Invoices created via POS, ensure Product Bundle packed items
	draw from their stocked Item Default / company warehouse when not stocked in POS warehouse."""
	if not cint(doc.get("is_pos")) or not cint(doc.get("update_stock")) or not doc.get("packed_items"):
		return

	for pi_row in doc.packed_items:
		if not pi_row.item_code:
			continue
		if not frappe.db.get_value("Item", pi_row.item_code, "is_stock_item"):
			continue

		current_wh = pi_row.warehouse or doc.get("set_warehouse")
		resolved_wh, _ = _resolve_component_warehouse(
			pi_row.item_code,
			current_wh,
			company=doc.company,
			required_qty=flt(pi_row.qty),
		)
		if resolved_wh and resolved_wh != pi_row.warehouse:
			pi_row.warehouse = resolved_wh
			if callable(getattr(pi_row, "set_actual_and_projected_qty", None)):
				pi_row.set_actual_and_projected_qty()


@frappe.whitelist()
def get_product_sellable_spares(
	item_code: str,
	price_list: str | None = None,
	pos_profile: str | None = None,
	warehouse: str | None = None,
) -> dict:
	"""Return all sellable spares (Item.is_sales_item == 1) required to make/bundle `item_code`
	by traversing active BOMs and enabled Product Bundles."""
	if not frappe.has_permission("Item", "read"):
		frappe.throw(_("Not permitted to read Item"), frappe.PermissionError)

	if not item_code or not frappe.db.exists("Item", item_code):
		return {
			"item_code": item_code,
			"item_name": "",
			"bom_no": None,
			"product_bundle": None,
			"has_structure": False,
			"total_components_count": 0,
			"spares": [],
		}

	default_currency = frappe.db.get_default("currency")
	if pos_profile:
		profile_vals = (
			frappe.db.get_value(
				"POS Profile",
				pos_profile,
				["warehouse", "selling_price_list", "currency"],
				as_dict=True,
			)
			or {}
		)
		warehouse = warehouse or profile_vals.get("warehouse")
		price_list = price_list or profile_vals.get("selling_price_list")
		default_currency = profile_vals.get("currency") or default_currency

	if not price_list:
		price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")

	item_name = frappe.db.get_value("Item", item_code, "item_name") or item_code
	root_bom = _get_active_bom_name(item_code)
	root_bundle = _get_active_product_bundle_name(item_code)

	components = _collect_components(item_code)
	has_structure = bool(root_bom or root_bundle or components)

	if not components:
		return {
			"item_code": item_code,
			"item_name": item_name,
			"bom_no": root_bom,
			"product_bundle": root_bundle,
			"has_structure": has_structure,
			"total_components_count": 0,
			"spares": [],
		}

	component_codes = list(components.keys())
	items = frappe.get_all(
		"Item",
		filters={"name": ["in", component_codes]},
		fields=[
			"name as item_code",
			"item_name",
			"item_group",
			"description",
			"image as item_image",
			"stock_uom",
			"sales_uom",
			"is_stock_item",
			"is_sales_item",
			"disabled",
			"has_variants",
		],
	)
	items_by_code = {d.item_code: d for d in items}

	spares = []
	for code in component_codes:
		item_doc = items_by_code.get(code)
		if not item_doc:
			continue
		if not item_doc.is_sales_item or item_doc.disabled or item_doc.has_variants:
			continue

		comp_meta = components[code]
		pos_details = _get_item_pos_details(
			item_doc=item_doc,
			warehouse=warehouse,
			price_list=price_list,
			default_currency=default_currency,
		)
		sources = comp_meta["sources"]
		source_types = []
		for src in sources:
			if src["type"] not in source_types:
				source_types.append(src["type"])

		spares.append(
			{
				**pos_details,
				"required_qty": flt(comp_meta["required_qty"], 6),
				"sources": sources,
				"source_types": source_types,
			}
		)

	return {
		"item_code": item_code,
		"item_name": item_name,
		"bom_no": root_bom,
		"product_bundle": root_bundle,
		"has_structure": has_structure,
		"total_components_count": len(components),
		"spares": spares,
	}


def _get_active_bom_name(item_code: str, preferred_bom: str | None = None) -> str | None:
	if preferred_bom:
		valid_preferred = frappe.db.get_value(
			"BOM",
			{"name": preferred_bom, "docstatus": 1, "is_active": 1},
			"name",
		)
		if valid_preferred:
			return valid_preferred

	default_bom = frappe.db.get_value("Item", item_code, "default_bom")
	if default_bom and frappe.db.exists(
		"BOM",
		{"name": default_bom, "item": item_code, "docstatus": 1, "is_active": 1},
	):
		return default_bom

	boms = frappe.get_all(
		"BOM",
		filters={"item": item_code, "docstatus": 1, "is_active": 1},
		pluck="name",
		order_by="is_default desc, modified desc",
		limit=1,
	)
	return boms[0] if boms else None


def _get_active_product_bundle_name(item_code: str) -> str | None:
	return frappe.db.get_value(
		"Product Bundle",
		{"new_item_code": item_code, "disabled": 0},
		"name",
	)


def _collect_components(root_item_code: str) -> dict:
	"""Recursively traverse Product Bundles and BOMs to collect all component items
	along with aggregated required quantities per 1 unit of `root_item_code`."""
	components: dict[str, dict] = {}
	bom_cache: dict[tuple[str, str | None], tuple[float, list]] = {}
	bundle_cache: dict[str, list] = {}

	def _record_component(child_code: str, qty: float, source_info: dict):
		entry = components.setdefault(
			child_code,
			{
				"required_qty": 0.0,
				"sources": [],
				"_source_keys": set(),
			},
		)
		entry["required_qty"] += flt(qty)
		src_key = (source_info["type"], source_info["ref"], source_info["parent_item"])
		if src_key not in entry["_source_keys"]:
			entry["_source_keys"].add(src_key)
			entry["sources"].append(source_info)

	def _get_bundle_items(bundle_name: str) -> list:
		if bundle_name not in bundle_cache:
			bundle_cache[bundle_name] = frappe.get_all(
				"Product Bundle Item",
				filters={"parent": bundle_name, "parenttype": "Product Bundle"},
				fields=["item_code", "qty"],
				order_by="idx asc",
			)
		return bundle_cache[bundle_name]

	def _get_bom_items(bom_name: str) -> tuple[float, list]:
		key = (bom_name, None)
		if key not in bom_cache:
			bom_qty = flt(frappe.db.get_value("BOM", bom_name, "quantity")) or 1.0
			rows = frappe.get_all(
				"BOM Item",
				filters={"parent": bom_name, "parenttype": "BOM"},
				fields=["item_code", "qty", "stock_qty", "bom_no"],
				order_by="idx asc",
			)
			bom_cache[key] = (bom_qty, rows)
		return bom_cache[key]

	def _traverse(current_item: str, multiplier: float, active_path: set[str], bom_override: str | None = None):
		bundle_name = _get_active_product_bundle_name(current_item)
		if bundle_name:
			for row in _get_bundle_items(bundle_name):
				child_code = row.item_code
				if not child_code or child_code in active_path:
					continue
				child_qty = flt(multiplier) * flt(row.qty or 0)
				_record_component(
					child_code,
					child_qty,
					{
						"type": "Product Bundle",
						"ref": bundle_name,
						"parent_item": current_item,
					},
				)
				_traverse(child_code, child_qty, active_path | {child_code})

		bom_name = _get_active_bom_name(current_item, preferred_bom=bom_override)
		if bom_name:
			bom_qty, bom_rows = _get_bom_items(bom_name)
			for row in bom_rows:
				child_code = row.item_code
				if not child_code or child_code in active_path:
					continue
				row_qty = flt(row.stock_qty) if row.stock_qty is not None else flt(row.qty)
				child_qty = flt(multiplier) * (row_qty / bom_qty)
				_record_component(
					child_code,
					child_qty,
					{
						"type": "BOM",
						"ref": bom_name,
						"parent_item": current_item,
					},
				)
				_traverse(
					child_code,
					child_qty,
					active_path | {child_code},
					bom_override=row.bom_no or None,
				)

	_traverse(root_item_code, 1.0, {root_item_code})

	for entry in components.values():
		entry.pop("_source_keys", None)

	return components


def _get_item_pos_details(
	item_doc: dict,
	warehouse: str | None,
	price_list: str | None,
	default_currency: str | None,
) -> dict:
	item_code = item_doc.item_code
	actual_qty = 0.0
	is_stock_item = bool(item_doc.is_stock_item)

	if warehouse:
		actual_qty, is_stock_item, _ = get_stock_availability(item_code, warehouse)

	item_uom = item_doc.stock_uom
	item_uom_price = {}

	if price_list:
		current_date = today()
		ItemPrice = DocType("Item Price")
		item_prices = (
			frappe.qb.from_(ItemPrice)
			.select(
				ItemPrice.price_list_rate,
				ItemPrice.currency,
				ItemPrice.uom,
				ItemPrice.batch_no,
				ItemPrice.valid_from,
				ItemPrice.valid_upto,
			)
			.where(ItemPrice.price_list == price_list)
			.where(ItemPrice.item_code == item_code)
			.where(ItemPrice.selling == 1)
			.where((ItemPrice.valid_from <= current_date) | (ItemPrice.valid_from.isnull()))
			.where((ItemPrice.valid_upto >= current_date) | (ItemPrice.valid_upto.isnull()))
			.orderby(ItemPrice.valid_from, order=Order.desc)
		).run(as_dict=True)

		stock_uom_price = next((d for d in item_prices if d.get("uom") == item_doc.stock_uom), {})
		item_uom_price = stock_uom_price

		if item_doc.sales_uom and item_doc.sales_uom != item_doc.stock_uom:
			item_uom = item_doc.sales_uom
			sales_uom_price = next((d for d in item_prices if d.get("uom") == item_doc.sales_uom), {})
			if sales_uom_price:
				item_uom_price = sales_uom_price

		if item_prices and not item_uom_price:
			item_uom = item_prices[0].get("uom")
			item_uom_price = item_prices[0]

		conversion_factor = flt(get_conversion_factor(item_code, item_uom).get("conversion_factor")) or 1.0
		if item_doc.stock_uom != item_uom and actual_qty:
			actual_qty = actual_qty // conversion_factor

		if item_uom_price and item_uom != item_uom_price.get("uom"):
			item_uom_price = {
				**item_uom_price,
				"price_list_rate": flt(item_uom_price.get("price_list_rate")) * conversion_factor,
			}

	return {
		"item_code": item_code,
		"item_name": item_doc.item_name,
		"item_group": item_doc.item_group,
		"description": item_doc.description,
		"item_image": item_doc.item_image,
		"stock_uom": item_doc.stock_uom,
		"uom": item_uom,
		"is_stock_item": is_stock_item,
		"actual_qty": flt(actual_qty),
		"price_list_rate": item_uom_price.get("price_list_rate"),
		"currency": item_uom_price.get("currency") or default_currency,
		"batch_no": item_uom_price.get("batch_no"),
	}

