library ieee;
use ieee.std_logic_1164.all;

entity mux4 is
  port (
    in0 : in  std_logic_vector(7 downto 0);
    in1 : in  std_logic_vector(7 downto 0);
    in2 : in  std_logic_vector(7 downto 0);
    in3 : in  std_logic_vector(7 downto 0);
    sel : in  std_logic_vector(1 downto 0);
    y   : out std_logic_vector(7 downto 0)
  );
end entity mux4;

architecture rtl of mux4 is
begin
  process (in0, in1, in2, in3, sel)
  begin
    case sel is
      when "00"   => y <= in0;
      when "01"   => y <= in1;
      when "10"   => y <= in2;
      when others => y <= in3;
    end case;
  end process;
end architecture rtl;
