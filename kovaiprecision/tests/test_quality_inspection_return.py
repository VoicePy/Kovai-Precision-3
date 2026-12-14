# Copyright (c) 2026, SD and Contributors
# See license.txt

import threading

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, nowdate, nowtime

from erpnext.controllers.sales_and_purchase_return import StockOverReturnError
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_return
from kovaiprecision.quality_inspection_return import (
	check_return_stock_eligibility,
	create_purchase_return_from_qi,
	ensure_quality_inspection_custom_field,
	get_purchase_receipt_return_details,
	get_qi_link_fieldname,
)


class TestQualityInspectionReturn(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_quality_inspection_custom_field()
		cls.company = (
			frappe.db.get_value("Company", {"company_name": "Kovai Precision Engineering"}, "name")
			or frappe.db.get_all("Company", pluck="name", limit=1)[0]
		)
		cls.abbr = frappe.db.get_value("Company", cls.company, "abbr")
		cls.currency = frappe.db.get_value("Company", cls.company, "default_currency") or "INR"
		cls.supplier = cls._ensure_supplier("Test ABC Components")
		cls.accepted_wh = cls._ensure_warehouse("Test QI Stores")
		cls.rejected_wh = cls._ensure_warehouse("Test QI Rejected")
		cls.expense_account = cls._ensure_expense_account()
		cls.tax_account = cls._ensure_tax_account()
		cls.nos_uom = cls._ensure_uom("Test Whole Nos", must_be_whole_number=1)
		cls.kg_uom = cls._ensure_uom("Test Fractional Kg", must_be_whole_number=0)
		cls.item_code = cls._ensure_item("TEST-PUMP-CASING", "Pump Casing", uom=cls.nos_uom)
		cls.decimal_item_code = cls._ensure_item("TEST-CASTING-KG", "Casting Kg", uom=cls.kg_uom)
		cls.serial_item_code = cls._ensure_item(
			"TEST-SERIAL-PUMP",
			"Serial Pump",
			uom=cls.nos_uom,
			has_serial_no=1,
			serial_no_series="TEST-SNP-.#####",
		)
		cls.batch_item_code = cls._ensure_item(
			"TEST-BATCH-PUMP",
			"Batch Pump",
			uom=cls.nos_uom,
			has_batch_no=1,
			create_new_batch=1,
			batch_number_series="TEST-BNP-.#####",
		)

	@classmethod
	def _ensure_supplier(cls, name):
		if not frappe.db.exists("Supplier", name):
			supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": name,
					"supplier_group": supplier_group,
					"supplier_type": "Company",
				}
			).insert(ignore_permissions=True)
		return name

	@classmethod
	def _ensure_warehouse(cls, warehouse_name):
		full_name = f"{warehouse_name} - {cls.abbr}"
		if not frappe.db.exists("Warehouse", full_name):
			frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": warehouse_name,
					"company": cls.company,
					"is_group": 0,
				}
			).insert(ignore_permissions=True)
		return full_name

	@classmethod
	def _ensure_expense_account(cls):
		acc = frappe.db.get_value("Company", cls.company, "default_expense_account")
		if acc:
			return acc
		return frappe.db.get_value(
			"Account", {"company": cls.company, "root_type": "Expense", "is_group": 0}, "name"
		)

	@classmethod
	def _ensure_tax_account(cls):
		acc = frappe.db.get_value(
			"Account",
			{"company": cls.company, "account_type": "Tax", "is_group": 0},
			"name",
		)
		if acc:
			return acc
		return frappe.db.get_value(
			"Account", {"company": cls.company, "root_type": "Liability", "is_group": 0}, "name"
		)

	@classmethod
	def _ensure_uom(cls, uom_name, must_be_whole_number=0):
		if not frappe.db.exists("UOM", uom_name):
			frappe.get_doc(
				{
					"doctype": "UOM",
					"uom_name": uom_name,
					"must_be_whole_number": must_be_whole_number,
				}
			).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("UOM", uom_name, "must_be_whole_number", must_be_whole_number)
		return uom_name

	@classmethod
	def _ensure_item(
		cls,
		item_code,
		item_name,
		uom="Nos",
		has_serial_no=0,
		serial_no_series=None,
		has_batch_no=0,
		create_new_batch=0,
		batch_number_series=None,
	):
		if not frappe.db.exists("Item", item_code):
			item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item_code,
					"item_name": item_name,
					"item_group": item_group,
					"stock_uom": uom,
					"is_stock_item": 1,
					"is_purchase_item": 1,
					"inspection_required_before_purchase": 1,
					"has_serial_no": has_serial_no,
					"serial_no_series": serial_no_series,
					"has_batch_no": has_batch_no,
					"create_new_batch": create_new_batch,
					"batch_number_series": batch_number_series,
				}
			).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("Item", item_code, "inspection_required_before_purchase", 1)
		return item_code

	def _make_purchase_order(self, item_code, qty=100, rate=500, submit=True):
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": self.supplier,
				"company": self.company,
				"currency": self.currency,
				"schedule_date": nowdate(),
				"items": [
					{
						"item_code": item_code,
						"qty": qty,
						"rate": rate,
						"warehouse": self.accepted_wh,
						"schedule_date": nowdate(),
					}
				],
			}
		)
		po.insert(ignore_permissions=True)
		if submit:
			po.submit()
		return po

	def _make_purchase_receipt(
		self,
		item_code=None,
		qty=80,
		rejected_qty=20,
		rate=500,
		submit=True,
		extra_rows=None,
		with_tax=False,
		purchase_order=None,
		purchase_order_item=None,
		use_serial_batch_fields=0,
	):
		item_code = item_code or self.item_code
		items = [
			{
				"item_code": item_code,
				"qty": qty,
				"rejected_qty": rejected_qty,
				"received_qty": flt(qty) + flt(rejected_qty),
				"rate": rate,
				"warehouse": self.accepted_wh if qty else self.accepted_wh,
				"rejected_warehouse": self.rejected_wh if rejected_qty else "",
				"expense_account": self.expense_account,
				"purchase_order": purchase_order,
				"purchase_order_item": purchase_order_item,
				"use_serial_batch_fields": use_serial_batch_fields,
			}
		]
		if extra_rows:
			items.extend(extra_rows)

		pr_dict = {
			"doctype": "Purchase Receipt",
			"supplier": self.supplier,
			"company": self.company,
			"currency": self.currency,
			"posting_date": nowdate(),
			"posting_time": nowtime(),
			"set_warehouse": self.accepted_wh,
			"rejected_warehouse": self.rejected_wh if any(r.get("rejected_qty") for r in items) else "",
			"items": items,
		}
		if with_tax and self.tax_account:
			pr_dict["taxes"] = [
				{
					"charge_type": "On Net Total",
					"account_head": self.tax_account,
					"description": "Test GST 18%",
					"rate": 18,
				}
			]

		pr = frappe.get_doc(pr_dict)
		# Allow submitting PR before QI is submitted if Stock Settings is Stop
		prev_setting = frappe.db.get_single_value("Stock Settings", "action_if_quality_inspection_is_not_submitted")
		frappe.db.set_single_value("Stock Settings", "action_if_quality_inspection_is_not_submitted", "Warn")
		frappe.db.set_single_value(
			"Stock Settings", "allow_to_make_quality_inspection_after_purchase_or_delivery", 1
		)
		try:
			pr.insert(ignore_permissions=True)
			if submit:
				pr.submit()
		finally:
			if prev_setting:
				frappe.db.set_single_value(
					"Stock Settings", "action_if_quality_inspection_is_not_submitted", prev_setting
				)
		return pr

	def _make_quality_inspection(
		self,
		pr_name,
		item_code=None,
		child_row_reference=None,
		inspection_type="Incoming",
		status="Rejected",
		submit=True,
		cancel=False,
	):
		qi = frappe.get_doc(
			{
				"doctype": "Quality Inspection",
				"company": self.company,
				"report_date": nowdate(),
				"inspection_type": inspection_type,
				"reference_type": "Purchase Receipt",
				"reference_name": pr_name,
				"item_code": item_code or self.item_code,
				"child_row_reference": child_row_reference,
				"sample_size": 5,
				"inspected_by": "Administrator",
				"manual_inspection": 1,
				"status": status,
			}
		)
		qi.insert(ignore_permissions=True)
		if submit:
			qi.submit()
		if cancel:
			qi.cancel()
		return qi

	def test_custom_field_exists_without_duplicates(self):
		fieldname = ensure_quality_inspection_custom_field()
		self.assertEqual(fieldname, get_qi_link_fieldname())
		self.assertEqual(fieldname, "custom_quality_inspection")

		# Calling again should not create duplicates
		fieldname_again = ensure_quality_inspection_custom_field()
		self.assertEqual(fieldname_again, "custom_quality_inspection")
		fields = frappe.get_all(
			"Custom Field",
			filters={"dt": "Purchase Receipt", "fieldtype": "Link", "options": "Quality Inspection"},
			pluck="name",
		)
		self.assertEqual(len(fields), 1)

	def test_visibility_and_eligibility_conditions(self):
		self.assertIn(
			"public/js/quality_inspection.js",
			frappe.get_hooks("doctype_js", app_name="kovaiprecision").get("Quality Inspection", []),
		)

		pr = self._make_purchase_receipt(qty=80, rejected_qty=20, submit=True)
		qi_rejected = self._make_quality_inspection(
			pr.name, child_row_reference=pr.items[0].name, inspection_type="Incoming", status="Rejected"
		)
		self.assertTrue(check_return_stock_eligibility(qi_rejected.name)["eligible"])

		# Draft QI (not cancelled) with Rejected status -> eligible
		qi_draft_rejected = self._make_quality_inspection(
			pr.name,
			child_row_reference=pr.items[0].name,
			inspection_type="Incoming",
			status="Rejected",
			submit=False,
		)
		self.assertTrue(check_return_stock_eligibility(qi_draft_rejected.name)["eligible"])

		# Accepted QI -> ineligible
		qi_accepted = self._make_quality_inspection(
			pr.name, child_row_reference=pr.items[0].name, inspection_type="Incoming", status="Accepted"
		)
		self.assertFalse(check_return_stock_eligibility(qi_accepted.name)["eligible"])

		# Outgoing + Rejected -> ineligible
		qi_outgoing = self._make_quality_inspection(
			pr.name, child_row_reference=pr.items[0].name, inspection_type="Outgoing", status="Rejected"
		)
		self.assertFalse(check_return_stock_eligibility(qi_outgoing.name)["eligible"])

		# In Process + Rejected -> ineligible
		qi_in_process = self._make_quality_inspection(
			pr.name, child_row_reference=pr.items[0].name, inspection_type="In Process", status="Rejected"
		)
		self.assertFalse(check_return_stock_eligibility(qi_in_process.name)["eligible"])

		# Cancelled QI -> ineligible
		qi_cancelled = self._make_quality_inspection(
			pr.name,
			child_row_reference=pr.items[0].name,
			inspection_type="Incoming",
			status="Rejected",
			submit=True,
			cancel=True,
		)
		self.assertFalse(check_return_stock_eligibility(qi_cancelled.name)["eligible"])

		# Unsubmitted PR -> ineligible
		draft_pr = self._make_purchase_receipt(qty=10, rejected_qty=5, submit=False)
		qi_draft_pr = self._make_quality_inspection(
			draft_pr.name, child_row_reference=draft_pr.items[0].name, submit=False
		)
		self.assertFalse(check_return_stock_eligibility(qi_draft_pr.name)["eligible"])

		# Missing PR -> ineligible
		qi_missing_pr = frappe.copy_doc(qi_rejected)
		qi_missing_pr.docstatus = 0
		qi_missing_pr.reference_name = "NON-EXISTENT-PR-999"
		qi_missing_pr.child_row_reference = ""
		qi_missing_pr.flags.ignore_links = True
		qi_missing_pr.insert(ignore_permissions=True)
		self.assertFalse(check_return_stock_eligibility(qi_missing_pr.name)["eligible"])

		# Remaining quantity == 0 -> ineligible
		create_purchase_return_from_qi(qi_rejected.name, "full")
		self.assertFalse(check_return_stock_eligibility(qi_rejected.name)["eligible"])

	def test_multiple_rows_same_item_uses_child_row_reference(self):
		pr = self._make_purchase_receipt(
			qty=80,
			rejected_qty=20,
			rate=500,
			extra_rows=[
				{
					"item_code": self.item_code,
					"qty": 30,
					"rejected_qty": 10,
					"received_qty": 40,
					"rate": 550,
					"warehouse": self.accepted_wh,
					"rejected_warehouse": self.rejected_wh,
					"expense_account": self.expense_account,
				}
			],
		)
		second_row = pr.items[1]
		qi = self._make_quality_inspection(pr.name, child_row_reference=second_row.name)

		details = get_purchase_receipt_return_details(qi.name)
		self.assertEqual(details["purchase_receipt_item"], second_row.name)
		self.assertEqual(details["received_qty"], 40)
		self.assertEqual(details["accepted_qty"], 30)
		self.assertEqual(details["rejected_qty"], 10)
		self.assertEqual(details["rate"], 550)

		res = create_purchase_return_from_qi(qi.name, "full")
		ret_doc = frappe.get_doc("Purchase Receipt", res["purchase_return"])
		self.assertEqual(len(ret_doc.items), 1)
		self.assertEqual(ret_doc.items[0].purchase_receipt_item, second_row.name)
		self.assertEqual(ret_doc.items[0].qty, -30)
		self.assertEqual(ret_doc.items[0].rejected_qty, -10)
		self.assertEqual(ret_doc.items[0].rate, 550)

	def test_example_scenario_custom_allocation_and_sle_gl(self):
		"""Example: Received=100, Accepted=80, Rejected=20, Custom=25 -> Rejected=20, Accepted=5."""
		po = self._make_purchase_order(self.item_code, qty=100, rate=500)
		pr = self._make_purchase_receipt(
			item_code=self.item_code,
			qty=80,
			rejected_qty=20,
			rate=500,
			with_tax=True,
			purchase_order=po.name,
			purchase_order_item=po.items[0].name,
		)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)

		details = get_purchase_receipt_return_details(qi.name)
		self.assertEqual(details["supplier"], self.supplier)
		self.assertEqual(details["purchase_receipt"], pr.name)
		self.assertEqual(details["received_qty"], 100)
		self.assertEqual(details["accepted_qty"], 80)
		self.assertEqual(details["rejected_qty"], 20)
		self.assertEqual(details["accepted_warehouse"], self.accepted_wh)
		self.assertEqual(details["rejected_warehouse"], self.rejected_wh)
		self.assertEqual(details["rate"], 500)

		res = create_purchase_return_from_qi(qi.name, "custom", custom_qty=25)
		self.assertEqual(res["rejected_qty"], 20)
		self.assertEqual(res["accepted_qty"], 5)

		ret_doc = frappe.get_doc("Purchase Receipt", res["purchase_return"])
		self.assertEqual(ret_doc.docstatus, 0)
		self.assertEqual(ret_doc.is_return, 1)
		self.assertEqual(ret_doc.return_against, pr.name)
		self.assertEqual(ret_doc.get("custom_quality_inspection"), qi.name)
		self.assertEqual(ret_doc.supplier, self.supplier)
		self.assertEqual(ret_doc.company, self.company)
		self.assertEqual(ret_doc.currency, self.currency)
		self.assertEqual(ret_doc.conversion_rate, pr.conversion_rate)
		self.assertEqual(ret_doc.items[0].purchase_order, po.name)
		self.assertEqual(ret_doc.items[0].purchase_order_item, po.items[0].name)
		self.assertEqual(ret_doc.items[0].purchase_receipt_item, pr.items[0].name)
		self.assertEqual(ret_doc.items[0].qty, -5)
		self.assertEqual(ret_doc.items[0].rejected_qty, -20)
		self.assertEqual(ret_doc.items[0].received_qty, -25)
		self.assertEqual(ret_doc.items[0].warehouse, self.accepted_wh)
		self.assertEqual(ret_doc.items[0].rejected_warehouse, self.rejected_wh)
		self.assertEqual(ret_doc.items[0].rate, 500)
		self.assertEqual(len(ret_doc.taxes), 1)
		self.assertLess(ret_doc.total_taxes_and_charges, 0)

		# Manually submit and verify SLEs & GL entries
		ret_doc.submit()
		sles = frappe.get_all(
			"Stock Ledger Entry",
			filters={"voucher_no": ret_doc.name, "is_cancelled": 0},
			fields=["warehouse", "actual_qty"],
		)
		sle_map = {s.warehouse: s.actual_qty for s in sles}
		self.assertEqual(sle_map.get(self.accepted_wh), -5)
		self.assertEqual(sle_map.get(self.rejected_wh), -20)

		if frappe.get_cached_value("Company", self.company, "enable_perpetual_inventory"):
			gles = frappe.get_all(
				"GL Entry",
				filters={"voucher_no": ret_doc.name, "is_cancelled": 0},
				fields=["debit", "credit"],
			)
			self.assertTrue(len(gles) > 0)
			self.assertAlmostEqual(sum(g.debit for g in gles), sum(g.credit for g in gles), places=2)

	def test_rejected_only_and_subsequent_full_return(self):
		pr = self._make_purchase_receipt(qty=80, rejected_qty=20, rate=500)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)

		# Return rejected only (20)
		res1 = create_purchase_return_from_qi(qi.name, "rejected_only")
		self.assertEqual(res1["rejected_qty"], 20)
		self.assertEqual(res1["accepted_qty"], 0)
		ret1 = frappe.get_doc("Purchase Receipt", res1["purchase_return"])
		self.assertEqual(ret1.items[0].qty, 0)
		self.assertEqual(ret1.items[0].rejected_qty, -20)
		self.assertEqual(ret1.items[0].rejected_warehouse, self.rejected_wh)
		ret1.submit()

		sles1 = frappe.get_all(
			"Stock Ledger Entry",
			filters={"voucher_no": ret1.name, "is_cancelled": 0},
			fields=["warehouse", "actual_qty"],
		)
		self.assertEqual(len(sles1), 1)
		self.assertEqual(sles1[0].warehouse, self.rejected_wh)
		self.assertEqual(sles1[0].actual_qty, -20)

		# Remaining should be 80 accepted, 0 rejected
		details = get_purchase_receipt_return_details(qi.name)
		self.assertEqual(details["previously_returned_qty"], 20)
		self.assertEqual(details["remaining_returnable_qty"], 80)
		self.assertEqual(details["remaining_accepted_qty"], 80)
		self.assertEqual(details["remaining_rejected_qty"], 0)

		# Rejected only again should fail
		self.assertRaises(StockOverReturnError, create_purchase_return_from_qi, qi.name, "rejected_only")

		# Full remaining return (80 from accepted warehouse)
		res2 = create_purchase_return_from_qi(qi.name, "full")
		ret2 = frappe.get_doc("Purchase Receipt", res2["purchase_return"])
		self.assertEqual(ret2.items[0].warehouse, self.accepted_wh)
		self.assertEqual(ret2.items[0].qty, -80)
		self.assertEqual(ret2.items[0].rejected_qty, 0)
		ret2.submit()

		# No remaining quantity left
		self.assertFalse(check_return_stock_eligibility(qi.name)["eligible"])

		# Also verify 100%-rejected PR item (accepted qty == 0) uses rejected-warehouse mapper
		pr_all_rej = self._make_purchase_receipt(qty=0, rejected_qty=15, rate=500)
		qi_all_rej = self._make_quality_inspection(
			pr_all_rej.name, child_row_reference=pr_all_rej.items[0].name
		)
		res_all_rej = create_purchase_return_from_qi(qi_all_rej.name, "rejected_only")
		ret_all_rej = frappe.get_doc("Purchase Receipt", res_all_rej["purchase_return"])
		self.assertEqual(ret_all_rej.items[0].warehouse, self.rejected_wh)
		self.assertEqual(ret_all_rej.items[0].qty, -15)
		self.assertEqual(ret_all_rej.items[0].return_qty_from_rejected_warehouse, 1)
		ret_all_rej.submit()

	def test_quantity_validations_and_decimal_uom(self):
		pr = self._make_purchase_receipt(qty=80, rejected_qty=20)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)

		# Zero, negative, excess, decimal on whole-number UOM
		self.assertRaises(frappe.ValidationError, create_purchase_return_from_qi, qi.name, "custom", 0)
		self.assertRaises(frappe.ValidationError, create_purchase_return_from_qi, qi.name, "custom", -5)
		self.assertRaises(StockOverReturnError, create_purchase_return_from_qi, qi.name, "custom", 101)
		self.assertRaises(frappe.ValidationError, create_purchase_return_from_qi, qi.name, "custom", 12.5)

		# Fractional UOM item allows decimal quantity
		pr_dec = self._make_purchase_receipt(item_code=self.decimal_item_code, qty=10.5, rejected_qty=2.5)
		qi_dec = self._make_quality_inspection(
			pr_dec.name, item_code=self.decimal_item_code, child_row_reference=pr_dec.items[0].name
		)
		res = create_purchase_return_from_qi(qi_dec.name, "custom", 3.25)
		self.assertEqual(res["rejected_qty"], 2.5)
		self.assertEqual(res["accepted_qty"], 0.75)

	def test_duplicate_prevention_drafts_cancellations_and_amendments(self):
		pr = self._make_purchase_receipt(qty=80, rejected_qty=20)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)

		# First return (draft): 10
		r1 = create_purchase_return_from_qi(qi.name, "custom", 10)
		ret1 = frappe.get_doc("Purchase Receipt", r1["purchase_return"])

		# Second return (submitted): 20
		r2 = create_purchase_return_from_qi(qi.name, "custom", 20)
		ret2 = frappe.get_doc("Purchase Receipt", r2["purchase_return"])
		ret2.submit()

		# Remaining should be 100 - 10 (draft) - 20 (submitted) = 70
		details = get_purchase_receipt_return_details(qi.name)
		self.assertEqual(details["remaining_returnable_qty"], 70)

		# Requesting 75 must fail
		self.assertRaises(StockOverReturnError, create_purchase_return_from_qi, qi.name, "custom", 75)

		# Delete draft ret1 -> releases 10 -> remaining becomes 80
		ret1.delete()
		self.assertEqual(get_purchase_receipt_return_details(qi.name)["remaining_returnable_qty"], 80)

		# Create another draft and discard it (docstatus = 2) -> releases qty
		r3 = create_purchase_return_from_qi(qi.name, "custom", 30)
		ret3 = frappe.get_doc("Purchase Receipt", r3["purchase_return"])
		self.assertEqual(get_purchase_receipt_return_details(qi.name)["remaining_returnable_qty"], 50)
		ret3.discard()
		self.assertEqual(get_purchase_receipt_return_details(qi.name)["remaining_returnable_qty"], 80)

		# Cancel submitted ret2 -> releases 20 -> remaining becomes 100
		ret2.reload()
		ret2.cancel()
		self.assertEqual(get_purchase_receipt_return_details(qi.name)["remaining_returnable_qty"], 100)

		# Amend cancelled ret2 as draft (20) -> reserves 20 -> remaining becomes 80
		amended = frappe.copy_doc(ret2)
		amended.amended_from = ret2.name
		amended.docstatus = 0
		amended.insert(ignore_permissions=True)
		self.assertEqual(get_purchase_receipt_return_details(qi.name)["remaining_returnable_qty"], 80)

		# Attempting to create 85 now fails
		self.assertRaises(StockOverReturnError, create_purchase_return_from_qi, qi.name, "custom", 85)

	def test_submission_blocked_if_remaining_qty_changed(self):
		pr = self._make_purchase_receipt(qty=80, rejected_qty=20)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)

		# Create draft return of 60 via QI
		res1 = create_purchase_return_from_qi(qi.name, "custom", 60)
		ret1 = frappe.get_doc("Purchase Receipt", res1["purchase_return"])

		# Create an unchecked manual draft bypassing API by temporarily copying before insert,
		# OR create second valid draft of 40 and then edit ret1?
		# Instead: create second valid draft of 40, then simulate a manual row / edit attempt:
		res2 = create_purchase_return_from_qi(qi.name, "custom", 40)
		ret2 = frappe.get_doc("Purchase Receipt", res2["purchase_return"])

		# Increasing ret2 above remaining 40 (taking ret1=60 into account) fails on validate & before_submit
		ret2.items[0].qty = -50
		ret2.items[0].received_qty = -50
		self.assertRaises(StockOverReturnError, ret2.save)

		# Also verify that if a draft existed with 50 in DB (bypassing hook via db_set), before_submit blocks it
		ret2.reload()
		frappe.db.set_value("Purchase Receipt Item", ret2.items[0].name, "qty", -50)
		frappe.db.set_value("Purchase Receipt Item", ret2.items[0].name, "received_qty", -50)
		ret2.reload()
		self.assertRaises(StockOverReturnError, ret2.submit)

		# Attempting to submit ret1 while ret2 holds 50 (60 + 50 > 100) is also blocked
		ret1.reload()
		self.assertRaises(StockOverReturnError, ret1.submit)

		# Once ret2 is restored to 40 (60 + 40 <= 100), ret1 submits cleanly
		frappe.db.set_value("Purchase Receipt Item", ret2.items[0].name, "qty", -40)
		frappe.db.set_value("Purchase Receipt Item", ret2.items[0].name, "received_qty", -40)
		ret1.reload()
		ret1.submit()
		ret2.reload()
		ret2.submit()

	def test_serial_and_batch_return_handling(self):
		# Serial-tracked item
		pr_sn = self._make_purchase_receipt(
			item_code=self.serial_item_code, qty=3, rejected_qty=2, rate=200
		)
		qi_sn = self._make_quality_inspection(
			pr_sn.name, item_code=self.serial_item_code, child_row_reference=pr_sn.items[0].name
		)
		res_sn = create_purchase_return_from_qi(qi_sn.name, "custom", 3)
		self.assertEqual(res_sn["rejected_qty"], 2)
		self.assertEqual(res_sn["accepted_qty"], 1)
		ret_sn = frappe.get_doc("Purchase Receipt", res_sn["purchase_return"])
		ret_sn.submit()
		self.assertTrue(ret_sn.items[0].serial_and_batch_bundle)
		self.assertTrue(ret_sn.items[0].rejected_serial_and_batch_bundle)

		# Batch-tracked item: rejected only then remaining accepted
		pr_bn = self._make_purchase_receipt(
			item_code=self.batch_item_code, qty=4, rejected_qty=2, rate=250
		)
		qi_bn = self._make_quality_inspection(
			pr_bn.name, item_code=self.batch_item_code, child_row_reference=pr_bn.items[0].name
		)
		res_bn_rej = create_purchase_return_from_qi(qi_bn.name, "rejected_only")
		ret_bn_rej = frappe.get_doc("Purchase Receipt", res_bn_rej["purchase_return"])
		ret_bn_rej.submit()
		self.assertTrue(ret_bn_rej.items[0].rejected_serial_and_batch_bundle)

		res_bn_acc = create_purchase_return_from_qi(qi_bn.name, "full")
		ret_bn_acc = frappe.get_doc("Purchase Receipt", res_bn_acc["purchase_return"])
		ret_bn_acc.submit()
		self.assertTrue(ret_bn_acc.items[0].serial_and_batch_bundle)

	def test_permission_validation(self):
		pr = self._make_purchase_receipt(qty=10, rejected_qty=5)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)

		prev_user = frappe.session.user
		try:
			frappe.set_user("Guest")
			self.assertRaises(frappe.PermissionError, get_purchase_receipt_return_details, qi.name)
			self.assertRaises(frappe.PermissionError, create_purchase_return_from_qi, qi.name, "full")
		finally:
			frappe.set_user(prev_user)

	def test_concurrent_return_requests_are_serialized(self):
		"""Two concurrent full-return requests for the same QI must allow only one draft."""
		pr = self._make_purchase_receipt(qty=8, rejected_qty=2, rate=500)
		qi = self._make_quality_inspection(pr.name, child_row_reference=pr.items[0].name)
		frappe.db.commit()

		site = frappe.local.site
		results = []
		errors = []
		barrier = threading.Barrier(2)

		def worker():
			frappe.init(site=site)
			frappe.connect()
			frappe.set_user("Administrator")
			frappe.db.commit()
			try:
				barrier.wait(timeout=10)
				res = create_purchase_return_from_qi(qi.name, "full")
				frappe.db.commit()
				results.append(res["purchase_return"])
			except Exception as exc:
				frappe.db.rollback()
				errors.append(exc)
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=worker), threading.Thread(target=worker)]
		try:
			for t in threads:
				t.start()
			for t in threads:
				t.join(timeout=30)

			self.assertEqual(len(results), 1, f"Expected 1 success, got results={results}, errors={errors}")
			self.assertEqual(len(errors), 1)
			self.assertIsInstance(errors[0], frappe.ValidationError)
		finally:
			# Clean up committed records created for concurrency test
			for ret_name in results:
				if frappe.db.exists("Purchase Receipt", ret_name):
					frappe.delete_doc("Purchase Receipt", ret_name, force=1, ignore_permissions=True)
			if frappe.db.exists("Quality Inspection", qi.name):
				qi_doc = frappe.get_doc("Quality Inspection", qi.name)
				if qi_doc.docstatus == 1:
					qi_doc.cancel()
				frappe.delete_doc("Quality Inspection", qi.name, force=1, ignore_permissions=True)
			if frappe.db.exists("Purchase Receipt", pr.name):
				pr_doc = frappe.get_doc("Purchase Receipt", pr.name)
				if pr_doc.docstatus == 1:
					pr_doc.cancel()
				frappe.delete_doc("Purchase Receipt", pr.name, force=1, ignore_permissions=True)
			frappe.db.commit()
