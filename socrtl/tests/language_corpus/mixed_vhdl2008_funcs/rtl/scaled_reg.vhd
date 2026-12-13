library ieee;
use ieee.std_logic_1164.all;
use work.fn_inst_pkg.all;  -- scale() of the instance: k = 3

-- a port range through a function of an INSTANTIATED generic package
entity scaled_reg is
  generic (width : positive := 2);
  port (
    clk : in  std_logic;
    d   : in  std_logic_vector(scale(width)-1 downto 0);
    q   : out std_logic_vector(scale(width)-1 downto 0)
  );
end entity scaled_reg;

architecture rtl of scaled_reg is
  signal r : std_logic_vector(scale(width)-1 downto 0);
begin
  process (clk)
  begin
    if rising_edge(clk) then
      r <= d;
    end if;
  end process;
  q <= r;
end architecture rtl;
