library ieee;
use ieee.std_logic_1164.all;

-- a FUNCTION generic (interface function: no default value, no subtype, no body); not instantiated from SV
entity fn_generic_box is
  generic (
    n : positive := 4;
    function f (x : integer) return integer
  );
  port (
    a : in  std_logic_vector(f(n)-1 downto 0);
    y : out std_logic
  );
end entity fn_generic_box;

architecture rtl of fn_generic_box is
begin
  y <= a(0);
end architecture rtl;
