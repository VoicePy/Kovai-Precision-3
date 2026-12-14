import frappe
from frappe.utils import today, add_to_date

def send_warranty_details(customer, doc_name, attachment=None):

    frappe.send_mail(
        receipients=[customer],
        subject="Warranty Activation Update from KPE!",
        message="Your warranty activation details are attached.",
        attachment=attachment or []
    )

    frappe.db.set_value("Warranty Activation Registration", doc_name, "email_status", "Sent")


def notify_warranty_expire():

    notify_list = frappe.get_all("Warranty Activation Registration", filters=[["approval_status","=", "Approved"], ["warranty_end_date", "=", add_to_date(today(), days=30)]], pluck="customer_email")
   
    frappe.sendmail(
        recepients = notify_list,
        subject = "Warranty Expires in 30 days!"
    )