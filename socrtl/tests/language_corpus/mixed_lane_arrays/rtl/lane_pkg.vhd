library ieee;
use ieee.std_logic_1164.all;

-- arrays of vectors (lanes): the SV side must see an unpacked array of packed elements, not one packed [n-1:0]
package lane_pkg is
  type t_lane6  is array (natural range <>) of std_logic_vector(5 downto 0);
  type t_lane32 is array (natural range <>) of std_logic_vector(31 downto 0);
  -- a NAMED constrained array type (the range is in the type, not at the port), like lod_U4p8_x4
  type lod_u4p8_x4 is array (0 to 3) of std_logic_vector(11 downto 0);
  -- two levels: an array of lane arrays, and a two-dimensional array (both [2][4] of 32 bits on the SV side)
  type t_lane32_x4 is array (0 to 3) of std_logic_vector(31 downto 0);
  type t_lane32_2x4 is array (0 to 1) of t_lane32_x4;
  type t_lane32_2d is array (0 to 1, 0 to 3) of std_logic_vector(31 downto 0);
end package lane_pkg;
