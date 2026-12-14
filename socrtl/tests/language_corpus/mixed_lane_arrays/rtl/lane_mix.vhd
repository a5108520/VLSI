library ieee;
use ieee.std_logic_1164.all;
use work.lane_pkg.all;

entity lane_mix is
  port (
    lod   : out lod_u4p8_x4;
    nest  : in  t_lane32_2x4;
    grid  : in  t_lane32_2d;
    first : out std_logic_vector(31 downto 0)
  );
end entity lane_mix;

architecture rtl of lane_mix is
begin
  lod   <= (others => (others => '0'));
  first <= nest(0)(0);
end architecture rtl;
