# Copyright (c) 2026, SD and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from frappe.utils import add_to_date


class WarrantyActivationRegistration(Document):
	def validate(self):

		check_values = frappe.get_value("Serial No", self.serial_number, ["name","customer"], as_dict=True)

		if self.serial_number != check_values.name:
			frappe.throw("Serial Number Does not match records.")

		# if self.retailer != check_values.customer:
		# 	frappe.throw("Retailer Name and Serial Number does not match records.")
	
		warranty_done = frappe.get_all(
			"Warranty Activation Registration",
			filters={
				"serial_number": self.serial_number,
				"approval_status": ["in", ["Pending", "Approved", "Rejected"]],
				"name": ["!=", self.name]
			}
		)


		if warranty_done:
			frappe.throw("Warranty Activation is already in process.")

		

	def before_save(self):

		serial_no = frappe.get_doc("Serial No", self.serial_number)

		self.item = serial_no.item_code

		item_details = frappe.db.get_value("Item",self.item, ["item_name","warranty_period"],as_dict=True)

		serial_no.db_set("warranty_period", item_details.warranty_period)

		self.item_name = item_details.item_name

		self.warranty_period_days = item_details.warranty_period

		self.warranty_start_date = self.purchase_date

		self.warranty_end_date = add_to_date(self.warranty_start_date, days = int(item_details.warranty_period))

		

	def on_update(self):
		if self.approval_status not in ["Draft"] and self.email_status != "Sent":

			pdf = frappe.get_print("Warranty Activation Registration", self.name, print_format = "")

			

			frappe.enqueue(
				method="kovaiprecision.email_send.send_warranty_email",
				customer = [self.customer_email],
				doc_name=self.name,
				attachment = pdf if pdf else None,
				enqueue_after_commit=True
			)