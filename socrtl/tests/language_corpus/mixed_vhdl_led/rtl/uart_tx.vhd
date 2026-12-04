library ieee;
use ieee.std_logic_1164.all;
use work.soc_types.all;

entity uart_tx is
  generic (DIV : natural := 4);
  port (
    clk   : in  std_logic;
    rst   : in  std_logic;
    data  : in  std_logic_vector(DATA_W-1 downto 0);
    start : in  std_logic;
    tx    : out std_logic;
    busy  : out std_logic
  );
end entity uart_tx;

architecture rtl of uart_tx is
  signal sh  : std_logic_vector(9 downto 0);
  signal act : std_logic;
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' then
        sh  <= (others => '1');
        act <= '0';
      elsif start = '1' then
        sh  <= '1' & data & '0';
        act <= '1';
      else
        sh  <= '1' & sh(9 downto 1);
      end if;
    end if;
  end process;
  tx   <= sh(0);
  busy <= act;
end architecture rtl;
