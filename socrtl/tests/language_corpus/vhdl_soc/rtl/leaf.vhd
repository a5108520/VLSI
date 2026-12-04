library ieee;
use ieee.std_logic_1164.all;
use work.soc_pkg.all;

entity leaf is
  generic (W : natural := W_DEF);
  port (
    clk  : in  std_logic;
    rst  : in  std_logic;
    din  : in  std_logic_vector(W-1 downto 0);
    en   : in  std_logic;
    sel  : in  std_logic_vector(1 downto 0);
    dout : out std_logic_vector(W-1 downto 0);
    flag : out std_logic
  );
end entity leaf;

architecture rtl of leaf is
  signal r : std_logic_vector(W-1 downto 0);
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' then
        r <= (others => '0');
      elsif en = '1' then
        case sel is
          when "00" => r <= din;
          when others => r <= not din;
        end case;
      end if;
    end if;
  end process;
  dout <= r;
  flag <= '1' when r = din else '0';
end architecture rtl;
