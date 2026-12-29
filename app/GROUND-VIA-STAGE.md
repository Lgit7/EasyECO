# Ground-via rework in the standard PCB workflow (optional, explicit)
The regular copper stage now has a narrowly scoped local rework step. It is
disabled when the project policy lacks `ground_via_rework`. Existing programs
continue their old path unchanged. It does not call external services.

For the normal full Skill flow, use the existing policy-file entry point. In
addition to the ordinary policy, bind the actual starting PCB digest and opt in:

```json
{
  "source_pcb_sha256": "<64-hex SHA256 of the actual starting PCB document>",
  "ground_via_rework": {
    "authorized": true,
    "pairs": [["<real designator>.<real GND pin>", "<another real GND pin>"]],
    "allowed_od_mil": [24, 26, 28],
    "proof_margin_mm": 0.0152,
    "clearance_margin_mm": 0.004
  }
}
```

The numbers above are example policy inputs, not universal fabrication rules.
The user's actual stack-up, fabrication limits, real netlist anchors, grounded
copper plan, allowed finished via sizes and margins determine eligibility.
Unknown or incompatible two-layer geometry, multi-ground domains or stale
source constraints are refused. This optional policy may not be combined with
the independent rail/via insertion ECO in the same copper-stage trial.

The step first preserves the ordinary copper candidate. It exports actual
copper, drills, native checks and both-face figures. Only positive predicted
ground-width improvement with explicit extra tolerance may generate another
copy. That copy is natively re-poured, reopened and captured independently.
The stage's protected-scope gate repeats the actual bound proposal and rechecks
both revisions' connectivity, ground and foreign copper, actual drilled-hole
inventory, actual enlarged flashes, board/clearance margins, same revision
visual evidence and planar widths. It must preserve every existing trace,
component, outline, exclusion, copper definition and prior teardrop; only
the authorized eligible existing GND via outer diameter may enlarge. If any
proof is missing, the geometry worsens, or the actual measured improvement
does not materialize, retain the old normal copper candidate. If protected
input unexpectedly changes, stop rather than presenting a damaged baseline.

The enlarged via candidate remains needs_review and goes through the existing
finish/independent review path. A planar-width witness does not establish
plated-barrel ampacity, thermal rise, AC return current, field coupling or
manufacturing approval. No manufacturing signature or final pass is generated.
This patch connects the existing policy-file Agent entry; there is no new
desktop checkbox or installed build replacement.
