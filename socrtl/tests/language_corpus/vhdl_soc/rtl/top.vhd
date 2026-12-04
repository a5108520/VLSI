library ieee;
use ieee.std_logic_1164.all;
use work.soc_pkg.all;

entity top is
  generic (N : natural := N_LEAF; WIDE : boolean := true);
  port (
    clk   : in  std_logic;
    rst   : in  std_logic;
    scan  : in  std_logic;
    d_in  : in  std_logic_vector(15 downto 0);
    q_out : out std_logic_vector(15 downto 0)
  );
end entity top;

architecture rtl of top is
  component leaf is
    generic (W : natural := 8);
    port (clk, rst : in std_logic; din : in std_logic_vector(W-1 downto 0); en : in std_logic;
          sel : in std_logic_vector(1 downto 0);
          dout : out std_logic_vector(W-1 downto 0); flag : out std_logic);
  end component;
  signal lo, hi : std_logic_vector(7 downto 0);
  signal go : std_logic;
  signal spare : std_logic_vector(3 downto 0);
begin
  go <= '1';
  u_lo : entity work.leaf
    generic map (W => 8)
    port map (clk => clk, rst => rst, din => d_in(7 downto 0), en => go, sel => "00", dout => lo, flag => open);
  u_hi : leaf
    port map (clk => clk, rst => rst, din => d_in(15 downto 8), en => go, sel => "01", dout => hi, flag => open);
  g_if : if WIDE generate
    u_wide : entity work.leaf
      generic map (W => 8)
      port map (clk => clk, rst => rst, din => lo, en => go, sel => "11", dout => open, flag => open);
  end generate g_if;
  g_arr : for i in 0 to N-1 generate
    u_arr : entity work.leaf
      port map (clk => clk, rst => rst, din => hi, en => scan, sel => "00", dout => open, flag => open);
  end generate g_arr;
  q_out <= hi & lo;
end architecture rtl;
