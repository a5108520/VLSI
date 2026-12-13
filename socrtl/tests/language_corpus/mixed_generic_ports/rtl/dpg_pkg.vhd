-- integer helpers used in port ranges (functions: the SV side cannot see them, the bridge must evaluate them)
package dpg_pkg is
  function dpg_max(a : integer; b : integer) return integer;
  function dpg_log2c(n : natural) return natural;
end package dpg_pkg;

package body dpg_pkg is
  function dpg_max(a : integer; b : integer) return integer is
  begin
    if a > b then
      return a;
    end if;
    return b;
  end function dpg_max;

  -- ceil(log2(n)): the smallest r with 2**r >= n
  function dpg_log2c(n : natural) return natural is
    variable r : natural := 0;
    variable v : natural := 1;
  begin
    while v < n loop
      v := v * 2;
      r := r + 1;
    end loop;
    return r;
  end function dpg_log2c;
end package body dpg_pkg;
