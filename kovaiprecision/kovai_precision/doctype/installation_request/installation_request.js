// Copyright (c) 2026, SD and contributors
// For license information, please see license.txt

frappe.ui.form.on("Installation Request", {
    refresh(frm) {
        if (frm.doc.status === "Approved") {
            frm.add_custom_button("Assign Technician", () => {
                let d = new frappe.ui.Dialog({
                    title: "Assign Technician",
                    fields: [
                        {
                            fieldname: "technician",
                            fieldtype: "Link",
                            options: "User",
                            label: "Technician",
                            reqd: 1
                        },
                        {
                            fieldname: "installation_date",
                            fieldtype: "Date",
                            label: "Installation Date",
                            reqd: 1
                        }
                    ],
                    primary_action_label: "Assign",
                    primary_action: function (values) {
                        frm.set_value({
                            "assigned_technician": values.technician,
                            "assigned_date": values.installation_date,
                            "installation_status": "Assigned"
                        }).then(() => {
                            frm.save().then(()=>{
                                d.hide();
                            })
                        });
                    }
                });
                d.show();
            })
        }
    },
});
