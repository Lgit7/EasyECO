---
name: pcb-schematic-layout
description: Evidence-led PCB layout, routing, and review. Public general guidance only.
---

Use the actual saved schematic and PCB as the source. Trace component references, pad numbers and nets; never infer a pin role, polarity, footprint or layer rule from a name alone.

1. Bind the source and work on a separate copy. Preserve protected geometry, fixed components, netlist, BOM, explicit outline and user constraints. Do not mutate the original.
2. Group functional circuitry using actual connectivity. Identify placement-critical components, shortest feedback and bypass loops, return paths, mechanical connectors and keepouts. Use exact pad positions and courtyards, not a screenshot or unrelated example alone.
3. Compare meaningful alternatives. Inspect area, pin-pair separation, critical-net lengths, congestion, orientation, clearances and layer transitions. Fewer vias alone do not demonstrate a better design. Do not enlarge the requested outline to make routing easier.
4. Check actual copper, not just the proposed route: continuity, inter-net clearance, minimum trace width, drill and mask, netlist equality, no disconnected islands and correct copper-plane connectivity. Keep source-to-result evidence.
5. Verify readable parts and labels, soldering access, mechanical clearance and manufacturer constraints. Teardrops require explicit contact geometry and native/CAM verification, never blanket cosmetic additions.
6. Unverified geometry, missing source, unknown electrical roles or incomplete native reports must remain needs-review. No approval, signature, physical safety assurance or fabrication-ready claim may be invented.

The public guide contains no private reference-board facts. Optional user-provided references must be authorized, independently verified and kept local.
