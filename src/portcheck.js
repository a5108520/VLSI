'use strict';
// Used by run_skill_dashboard.csh: node src/portcheck.js <port|auto> [host]
// Prints the port to use (a number) when it is free, or "ERR: <reason>" when it is not. Always exits 0, so a csh script can read the output.
const net = require('node:net');
const out = s => process.stdout.write(String(s) + '\n');   // plain text: console.log colours numbers on a terminal and a csh script must read them
const arg = String(process.argv[2] || '8766'), host = process.argv[3] || '0.0.0.0';
const tryPort = p => new Promise(res => {
  const s = net.createServer();
  s.once('error', e => res(e.code || String(e.message)));
  s.listen(p, host, () => s.close(() => res(null)));
});
(async () => {
  if (arg === 'auto') {
    for (let p = 8766; p <= 8799; p++) if ((await tryPort(p)) === null) { out(p); return; }
    out('ERR: no free port between 8766 and 8799');
    return;
  }
  const p = Number(arg);
  if (!Number.isInteger(p) || p < 1 || p > 65535) { out('ERR: PORT must be a number 1-65535 or auto (got "' + arg + '")'); return; }
  const e = await tryPort(p);
  if (e === null) out(p);
  else if (e === 'EADDRINUSE') out('ERR: port ' + p + ' is already in use');
  else if (e === 'EACCES') out('ERR: no permission to use port ' + p + ' (ports below 1024 need extra rights)');
  else out('ERR: port ' + p + ' cannot be used (' + e + ')');
})();