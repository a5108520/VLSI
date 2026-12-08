library ieee;
use ieee.std_logic_1164.all;

entity etop is
  port (
    clk : in  std_logic;
    x   : in  std_logic_vector(3 downto 0);
    y   : out std_logic_vector(3 downto 0)
  );
end entity etop;

architecture rtl of etop is
begin
  u_a : entity work.leaf
    generic map (W => 4)
    port map (
      clk  => clk,   -- clock
      a    => '1',
      b    => x(0),
      en_i => x(1),
      d    => x,
      dbg  => open,
      q    => y
    );
  u_s : entity work.stub;
end architecture rtl;
