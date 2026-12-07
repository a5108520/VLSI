# IO Studio documentation

IO Studio creates and maintains `.io` files (one per module) from the compiled design, rulesets and existing `.io` files.
The guides ship with SoC Builder (inside the package, so the installed app can show them: **Help** menu, or the *Guide*
button in IO Studio):

| Guide | For | File |
|---|---|---|
| IO Studio guide | using IO Studio step by step (GUI and `socbuilder io`) | [socrtl/iostudio/docs/IO_STUDIO_GUIDE.md](../socrtl/iostudio/docs/IO_STUDIO_GUIDE.md) |
| Writing rulesets | the YAML format of your own rules: keys, conditions, actions, priority, a complete example | [socrtl/iostudio/docs/RULESET_FORMAT.md](../socrtl/iostudio/docs/RULESET_FORMAT.md) |
| Renesas IO rules | the column rules IO Studio follows (reference) | [socrtl/iostudio/docs/RENESAS_IO_RULES.md](../socrtl/iostudio/docs/RENESAS_IO_RULES.md) |

Shipped rulesets: [socrtl/iostudio/rulesets/](../socrtl/iostudio/rulesets/) (`baseline.yaml`, always loaded; `examples/`).
Example files: [socrtl/iostudio/examples/](../socrtl/iostudio/examples/).
