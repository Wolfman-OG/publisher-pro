"""Stage 5: reading a company straight from QuickBooks Desktop (Windows, with QuickBooks open).

connection  talks to QuickBooks through its SDK's request processor (QBXMLRP2, COM)
qbxml       the qbXML requests, and reading the answers
exporter    turns the answers into the same files QuickBooks would export (an IIF file of
            lists and the five reports), so the import goes on exactly as with exported
            files: the same checks, mapping, resume and comparison (Stage 12).
"""
