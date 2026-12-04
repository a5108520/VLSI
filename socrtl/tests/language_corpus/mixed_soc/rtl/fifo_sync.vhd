library ieee;
use ieee.std_logic_1164.all;
use work.soc_types.all;

entity fifo_sync is
  generic (W : natural := DATA_W; DEPTH : natural := FIFO_DEPTH);
  port (
    clk   : in  std_logic;
    rst   : in  std_logic;
    wr_en : in  std_logic;
    rd_en : in  std_logic;
    din   : in  std_logic_vector(W-1 downto 0);
    dout  : out std_logic_vector(W-1 downto 0);
    full  : out std_logic;
    empty : out std_logic
  );
end entity fifo_sync;

architecture rtl of fifo_sync is
  signal r : std_logic_vector(W-1 downto 0);
  signal v : std_logic;
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' then
        v <= '0';
      elsif wr_en = '1' then
        r <= din;
        v <= '1';
      elsif rd_en = '1' then
        v <= '0';
      end if;
    end if;
  end process;
  dout  <= r;
  full  <= v;
  empty <= not v;
end architecture rtl;
