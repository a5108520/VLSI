library ieee;
use ieee.std_logic_1164.all;

-- arrays of vectors (lanes): the SV side must see an unpacked array of packed elements, not one packed [n-1:0]
package lane_pkg is
  type t_lane6  is array (natural range <>) of std_logic_vector(5 downto 0);
  type t_lane32 is array (natural range <>) of std_logic_vector(31 downto 0);
end package lane_pkg;
