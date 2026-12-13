library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.lane_pkg.all;

entity lane_alu is
  generic (lanes : positive := 4);
  port (
    x_lsbs : in  t_lane6(lanes-1 downto 0);
    y_lsbs : in  t_lane6(lanes-1 downto 0);
    z      : out t_lane32(lanes-1 downto 0)
  );
end entity lane_alu;

architecture rtl of lane_alu is
begin
  g_lane : for i in 0 to lanes-1 generate
    z(i) <= std_logic_vector(resize(unsigned(x_lsbs(i)) * unsigned(y_lsbs(i)), 32));
  end generate;
end architecture rtl;
