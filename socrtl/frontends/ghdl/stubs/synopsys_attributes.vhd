-- SoC Builder stub of the Synopsys "attributes" package (library synopsys), analysed only with GHDL -fsynopsys.
-- Synthesis attribute DECLARATIONS only (what `use synopsys.attributes.all;` makes visible); they do not change the
-- structure SoC Builder models. Not the Synopsys file: names as documented for Design Compiler.
package attributes is
  attribute async_set_reset           : string;
  attribute sync_set_reset            : string;
  attribute async_set_reset_local     : string;
  attribute sync_set_reset_local      : string;
  attribute async_set_reset_local_all : string;
  attribute sync_set_reset_local_all  : string;
  attribute one_hot                   : string;
  attribute one_cold                  : string;
  attribute infer_mux                 : string;
  attribute infer_multibit            : string;
  attribute dont_infer_multibit       : string;
  attribute implementation            : string;
  attribute dont_touch                : boolean;
  attribute dont_touch_network        : boolean;
  attribute keep                      : boolean;
  attribute state_vector              : string;
  attribute label_applies_to          : string;
  attribute map_to_module             : string;
  attribute return_port_name          : string;
  attribute arrival                   : real;
  attribute fall_arrival              : real;
  attribute rise_arrival              : real;
  attribute max_delay                 : real;
  attribute max_transition            : real;
  attribute load                      : real;
  attribute drive_strength            : real;
  attribute equal                     : string;
  attribute opposite                  : string;
  attribute logic_zero                : boolean;
  attribute logic_one                 : boolean;
end attributes;
