# Copyright (c) 2026, SD and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from kovaiprecision.api import (
	assign_pos_packed_item_warehouses,
	get_product_sellable_spares,
	get_stock_availability,
	pos_get_items,
)


class TestPOSProductComponentVisibility(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = (
			frappe.db.get_value("Company", {"company_name": "Kovai Precision Engineering"}, "name")
			or frappe.db.get_all("Company", pluck="name", limit=1)[0]
		)
		self.price_list = self._ensure_price_list("TEST POS Selling")
		self.warehouse = self._ensure_warehouse("Test POS WH")

	def _ensure_price_list(self, name):
		if not frappe.db.exists("Price List", name):
			pl = frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": name,
					"selling": 1,
					"enabled": 1,
					"currency": frappe.db.get_value("Company", self.company, "default_currency") or "INR",
				}
			)
			pl.insert(ignore_permissions=True)
		return name

	def _ensure_warehouse(self, warehouse_name):
		abbr = frappe.db.get_value("Company", self.company, "abbr")
		full_name = f"{warehouse_name} - {abbr}"
		if not frappe.db.exists("Warehouse", full_name):
			wh = frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": warehouse_name,
					"company": self.company,
					"is_group": 0,
				}
			)
			wh.insert(ignore_permissions=True)
		return full_name

	def _make_item(
		self,
		item_code,
		item_name=None,
		is_sales_item=1,
		is_stock_item=1,
		disabled=0,
		rate=None,
	):
		if not frappe.db.exists("Item", item_code):
			item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			doc = frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item_code,
					"item_name": item_name or item_code,
					"item_group": item_group,
					"stock_uom": "Nos",
					"is_stock_item": is_stock_item,
					"is_sales_item": is_sales_item,
					"disabled": disabled,
				}
			)
			doc.insert(ignore_permissions=True)
		if rate is not None:
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item_code,
					"price_list": self.price_list,
					"price_list_rate": rate,
					"selling": 1,
					"uom": "Nos",
				}
			).insert(ignore_permissions=True)
		return item_code

	def _make_bom(self, item_code, items, quantity=1.0, is_active=1, is_default=1, submit=True):
		bom = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": item_code,
				"company": self.company,
				"quantity": quantity,
				"is_active": is_active,
				"is_default": is_default,
				"rm_cost_as_per": "Valuation Rate",
				"items": [
					{
						"item_code": row["item_code"],
						"qty": row.get("qty", 1),
						"uom": "Nos",
						"rate": row.get("rate", 100),
						"bom_no": row.get("bom_no", ""),
					}
					for row in items
				],
			}
		)
		bom.insert(ignore_permissions=True)
		if submit:
			bom.submit()
		return bom

	def _make_bundle(self, parent_item, items, disabled=0):
		bundle = frappe.get_doc(
			{
				"doctype": "Product Bundle",
				"new_item_code": parent_item,
				"description": parent_item,
				"disabled": disabled,
				"items": [{"item_code": row["item_code"], "qty": row.get("qty", 1)} for row in items],
			}
		)
		bundle.insert(ignore_permissions=True)
		return bundle

	def test_kit_resolves_product_bundle_and_multilevel_bom_sellable_spares(self):
		kit = self._make_item("TEST-KIT-1HP", "Test Water Pump Kit", is_stock_item=0, rate=15000)
		pump = self._make_item("TEST-PUMP-1HP", "Test Water Pump", is_stock_item=1, rate=12000)
		motor = self._make_item("TEST-MOTOR-1HP", "Test Electric Motor", is_stock_item=1, rate=4500)
		shaft = self._make_item("TEST-SHAFT-1HP", "Test Pump Shaft", is_stock_item=1, rate=1200)
		impeller = self._make_item("TEST-IMPELLER-1HP", "Test Impeller", is_stock_item=1, rate=900)
		seal = self._make_item("TEST-SEAL-NS", "Non-Sellable Seal", is_sales_item=0, is_stock_item=1)
		bolt = self._make_item("TEST-BOLT-NS", "Non-Sellable Bolt", is_sales_item=0, is_stock_item=1)
		raw_bar = self._make_item("TEST-RAW-BAR-NS", "Non-Sellable Raw Bar", is_sales_item=0, is_stock_item=1)
		disabled_spare = self._make_item(
			"TEST-DISABLED-SPARE", "Disabled Spare", is_sales_item=1, disabled=1, rate=500
		)

		shaft_bom = self._make_bom(shaft, [{"item_code": raw_bar, "qty": 2}])
		motor_bom = self._make_bom(
			motor,
			[
				{"item_code": shaft, "qty": 1, "bom_no": shaft_bom.name},
				{"item_code": bolt, "qty": 10},
			],
		)
		self._make_bom(
			pump,
			[
				{"item_code": motor, "qty": 1, "bom_no": motor_bom.name},
				{"item_code": impeller, "qty": 2},
				{"item_code": seal, "qty": 1},
				{"item_code": disabled_spare, "qty": 1},
			],
		)
		self._make_bundle(
			kit,
			[
				{"item_code": pump, "qty": 1},
				{"item_code": bolt, "qty": 4},
			],
		)

		res = get_product_sellable_spares(
			kit,
			price_list=self.price_list,
			warehouse=self.warehouse,
		)

		self.assertTrue(res["has_structure"])
		self.assertEqual(res["product_bundle"], kit)
		spare_map = {s["item_code"]: s for s in res["spares"]}

		self.assertEqual(
			set(spare_map.keys()),
			{pump, motor, impeller, shaft},
		)
		self.assertEqual(spare_map[pump]["required_qty"], 1.0)
		self.assertEqual(spare_map[pump]["price_list_rate"], 12000.0)
		self.assertEqual(spare_map[pump]["source_types"], ["Product Bundle"])
		self.assertEqual(spare_map[impeller]["required_qty"], 2.0)
		self.assertEqual(spare_map[impeller]["source_types"], ["BOM"])
		self.assertEqual(spare_map[shaft]["required_qty"], 1.0)
		self.assertNotIn(seal, spare_map)
		self.assertNotIn(bolt, spare_map)
		self.assertNotIn(raw_bar, spare_map)
		self.assertNotIn(disabled_spare, spare_map)

	def test_ignores_draft_inactive_bom_and_disabled_bundle(self):
		parent = self._make_item("TEST-PUMP-INACTIVE", "Pump Inactive", is_stock_item=1, rate=1000)
		spare = self._make_item("TEST-SPARE-ACTIVE", "Spare Active", is_stock_item=1, rate=200)
		bundle_item = self._make_item("TEST-KIT-DISABLED", "Kit Disabled", is_stock_item=0, rate=1500)

		# Draft BOM should be ignored
		self._make_bom(parent, [{"item_code": spare, "qty": 1}], submit=False)
		# Disabled Product Bundle should be ignored
		self._make_bundle(bundle_item, [{"item_code": spare, "qty": 1}], disabled=1)

		res_bom = get_product_sellable_spares(parent, price_list=self.price_list, warehouse=self.warehouse)
		self.assertFalse(res_bom["has_structure"])
		self.assertEqual(res_bom["spares"], [])

		res_bundle = get_product_sellable_spares(
			bundle_item, price_list=self.price_list, warehouse=self.warehouse
		)
		self.assertFalse(res_bundle["has_structure"])
		self.assertEqual(res_bundle["spares"], [])

	def test_aggregates_repeated_spare_quantities_and_respects_bom_output_qty(self):
		pump = self._make_item("TEST-PUMP-BATCH", "Pump Batch", is_stock_item=1, rate=5000)
		sub = self._make_item("TEST-SUB-BATCH", "Sub Assembly", is_stock_item=1, rate=1000)
		o_ring = self._make_item("TEST-ORING-SELL", "O-Ring Sellable", is_stock_item=1, rate=50)

		# BOM with output quantity = 2 requiring 4 o-rings -> 2 o-rings per 1 unit of sub
		sub_bom = self._make_bom(sub, [{"item_code": o_ring, "qty": 4}], quantity=2.0)
		# Pump uses 2 units of sub (= 4 o-rings) plus 1 direct o-ring (= 5 o-rings total)
		self._make_bom(
			pump,
			[
				{"item_code": sub, "qty": 2, "bom_no": sub_bom.name},
				{"item_code": o_ring, "qty": 1},
			],
		)

		res = get_product_sellable_spares(pump, price_list=self.price_list, warehouse=self.warehouse)
		spare_map = {s["item_code"]: s for s in res["spares"]}

		self.assertEqual(spare_map[sub]["required_qty"], 2.0)
		self.assertEqual(spare_map[o_ring]["required_qty"], 5.0)

	def test_product_bundle_multi_warehouse_availability_and_packed_item_warehouse(self):
		wh_fg = self.warehouse
		wh_bo = self._ensure_warehouse("Test Bought Out WH")

		kit = self._make_item("TEST-KIT-MULTIWH", "Kit Multi WH", is_stock_item=0, rate=12000)
		pump = self._make_item("TEST-PUMP-MULTIWH", "Pump Multi WH", is_stock_item=1, rate=10000)
		bolt = self._make_item("TEST-BOLT-MULTIWH", "Bolt Multi WH", is_sales_item=0, is_stock_item=1)

		bolt_doc = frappe.get_doc("Item", bolt)
		existing_default = next(
			(d for d in bolt_doc.item_defaults if d.company == self.company), None
		)
		if existing_default:
			existing_default.default_warehouse = wh_bo
		else:
			bolt_doc.append("item_defaults", {"company": self.company, "default_warehouse": wh_bo})
		bolt_doc.save(ignore_permissions=True)

		self._make_bundle(
			kit,
			[
				{"item_code": pump, "qty": 1},
				{"item_code": bolt, "qty": 4},
			],
		)

		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": self.company,
				"items": [
					{
						"item_code": pump,
						"t_warehouse": wh_fg,
						"qty": 10,
						"basic_rate": 5000,
					},
					{
						"item_code": bolt,
						"t_warehouse": wh_bo,
						"qty": 20,
						"basic_rate": 5,
					},
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()

		avail, is_stock, _ = get_stock_availability(kit, wh_fg)
		self.assertTrue(is_stock)
		self.assertEqual(avail, 5.0)

		# Verify packed_items warehouse resolution on POS Sales Invoice
		doc = frappe._dict(
			{
				"is_pos": 1,
				"update_stock": 1,
				"company": self.company,
				"set_warehouse": wh_fg,
				"packed_items": [
					frappe._dict({"item_code": pump, "qty": 1, "warehouse": wh_fg}),
					frappe._dict({"item_code": bolt, "qty": 4, "warehouse": wh_fg}),
				],
			}
		)
		assign_pos_packed_item_warehouses(doc)
		self.assertEqual(doc.packed_items[0].warehouse, wh_fg)
		self.assertEqual(doc.packed_items[1].warehouse, wh_bo)

