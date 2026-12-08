#!/usr/bin/perl
# usage: perl merge.pl <your mms_dashboard.html> <output Chip_Explorer.html>
# Applies the dashboard integration (patches.txt: exact text replacements, every anchor must exist exactly once) to your original page.
use strict; use warnings;
my ($in, $out) = @ARGV; die "usage: perl merge.pl <original.html> <output.html>\n" unless $in && $out;
use File::Basename qw(dirname); my $dir = dirname($0) . "/";
sub slurp { my $f = shift; open(my $h, '<:raw', $f) or die "cannot read $f: $!\n"; local $/; my $t = <$h>; close $h; return $t }
my $html = slurp($in); $html =~ s/\r\n/\n/g;
my $pt = slurp($dir . 'patches.txt'); $pt =~ s/\r\n/\n/g;
my ($n, $bad) = (0, 0);
while ($pt =~ /\@\@ANCHOR\n(.*?)\n\@\@TEXT\n(.*?)\n\@\@END\n/sg) {
  my ($a, $t) = ($1, $2); $n++;
  $t =~ s/^\@\@INCLUDE (\S+)$/my $x = slurp($dir . $1); $x =~ s{\r?\n\z}{}; $x/mge;
  my $cnt = 0; my $p = 0; while (($p = index($html, $a, $p)) >= 0) { $cnt++; $p += length $a }
  if ($cnt != 1) { print STDERR "PATCH $n: anchor found $cnt times (needs exactly 1): " . substr($a, 0, 80) . "\n"; $bad++; next }
  substr($html, index($html, $a), length $a) = $t;
}
die "$bad of $n patches could not be applied: the page changed there, update patches.txt\n" if $bad;
open(my $o, '>:raw', $out) or die "cannot write $out: $!\n"; print $o $html; close $o;
print "OK: $n patches applied -> $out\n";
