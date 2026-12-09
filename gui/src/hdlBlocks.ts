// More common blocks for the RTL editor (completion + "Insert block…"). @CLK@ / @RSTEDGE@ / @RSTCOND@ / @RST@ are the
// clock / reset of the module under the cursor (see expandSnippet in editorIntel). Monaco snippet syntax: ${n:default},
// $0 = final cursor, \\$ = a literal $ (system functions).
import type { Snip } from "./editorIntel";

const b = (group: string, label: string, doc: string, body: string): Snip => ({ group, label, doc, body });

/** SystemVerilog: added to the base library */
export const SV_MORE: Snip[] = [
  // ---------------------------------------------------------------- memories and FIFOs
  b("Memories & FIFOs", "sync_fifo", "synchronous FIFO (DEPTH a power of 2), full / empty",
    "// DEPTH must be a power of 2\nlocalparam int ${1:DEPTH} = ${2:16};\nlocalparam int ${3:FW} = ${4:8};\nlocalparam int ${5:fifo}_AW = \\$clog2(${1:DEPTH});\n" +
    "logic [${3:FW}-1:0] ${5:fifo}_mem [${1:DEPTH}];\nlogic [${5:fifo}_AW:0] ${5:fifo}_wptr, ${5:fifo}_rptr;\n" +
    "assign ${6:full}  = (${5:fifo}_wptr[${5:fifo}_AW] != ${5:fifo}_rptr[${5:fifo}_AW]) &&\n               (${5:fifo}_wptr[${5:fifo}_AW-1:0] == ${5:fifo}_rptr[${5:fifo}_AW-1:0]);\n" +
    "assign ${7:empty} = (${5:fifo}_wptr == ${5:fifo}_rptr);\nassign ${8:rdata} = ${5:fifo}_mem[${5:fifo}_rptr[${5:fifo}_AW-1:0]];\n\n" +
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${5:fifo}_wptr <= '0;\n\t\t${5:fifo}_rptr <= '0;\n\tend else begin\n" +
    "\t\tif (${9:wr_en} && !${6:full})  ${5:fifo}_wptr <= ${5:fifo}_wptr + 1'b1;\n\t\tif (${10:rd_en} && !${7:empty}) ${5:fifo}_rptr <= ${5:fifo}_rptr + 1'b1;\n\tend\nend\n" +
    "always_ff @(posedge @CLK@) begin\n\tif (${9:wr_en} && !${6:full}) ${5:fifo}_mem[${5:fifo}_wptr[${5:fifo}_AW-1:0]] <= ${11:wdata};\nend$0"),
  b("Memories & FIFOs", "ram_sp", "single-port RAM, synchronous read (read-first)",
    "logic [${1:31}:0] ${2:ram} [${3:1024}];\nalways_ff @(posedge @CLK@) begin\n\tif (${4:we}) ${2:ram}[${5:addr}] <= ${6:wdata};\n\t${7:rdata} <= ${2:ram}[${5:addr}];\nend$0"),
  b("Memories & FIFOs", "ram_dp", "simple dual-port RAM: one write port, one synchronous read port",
    "logic [${1:31}:0] ${2:ram} [${3:1024}];\nalways_ff @(posedge @CLK@) begin\n\tif (${4:we}) ${2:ram}[${5:waddr}] <= ${6:wdata};\nend\n" +
    "always_ff @(posedge @CLK@) begin\n\t${7:rdata} <= ${2:ram}[${8:raddr}];\nend$0"),
  b("Memories & FIFOs", "rom_case", "ROM as a case table",
    "always_comb begin\n\tunique case (${1:addr})\n\t\t${2:2'd0}: ${3:dout} = ${4:8'h00};\n\t\t${5:2'd1}: ${3:dout} = ${6:8'h01};\n\t\tdefault: ${3:dout} = '0;\n\tendcase\nend$0"),
  // ---------------------------------------------------------------- CDC and reset
  b("CDC & reset", "reset_sync", "reset synchronizer: asynchronous assert, synchronous release",
    "logic [1:0] ${1:rst}_sync;\nalways_ff @(posedge @CLK@ or negedge ${2:arst_n}) begin\n\tif (!${2:arst_n}) ${1:rst}_sync <= '0;\n" +
    "\telse ${1:rst}_sync <= {${1:rst}_sync[0], 1'b1};\nend\nassign ${3:rst_n_sync} = ${1:rst}_sync[1];$0"),
  b("CDC & reset", "pulse_sync", "pulse synchronizer (toggle): a one-cycle pulse into another clock domain",
    "// source domain: each pulse toggles a level\nlogic ${1:p}_tgl_src;\nalways_ff @(posedge ${2:clk_src} or negedge ${3:rst_src_n}) begin\n" +
    "\tif (!${3:rst_src_n}) ${1:p}_tgl_src <= 1'b0;\n\telse if (${4:pulse_src}) ${1:p}_tgl_src <= ~${1:p}_tgl_src;\nend\n" +
    "// destination domain: the synchronized level changed = one pulse\nlogic [2:0] ${1:p}_tgl_dst;\nalways_ff @(posedge ${5:clk_dst} or negedge ${6:rst_dst_n}) begin\n" +
    "\tif (!${6:rst_dst_n}) ${1:p}_tgl_dst <= '0;\n\telse ${1:p}_tgl_dst <= {${1:p}_tgl_dst[1:0], ${1:p}_tgl_src};\nend\n" +
    "assign ${7:pulse_dst} = ${1:p}_tgl_dst[2] ^ ${1:p}_tgl_dst[1];$0"),
  b("CDC & reset", "gray_counter", "binary + Gray counter (for pointers crossing clock domains)",
    "logic [${1:3}:0] ${2:bin}_q, ${2:bin}_next, ${3:gray}_q;\nassign ${2:bin}_next = ${2:bin}_q + ${4:inc};\n" +
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${2:bin}_q  <= '0;\n\t\t${3:gray}_q <= '0;\n\tend else begin\n" +
    "\t\t${2:bin}_q  <= ${2:bin}_next;\n\t\t${3:gray}_q <= ${2:bin}_next ^ (${2:bin}_next >> 1);\n\tend\nend$0"),
  // ---------------------------------------------------------------- handshake / arbitration
  b("Handshake & arbitration", "skid_buffer", "valid / ready register slice (skid buffer): full throughput, registered ready",
    "logic [${1:31}:0] ${2:sk}_data_q, ${2:sk}_skid_q;\nlogic ${2:sk}_valid_q, ${2:sk}_skid_valid_q;\n" +
    "assign ${3:in_ready}  = !${2:sk}_skid_valid_q;\nassign ${4:out_valid} = ${2:sk}_valid_q;\nassign ${5:out_data}  = ${2:sk}_data_q;\n" +
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${2:sk}_valid_q      <= 1'b0;\n\t\t${2:sk}_skid_valid_q <= 1'b0;\n\tend else begin\n" +
    "\t\tif (${2:sk}_valid_q && ${6:out_ready}) begin                // output taken\n" +
    "\t\t\t${2:sk}_valid_q      <= ${2:sk}_skid_valid_q || (${7:in_valid} && ${3:in_ready});\n\t\t\t${2:sk}_skid_valid_q <= 1'b0;\n" +
    "\t\tend else if (!${2:sk}_valid_q) begin                        // output empty\n\t\t\t${2:sk}_valid_q      <= ${7:in_valid} && ${3:in_ready};\n" +
    "\t\tend else if (${7:in_valid} && ${3:in_ready}) begin          // output stalled: park the input\n\t\t\t${2:sk}_skid_valid_q <= 1'b1;\n\t\tend\n\tend\nend\n" +
    "always_ff @(posedge @CLK@) begin\n\tif (${2:sk}_valid_q && ${6:out_ready}) ${2:sk}_data_q <= ${2:sk}_skid_valid_q ? ${2:sk}_skid_q : ${8:in_data};\n" +
    "\telse if (!${2:sk}_valid_q) ${2:sk}_data_q <= ${8:in_data};\n\telse if (${7:in_valid} && ${3:in_ready}) ${2:sk}_skid_q <= ${8:in_data};\nend$0"),
  b("Handshake & arbitration", "rr_arbiter", "round-robin arbiter: one-hot grant, rotates after each grant",
    "localparam int ${1:N} = ${2:4};\nlogic [${1:N}-1:0] ${3:req}, ${4:gnt};\nlogic [${1:N}-1:0] ${5:rr}_mask_q, ${5:rr}_masked;     // mask: requesters after the last grant\n" +
    "assign ${5:rr}_masked = ${3:req} & ${5:rr}_mask_q;\n" +
    "assign ${4:gnt} = (|${5:rr}_masked) ? (${5:rr}_masked & (~${5:rr}_masked + 1'b1))   // lowest masked request\n" +
    "                       : (${3:req} & (~${3:req} + 1'b1));                  // else the lowest request\n" +
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${5:rr}_mask_q <= '1;\n\telse if (|${4:gnt}) ${5:rr}_mask_q <= ~((${4:gnt} << 1) - 1'b1);   // the bits above the grant\nend$0"),
  b("Handshake & arbitration", "req_ack", "4-phase request / acknowledge (requester side)",
    "typedef enum logic [1:0] {${1:H}_IDLE, ${1:H}_REQ, ${1:H}_WAIT} ${1:H}_t;\n${1:H}_t ${2:hs}_q;\n" +
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${2:hs}_q <= ${1:H}_IDLE;\n\t\t${3:req} <= 1'b0;\n\tend else begin\n\t\tunique case (${2:hs}_q)\n" +
    "\t\t\t${1:H}_IDLE: if (${4:start}) begin ${3:req} <= 1'b1; ${2:hs}_q <= ${1:H}_REQ; end\n\t\t\t${1:H}_REQ:  if (${5:ack}) begin ${3:req} <= 1'b0; ${2:hs}_q <= ${1:H}_WAIT; end\n" +
    "\t\t\t${1:H}_WAIT: if (!${5:ack}) ${2:hs}_q <= ${1:H}_IDLE;\n\t\t\tdefault: ${2:hs}_q <= ${1:H}_IDLE;\n\t\tendcase\n\tend\nend$0"),
  // ---------------------------------------------------------------- encoding / arithmetic / timing
  b("Encoding & arithmetic", "prio_enc", "priority encoder (the lowest index wins), with valid",
    "always_comb begin\n\t${1:idx}   = '0;\n\t${2:valid} = 1'b0;\n\tfor (int i = ${3:N}-1; i >= 0; i--) begin   // the lowest index is assigned last: it wins\n" +
    "\t\tif (${4:req}[i]) begin\n\t\t\t${1:idx}   = i;\n\t\t\t${2:valid} = 1'b1;\n\t\tend\n\tend\nend$0"),
  b("Encoding & arithmetic", "onehot2bin", "one-hot to binary",
    "always_comb begin\n\t${1:bin} = '0;\n\tfor (int i = 0; i < ${2:N}; i++)\n\t\tif (${3:onehot}[i]) ${1:bin} = ${1:bin} | i;\nend$0"),
  b("Encoding & arithmetic", "decoder", "binary to one-hot decoder",
    "always_comb begin\n\t${1:dec} = '0;\n\t${1:dec}[${2:sel}] = ${3:1'b1};\nend$0"),
  b("Encoding & arithmetic", "mux_param", "N-input multiplexer from an array",
    "logic [${1:7}:0] ${2:mux}_in [${3:4}];\nassign ${4:mux_out} = ${2:mux}_in[${5:sel}];$0"),
  b("Encoding & arithmetic", "sat_add", "saturating unsigned add",
    "logic [${1:8}:0] ${2:sum}_full;\nassign ${2:sum}_full = ${3:a} + ${4:b};\nassign ${5:sum} = ${2:sum}_full[${1:8}] ? '1 : ${2:sum}_full[${1:8}-1:0];$0"),
  b("Encoding & arithmetic", "lfsr16", "16-bit LFSR (x^16 + x^14 + x^13 + x^11 + 1), pseudo-random",
    "logic [15:0] ${1:lfsr}_q;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${1:lfsr}_q <= 16'h${2:ACE1};          // any non-zero seed\n" +
    "\telse if (${3:en}) ${1:lfsr}_q <= {${1:lfsr}_q[14:0], ${1:lfsr}_q[15] ^ ${1:lfsr}_q[13] ^ ${1:lfsr}_q[12] ^ ${1:lfsr}_q[10]};\nend$0"),
  b("Timing", "tick_gen", "clock enable every DIV cycles (prescaler)",
    "localparam int ${1:DIV} = ${2:100};\nlogic [\\$clog2(${1:DIV})-1:0] ${3:div}_cnt;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n" +
    "\t\t${3:div}_cnt <= '0;\n\t\t${4:tick}    <= 1'b0;\n\tend else begin\n\t\t${4:tick}    <= (${3:div}_cnt == ${1:DIV}-1);\n" +
    "\t\t${3:div}_cnt <= (${3:div}_cnt == ${1:DIV}-1) ? '0 : ${3:div}_cnt + 1'b1;\n\tend\nend$0"),
  b("Timing", "debounce", "debouncer: a level must be stable for 2^W cycles",
    "logic [${1:15}:0] ${2:db}_cnt;\nlogic [1:0] ${2:db}_sync;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n" +
    "\t\t${2:db}_sync <= '0;\n\t\t${2:db}_cnt  <= '0;\n\t\t${3:clean}   <= 1'b0;\n\tend else begin\n\t\t${2:db}_sync <= {${2:db}_sync[0], ${4:noisy}};\n" +
    "\t\tif (${2:db}_sync[1] == ${3:clean}) ${2:db}_cnt <= '0;\n\t\telse if (&${2:db}_cnt) begin\n\t\t\t${3:clean}  <= ${2:db}_sync[1];\n\t\t\t${2:db}_cnt <= '0;\n" +
    "\t\tend else ${2:db}_cnt <= ${2:db}_cnt + 1'b1;\n\tend\nend$0"),
  b("Timing", "timeout", "timeout counter: restarts on activity, flags after LIMIT idle cycles",
    "logic [${1:15}:0] ${2:to}_cnt;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@ || ${3:activity}) ${2:to}_cnt <= '0;\n" +
    "\telse if (!${4:timeout}) ${2:to}_cnt <= ${2:to}_cnt + 1'b1;\nend\nassign ${4:timeout} = (${2:to}_cnt == ${5:LIMIT});$0"),
  // ---------------------------------------------------------------- declarations / structure
  b("Declarations", "typedef_union", "packed union", "typedef union packed {\n\tlogic [${1:31}:0] ${2:word};\n\tlogic [3:0][7:0] ${3:bytes};\n} ${4:name}_u;"),
  b("Declarations", "array_unpacked", "unpacked array (memory) with a type", "logic [${1:7}:0] ${2:name} [${3:16}];"),
  b("Declarations", "interface_clocking", "interface with a clocking block (testbench)",
    "interface ${1:name}_if (input logic clk);\n\tlogic ${2:valid}, ${3:ready};\n\tlogic [${4:31}:0] ${5:data};\n" +
    "\tclocking cb @(posedge clk);\n\t\tdefault input #1step output #1;\n\t\toutput ${2:valid}, ${5:data};\n\t\tinput  ${3:ready};\n\tendclocking\n\tmodport tb (clocking cb);\n\t$0\nendinterface"),
  b("Declarations", "module_header", "file header + `default_nettype none + module",
    "// ${1:name}.sv - ${2:description}\n`default_nettype none\nmodule ${1:name} #(\n\tparameter int ${3:W} = ${4:8}\n) (\n" +
    "\tinput  logic         clk,\n\tinput  logic         rst_n,\n\tinput  logic [${3:W}-1:0] ${5:din},\n\toutput logic [${3:W}-1:0] ${6:dout}\n);\n\t$0\nendmodule\n`default_nettype wire"),
  // ---------------------------------------------------------------- verification
  b("Verification", "cover_property", "cover a sequence", "${1:c_name}: cover property (@(posedge @CLK@) disable iff (@RSTCOND@) ${2:req} ##1 ${3:ack});"),
  b("Verification", "assume_property", "assumption (formal)", "${1:m_name}: assume property (@(posedge @CLK@) disable iff (@RSTCOND@) ${2:cond});"),
  b("Verification", "assert_onehot", "assert at most one bit set",
    "${1:a_onehot}: assert property (@(posedge @CLK@) disable iff (@RSTCOND@) \\$onehot0(${2:sel}))\n\telse \\$error(\"${2:sel} is not one-hot\");"),
  b("Verification", "assert_known", "assert a signal is never X / Z after reset",
    "${1:a_known}: assert property (@(posedge @CLK@) disable iff (@RSTCOND@) !\\$isunknown(${2:sig}))\n\telse \\$error(\"${2:sig} is X\");"),
  b("Preprocessor", "timescale", "`timescale", "`timescale ${1:1ns}/${2:1ps}"),
  b("Preprocessor", "default_nettype", "`default_nettype none (no implicit wires)", "`default_nettype none"),
];

