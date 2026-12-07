# Example (RENESAS_IO_RULES.md section 5.3): one bus, two slices with different attributes. NOT an official file.
!ATTR PORT                          WLEN WLOAD PCAP CLOCK PHASE ACTIV SPECT SYNT NET CONNECT UPTO UPMOD ISO DFTWrap ASYNR BBOX
OUT   rtla_axi_aruser_memif[145:39] -    -     -    -     -     -     -     -    -   FLT     1    -     -   -       -     107'h0
OUT   rtla_axi_aruser_memif[38:0]   -    -     -    -     -     -     -     -    -   -       2    bus   -   -       -     39'h0
