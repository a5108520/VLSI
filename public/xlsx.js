'use strict';
// Styled Excel (.xlsx) writer without external libraries (ZIP of OOXML parts).
// Backward compatible: XL.build(rows, name), XL.blob(rows, name), XL.buildSheets(sheets), XL.blobSheets(sheets).
// Sheet options: { name, rows, title?, subtitle?, headerRows?, kvRows?, totalRows?, freezeRow?, autoFilter? }
const XL = (() => {
  const enc = new TextEncoder();
  const crcT = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c >>> 0;
    }
    return t;
  })();
  const crc32 = b => {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < b.length; i++) c = crcT[(c ^ b[i]) & 255] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  };
  const u16 = n => [n & 255, (n >>> 8) & 255];
  const u32 = n => [n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255];
  const bytes = a => Uint8Array.from(a);

  function zip(files) {
    const parts = [], central = [];
    let off = 0;
    files.forEach(f => {
      const name = enc.encode(f.name), data = enc.encode(f.text), crc = crc32(data);
      const lh = bytes([].concat(u32(0x04034b50), u16(20), u16(0x0800), u16(0), u16(0), u16(33), u32(crc), u32(data.length), u32(data.length), u16(name.length), u16(0)));
      parts.push(lh, name, data);
      central.push(bytes([].concat(u32(0x02014b50), u16(20), u16(20), u16(0x0800), u16(0), u16(0), u16(33), u32(crc), u32(data.length), u32(data.length), u16(name.length), u16(0), u16(0), u16(0), u16(0), u32(0), u32(off))), name);
      off += lh.length + name.length + data.length;
    });
    let cd = 0; central.forEach(c => { cd += c.length; });
    const end = bytes([].concat(u32(0x06054b50), u16(0), u16(0), u16(files.length), u16(files.length), u32(cd), u32(off), u16(0)));
    const all = parts.concat(central, [end]);
    let n = 0; all.forEach(p => { n += p.length; });
    const out = new Uint8Array(n);
    let o = 0; all.forEach(p => { out.set(p, o); o += p.length; });
    return out;
  }

  function cleanVal(v) {
    if (v == null || (typeof v === 'number' && !Number.isFinite(v))) return '';
    let s = String(v).replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/g, '');
    s = s.replace(/[\u25B2\u25BC\u25B8\u25BE\u2191\u2193\u26A0\u2605\uFE0F]/g, '');
    s = s.split('\n').map(l => l.trimEnd()).join('\n').trim();
    if (s === 'NaN' || s === 'undefined' || s === 'null') return '';
    return s;
  }
  const esc = s => cleanVal(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const colName = n => {
    let s = '', k = n + 1;
    while (k > 0) {
      const m = (k - 1) % 26;
      s = String.fromCharCode(65 + m) + s;
      k = Math.floor((k - 1) / 26);
    }
    return s;
  };
  const NUM = /^-?(0|[1-9]\d{0,11})(\.\d{1,6})?$/;

  function statusStyle(s) {
    if (!s) return 0;
    if (/^(Healthy|Approved|Active|Met|Above(\s|\()|Yes|Published)$/i.test(s)) return 7;
    if (/^(Watch|Pending|Draft|Below(\s|\()|Goals in review|Requested|Unassigned)$/i.test(s)) return 8;
    if (/^(Critical|Overdue|Rejected|Unstaffed|Over capacity|No|Returned)$/i.test(s)) return 9;
    return 0;
  }

  function stylesXml() {
    const H = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
    return H + '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
      '<fonts count="9">' +
        '<font><sz val="10.5"/><color rgb="FF1E293B"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="10.5"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="10.5"/><color rgb="FF0F172A"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="13"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="10.5"/><color rgb="FF065F46"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="10.5"/><color rgb="FF92400E"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="10.5"/><color rgb="FF991B1B"/><name val="Calibri"/></font>' +
        '<font><i/><sz val="10"/><color rgb="FF475569"/><name val="Calibri"/></font>' +
        '<font><b/><sz val="10.5"/><color rgb="FF334155"/><name val="Calibri"/></font>' +
      '</fonts>' +
      '<fills count="10">' +
        '<fill><patternFill patternType="none"/></fill>' +
        '<fill><patternFill patternType="gray125"/></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FF16256B"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FFE8EEFC"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FF0F1E5C"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FFD1FAE5"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFEF3C7"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFEE2E2"/></patternFill></fill>' +
        '<fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/></patternFill></fill>' +
      '</fills>' +
      '<borders count="3">' +
        '<border><left/><right/><top/><bottom/><diagonal/></border>' +
        '<border><left style="thin"><color rgb="FFCBD5E1"/></left><right style="thin"><color rgb="FFCBD5E1"/></right><top style="thin"><color rgb="FFCBD5E1"/></top><bottom style="thin"><color rgb="FFCBD5E1"/></bottom><diagonal/></border>' +
        '<border><left style="thin"><color rgb="FF16256B"/></left><right style="thin"><color rgb="FF16256B"/></right><top style="thin"><color rgb="FF16256B"/></top><bottom style="thin"><color rgb="FF16256B"/></bottom><diagonal/></border>' +
      '</borders>' +
      '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
      '<cellXfs count="12">' +
        // 0: default text
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>' +
        // 1: navy header
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="2" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>' +
        // 2: zebra text
        '<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>' +
        // 3: numeric
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>' +
        // 4: numeric zebra
        '<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>' +
        // 5: total / section
        '<xf numFmtId="0" fontId="2" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>' +
        // 6: title banner
        '<xf numFmtId="0" fontId="3" fillId="5" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>' +
        // 7: positive status
        '<xf numFmtId="0" fontId="4" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>' +
        // 8: warning status
        '<xf numFmtId="0" fontId="5" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>' +
        // 9: critical status
        '<xf numFmtId="0" fontId="6" fillId="8" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>' +
        // 10: subtitle
        '<xf numFmtId="0" fontId="7" fillId="9" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>' +
        // 11: KV label
        '<xf numFmtId="0" fontId="8" fillId="9" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>' +
      '</cellXfs>' +
    '</styleSheet>';
  }

  function sheetXml(sh) {
    const rawRows = Array.isArray(sh.rows) ? sh.rows : [];
    const maxCols = Math.max(1, ...rawRows.map(r => (Array.isArray(r) ? r.length : 0)));
    const rows = [];
    const merges = [];
    const meta = []; // per emitted row: { kind: 'title'|'subtitle'|'blank'|'header'|'kv'|'total'|'data', zebra: bool }
    let offset = 0;

    if (sh.title) {
      rows.push([cleanVal(sh.title)]);
      meta.push({ kind: 'title' });
      if (maxCols > 1) merges.push('A1:' + colName(maxCols - 1) + '1');
      offset++;
      if (sh.subtitle) {
        rows.push([cleanVal(sh.subtitle)]);
        meta.push({ kind: 'subtitle' });
        if (maxCols > 1) merges.push('A2:' + colName(maxCols - 1) + '2');
        offset++;
      }
      rows.push([]);
      meta.push({ kind: 'blank' });
      offset++;
    }

    const hdrSet = new Set(Array.isArray(sh.headerRows) ? sh.headerRows : (sh.kvRows ? [] : (rawRows.length ? [0] : [])));
    const kvSet = new Set(Array.isArray(sh.kvRows) ? sh.kvRows : []);
    const totSet = new Set(Array.isArray(sh.totalRows) ? sh.totalRows : []);
    let dataIdx = 0;

    rawRows.forEach((r, ri) => {
      const arr = Array.isArray(r) ? r : [];
      const isBlank = arr.every(v => cleanVal(v) === '');
      if (isBlank) {
        rows.push([]);
        meta.push({ kind: 'blank' });
        dataIdx = 0;
        return;
      }
      const c0 = cleanVal(arr[0]);
      rows.push(arr);
      if (hdrSet.has(ri)) {
        meta.push({ kind: 'header' });
        dataIdx = 0;
      } else if (kvSet.has(ri)) {
        meta.push({ kind: 'kv' });
      } else if (totSet.has(ri) || c0 === 'AVG' || c0 === 'Total') {
        meta.push({ kind: 'total' });
      } else {
        meta.push({ kind: 'data', zebra: (dataIdx++ % 2) === 1 });
      }
    });

    const widths = new Array(maxCols).fill(10);
    rows.forEach((r, ri) => {
      const kind = meta[ri].kind;
      if (kind === 'title' || kind === 'subtitle' || kind === 'blank') return;
      r.forEach((v, ci) => {
        const s = cleanVal(v);
        if (!s) return;
        const maxLine = Math.max(...s.split('\n').map(l => l.length));
        widths[ci] = Math.min(46, Math.max(widths[ci] || 10, maxLine + 3));
      });
    });

    const firstHdrIdx = meta.findIndex(m => m.kind === 'header');
    const hdrCount = meta.filter(m => m.kind === 'header').length;
    const freezeY = sh.freezeRow != null ? sh.freezeRow : (firstHdrIdx >= 0 && hdrCount === 1 ? firstHdrIdx + 1 : (sh.title ? 0 : 1));

    let x = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">';
    if (freezeY > 0) {
      x += '<sheetViews><sheetView workbookViewId="0"><pane ySplit="' + freezeY + '" topLeftCell="A' + (freezeY + 1) + '" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>';
    } else {
      x += '<sheetViews><sheetView workbookViewId="0"/></sheetViews>';
    }
    x += '<cols>' + widths.map((w, i) => '<col min="' + (i + 1) + '" max="' + (i + 1) + '" width="' + w + '" customWidth="1"/>').join('') + '</cols><sheetData>';

    rows.forEach((r, ri) => {
      const m = meta[ri];
      if (m.kind === 'blank') { x += '<row r="' + (ri + 1) + '" ht="10" customHeight="1"/>'; return; }
      let maxLines = 1;
      if (m.kind !== 'title' && m.kind !== 'subtitle') {
        r.forEach(v => {
          const s = cleanVal(v);
          if (!s) return;
          const nl = s.split('\n').reduce((acc, l) => acc + Math.max(1, Math.ceil(l.length / 44)), 0);
          if (nl > maxLines) maxLines = nl;
        });
      }
      const ht = m.kind === 'title' ? 28 : m.kind === 'subtitle' ? 20 : m.kind === 'header' ? 26 : Math.max(19, Math.min(120, maxLines * 15 + 6));
      x += '<row r="' + (ri + 1) + '" ht="' + ht + '" customHeight="1">';

      const colLimit = m.kind === 'title' || m.kind === 'subtitle' ? maxCols : r.length;
      for (let ci = 0; ci < colLimit; ci++) {
        const ref = colName(ci) + (ri + 1);
        const s = cleanVal(r[ci]);
        if (m.kind === 'title') {
          x += '<c r="' + ref + '" s="6"' + (ci === 0 && s ? ' t="inlineStr"><is><t xml:space="preserve">' + esc(s) + '</t></is></c>' : '/>');
          continue;
        }
        if (m.kind === 'subtitle') {
          x += '<c r="' + ref + '" s="10"' + (ci === 0 && s ? ' t="inlineStr"><is><t xml:space="preserve">' + esc(s) + '</t></is></c>' : '/>');
          continue;
        }
        const isNum = s !== '' && NUM.test(s);
        let st = 0;
        if (m.kind === 'header') st = 1;
        else if (m.kind === 'total') st = 5;
        else if (m.kind === 'kv') st = ci === 0 ? 11 : (statusStyle(s) || (isNum ? 3 : 0));
        else {
          const ss = statusStyle(s);
          if (ss) st = ss;
          else if (isNum) st = m.zebra ? 4 : 3;
          else st = m.zebra ? 2 : 0;
        }
        if (s === '') { x += '<c r="' + ref + '" s="' + st + '"/>'; continue; }
        if (m.kind !== 'header' && isNum) x += '<c r="' + ref + '" s="' + st + '"><v>' + s + '</v></c>';
        else x += '<c r="' + ref + '" s="' + st + '" t="inlineStr"><is><t xml:space="preserve">' + esc(s) + '</t></is></c>';
      }
      x += '</row>';
    });
    x += '</sheetData>';

    if (sh.autoFilter !== false && hdrCount === 1 && firstHdrIdx >= 0 && rows.length > firstHdrIdx + 1) {
      x += '<autoFilter ref="A' + (firstHdrIdx + 1) + ':' + colName(maxCols - 1) + rows.length + '"/>';
    }
    if (merges.length) {
      x += '<mergeCells count="' + merges.length + '">' + merges.map(r => '<mergeCell ref="' + r + '"/>').join('') + '</mergeCells>';
    }
    return x + '</worksheet>';
  }

  function buildSheets(sheets) {
    const src = Array.isArray(sheets) && sheets.length ? sheets : [{ name: 'Sheet1', rows: [] }];
    const used = new Set();
    const list = src.map((sh, i) => {
      const base = String((sh && sh.name) || ('Sheet' + (i + 1))).replace(/[\\\/\?\*\[\]:]/g, ' ').trim().slice(0, 31) || ('Sheet' + (i + 1));
      let nm = base, k = 2;
      while (used.has(nm.toLowerCase())) {
        const suf = ' (' + k++ + ')';
        nm = base.slice(0, 31 - suf.length) + suf;
      }
      used.add(nm.toLowerCase());
      return { ...(sh || {}), name: nm, escName: esc(nm) };
    });
    const H = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
    const ctOverrides = list.map((_, i) => '<Override PartName="/xl/worksheets/sheet' + (i + 1) + '.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>').join('');
    const wbSheets = list.map((sh, i) => '<sheet name="' + sh.escName + '" sheetId="' + (i + 1) + '" r:id="rId' + (i + 1) + '"/>').join('');
    const rels = list.map((_, i) => '<Relationship Id="rId' + (i + 1) + '" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet' + (i + 1) + '.xml"/>').join('') +
      '<Relationship Id="rId' + (list.length + 1) + '" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>';
    const files = [
      { name: '[Content_Types].xml', text: H + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' + ctOverrides + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>' },
      { name: '_rels/.rels', text: H + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>' },
      { name: 'xl/workbook.xml', text: H + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + wbSheets + '</sheets></workbook>' },
      { name: 'xl/_rels/workbook.xml.rels', text: H + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rels + '</Relationships>' },
      { name: 'xl/styles.xml', text: stylesXml() },
    ];
    list.forEach((sh, i) => files.push({ name: 'xl/worksheets/sheet' + (i + 1) + '.xml', text: sheetXml(sh) }));
    return zip(files);
  }

  const build = (rows, sheetName, opts) => buildSheets([{ ...(opts || {}), name: sheetName || 'Sheet1', rows }]);
  const blobSheets = sheets => new Blob([buildSheets(sheets)], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  const blob = (rows, sheetName, opts) => new Blob([build(rows, sheetName, opts)], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  return { build, blob, buildSheets, blobSheets, cleanVal };
})();
if (typeof module !== 'undefined') module.exports = XL;
