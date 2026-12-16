---
name: extract_dispatch_slots
version: v1
purpose: Extract e-way bill dispatch slot hints from owner text or transcript.
output_schema: DispatchSlots
changelog:
  - v1: Initial Appendix C.3 specification
---

Extract nullable strings from `<data>`:
customer_name, invoice_no, vehicle_no_as_given, destination_place, destination_pincode, transporter_name, distance_km_as_given.
Never invent missing slots.
