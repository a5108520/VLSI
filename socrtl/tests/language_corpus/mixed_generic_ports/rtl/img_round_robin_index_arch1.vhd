library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.dpg_pkg.all;

-- port widths depend on a generic WITHOUT a default and on package functions
entity img_round_robin_index_arch1 is
  generic (
    width         : positive;
    hold_previous : std_logic := '1'
  );
  port (
    valids         : in  std_logic_vector(width-1 downto 0);
    previous_index : in  std_logic_vector(dpg_max(1, dpg_log2c(width))-1 downto 0);
    next_index     : out std_logic_vector(dpg_max(1, dpg_log2c(width))-1 downto 0)
  );
end entity img_round_robin_index_arch1;

architecture rtl of img_round_robin_index_arch1 is
  signal pick : unsigned(dpg_max(1, dpg_log2c(width))-1 downto 0);
begin
  process (valids, previous_index)
  begin
    pick <= unsigned(previous_index);
    for i in 0 to width-1 loop
      if valids(i) = '1' then
        pick <= to_unsigned(i, pick'length);
      end if;
    end loop;
  end process;
  next_index <= std_logic_vector(pick) when hold_previous = '0' else previous_index;
end architecture rtl;
