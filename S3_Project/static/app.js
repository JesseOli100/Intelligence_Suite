
let DATA=null, currentView="overview";
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function api(url,opts={}){const r=await fetch(url,{headers:{"Content-Type":"application/json"},...opts});if(!r.ok)throw new Error("Request failed");return r.json()}
function toast(msg){const t=$("toast");t.textContent=msg;t.classList.add("show");setTimeout(()=>t.classList.remove("show"),2500)}
function issueField(code){return ({MISSING_TIMESTAMP:"execution_timestamp",INVALID_TIMESTAMP:"execution_timestamp",UNMAPPED_SYMBOL:"symbol",DUPLICATE_ORDER:"order_id",INVALID_QUANTITY:"quantity",UNMAPPED_VENUE:"venue",MISSING_ORDER_ID:"order_id"})[code]||"—"}
function allIssues(records){return records.flatMap(r=>r.issues.filter(i=>!i.resolved).map(i=>({...i,record:r})))}

async function refresh(){DATA=await api("/api/data");renderAll()}
function renderAll(){renderOverview();renderQueue();renderClients();$("navExceptions").textContent=DATA.summary.exception_count}

function renderOverview(){
 const s=DATA.summary;
 $("totalRecords").textContent=s.total;
 $("qualityScore").innerHTML=s.quality+'<small>%</small>';
 $("qualityBar").style.width=s.quality+"%";
 $("exceptionCount").textContent=s.exception_count;
 $("exceptionRows").textContent=s.exceptions+" impacted rows";
 $("criticalCount").textContent=s.critical;
 $("focusCount").textContent=s.critical;

 const types=DATA.issue_types.slice(0,5);
 const max=Math.max(1,...types.map(x=>x.count));
 $("issueList").innerHTML=types.map(x=>`<div class="issue-item"><div class="issue-icon ${x.name.includes("venue")||x.name.includes("Duplicate")?"medium":""}">${x.name.includes("timestamp")?"◷":x.name.includes("identifier")?"⌗":x.name.includes("Duplicate")?"⧉":"⌁"}</div><div><b>${esc(x.name)}</b><small>Validation rule triggered</small></div><div class="issue-count">${x.count.toString().padStart(2,"0")}</div></div>`).join("")||'<div class="empty">No active exceptions. Nice work.</div>';

 const recent=DATA.records.slice(0,6);
 $("recentRows").innerHTML=recent.map(r=>`<tr data-record="${r.record_id}"><td class="record-id">${r.record_id}</td><td class="client-cell">${esc(r.client)}</td><td class="symbol-cell">${esc(r.symbol)}</td><td>${r.execution_timestamp?esc(r.execution_timestamp):'<span style="color:#bd765e">Missing</span>'}</td><td><span class="status status-${r.status.toLowerCase()}">${r.status}</span></td><td class="row-arrow">↗</td></tr>`).join("");

 document.querySelectorAll("#recentRows tr").forEach(tr=>tr.onclick=()=>openRecord(tr.dataset.record));
}

