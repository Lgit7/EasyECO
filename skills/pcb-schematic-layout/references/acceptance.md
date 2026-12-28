# Public PCB acceptance boundary

- A planning response is a candidate, not native DRC or manufacturing approval.
- Confirm electrical consistency using actual schematic/PCB pad-net mappings and BOM identity, preserving explicitly protected items.
- Require a separately saved/reopened candidate, current same-revision native DRC/ERC, and independently checked manufacturing outputs for claims about the manufacturing layers.
- In a route review, name the actual failed net or pad, geometry, clearance, angle, and layer. Keep uncertainty explicit. No missing file or skipped check counts as a pass.
- A design review is not physical testing or fabrication readiness. Bench testing and manufacturer-specific process requirements are separate.
- Stop on changed project, stale evidence, invalid authorization, timeout, missing geometry or unresolved blockers. Retain read-only best candidates without marking them approved.
