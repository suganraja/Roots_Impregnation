# RCPL Global LIVE Final Acceptance Matrix

| ID | Requirement | Status | Evidence | Remaining issue |
|---|---|---|---|---|
| R3-1 | Batch exact heading and report information | PASS | Batch PDF renders exact heading/report information and database-backed overview, assignment, movement, status and alert fields. | Advanced event/audit appears only when `include_advanced=true`. |
| R3-2 | Batch actual database values | PASS | Isolated Batch report includes database-backed batch and movement values. | None. |
| R4-1 | Basket exact heading and report information | PASS | Basket PDF renders exact heading/report information and database-backed overview, movement, duration, tracking and identity summary. | Advanced tracker/event/audit appears only when `include_advanced=true`. |
| R4-2 | Basket and Batch IDs never mixed | PASS | Basket report displays basket ID in Basket ID field and linked batch ID separately. | None. |
| R5-1 | Report ID formats and uniqueness | PASS | Batch and Basket IDs and independent sequential Report IDs passed isolated tests. | Existing-report retrieval policy verified; concurrent process stress test not yet executed. |
| R5-2 | Generated At Asia/Kolkata | PASS | PDFs contain ISO timestamp with +05:30 in isolated output. | None. |
| R6-1 | Official RCPL letterhead | NOT VERIFIED | A Roots logo is loaded, but no official PDF/DOCX letterhead, address, contact or footer template exists in the repository. | Pending approval for official letterhead source or replacement. |
| R7-1 | Complete historical/current records | PASS | `/records` is database-backed, paginated and unbounded; isolated endpoint and database tests passed. | Large-dataset browser run not completed. |
| R7-2 | Latest visit and not entered behavior | PASS | Main records implementation uses latest confirmed visit and `Not Entered` fallback. | None. |
| R8-1 | Batch and Basket click-through | PASS | Dedicated batch/basket detail endpoints and clickable frontend controls passed static integration tests. | Browser automation was not available. |
| R9-1 | Chronological movement and re-entry | PASS | Isolated Z1 1st/2nd entries and Z4 1st entry passed. | Overdue open visit not included in acceptance PDF fixture. |
| R10-1 | Advanced Details | PASS | Backend detail payloads and collapsed frontend panels expose links, events, reviews, zone history and batch assignment data. | Full identity-resolution UI history should be browser-verified. |
| R11-1 | Filters, sorting and pagination | PASS | Backend and frontend implement combined filters, sorting and pagination; targeted tests passed. | Browser-combination visual run not completed. |
| R12-1 | PDF output | PASS | Batch, Basket and Global PDFs opened and all pages rendered successfully with PyMuPDF. | Official letterhead remains unverified. |
| R12-2 | Excel output | PASS | Isolated workbook opened and Global LIVE sheet/filters/frozen header verified. | Batch/Basket/Advanced workbook sheets require further acceptance inspection. |
| R12-3 | CSV output | PASS | Isolated UTF-8 CSV opened and Basket ID data verified. | No Tamil-character corruption test fixture. |
| R13-1 | Frontend/API/backend/database E2E | PASS | Isolated API and database trace passed for details, records and exports. | Browser console/network automation not executed. |
| R14-1 | Industrial process regression | FAIL | Coordinator suite alone has 14 failing regressions; two camera mapping/API suites are not sufficient evidence. | Fix existing coordinator identity, capacity, route, LIFO and review defects. |
| R17-1 | Isolated test dataset | PASS | Isolated dataset includes batch, basket, completed visits, re-entry and open/history data. | Overdue and identity-review fixture was not visually/report rendered. |
| R18-1 | Production database safety | PASS | Read-only production verification only; production record counts remained unchanged. | None.
