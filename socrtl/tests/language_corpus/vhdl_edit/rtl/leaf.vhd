library ieee;
use ieee.std_logic_1164.all;

entity leaf is
  generic (W : natural := 4);
  port (
    clk    : in  std_logic;  -- the clock
    a, b   : in  std_logic;
    e1, e2 : in  std_logic := '0';
    en_i   : in  std_logic := '1';
    d      : in  std_logic_vector(W-1 downto 0);
    dbg    : out std_logic;
    q      : out std_logic_vector(W-1 downto 0)  -- registered
  );
end entity leaf;

architecture rtl of leaf is
  signal r      : std_logic_vector(W-1 downto 0);
  signal t1, t2 : std_logic;
begin
  process (clk)
  begin
    if rising_edge(clk) then
      r <= d;
    end if;
  end process;
  t1 <= a and b;
  q  <= r;
end architecture rtl;
