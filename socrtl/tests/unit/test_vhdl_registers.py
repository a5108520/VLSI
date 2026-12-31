"""Register suggestions from a compiled VHDL design: every copy of a register block is listed."""

from __future__ import annotations

from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.spec_registers import suggest_registers

REGS = """library ieee;
use ieee.std_logic_1164.all;

entity regs is
  port (clk, psel, pwrite, busy : in std_logic;
        paddr : in std_logic_vector(7 downto 0);
        pwdata : in std_logic_vector(31 downto 0);
        prdata : out std_logic_vector(31 downto 0));
end entity regs;

architecture rtl of regs is
  constant A_CTRL : std_logic_vector(7 downto 0) := x"00";
  signal ctrl_q : std_logic_vector(31 downto 0);
begin
  write : process (clk)
  begin
    if rising_edge(clk) then
      if psel = '1' and pwrite = '1' then
        case paddr is
          when A_CTRL => ctrl_q <= pwdata;
          when others => null;
        end case;
      end if;
    end if;
  end process;

  read : process (paddr, ctrl_q, busy)
  begin
    prdata <= (others => '0');
    case paddr is
      when A_CTRL => prdata <= ctrl_q;
      when x"04" => prdata(0) <= busy;
      when others => null;
    end case;
  end process;
end architecture rtl;
"""
TOP = """library ieee;
use ieee.std_logic_1164.all;

entity top is
  port (clk, psel, pwrite, busy : in std_logic;
        paddr : in std_logic_vector(7 downto 0);
        pwdata : in std_logic_vector(31 downto 0);
        rd0, rd1 : out std_logic_vector(31 downto 0));
end entity top;

architecture rtl of top is
begin
  u_a : entity work.regs port map (clk => clk, psel => psel, pwrite => pwrite, busy => busy, paddr => paddr, pwdata => pwdata, prdata => rd0);
  u_b : entity work.regs port map (clk => clk, psel => psel, pwrite => pwrite, busy => busy, paddr => paddr, pwdata => pwdata, prdata => rd1);
end architecture rtl;
"""


def test_every_copy_of_a_vhdl_register_block_is_listed(tmp_path):
    (tmp_path / "regs.vhd").write_text(REGS, encoding="utf-8")
    (tmp_path / "top.vhd").write_text(TOP, encoding="utf-8")
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: r, top: top}\nsources:\n  - {language: vhdl, files: [regs.vhd, top.vhd]}\n',
        encoding="utf-8")
    model = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    got = sorted((r["block"], r["offset"], r["name"], r["access"], r["bits"]) for r in suggest_registers(model, "top"))
    assert got == [(block, offset, name, access, bits) for block in ("u_a", "u_b")
                   for offset, name, access, bits in (('x"00"', "ctrl_q", "RW", "31:0"), ('x"04"', "busy", "RO", "0"))]