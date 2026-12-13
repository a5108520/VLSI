-- VHDL-2008 generic package: its functions are reached through an instance (no body of their own)
package gen_fn_pkg is
  generic (k : integer);
  function scale(n : integer) return integer;
end package gen_fn_pkg;

package body gen_fn_pkg is
  function scale(n : integer) return integer is
  begin
    return n * k;
  end function scale;
end package body gen_fn_pkg;
