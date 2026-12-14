-- VHDL names are case-insensitive: the SV instance writes ADDRESS_W / CLK / ADDR for Address_W / Clk / Addr
library ieee; use ieee.std_logic_1164.all;
entity Twiddle_AddVolume is
  generic (Address_W : integer);
  port (Clk : in std_logic; Addr : out std_logic_vector(Address_W-1 downto 0));
end entity;
architecture rtl of Twiddle_AddVolume is begin Addr <= (others => Clk); end architecture;
