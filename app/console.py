"""Halaman uji lokal. Semua keputusan orkestrasi dijalankan di Python."""

PAGE = r"""<!doctype html>
<html lang="id"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Risetra AI · Orkestrator</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0c1021;color:#eef1ff;font:15px/1.5 system-ui}
main{width:min(1060px,94%);margin:4vh auto}header,.row{display:flex;align-items:center;justify-content:space-between;gap:12px}
header{padding-bottom:20px;border-bottom:1px solid #323956}header strong{font-size:21px}
i{background:linear-gradient(140deg,#8264ff,#5440cb);padding:5px 11px;border-radius:9px;margin-right:9px}
h1{font-size:clamp(25px,4vw,36px);margin:28px 0 6px;letter-spacing:-1px}
p,small{color:#b8c1df;margin:5px 0 16px}a{color:#acbaff}
.grid{display:grid;grid-template-columns:1.15fr 1fr;gap:18px;margin:24px 0}
section{padding:23px;border:1px solid #323956;border-radius:18px;background:linear-gradient(145deg,#1c2340,#12172c);min-width:0}
h2{margin:0 0 18px;font-size:19px}label{display:block;flex:1;min-width:0}
textarea,select,input[type=password],button{display:block;padding:11px 12px;width:100%;margin:7px 0 15px;border:1px solid #3d476d;border-radius:9px;background:#0e1429;color:inherit;font:inherit}
textarea{resize:vertical}button{cursor:pointer;background:#6750db;font-weight:600;border-color:#8672f1;margin:18px 0 0}
button:disabled{opacity:.6}input[type=checkbox]{accent-color:#9777ff;margin:9px 6px 9px 0}
#clear,#reset{background:none;color:#bfbeff;border:none;width:auto;padding:3px;margin:0;font-size:14px}
#note{color:#80eadb}#flow div{border-left:3px solid #8a79f9;padding:10px 14px;background:#252d50;margin:12px 0;border-radius:6px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#d1d8f5;font-size:13px}
[hidden]{display:none!important}@media(max-width:760px){.grid{grid-template-columns:1fr}section{padding:16px}.row{flex-wrap:wrap}}
progress{width:100%;accent-color:#83ead5;height:10px}
#stop,#wipe{background:none;color:#ffb4c5;border-color:#91506a}
#wipe,#export{margin:0;width:auto;padding:7px 12px}
#history button{background:#1d2749;text-align:left;border:1px solid #42517e;margin:10px 0;overflow-wrap:anywhere}
#history small{display:block;margin:4px 0}
#flow div{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
#flow div[data-state=completed]{border-color:#61dfbc}
#flow div[data-state=failed]{border-color:#ff8196}
#flow div[data-state=running]{background:#44338b}
#flow span{color:#cedaff;font-size:14px}
input[type=file]{max-width:100%;margin:10px 0}
</style>
<main><header><strong><i>R</i>Risetra AI</strong><a href="/docs">Dokumentasi API ↗</a></header>
<h1>Orkestrator riset</h1><p>Tahap 4 · Pantau agen, buka kembali hasil, atau unduh laporan Markdown.</p>
<div class="grid"><section>
<label>Instruksi riset<textarea id="prompt" maxlength="4000" rows="3">Cari paper tentang AI dalam pendidikan, periksa DOI, susun tinjauan pustaka dan temukan celah riset.</textarea></label>
<div class="row"><label>Mode<select id="mode"><option value="auto">Otomatis</option><option value="full">Riset lengkap</option><option value="manual">Satu agen</option></select></label>
<label>Eksekusi<select id="action"><option value="live">Riset langsung</option><option value="demo">Simulasi</option><option value="plan">Rencana saja</option></select></label></div>
<label id="manual" hidden>Agen<select id="agent"></select></label>
<label id="reuse"><input type="checkbox" id="follow">Gunakan sumber dari tugas terbaru</label>
<div id="live">
<label>Topik pencarian (opsional)<textarea id="topic" rows="1" maxlength="300" placeholder="Contoh: machine learning"></textarea></label>
<label>PDF teks lokal · maks. 5 berkas, 10 MB per berkas<br><input type="file" accept=".pdf" id="pdf" multiple></label>
<small>Dokumen yang dipilih menggantikan pencarian. Untuk DOI, tulis “Periksa DOI 10.1038/nature12373”.</small>
</div>
<div id="options"><label><input type="checkbox" id="enabled">Gunakan Gemini untuk perutean dan analisis</label>
<div class="row">Gemini API key<button id="clear">Hapus kunci</button></div>
<input id="key" type="password" aria-label="Gemini API key" autocomplete="off" maxlength="256" placeholder="Opsional · masukkan kunci saat diperlukan">
<small>Jika dicentang, instruksi, judul dan cuplikan bukti dapat dikirim ke Google. Tinjauan dan celah riset memerlukan Gemini. Kolom kosong memakai kunci .env jika tersedia. Kunci yang diketik hanya berlaku di halaman ini.</small></div>
<p><small>Instruksi, hasil dan cuplikan disimpan di riwayat lokal. Gunakan Hapus riwayat sebelum meninggalkan perangkat bersama.</small></p><button id="run">Jalankan simulasi →</button><button id="stop" hidden>Hentikan proses</button>
</section><section><div class="row"><h2>Alur kerja</h2><button id="reset">Sesi baru</button></div>
<p id="note" role="status">Menunggu instruksi</p><progress id="meter" hidden></progress><p id="counts"></p><div id="flow"></div><button hidden id="export">Unduh Markdown ↓</button><p id="source"></p><div id="output" style="white-space:pre-wrap;overflow-wrap:anywhere"></div>
<p id="help">Agen pada langkah yang sama dapat bekerja secara paralel.</p>
<details id="details" hidden><summary>Detail respons</summary><pre id="json"></pre></details></section></div><section><div class="row"><h2>Riwayat sesi</h2><button id="wipe">Hapus riwayat</button></div>
<p>Riwayat ini tersedia selama sesi tab yang sama. Sesi baru memakai ID lain.</p><div id="history"></div></section></main>
<script>
const el=id=>document.getElementById(id), names={};
const session=sessionStorage.risetra||crypto.randomUUID();
sessionStorage.risetra=session;
let current=null;
const auth={'X-Session-ID':session};
async function api(url,opts={}){
 const r=await fetch(url,{...opts,headers:{...auth,...opts.headers}});
 if(!r.ok){const info=await r.json();throw Error(typeof info.detail==='string'?info.detail:'Periksa isian tugas.')}
 return r
}
function busy(value){
 for(const id of ['run','wipe','reset'])el(id).disabled=value;
 for(const b of el('history').children)b.disabled=value;
 if(!value)el('stop').hidden=true;
}
function resetOutput(){
 for(const id of ['flow','output','counts','source','json'])el(id).replaceChildren();
 for(const id of ['export','details','meter'])el(id).hidden=true;
}
function showError(e){el('note').textContent=e.message||'Koneksi terputus. Muat ulang untuk menyambung.'}
async function historyList(resume=false){
 const rows=await (await api('/history')).json();
 el('history').replaceChildren();
 for(const r of rows){
  const btn=document.createElement('button'), meta=document.createElement('small');
  btn.textContent=r.instruction.slice(0,120);
  meta.textContent=[new Date(r.created+'Z').toLocaleString('id-ID'),r.execution,r.status].join(' · ');
  btn.append(meta);btn.onclick=()=>openJob(r.id,r.status==='pending');
  el('history').append(btn)
 }
 if(!rows.length)el('history').textContent='Belum ada tugas di sesi ini.';
 const pending=rows.find(r=>r.status==='pending');
 if(resume&&pending)await openJob(pending.id,true)
}
async function openJob(id,watch){
 resetOutput();busy(true);
 try{await display(id,watch)}catch(e){showError(e)}finally{busy(false)}
}
el('stop').onclick=async()=>{
 try{await api('/jobs/'+current+'/cancel',{method:'POST'});el('stop').hidden=true}
 catch(e){showError(e)}
};
el('export').onclick=async()=>{
 try{const file=await (await api('/jobs/'+current+'/report')).blob();
 const a=document.createElement('a');a.href=URL.createObjectURL(file);a.download='Risetra-'+current+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)}
 catch(e){showError(e)}
};
el('wipe').onclick=async()=>{
 if(!confirm('Hapus semua hasil, cache dan dokumen sementara sesi ini?'))return;
 try{await api('/history',{method:'DELETE'});resetOutput();el('note').textContent='Riwayat dihapus';el('follow').checked=false;el('pdf').value='';await historyList()}
 catch(e){showError(e)}
};
const statuses={waiting:'Menunggu',running:'Berjalan',retrying:'Mencoba ulang',completed:'Selesai',partial:'Sebagian',failed:'Gagal',skipped:'Dilewati',cancelled:'Dibatalkan'};
function progress(ev){
 if(ev.kind==='queued')el('note').textContent='Dalam antrean';
 if(ev.kind==='running')el('note').textContent='Menentukan langkah…';
 if(ev.kind==='agent')el('note').textContent='Memproses tugas…';
 if(ev.kind==='retry'||ev.kind==='recovery')el('note').textContent='Mencoba kembali…';
 if(!ev.total)return;
 el('meter').hidden=false;el('meter').max=ev.total;el('meter').value=ev.done;
 el('counts').textContent=ev.done+' dari '+ev.total+' agen selesai';
 el('flow').replaceChildren();
 for(const [name,state] of Object.entries(ev.agents_state)){
 const row=document.createElement('div'),label=document.createElement('span');
 row.dataset.state=state;row.textContent=names[name]||name;label.textContent=statuses[state]||state;
 row.append(label);el('flow').append(row)}
}
async function monitor(id){
 let last=0;
 for(let attempt=0;attempt<3;attempt++){
  try{
   const r=await api('/jobs/'+id+'/events',{headers:{'Last-Event-ID':String(last)}});
   const reader=r.body.pipeThrough(new TextDecoderStream()).getReader();
   let text='';
   while(true){
    const {done,value}=await reader.read();if(done)break;
    text+=value;
    const blocks=text.split('\n\n');text=blocks.pop();
    for(const block of blocks){
     const line=block.split('\n').find(x=>x.startsWith('data: '));if(!line)continue;
     const ev=JSON.parse(line.slice(6));last++;progress(ev);
     if(ev.kind==='end')return
    }
   }
  }catch(e){if(attempt===2)throw e}
  await new Promise(resolve=>setTimeout(resolve,500))
 }
 throw Error('Muat ulang untuk melanjutkan pemantauan.')
}
fetch('/agents').then(r=>r.json()).then(rows=>rows.forEach(a=>{
 names[a.id]=a.name;el('agent').add(new Option(a.name,a.id));
}));
function sync(){
 el('manual').hidden=el('mode').value!=='manual';
 el('live').hidden=el('action').value!=='live';
 el('options').hidden=el('live').hidden&&el('mode').value!=='auto';
 el('reuse').hidden=el('action').value==='plan';
 el('run').textContent=el('reuse').hidden?'Susun rencana →':el('live').hidden?'Jalankan simulasi →':'Jalankan riset →';
}
el('mode').onchange=el('action').onchange=sync;
el('clear').onclick=()=>{el('key').value='';el('enabled').checked=false};
el('reset').onclick=()=>{if(confirm('Akses ke sesi lama akan hilang. Riwayat tetap ada di SQLite. Mulai sesi baru?')){sessionStorage.removeItem('risetra');location.reload()}};
window.addEventListener('pagehide',()=>el('clear').click());
el('run').onclick=async()=>{
 const data={instruction:el('prompt').value.trim(),session_id:session,mode:el('mode').value,
 execution:el('action').value,follow_up:!el('reuse').hidden&&el('follow').checked};
 if(!data.instruction){el('prompt').focus();return}
 if(data.mode==='manual')data.agent=el('agent').value;
 if(!el('options').hidden&&el('enabled').checked){
 data.use_gemini=true;if(el('key').value.trim())data.gemini_key=el('key').value.trim()}
 resetOutput();busy(true);
 el('note').textContent='Memproses…';
 try{
 if(data.execution==='live'){
 data.topic=el('topic').value;
 if(!data.follow_up){
 const files=Array.from(el('pdf').files);
 if(files.length>5)throw Error('Pilih maksimal 5 PDF.');
 data.document_ids=[];
 for(const f of files){
 const u=await fetch('/documents/'+session,{method:'POST',body:f});
 const info=await u.json();if(!u.ok)throw Error(info.detail);
 data.document_ids.push(info.document_id);
 }
 }
 }
 const job=await (await api('/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})).json();
 await display(job.id,true)
 }catch(e){showError(e)}
 finally{busy(false)}
};
async function display(id,watch){
 current=id;
 if(watch){el('stop').hidden=false;await monitor(id)}
 const d=await (await api('/jobs/'+id)).json();
 el('stop').hidden=true;
 const logs=d.activity||[];
 if(logs.length)progress(logs.at(-1));
 el('source').textContent=[d.execution,logs.filter(x=>x.kind==='cache').length+' hasil dari cache',d.reused_sources?d.reused_sources+' sumber sebelumnya':''].filter(Boolean).join(' · ');
 el('export').hidden=false;
 const labels={cancelled:'Dibatalkan',interrupted:'Terputus saat server berhenti',completed:d.execution==='demo'?'Simulasi selesai':'Selesai',partial:'Sebagian selesai',failed:'Gagal',planned:'Rencana siap',clarify:'Perjelas tugas atau pilih agen.',needs_context:'Jalankan pencarian dahulu.',busy:'Sesi sedang digunakan.'};
 el('note').textContent=[labels[d.status]||d.status,d.router,d.notice].filter(Boolean).join(' · ');
 if(d.status==='planned'){el('meter').hidden=true;el('counts').textContent='Rencana tanpa eksekusi';el('flow').replaceChildren()}
 if(d.status==='planned')(d.plan||[]).forEach((batch,i)=>{const row=document.createElement('div');
 row.textContent=(i+1)+'  ·  '+batch.map(a=>names[a]||a).join(' + ');el('flow').append(row)});
 function add(tag,text){const item=document.createElement(tag);item.textContent=text;el('output').append(item);return item}
 for(const [id,r] of Object.entries(d.results||{})){
 add('strong',names[id]+' · '+r.status);add('p',r.message);
 }
 (d.papers||[]).forEach((p,i)=>{
 add('h3','['+(i+1)+'] '+p.title);
 add('p',[p.origin,p.year,p.verification,p.doi].filter(Boolean).join(' · '));
 if(p.url){const a=add('a','Buka sumber ↗');a.href=p.url;a.target='_blank';a.rel='noopener noreferrer'}
 if(p.analysis)add('p',p.analysis);
 for(const e of p.evidence)add('p',e);
 });
 el('json').textContent=JSON.stringify(d,null,2);el('details').hidden=false;
 if(watch)await historyList()
}
sync();
historyList(true).catch(showError)
</script></html>"""