function renderQueue(){
 const issues=allIssues(DATA.records);
 $("queueSummary").textContent=issues.length+" open items";
 const q=($("searchInput")?.value||"").toLowerCase();
 const sev=$("severityFilter")?.value||"all";
 const st=$("statusFilter")?.value||"open";

 let rows=DATA.records.filter(r=>{
  const has=r.issues.length>0,open=r.active_issues.length>0;
  if(st==="open"&&!open)return false;
  if(st==="resolved"&&(!has||open))return false;
  if(q&&!`${r.record_id} ${r.client} ${r.symbol} ${r.order_id}`.toLowerCase().includes(q))return false;
  if(sev!=="all"&&!r.active_issues.some(i=>i.severity===sev))return false;
  return st==="all"||st==="resolved"||open;
 });

 $("resultCount").textContent=`${rows.length} records shown`;
 $("exceptionRowsTable").innerHTML=rows.slice(0,100).map(r=>{
  const issue=r.active_issues[0]||r.issues[0];
  const resolved=r.issues.length&&!r.active_issues.length;
  return `<tr data-record="${r.record_id}"><td><span class="record-id">${r.record_id}</span><br><span class="client-cell">${esc(r.client)}</span></td><td>${issue?esc(issue.title):"All validations passed"}</td><td>${issue?`<span class="severity severity-${issue.severity}">${issue.severity.toUpperCase()}</span>`:"—"}</td><td><code>${issue?issueField(issue.code):"—"}</code></td><td><span class="status status-${resolved?"resolved":issue?"exception":"clean"}">${resolved?"RESOLVED":issue?"OPEN":"CLEAN"}</span></td><td class="row-arrow">↗</td></tr>`
 }).join("")||'<tr><td colspan="6" style="padding:30px;text-align:center;color:#91a09c">No records match these filters.</td></tr>';

 document.querySelectorAll("#exceptionRowsTable tr[data-record]").forEach(tr=>tr.onclick=()=>openRecord(tr.dataset.record));
}

function renderClients(){
 const clients=DATA.clients;
 $("clientGrid").innerHTML=clients.map((c,i)=>{
  const rs=DATA.records.filter(r=>r.client===c);
  const clean=rs.filter(r=>!r.active_issues.length).length;
  const open=rs.reduce((n,r)=>n+r.active_issues.length,0);
  const score=Math.round(clean/rs.length*100);

  return `<div class="client-card"><div class="client-card-head"><div class="client-logo">${c[0]}</div><div><h3>${esc(c)}</h3><small>Broker-dealer · ${rs.length} records processed</small></div></div><div class="client-health"><b>${score}%</b><span>DATA QUALITY</span></div><div class="client-progress"><i style="width:${score}%"></i></div><div class="client-stats"><span>Open exceptions</span><b>${open}</b></div><div class="client-stats"><span>Records passing</span><b>${clean} / ${rs.length}</b></div></div>`
 }).join("");
}

function openRecord(id){
 const r=DATA.records.find(x=>x.record_id===id);
 if(!r)return;

 $("drawerTitle").textContent=r.record_id;

 let fields=[
  ["Client",r.client],["Order ID",r.order_id],
  ["Execution ID",r.execution_id],["Symbol",r.symbol],
  ["Side",r.side],["Quantity",r.quantity],
  ["Price",`$${r.price}`],["Venue",r.venue],
  ["Execution timestamp",r.execution_timestamp||"MISSING"],
  ["Source file",r.source_file]
 ];

 let issues=r.issues;

 $("drawerContent").innerHTML=`<div class="detail-block"><h4>TRADE RECORD</h4><div class="detail-grid">${fields.map(([k,v])=>`<div class="detail-field"><small>${k.toUpperCase()}</small><b>${esc(v)}</b></div>`).join("")}</div></div><div class="detail-block"><h4>VALIDATION & REMEDIATION (${issues.length})</h4>${issues.length?issues.map(i=>`<div class="issue-card"><div style="display:flex;justify-content:space-between;gap:8px"><h5>${esc(i.title)}</h5><span class="severity severity-${i.severity}">${i.severity.toUpperCase()}</span></div><p>${esc(i.explanation)}</p><div class="recommendation"><b>RECOMMENDED ACTION</b><br>${esc(i.recommendation)}</div><button class="resolve-btn" ${i.resolved?'disabled':''} data-code="${i.code}" data-record="${r.record_id}">${i.resolved?"✓ Resolution recorded":"Approve demo resolution →"}</button></div>`).join(""):'<p style="font-size:10px;color:#7b9288">No validation issues detected for this record.</p>'}</div><div class="detail-block"><h4>AUDIT CONTEXT</h4><p style="font-size:10px;color:#859692;line-height:1.6">This is a synthetic record. Approving a resolution updates the in-memory prototype audit state only; the original CSV remains unchanged.</p></div>`;

 document.querySelectorAll(".resolve-btn:not(:disabled)").forEach(b=>b.onclick=async()=>{
  await api("/api/resolve",{method:"POST",body:JSON.stringify({record_id:b.dataset.record,code:b.dataset.code})});
  await refresh();
  openRecord(id);
  toast("Resolution added to demo audit trail");
 });

 $("drawerBackdrop").classList.add("open");
 $("detailDrawer").classList.add("open");
}

