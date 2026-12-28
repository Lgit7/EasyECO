# Public layout and routing rules

- Determine board dimensions, stack-up, port positions, true footprint/keepout envelope and assembly constraints before placing critical components.
- Define functional groups from the netlist. Keep decoupling near the relevant supply and return pins; keep feedback loops short, and keep noisy switching regions separate from sensitive analog returns as required by the circuit.
- Where constraints permit, arrange related passives consistently, with readable labels and enough pad and tool clearance to assemble the board. Do not route unrelated traces through pad gaps without the required clearance.
- Prioritize critical paths, avoid unnecessary detours or layer changes, and protect existing verified routes. Respect explicit trace widths, board-edge keepout, copper geometry and physical layer constraints. Use actual trial metrics rather than assuming a model plan is feasible.
- Rebuild copper pours and evaluate their actual connectivity; isolated islands, unintended shorts, slivers and return discontinuities are blockers where relevant.
- Review all potential teardrop contact classes and use same-revision manufacturing evidence. A visual teardrop mark is not proof of copper geometry.
- During bounded rework preserve source/scope, fixed geometry, board size and minimum widths. Use actual independent review feedback and local metrics. Stop at the authorized budget or no progress; a rejected best candidate remains read-only.