/** Verilog-2001 (.v / .vh files): reg / wire, always @(...), generate with genvar, localparam state machines */
export const V_SNIPPETS: Snip[] = [
  b("Processes", "always_seq", "clocked always, asynchronous reset (the module's clock / reset)",
    "always @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${1:q} <= ${2:0};\n\tend else begin\n\t\t${1:q} <= ${3:d};\n\tend\nend"),
  b("Processes", "always_seq_sync", "clocked always, synchronous reset",
    "always @(posedge @CLK@) begin\n\tif (@RSTCOND@) begin\n\t\t${1:q} <= ${2:0};\n\tend else begin\n\t\t${1:q} <= ${3:d};\n\tend\nend"),
  b("Processes", "always_noreset", "clocked always without reset", "always @(posedge @CLK@) begin\n\t${1:q} <= ${2:d};\nend"),
  b("Processes", "always_comb", "combinational always @(*)", "always @(*) begin\n\t$0\nend"),
  b("Processes", "assign", "continuous assignment", "assign ${1:lhs} = ${2:rhs};"),
  b("Processes", "initial", "initial block (simulation)", "initial begin\n\t$0\nend"),
  b("Statements", "if", "if block", "if (${1:cond}) begin\n\t$0\nend"),
  b("Statements", "ifelse", "if / else", "if (${1:cond}) begin\n\t$2\nend else begin\n\t$0\nend"),
  b("Statements", "case", "case with default", "case (${1:sel})\n\t${2:0}: $3;\n\tdefault: $0;\nendcase"),
  b("Statements", "casez", "casez with don't-care bits", "casez (${1:sel})\n\t${2:4'b1???}: $3;\n\tdefault: $0;\nendcase"),
  b("Statements", "for", "for loop (declare: integer i;)", "for (${1:i} = 0; ${1:i} < ${2:N}; ${1:i} = ${1:i} + 1) begin\n\t$0\nend"),
  b("Statements", "begin", "begin / end", "begin\n\t$0\nend"),
  b("Generate", "forgen", "generate loop with genvar", "genvar ${1:i};\ngenerate\n\tfor (${1:i} = 0; ${1:i} < ${2:N}; ${1:i} = ${1:i} + 1) begin : g_${3:name}\n\t\t$0\n\tend\nendgenerate"),
  b("Generate", "ifgen", "generate if / else", "generate\n\tif (${1:PARAM}) begin : g_${2:on}\n\t\t$3\n\tend else begin : g_${4:off}\n\t\t$0\n\tend\nendgenerate"),
  b("Common blocks", "fsm", "state machine: localparam states, state register, next-state logic",
    "localparam [${1:1}:0] ${2:IDLE} = 2'd0,\n           ${3:RUN}  = 2'd1,\n           ${4:DONE} = 2'd2;\nreg [${1:1}:0] ${5:state}, ${5:state}_nxt;\n\n" +
    "always @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${5:state} <= ${2:IDLE};\n\telse ${5:state} <= ${5:state}_nxt;\nend\n\n" +
    "always @(*) begin\n\t${5:state}_nxt = ${5:state};\n\tcase (${5:state})\n\t\t${2:IDLE}: if (${6:start}) ${5:state}_nxt = ${3:RUN};\n" +
    "\t\t${3:RUN}:  if (${7:finish}) ${5:state}_nxt = ${4:DONE};\n\t\t${4:DONE}: ${5:state}_nxt = ${2:IDLE};\n\t\tdefault: ${5:state}_nxt = ${2:IDLE};\n\tendcase\nend$0"),
  b("Common blocks", "counter", "counter with enable and clear",
    "reg [${1:7}:0] ${2:cnt};\nalways @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@)      ${2:cnt} <= 0;\n\telse if (${3:clr}) ${2:cnt} <= 0;\n\telse if (${4:en})  ${2:cnt} <= ${2:cnt} + 1'b1;\nend$0"),
  b("Common blocks", "sync2", "2-flop synchronizer",
    "reg [1:0] ${1:sig}_sync;\nalways @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${1:sig}_sync <= 2'b00;\n\telse ${1:sig}_sync <= {${1:sig}_sync[0], ${2:async_in}};\nend\n" +
    "wire ${3:sig_s} = ${1:sig}_sync[1];$0"),
  b("Common blocks", "edge_detect", "rising-edge detect",
    "reg ${1:sig}_d;\nalways @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${1:sig}_d <= 1'b0;\n\telse ${1:sig}_d <= ${1:sig};\nend\nwire ${2:sig_rise} = ${1:sig} & ~${1:sig}_d;$0"),
  b("Common blocks", "shift_reg", "shift register",
    "reg [${1:7}:0] ${2:sr};\nalways @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${2:sr} <= 0;\n\telse if (${3:shift}) ${2:sr} <= {${2:sr}[${1:7}-1:0], ${4:din}};\nend$0"),
  b("CDC & reset", "reset_sync", "reset synchronizer",
    "reg [1:0] ${1:rst}_sync;\nalways @(posedge @CLK@ or negedge ${2:arst_n}) begin\n\tif (!${2:arst_n}) ${1:rst}_sync <= 2'b00;\n\telse ${1:rst}_sync <= {${1:rst}_sync[0], 1'b1};\nend\n" +
    "wire ${3:rst_n_sync} = ${1:rst}_sync[1];$0"),
  b("Memories & FIFOs", "ram_sp", "single-port RAM, synchronous read",
    "reg [${1:31}:0] ${2:ram} [0:${3:1023}];\nalways @(posedge @CLK@) begin\n\tif (${4:we}) ${2:ram}[${5:addr}] <= ${6:wdata};\n\t${7:rdata} <= ${2:ram}[${5:addr}];\nend$0"),
  b("Memories & FIFOs", "sync_fifo", "synchronous FIFO (DEPTH = 2^AW)",
    "localparam ${1:AW} = ${2:4};\nlocalparam ${3:FW} = ${4:8};\nreg [${3:FW}-1:0] ${5:fifo}_mem [0:(1<<${1:AW})-1];\nreg [${1:AW}:0] ${5:fifo}_wptr, ${5:fifo}_rptr;\n" +
    "wire ${6:full}  = (${5:fifo}_wptr[${1:AW}] != ${5:fifo}_rptr[${1:AW}]) && (${5:fifo}_wptr[${1:AW}-1:0] == ${5:fifo}_rptr[${1:AW}-1:0]);\n" +
    "wire ${7:empty} = (${5:fifo}_wptr == ${5:fifo}_rptr);\nwire [${3:FW}-1:0] ${8:rdata} = ${5:fifo}_mem[${5:fifo}_rptr[${1:AW}-1:0]];\n" +
    "always @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${5:fifo}_wptr <= 0;\n\t\t${5:fifo}_rptr <= 0;\n\tend else begin\n" +
    "\t\tif (${9:wr_en} && !${6:full})  ${5:fifo}_wptr <= ${5:fifo}_wptr + 1'b1;\n\t\tif (${10:rd_en} && !${7:empty}) ${5:fifo}_rptr <= ${5:fifo}_rptr + 1'b1;\n\tend\nend\n" +
    "always @(posedge @CLK@) begin\n\tif (${9:wr_en} && !${6:full}) ${5:fifo}_mem[${5:fifo}_wptr[${1:AW}-1:0]] <= ${11:wdata};\nend$0"),
  b("Declarations", "module", "module (Verilog-2001 ANSI ports)",
    "module ${1:name} #(\n\tparameter ${2:W} = ${3:8}\n) (\n\tinput  wire           ${4:clk},\n\tinput  wire           ${5:rst_n},\n\tinput  wire [${2:W}-1:0] ${6:din},\n\toutput reg  [${2:W}-1:0] ${7:dout}\n);\n\t$0\nendmodule"),
  b("Declarations", "reg", "reg declaration", "reg [${1:7}:0] ${2:name};"),
  b("Declarations", "wire", "wire declaration", "wire [${1:7}:0] ${2:name};"),
  b("Declarations", "localparam", "local parameter", "localparam ${1:NAME} = ${2:0};"),
  b("Declarations", "parameter", "parameter", "parameter ${1:NAME} = ${2:0}"),
  b("Declarations", "integer", "integer (loop variable)", "integer ${1:i};"),
  b("Declarations", "function", "function",
    "function [${1:7}:0] ${2:name};\n\tinput [${3:7}:0] ${4:a};\n\tbegin\n\t\t${2:name} = ${4:a};\n\tend\nendfunction"),
  b("Declarations", "task", "task", "task ${1:name};\n\tinput ${2:a};\n\tbegin\n\t\t$0\n\tend\nendtask"),
  b("Preprocessor", "ifdef", "`ifdef / `else / `endif", "`ifdef ${1:MACRO}\n\t$2\n`else\n\t$0\n`endif"),
  b("Preprocessor", "define", "`define", "`define ${1:NAME} ${2:value}"),
  b("Preprocessor", "include", "`include", "`include \"${1:file.vh}\""),
  b("Preprocessor", "timescale", "`timescale", "`timescale ${1:1ns}/${2:1ps}"),
  b("Preprocessor", "default_nettype", "`default_nettype none", "`default_nettype none"),
];
