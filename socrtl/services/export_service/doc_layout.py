"""Documentation-site layout shared by the spec and the dossier: top bar, chapter navigation on the left, the text in the
middle, "On this page" on the right. Self-contained: the two side columns are built in the browser from the headings."""

LAYOUT_CSS = """
body{background:#fff;color:#28272d;font:15px/1.65 "Segoe UI",Inter,Roboto,Arial,sans-serif;padding-top:48px}
.dl-top{position:fixed;top:0;left:0;right:0;height:48px;background:#2f2a6b;color:#fff;display:flex;align-items:center;
padding:0 20px;gap:14px;font-weight:600;z-index:20}.dl-top span{font-weight:400;opacity:.8}
.dl-left,.dl-right{position:fixed;top:48px;bottom:0;overflow:auto;font-size:13px;line-height:1.4;padding:16px 0}
.dl-left{left:0;width:240px;background:#fbfafd;border-right:1px solid #e5e4ea}
.dl-right{right:0;width:240px;padding-right:12px}
.dl-left b,.dl-right b{display:block;padding:0 16px 10px;color:#1f1e5a;font-size:14px}
.dl-left a,.dl-right a{display:block;padding:5px 16px;color:#44424b;text-decoration:none}
.dl-right a{border-left:2px solid #e5e4ea;padding:3px 12px}.dl-right a.sub{padding-left:24px}
.dl-left a:hover,.dl-right a:hover{color:#1f75cb}
.dl-left a.on{background:#ececef;border-right:3px solid #2f2a6b;color:#1f1e5a;font-weight:600}
.wrap{max-width:980px;margin:0 260px;padding:28px 36px 80px}
@media (min-width:1500px){.wrap{margin:0 auto}}
h1,h2,h3,h4,.sec>summary,.sec .no{color:#1f1e5a}
.wrap h1{font-size:34px;line-height:1.2}.wrap h2{font-size:26px;border-bottom:0}.sec>summary{font-size:24px;border-bottom:0}
.sec[open]>summary{border-bottom:0}.sec .no{font-size:20px}
section.ch1 h3{font-size:19px}.cover{border-top:0;padding-top:0}.cover h1{color:#1f1e5a}
.toc,.act a{display:none}
table.grid td,table.grid td .nm,table.grid td.nm{font-family:inherit;font-size:13.5px}table.grid td.b,table.grid td .b{font-weight:400}
table.grid{border-top:1px solid #dcdcde;border-bottom:1px solid #dcdcde}
table.grid th{background:#fbfafd;color:#1f1e5a}table.grid th,table.grid td{border:1px solid #dcdcde}
@media (max-width:1100px){.dl-right{display:none}.wrap{margin-right:0}}
@media (max-width:800px){.dl-left{display:none}.wrap{margin-left:0}}
@media print{body{padding-top:0}.dl-top,.dl-left,.dl-right{display:none}.wrap{margin:0;max-width:none}.toc{display:block}}
"""

LAYOUT_JS = """
document.addEventListener('DOMContentLoaded',function(){
  function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e;}
  var chapters=Array.prototype.slice.call(document.querySelectorAll('section.ch1,details.sec'));
  if(!chapters.length)return;
  var top=el('div','dl-top',document.title.split(' \\u00b7 ')[0]);top.appendChild(el('span','','Docs'));
  var left=el('nav','dl-left'),right=el('nav','dl-right');left.appendChild(el('b','','Contents'));
  function heading(c){
    var h=c.querySelector('summary,h2').cloneNode(true);
    Array.prototype.forEach.call(h.querySelectorAll('.sub,.no'),function(x){x.remove();});
    return h.textContent.trim();
  }
  var links=chapters.map(function(c){
    var a=el('a','',heading(c));a.href='#'+c.id;
    a.addEventListener('click',function(){if(c.tagName==='DETAILS')c.open=true;});
    left.appendChild(a);return a;
  });
  var current=-1;
  function show(i){
    if(i===current)return;current=i;
    links.forEach(function(a,n){a.classList.toggle('on',n===i);});
    right.textContent='';
    var hs=chapters[i].querySelectorAll('h3,h4');
    if(!hs.length)return;
    right.appendChild(el('b','','On this page'));
    Array.prototype.forEach.call(hs,function(h,n){
      if(!h.id)h.id=chapters[i].id+'-h'+n;
      var a=el('a',h.tagName==='H4'?'sub':'',h.textContent.trim());a.href='#'+h.id;right.appendChild(a);
    });
  }
  function spy(){
    var i=0;chapters.forEach(function(c,n){if(c.getBoundingClientRect().top<140)i=n;});
    if(window.innerHeight+window.scrollY>=document.body.scrollHeight-4)i=chapters.length-1;
    show(i);
  }
  document.body.appendChild(top);document.body.appendChild(left);document.body.appendChild(right);
  window.addEventListener('scroll',spy,{passive:true});spy();
});
"""