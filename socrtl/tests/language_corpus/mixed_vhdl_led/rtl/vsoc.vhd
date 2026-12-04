library ieee;
use ieee.std_logic_1164.all;
use work.soc_types.all;

entity vsoc is
  generic (CHANNELS : natural := 2);
  port (
    clk   : in  std_logic;
    rst   : in  std_logic;
    pld   : in  std_logic_vector(DATA_W-1 downto 0);
    go    : in  std_logic;
    txd   : out std_logic_vector(CHANNELS-1 downto 0);
    crc_o : out std_logic_vector(7 downto 0)
  );
end entity vsoc;

architecture rtl of vsoc is
  component crc_lane is                           -- a SystemVerilog module
    port (clk : in std_logic; d : in std_logic_vector(7 downto 0); q : out std_logic_vector(7 downto 0));
  end component;
  signal busy : std_logic_vector(CHANNELS-1 downto 0);
begin
  g_ch : for i in 0 to CHANNELS-1 generate
    u_tx : entity work.uart_tx
      generic map (DIV => 4 + i)
      port map (clk => clk, rst => rst, data => pld, start => go, tx => txd(i), busy => busy(i));
  end generate g_ch;
  u_crc : crc_lane port map (clk => clk, d => pld, q => crc_o);
end architecture rtl;