function closeDrawer(){
 $("drawerBackdrop").classList.remove("open");
 $("detailDrawer").classList.remove("open");
}

function setView(view){
 currentView=view;
 document.querySelectorAll(".view").forEach(v=>v.classList.toggle("active",v.id==="view-"+view));
 document.querySelectorAll(".nav-item").forEach(n=>n.classList.toggle("active",n.dataset.view===view));

 const labels={overview:"Overview",exceptions:"Exception queue",clients:"Client portfolio",assistant:"AI investigation"};
 $("crumbPage").textContent=labels[view];

 $("pageTitle").innerHTML=({
  overview:"Good evening. <em>Let's get ahead of the noise.</em>",
  exceptions:'Find the signal. <em>Resolve the exception.</em>',
  clients:'Know your clients. <em>Stay one step ahead.</em>',
  assistant:'Investigate with context. <em>Not guesswork.</em>'
 })[view];

 $("pageSub").textContent=({
  overview:"A live operational picture of client data health, exceptions, and remediation.",
  exceptions:"Trace every exception to a record, a reason, and a recommended action.",
  clients:"A consolidated view of data health across supported accounts.",
  assistant:"Turn operational questions into structured investigations."
 })[view];
}

document.querySelectorAll(".nav-item").forEach(b=>b.onclick=()=>setView(b.dataset.view));
document.querySelectorAll("[data-go]").forEach(b=>b.onclick=()=>setView(b.dataset.go));

$("searchInput").addEventListener("input",renderQueue);
$("severityFilter").onchange=renderQueue;
$("statusFilter").onchange=renderQueue;

$("closeDrawer").onclick=closeDrawer;
$("drawerBackdrop").onclick=closeDrawer;

$("resetBtn").onclick=async()=>{
 await api("/api/reset",{method:"POST"});
 await refresh();
 closeDrawer();
 toast("Demo state reset to original CSV");
};

$("reloadBtn").onclick=async()=>{
 await api("/api/reload",{method:"POST"});
 await refresh();
 toast("Synthetic CSV reloaded");
};

async function ask(prompt){
 if(!prompt.trim())return;
 const messages=$("chatMessages");

 messages.insertAdjacentHTML("beforeend",`<div class="message user"><div class="message-avatar">JO</div><div><div class="message-label">YOU <span>JUST NOW</span></div><div class="bubble">${esc(prompt)}</div></div></div>`);

 $("chatInput").value="";
 messages.scrollTop=messages.scrollHeight;

 const result=await api("/api/assistant",{method:"POST",body:JSON.stringify({prompt})});

 messages.insertAdjacentHTML("beforeend",`<div class="message assistant"><div class="message-avatar">✳</div><div><div class="message-label">OPS INTELLIGENCE <span>JUST NOW</span></div><div class="bubble">${esc(result.answer)}</div></div></div>`);

 $("sqlOutput").textContent=result.sql;
 messages.scrollTop=messages.scrollHeight;
}

$("chatForm").onsubmit=e=>{
 e.preventDefault();
 ask($("chatInput").value);
};

document.querySelectorAll("[data-prompt]").forEach(b=>b.onclick=()=>ask(b.dataset.prompt));

$("copySql").onclick=async()=>{
 await navigator.clipboard.writeText($("sqlOutput").textContent);
 toast("SQL copied to clipboard");
};

refresh().catch(e=>toast("Unable to load demo data. Check Flask server."));
