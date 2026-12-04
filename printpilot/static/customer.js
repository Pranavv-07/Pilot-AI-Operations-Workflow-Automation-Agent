"use strict";

const $ = selector => document.querySelector(selector);
const escapeText = data => String(data ?? "").replace(/[&<>"']/g,char=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[char]);
const csrf = $('meta[name="csrf"]').content;
const composer = $("#customer-composer");
const money = amount => new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR"}).format(Number(amount));
const localTime = timestamp => new Intl.DateTimeFormat("en-IN",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Kolkata"}).format(new Date(timestamp));
const languages = {en:"English",te:"Telugu",hi:"Hindi"};
const fieldLabels = {width:"Width",height:"Height",dimension_unit:"Unit",material:"Material",gsm:"GSM",pages:"Pages",sides:"Printing sides",colour:"Colour",finish:"Finish"};
let draft, busy = false;

function showStatus(message="",error=false) {
  const banner=$("#portal-status");
  banner.hidden=!message;
  banner.className=error?"alert error":"alert good";
  banner.textContent=message;
}

async function call(path,body) {
  const response=await fetch("/api/customer"+path,body===undefined?{}:{
    method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":csrf},body:JSON.stringify(body)
  });
  if(response.status===401){location.assign("/customer");throw new Error("Access expired.");}
  const data=await response.json();
  if(!response.ok)throw new Error(data.detail||"The request could not be processed.");
  return data;
}

function handle(node,action) {
  node.addEventListener("click",async ()=>{
    if(node.disabled||busy)return;
    node.disabled=true;
    try{await action();}
    catch(error){showStatus(error.message,true);}
    finally{node.disabled=false;}
  });
}
function chat(message,mine,choices=[]) {
  const bubble=document.createElement("div");
  bubble.className="chat-row"+(mine?" user":"");
  bubble.textContent=message;
  if(choices.length){
    const buttons=document.createElement("div");
    buttons.className="actions spaced";
    for(const choice of choices){
      const button=document.createElement("button");
      button.type="button";button.className="secondary";button.textContent=choice;
      handle(button,()=>{ $("#message").value=choice;composer.requestSubmit(); });
      buttons.append(button);
    }
    bubble.append(buttons);
  }
  const log=$("#portal-chat");
  log.append(bubble);log.scrollTop=log.scrollHeight;
}

function details(pairs) {
  return `<dl class="kv">${pairs.map(([label,value])=>`<dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd>`).join("")}</dl>`;
}
function drawDraft() {
  const panel=$("#customer-draft");
  if(!draft){panel.innerHTML='<p class="muted">Your print details will appear here.</p>';return;}
  const reviewed=draft;
  panel.innerHTML=`${reviewed.before?`<p class="tiny muted">Based on order ${escapeText(reviewed.before)}</p>`:""}
    <div class="portal-items">${reviewed.items.map(item=>`<div><strong>${escapeText(item.product||"Product pending")}${item.quantity?` · ${item.quantity}`:""}</strong>
      ${Object.keys(item.specs).length?details(Object.entries(item.specs).map(([key,value])=>[fieldLabels[key],value])):""}</div>`).join("")}</div>
    ${details([["Requested date",reviewed.due||"Pending"],...(reviewed.notes?[["Notes",reviewed.notes]]:[])])}
    ${reviewed.missing.length?`<p class="alert">Still to confirm: ${escapeText(reviewed.missing.join(", "))}.</p>`:""}
    <div class="actions">${reviewed.can_submit?'<button type="button" class="primary" id="submit-request">Send request</button>':""}
    <button type="button" class="secondary" id="discard-request">Start over</button></div>`;
  if($("#submit-request"))handle($("#submit-request"),async ()=>{
    const result=await call(`/drafts/${reviewed.id}/submit`,{version:reviewed.version});
    draft=null;drawDraft();await showTracking();
    showStatus(`Request #${result.id} sent. Awaiting business confirmation.`);
  });
  handle($("#discard-request"),async ()=>{
    await call(`/drafts/${reviewed.id}/discard`,{version:reviewed.version});
    draft=null;drawDraft();showStatus("Draft cleared. You can start another request.");
  });
}

function listOf(items,render,empty) {
  return items.length?`<ul class="item-list">${items.map(item=>`<li>${render(item)}</li>`).join("")}</ul>`:`<p class="empty">${empty}</p>`;
}
function drawTracking(account){
  const status={Pending:"Awaiting business confirmation",Committed:"Confirmed",Discarded:"Declined"};
  $("#requests").innerHTML=listOf(account.requests,row=>`<div class="split"><strong>Request #${row.id}</strong>
    <span>${escapeText(status[row.state]||row.state)}${row.number?" · "+escapeText(row.number):""}</span></div>
    <small class="muted">${escapeText(localTime(row.submitted))} IST</small>`,"You haven’t sent a request yet.");
  $("#customer-orders").innerHTML=listOf(account.orders,order=>`<div class="detail-section">
    <div class="split"><strong>${escapeText(order.number)}</strong><span class="chip">${escapeText(order.status)}</span></div>
    <p>${order.items.map(item=>escapeText(`${item.product} · ${item.quantity} ${item.unit}`)).join(", ")}</p>
    ${details([["Scheduled delivery",order.due],["Total",money(order.total)],["Balance",money(order.balance)],
      ...(order.delivered_at?[["Delivered",localTime(order.delivered_at)+" IST"]]:[])])}
    <div class="actions"><a class="button secondary" href="/customer/orders/${order.id}/status.pdf">Latest order PDF</a>
      ${["Cancelled","Closed"].includes(order.status)?"":`<button type="button" class="secondary" data-repeat="${escapeText(order.number)}">Repeat order</button>`}</div></div>`,"Your confirmed orders will appear here.");
  for(const button of document.querySelectorAll("[data-repeat]"))handle(button,()=>{
    setTab(false);$("#message").value=`Repeat ${button.dataset.repeat}`;$("#message").focus();
  });
}
function setTab(tracking) {
  $("#order-panel").hidden=tracking;$("#tracking-panel").hidden=!tracking;
  $("#order-tab").classList.toggle("selected",!tracking);$("#tracking-tab").classList.toggle("selected",tracking);
  $("#order-tab").setAttribute("aria-current",tracking?"false":"page");
  $("#tracking-tab").setAttribute("aria-current",tracking?"page":"false");
}
async function showTracking(){setTab(true);drawTracking(await call("/account"));}

$("#portal-voice").innerHTML=voiceMarkup();
bindVoice({endpoint:"/api/customer/transcribe",csrf,signIn:"/customer",available:document.body.dataset.voice==="true"});
handle($("#customer-signout"),async ()=>{await call("/logout",{});location.assign("/customer");});
handle($("#order-tab"),()=>setTab(false));
handle($("#tracking-tab"),showTracking);
handle($("#refresh-tracking"),showTracking);

composer.addEventListener("submit",async event=>{
  event.preventDefault();
  if(busy)return;
  const input=$("#message"), text=input.value.trim(), button=composer.querySelector('button[type="submit"]');
  if(!text)return;
  busy=true;button.disabled=true;showStatus();
  chat(text,true);input.value="";
  try{
    const result=await call("/agent",{text,draft_id:draft?.id,version:draft?.version});
    if(result.draft){draft=result.draft;drawDraft();}
    chat(result.reply,false,result.choices);
    $("#customer-language").textContent=result.language?languages[result.language]+" detected":"";
  }catch(error){input.value=text;showStatus(error.message,true);}
  finally{busy=false;button.disabled=false;}
});

call("/account").then(account=>{draft=account.active;drawDraft();}).catch(error=>showStatus(error.message,true));

window.setInterval(()=>{
  if (!document.hidden && !$("#tracking-panel").hidden) {
    call("/account").then(drawTracking).catch(error=>showStatus(error.message,true));
  }
},30000);
