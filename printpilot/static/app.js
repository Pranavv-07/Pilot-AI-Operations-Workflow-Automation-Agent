"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const content = $("#content");
const csrf = $('meta[name="csrf"]').content;
const clean = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[char]);
const formatMoney = value => new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR"}).format(Number(value || 0));
const formatRate = value => new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",minimumFractionDigits:2,maximumFractionDigits:4}).format(Number(value || 0));
const formatDate = value => value ? new Intl.DateTimeFormat("en-IN",{dateStyle:"medium",timeZone:"Asia/Kolkata"}).format(new Date(value.length === 10 ? value+"T00:00:00+05:30" : value)) : "Pending";
const dateTime = value => new Intl.DateTimeFormat("en-IN",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Kolkata"}).format(new Date(value))+" IST";
const idNumber = value => Number.isSafeInteger(Number(value)) ? Number(value) : 0;
const languageLabels = {en:"English",te:"Telugu",hi:"Hindi"};
const iconPaths = {
  grid:"M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z",
  spark:"M12 2l1.9 6.1L20 10l-6.1 1.9L12 18l-1.9-6.1L4 10l6.1-1.9zM19 15v6m-3-3h6",
  orders:"M7 3h9l4 4v14H7zM3 7v14m12-18v5h5M10 12h7m-7 4h7",
  people:"M16 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2m7-11a4 4 0 1 0 0-8 4 4 0 0 0 0 8m8 5a4 4 0 0 1 4 4v2m-5-18a4 4 0 0 1 0 7",
  settings:"M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8m0-6v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2m0-14-2 2M7 17l-2 2",
  shop:"M3 9h18l-2-6H5zM4 10v11h16V10M9 21v-7h6v7M3 9a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0",
  logout:"M10 4H4v16h6m4-4 4-4-4-4m4 4H9",
  calendar:"M5 4h14a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm2-2v4m10-4v4M3 9h18",
  plus:"M12 5v14M5 12h14", check:"m5 12 4 4L19 6",
  close:"m6 6 12 12M18 6 6 18",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0zM12 6v6l4 2",
  wallet:"M3 5h16v15H3zM3 5l12-3 2 3m-3 6h7v5h-7z",
  warning:"M12 3 2 20h20zM12 9v5m0 3v.2",
  inbox:"M3 15 6 4h12l3 11v5H3zm0 0h5l2 2h4l2-2h5",
  mic:"M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6",
  file:"M5 3h9l5 5v13H5zm9 0v6h5M9 13h6m-6 4h6",
  image:"M3 4h18v16H3zm0 12 5-5 4 4 3-3 6 6M16 8h.1",
  box:"M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4m-9 4v10"
};
function icon(name,size=18) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${iconPaths[name] || iconPaths.file}"></path></svg>`;
}
$$("[data-icon]").forEach(node => node.innerHTML = icon(node.dataset.icon));
$("#business-date").textContent = formatDate($("#business-date").dateTime);

let toastTimer;
function toast(message,error=false) {
  const node = $("#toast");
  clearTimeout(toastTimer);
  node.textContent = message;
  node.classList.toggle("bad",error);
  node.hidden = false;
  toastTimer = setTimeout(() => node.hidden = true,4800);
}

async function api(path, method="GET", data) {
  const headers = {"X-CSRF-Token":csrf};
  if (data !== undefined && !(data instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    data = JSON.stringify(data);
  }
  const response = await fetch(path,{method,headers,body:data});
  if (response.status === 401) {
    location.assign("/login");
    throw new Error("Sign in again.");
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(typeof payload.detail === "string" ? payload.detail : "The request could not be completed.");
  }
  return response.json();
}

function listen(selector, event, handler, root=document) {
  const node = $(selector,root);
  if (!node) return;
  node.addEventListener(event, async ev => {
    const button = ev.submitter || (node.tagName === "BUTTON" ? node : null);
    if (button?.disabled) return;
    if (button) button.disabled = true;
    try { await handler(ev); }
    catch (err) { toast(err.message,true); }
    finally { if (button) button.disabled = false; }
  });
}

const action = (label,id,kind="secondary",symbol="") => `<button type="button" class="${kind}" id="${id}">${symbol ? icon(symbol,16) : ""}${clean(label)}</button>`;
const link = (label,href,kind="secondary",symbol="") => `<a class="button ${kind}" href="${clean(href)}">${symbol ? icon(symbol,16) : ""}${clean(label)}</a>`;
const external = (label,href) => `<a class="button secondary" href="${clean(href)}" target="_blank" rel="noopener">${icon("file",16)}${clean(label)}</a>`;
const chip = (value, tone=value) => `<span class="chip ${String(tone || "").toLowerCase().replace(/[^a-z]+/g,"-")}">${clean(value)}</span>`;
const empty = text => `<p class="empty">${clean(text)}</p>`;
const head = (title,copy,actions="") => `<div class="page-head"><div><h1>${clean(title)}</h1><p>${clean(copy)}</p></div><div class="actions">${actions}</div></div>`;
const card = (title,body,subtitle="",actions="") => `<section class="card"><header class="card-head"><div><h2>${clean(title)}</h2>${subtitle ? `<p>${clean(subtitle)}</p>` : ""}</div><div class="actions">${actions}</div></header>${body}</section>`;
const table = (headers,rows,missing) => rows.length ? `<div class="table-scroll"><table class="data-table"><thead><tr>${headers.map(h=>`<th scope="col">${clean(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : empty(missing);
const list = rows => `<ul class="item-list">${rows.map(row=>`<li>${row}</li>`).join("")}</ul>`;
const kv = rows => `<dl class="kv">${rows.map(([key,value])=>`<dt>${clean(key)}</dt><dd>${clean(value ?? "Pending")}</dd>`).join("")}</dl>`;
const orderLink = row => `<a href="/orders/${idNumber(row.id)}">${clean(row.number)}</a>`;
const btnData = (label,key,id,kind="secondary") => `<button type="button" class="${kind}" data-${key}="${idNumber(id)}">${clean(label)}</button>`;
const formValue = (form,key) => new FormData(form).get(key);
const numValue = val => val === "" || val === null ? null : Number(val);

function field(label,name,value="",opts={}) {
  const {type="text",options,wide,required,min,max,step,placeholder,checked,accept,maxlength} = opts;
  const props = `${required ? " required" : ""}${min !== undefined ? ` min="${clean(min)}"` : ""}${max !== undefined ? ` max="${clean(max)}"` : ""}${step ? ` step="${clean(step)}"` : ""}${placeholder ? ` placeholder="${clean(placeholder)}"` : ""}${maxlength ? ` maxlength="${clean(maxlength)}"` : ""}`;
  const nameAttr = `name="${clean(name)}"`;
  if (type==="checkbox") return `<label class="check ${wide?"wide":""}"><input type="checkbox" ${nameAttr} ${checked || value ? "checked":""}>${clean(label)}</label>`;
  let control;
  if (options) control = `<select ${nameAttr}${props}>${options.map(option=>{
    const [key,title] = Array.isArray(option) ? option : [option,option];
    return `<option value="${clean(key)}"${String(key)===String(value ?? "") ? " selected":""}>${clean(title)}</option>`;
  }).join("")}</select>`;
  else if (type==="textarea") control = `<textarea ${nameAttr}${props}>${clean(value)}</textarea>`;
  else control = `<input ${nameAttr} type="${type}" value="${type==="password" || type==="file" ? "" : clean(value)}"${props}${accept ? ` accept="${clean(accept)}"`:""}>`;
  return `<label class="${wide?"wide":""}">${clean(label)}${control}</label>`;
}
const grid = (fields, extra="") => `<div class="form-grid ${extra}">${fields.join("")}</div>`;
const numbers = (label,name,value,step="1",extra={}) => field(label,name,value,{type:"number",min:0,step,...extra});
const textarea = (label,name,value,maxlength=1000) => field(label,name,value,{type:"textarea",wide:true,maxlength});
const select = (label,name,value,options) => field(label,name,value,{options});
const dateField = (label,name,value) => field(label,name,value,{type:"date"});
function options(records,fallback) {
  return [[ "",fallback],...records.map(r=>[r.id,r.name+(r.archived ? " (archived)" : "")])];
}

const modal = $("#dialog");
let modalHandler;
function openModal(title,fields,submit,callback) {
  $("#modal-title").textContent = title;
  $("#modal-fields").innerHTML = fields;
  $("#modal-submit").textContent = submit;
  $("#modal-error").hidden = true;
  modalHandler = callback;
  modal.showModal();
}
function closeModal() { modal.close(); }
$("#modal-close").addEventListener("click",closeModal);
$("#modal-cancel").addEventListener("click",closeModal);
$("#modal-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const btn = $("#modal-submit");
  if (btn.disabled) return;
  btn.disabled = true;
  $("#modal-error").hidden = true;
  try {
    await modalHandler(new FormData(e.target));
    closeModal();
  } catch (error) {
    $("#modal-error").textContent = error.message;
    $("#modal-error").hidden = false;
  } finally { btn.disabled=false; }
});
listen("#logout","click",async ()=>{await api("/api/logout","POST");location.assign("/login");});

function confirmAction(title,details,submit,callback) {
  openModal(title,`<p>${clean(details)}</p>`,submit,callback);
}

function orderTable(rows,missing="No orders match this view.") {
  return table(["Order","Customer","Status","Delivery","Balance"],rows.map(row=>[orderLink(row),clean(row.customer),chip(row.status),clean(formatDate(row.due)),clean(formatMoney(row.balance))]),missing);
}
function stat(title,value,note,symbol,href,tone="") {
  return `<a class="stat" href="${clean(href)}"><span class="stat-title"><span class="stat-icon ${tone}">${icon(symbol,16)}</span>${clean(title)}</span><b>${clean(value)}</b><small>${clean(note)}</small></a>`;
}
async function overview() {
  const data = await api("/api/overview");
  const dueRows = data.due.map(row=>[orderLink(row),clean(row.customer),clean(formatDate(row.due)),
    row.due<data.date?chip("Overdue","overdue"):chip("Due soon","warn")]);
  const countRow = (label,count,symbol,target) => `<a href="${target}">${icon(symbol,16)}${clean(label)}<b>${count}</b></a>`;
  const issues = [
    ...data.artwork.map(row=>[row,"Missing artwork"]),
    ...data.approvals.map(row=>[row,"Artwork awaiting approval"]),
    ...data.stock.map(row=>[row,row.issues.join(" ")]),
  ];
  const pending = data.pending.length ? list(data.pending.map(row=>`<a class="inline-link" href="/desk?draft=${idNumber(row.id)}">${clean(row.customer || "Customer to confirm")}</a> <span class="muted tiny">· Request #${idNumber(row.id)}</span>`)) : empty("No pending requests.");
  const integrations = data.failed.length ? list(data.failed.map(row=>`<a class="inline-link" href="/orders/${idNumber(row.order_id)}?tab=History">${clean(row.number)}</a> · ${clean(row.channel)}<br><small>${clean(row.detail)}</small>`)) : empty("No integration failures require attention.");
  content.innerHTML = `
    <section class="hero" aria-labelledby="overview-title"><div class="hero-content">
      <p class="eyebrow">Print operations</p><h1 id="overview-title">Production overview</h1>
      <p>Review incoming requests, upcoming deadlines and jobs that need attention.</p>
      <div class="actions">${link("Open Order Desk","/desk","primary","plus")}${link("View orders","/orders")}</div>
    </div><div class="hero-visual" aria-hidden="true"><i class="orbit"></i><i class="orbit"></i><i class="orbit"></i><span class="paper-stack"><i></i><i></i><i></i></span></div></section>
    <section class="stat-grid" aria-label="Order metrics">
      ${stat("Pending requests",data.pending.length,"Awaiting owner review","inbox","#pending","amber")}
      ${stat("Active orders",data.active.length,"Confirmed through ready","orders","/orders?view=active","blue")}
      ${stat("Due soon",data.due.length-data.overdue.length,`${data.overdue.length} overdue`,"clock","#deadlines","rose")}
      ${stat("Unpaid balance",formatMoney(data.balance),`${data.unpaid.length} outstanding orders`,"wallet","#balances")}
    </section>
    <div class="two-col"><div class="stack">
      <div id="deadlines">${card("Upcoming deadlines",table(["Order","Customer","Delivery","Priority"],dueRows,"No orders due in the next three days."),"Overdue and due in the next three days")}</div>
      <div id="pending">${card("Pending order requests",pending,"Submitted requests awaiting review")}</div>
      <div id="balances">${card("Outstanding balances",orderTable(data.unpaid,"All eligible orders are settled."))}</div>
    </div><div class="stack">
      ${card("Needs attention",`<div class="card-body counts">${countRow("Missing artwork",data.artwork.length,"image","#blockers")}${countRow("Pending approvals",data.approvals.length,"check","#blockers")}${countRow("Stock blockers",data.stock.length,"box","#blockers")}${countRow("Integration failures",data.failed.length,"warning","#failures")}</div>`)}
      ${data.artwork_risks.length?card("Artwork deadlines at risk",list(data.artwork_risks.map(row=>`<strong>${orderLink(row)}</strong> · ${clean(formatDate(row.due))}<br><small>${clean(row.next_action)}</small>`))):""}
      <div id="blockers">${card("Production blockers",issues.length ? list(issues.map(([row,reason])=>`<strong>${orderLink(row)}</strong><br><small class="muted">${clean(reason)}</small>`)) : empty("No artwork or stock blockers."))}</div>
      <div id="failures">${card("Integration activity",integrations,"Failed deliveries appear here",link("Settings","/settings?tab=Integrations"))}</div>
    </div></div>`;
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

const specLabels = {
  width:"Width",height:"Height",dimension_unit:"Dimension unit",material:"Paper or material",gsm:"GSM",
  pages:"Page count",sides:"Printing sides",colour:"Colour specification",finish:"Binding or finish"
};
const statuses = ["Confirmed","In Production","Ready","Delivered","Cancelled","Archived"];
const params = () => new URLSearchParams(location.search);
const keepParam = (key,value) => {
  const url = new URL(location.href);
  if (value) url.searchParams.set(key,value); else url.searchParams.delete(key);
  history.replaceState({},"",url);
};
const blankItem = () => ({product_id:null,quantity:null,specs:{}});
const blankDraft = () => ({customer_id:null,items:[blankItem()],due:null,notes:"",artwork_reference:"",discount:"0",advance:"0"});
let desk = {catalog:null,view:null,chat:[],events:[],mode:"",temp:null,dirty:false,pending:false};

function quoteBody(q) {
  if (!q) return "";
  const rows = q.lines.map(row=>[clean(row.product),`${row.quantity} × ${clean(row.unit)}`,clean(formatRate(row.unit_rate)),clean(formatMoney(row.base)),
    clean(formatMoney(row.setup)),clean(formatMoney(row.finishing)),clean(row.tax_percent)+"%"]);
  return `${table(["Product","Quantity","Unit rate","Base","Setup","Finish","Tax"],rows,"")}
    <div class="card-body"><dl class="quote-grid">
      <dt>Subtotal</dt><dd>${formatMoney(q.subtotal)}</dd><dt>Discount</dt><dd>${formatMoney(q.discount)}</dd>
      <dt>Tax</dt><dd>${formatMoney(q.tax)}</dd><dt class="total">Total</dt><dd class="total">${formatMoney(q.total)}</dd>
      <dt>Advance</dt><dd>${formatMoney(q.advance)}</dd><dt class="total">Balance after advance</dt><dd class="total">${formatMoney(q.balance)}</dd>
    </dl></div>`;
}
function changes(before,after,catalogData,priced) {
  if (!before) return "";
  const prior = before.draft;
  const name = (rows,id) => rows.find(row=>row.id===id)?.name || "Pending";
  const compare = [["Customer",before.customer,name(catalogData.customers,after.customer_id)],["Delivery",prior.due,after.due],["Notes",prior.notes,after.notes],["Artwork reference",prior.artwork_reference,after.artwork_reference],["Discount",prior.discount,after.discount],["Advance",prior.advance,after.advance]];
  if(priced)compare.push(["Quotation total",formatMoney(before.quote.total),formatMoney(priced.total)]);
  for (let i=0;i<Math.max(prior.items.length,after.items.length);i++) {
    const a=prior.items[i]||blankItem(),b=after.items[i]||blankItem();
    const label = `Item ${i+1} · `;
    compare.push([label+"Product",name(catalogData.products,a.product_id),name(catalogData.products,b.product_id)],[label+"Quantity",a.quantity,b.quantity]);
    if(priced && before.quote.lines[i] && priced.lines[i])compare.push([label+"Unit rate",formatRate(before.quote.lines[i].unit_rate),formatRate(priced.lines[i].unit_rate)]);
    for (const [key,title] of Object.entries(specLabels)) compare.push([label+title,a.specs[key],b.specs[key]]);
  }
  const diff = compare.filter(([,a,b])=>String(a??"")!==String(b??""));
  return `<details ${diff.length?"open":""}><summary><strong>Changes from ${clean(before.number)}</strong></summary>
    ${table(["Field","Before","After"],diff.map(row=>row.map(value=>clean(value || "—"))),"No specification changes.")}</details>`;
}

function itemEditor(item,index, catalogData) {
  const n = key=>`i${index}_${key}`;
  const spec = item.specs || {};
  return `<fieldset class="draft-item"><legend>Item ${index+1}</legend>${grid([
    select("Product",n("product_id"),item.product_id,options(catalogData.products.filter(row=>!row.archived || row.id===item.product_id),"Choose product")),
    numbers("Quantity",n("quantity"),item.quantity,"1",{min:1,max:1000000}),
    numbers("Width",n("width"),spec.width,".001",{min:.001}),
    numbers("Height",n("height"),spec.height,".001",{min:.001}),
    select("Dimension unit",n("dimension_unit"),spec.dimension_unit,[["","Choose unit"],"mm","cm","in"]),
    field("Paper or material",n("material"),spec.material,{maxlength:120}),
    numbers("GSM",n("gsm"),spec.gsm,"1",{min:10,max:2000}),
    numbers("Page count",n("pages"),spec.pages,"1",{min:1,max:10000}),
    select("Printing sides",n("sides"),spec.sides,[["","Choose sides"],["single","Single-sided"],["double","Double-sided"]]),
    field("Colour specification",n("colour"),spec.colour,{maxlength:100}),
    field("Binding or finish",n("finish"),spec.finish,{maxlength:120}),
  ])}
  ${index>0?btnData("Remove item","remove-item",index,"quiet"):""}</fieldset>`;
}
function readDraft(form) {
  const f = new FormData(form);
  const raw = key=>String(f.get(key)||"").trim();
  const items = $$(".draft-item",form).map((_,i)=>{
    const get = key=>raw(`i${i}_${key}`);
    return {product_id:numValue(get("product_id")),quantity:numValue(get("quantity")),specs:{
      width:get("width")||null,height:get("height")||null,dimension_unit:get("dimension_unit")||null,material:get("material")||null,
      gsm:numValue(get("gsm")),pages:numValue(get("pages")),sides:get("sides")||null,colour:get("colour")||null,finish:get("finish")||null
    }};
  });
  return {customer_id:numValue(raw("customer_id")),due:raw("due")||null,artwork_reference:raw("artwork_reference"),notes:raw("notes"),
    discount:raw("discount")||"0",advance:raw("advance")||"0",items};
}
function approvalReview(v) {
  const q=v.review.quote;
  return `${kv([["Customer",v.review.customer],["Delivery (IST)",v.draft.due],["Draft version",v.version],["Artwork reference",v.draft.artwork_reference||"None"],["Artwork to copy",v.reused_artwork?.original_name||"None"],["Notes",v.draft.notes||"None"]])}
    ${list(v.draft.items.map((item,index)=>`<strong>${clean(q.lines[index].product)} · ${item.quantity} ${clean(q.lines[index].unit)}</strong><br><small>${clean(Object.entries(item.specs).filter(([,value])=>value!==null).map(([key,value])=>`${specLabels[key]} ${value}`).join(" · "))}</small>`))}`;
}
function draftMarkup() {
  const v=desk.view;
  const draft=desk.temp || v?.draft || blankDraft();
  const review=v?.review;
  const q=review?.quote;
  const editor = `<div class="card-body"><form class="draft-form" id="draft-form">
    ${grid([
      select("Customer","customer_id",draft.customer_id,options(desk.catalog.customers.filter(row=>!row.archived || row.id===draft.customer_id),"Choose customer")),
      dateField("Delivery date (IST)","due",draft.due),
      field("Artwork reference","artwork_reference",draft.artwork_reference,{maxlength:300,wide:true}),
      textarea("Order notes","notes",draft.notes,2000),
      numbers("Discount (INR)","discount",draft.discount,".01"),
      numbers("Advance received (INR)","advance",draft.advance,".01",{max:v?.target_order ? draft.advance : undefined})
    ])}
    ${draft.items.map((item,i)=>itemEditor(item,i,desk.catalog)).join("")}
    <div class="actions">${draft.items.length<20 ? action("Add item","add-item","secondary","plus"):""}<button type="submit" class="secondary">Save and calculate</button></div>
    </form></div>`;
  const reviewPanel = v ? `<div class="card-body detail-section">
      ${v.question ? `<p class="alert">${clean(v.question)}</p>`:""}
      ${review?.missing.length ? `<p class="alert">Required to quote: ${clean(review.missing.join(", "))}.</p>`:""}
      ${review?.quote_error ? `<p class="alert">${clean(review.quote_error)}</p>`:""}
      ${review?.stock.issues.map(reason=>`<p class="alert">${clean(reason)}</p>`).join("") || ""}
      ${changes(v.before,v.draft,desk.catalog,q)}
      ${v.reused_artwork ? `<p class="alert">Artwork to reuse: ${clean(v.reused_artwork.original_name)} (source version #${v.reused_artwork.id}). The new order requires its own approval.</p>`:""}
      ${q ? `<div class="review-box"><h3>Quotation review</h3>${v.target_order?"":approvalReview(v)}${quoteBody(q)}
      ${v.question||v.target_order?"":'<p class="tiny muted">Approval saves the order and queues any enabled customer confirmations.</p>'}
      <div class="actions">${external("Quotation PDF",`/api/drafts/${v.id}/quotation.pdf`)}${v.question?"":action(v.target_order?"Confirm amendment":v.state==="Pending"?"Approve & issue":"Confirm order","confirm","primary","check")}</div></div>`:""}
      <div class="actions">${action(v.state==="Pending"?"Decline request":"Discard draft","discard","quiet")}</div>
    </div>`:"";
  if(v?.state==="Pending" && q && !v.question){
    return reviewPanel+`<details class="request-edit" ${desk.dirty?"open":""}><summary>Edit specifications or pricing</summary>${editor}</details>`;
  }
  return editor+reviewPanel;
}

function chatMarkup() {
  if (!desk.chat.length) return `<p class="chat-row">Tell me the customer, print product and quantity to start. You can also ask about deadlines, balances or production blockers.</p>`;
  return desk.chat.map(entry=>`<div class="chat-row ${entry.user?"user":""}">${clean(entry.text)}${entry.choices?.length ?
  `<div class="actions spaced">${entry.choices.map(choice=>`<button class="secondary" type="button" data-desk-choice="${clean(choice)}">${clean(choice)}</button>`).join("")}</div>`:""}${entry.results?.length ? list(entry.results.map(row=>`<strong>${orderLink(row)}</strong> · ${clean(row.customer)}<br><small>${clean(row.reasons?.join(" ") || `${row.status} · ${formatDate(row.due)} · ${formatMoney(row.balance)}`)}</small>`)):""}</div>`).join("");
}
function activityMarkup() {
  const events=desk.events.slice(-27).reverse();
  return events.length ? `<ul class="activity">${events.map(event=>`<li><i>${icon("check",14)}</i><span><strong>${clean(event.title)}</strong>${event.detail ? `<small>${clean(event.detail)}</small>`:""}</span></li>`).join("")}</ul>`: `<p class="muted">Tool results appear as you work.</p>`;
}
function renderDraft() {
  $("#draft-zone").innerHTML = card("Order draft",draftMarkup(),desk.view ? `Draft #${desk.view.id} · version ${desk.view.version}`:"Edit the details, then calculate a quotation.",
    desk.view ? chip(desk.view.state) : "");
  const form=$("#draft-form");
  form.addEventListener("input",()=>{desk.dirty=true;const confirm=$("#confirm");if(confirm)confirm.disabled=true;});
  listen("#draft-form","submit",async e=>{
    e.preventDefault();
    const draft=readDraft(form);
    desk.view = desk.view ? await api(`/api/drafts/${desk.view.id}`,"PUT",{draft,version:desk.view.version}) : await api("/api/drafts","POST",draft);
    desk.temp=null;desk.dirty=false;
    desk.events.push({title:"Saved edited draft",detail:`Draft #${desk.view.id} · v${desk.view.version}`});
    if(desk.view.review.quote) desk.events.push({title:"Calculated quotation",detail:formatMoney(desk.view.review.quote.total)});
    keepParam("draft",desk.view.id);
    renderDraft();refreshDesk();await refreshDraftList();
    toast("Draft saved.");
  });
  listen("#add-item","click",()=>{desk.temp=readDraft(form);desk.temp.items.push(blankItem());desk.dirty=true;renderDraft();});
  $$("[data-remove-item]",form).forEach(btn=>btn.addEventListener("click",()=>{
    desk.temp=readDraft(form);desk.temp.items.splice(Number(btn.dataset.removeItem),1);desk.dirty=true;renderDraft();
  }));
  if(desk.dirty && $("#confirm")) $("#confirm").disabled=true;
  listen("#confirm","click",async()=>{
    const v=desk.view;
    if(desk.dirty) throw new Error("Save the latest draft changes first.");
    const approve=async()=>{
      const result=await api(`/api/drafts/${v.id}/confirm`,"POST",{version:v.version});
      sessionStorage.setItem("printpilotFlash",`Order ${result.order.number} saved`);
      location.assign(`/orders/${result.order.id}`);
    };
    if(v.target_order){
      const quote=v.review.quote;
      openModal("Confirm amendment",`<div class="detail-section"><p>Apply these details to the issued order.</p>
        ${approvalReview(v)}${kv([["Total",formatMoney(quote.total)],["Advance",formatMoney(quote.advance)],["Balance after advance",formatMoney(quote.balance)]])}
        ${changes(v.before,v.draft,desk.catalog,quote)}</div>`,"Confirm",approve);
      return;
    }
    await approve();
  });
  listen("#discard","click",()=>confirmAction(desk.view.state==="Pending"?"Decline request":"Discard draft","This closes the request or draft. The activity history will record the action.","Close draft",async ()=>{
    await api(`/api/drafts/${desk.view.id}/discard`,"POST",{version:desk.view.version});location.assign("/desk");
  }));
}

function refreshDesk() {
  $("#messages").innerHTML=chatMarkup();
  $("#messages").scrollTop=$("#messages").scrollHeight;
  $$("[data-desk-choice]",$("#messages")).forEach(button=>button.addEventListener("click",()=>{
    const input=$("#message");
    input.value=button.dataset.deskChoice;
    const form=$("#composer");
    form.requestSubmit($('button[type="submit"]',form));
  }));
  $("#activity-body").innerHTML=activityMarkup();
  $("#desk-mode").textContent=desk.mode;
}
async function refreshDraftList(){
  const drafts=await api("/api/drafts");
  $("#draft-list").innerHTML=drafts.length ? `<label>Open saved draft<select id="open-draft">
    <option value="">Select a draft or request</option>${drafts.map(row=>`<option value="${row.id}"${desk.view?.id===row.id?" selected":""}>${clean(row.state)} #${row.id} · ${clean(row.customer||"Customer pending")}</option>`).join("")}</select></label>`:"";
  listen("#open-draft","change",e=>{if(e.target.value)location.assign(`/desk?draft=${idNumber(e.target.value)}`);});
}

async function orderDesk() {
  const draftID = idNumber(params().get("draft"));
  const repeat = params().get("repeat");
  const demo = document.body.dataset.demo === "true";
  [desk.catalog,desk.view] = await Promise.all([api("/api/catalog"),draftID?api(`/api/drafts/${draftID}`):null]);
  if(desk.view?.state==="Committed" && desk.view.committed_order){location.replace(`/orders/${desk.view.committed_order}`);return;}
  if(desk.view?.state==="Discarded"){location.replace("/desk");return;}
  content.innerHTML = `${head("Order Desk","Create a draft from a message, a recording or the order form.",link("New draft","/desk","secondary","plus"))}
  <div class="desk-grid"><div class="stack">
    ${card("PrintPilot AI",`<div id="messages" class="chat-log" role="log" aria-label="Order conversation"></div>
    <form id="composer" class="composer"><div class="prompts">${demo ? action("Sample order","sample","secondary")+action("Repeat sample","sample-repeat","secondary") : ""}
    ${action("Due orders","sample-due","secondary")}</div>
    <label>Message or editable transcript<textarea id="message" name="text" maxlength="4500" placeholder="e.g. 200 brochures for Meadow Learning Centre by Friday" required></textarea></label>
    ${voiceMarkup()}
    <div class="split"><small class="muted" id="desk-mode"></small><button type="submit" class="primary">Process message</button></div></form>`,
    "Intake and operational queries")}
    ${card("Agent Activity",'<div class="card-body" id="activity-body"></div>',"Executed tools and results")}
  </div><div class="stack"><div id="draft-list"></div><div id="draft-zone"></div></div></div>`;
  renderDraft();refreshDesk();await refreshDraftList();
  const input=$("#message");
  const prompts = {
    "#sample":"200 brochures for Meadow Learning Centre, A5, 170 GSM coated paper, 4 pages, double-sided, full colour, fold, due in 7 days",
    "#sample-repeat":"Repeat the last answer booklet order for Maple Grove School, quantity 180, due in 10 days",
    "#sample-due":"Show orders due in the next 3 days"
  };
  for(const [selector,value] of Object.entries(prompts)) listen(selector,"click",()=>{input.value=value;input.focus();});
  if(repeat){input.value=`Repeat ${repeat}, due in 7 days`;input.focus();}
  listen("#composer","submit",async e=>{
    e.preventDefault();
    if(desk.dirty) throw new Error("Save your draft edits before processing another message.");
    if(desk.pending)return;
    const text=input.value.trim();
    if(!text)return;
    const v=desk.view;
    desk.pending=true;
    desk.chat.push({user:true,text});input.value="";refreshDesk();
    try {
      const result=await api("/api/agent","POST",{text,draft_id:v?.id,version:v?.version});
      desk.chat.push({text:result.reply,results:result.results||result.recent_orders,choices:result.choices});
      desk.events.push(...result.events);
      desk.mode=[result.mode,result.language && languageLabels[result.language]+" detected"].filter(Boolean).join(" · ");
      if(result.view){desk.view=result.view;keepParam("draft",desk.view.id);renderDraft();await refreshDraftList();}
    } catch(error) {
      input.value=text;desk.chat.push({text:error.message});throw error;
    } finally {desk.pending=false;refreshDesk();}
  });
  bindVoice({endpoint:"/api/transcribe",csrf,signIn:"/login",available:document.body.dataset.voice==="true"});
}


async function ordersScreen() {
  const query=params();
  const active=query.get("view")==="active";
  const q=query.get("q")||"";
  const status=query.get("status")||"";
  const rows=await api(`/api/orders?q=${encodeURIComponent(q)}&status=${encodeURIComponent(status)}`);
  const visible=active && !status ? rows.filter(row=>["Confirmed","In Production","Ready"].includes(row.status)):rows;
  content.innerHTML=`${head("Orders","Review issued jobs and their production progress.",link("New order","/desk","primary","plus"))}
    <form class="filters" id="order-filter">
      <input name="q" type="search" aria-label="Search orders" placeholder="Order number or customer" value="${clean(q)}">
      <select aria-label="Order status" name="status"><option value="">${active?"Active statuses":"All statuses"}</option>
      ${statuses.map(value=>`<option${value===status?" selected":""}>${value}</option>`).join("")}</select>
      <button type="submit" class="secondary">Filter</button>${active || q || status?link("Clear","/orders","quiet"):""}
    </form>${card(active ? "Active orders" : "Order register",orderTable(visible,"No issued orders match this filter."),`${visible.length} order(s)`)}`;
  listen("#order-filter","submit",e=>{
    e.preventDefault();
    const f=new FormData(e.target), next=new URLSearchParams();
    if(f.get("q"))next.set("q",f.get("q"));
    if(f.get("status"))next.set("status",f.get("status"));
    if(active)next.set("view","active");
    location.assign(`/orders?${next}`);
  });
}

const detailTabs=["Specifications","Quotation","Artwork & approvals","Production","Payments","History"];
function navTabs(labels,selected) {
  return `<nav class="tabs" aria-label="Section">${labels.map(label=>`<button type="button" data-tab="${clean(label)}" class="${label===selected?"selected":""}" aria-current="${label===selected?"page":"false"}">${clean(label)}</button>`).join("")}</nav>`;
}
function bindTabs(handler){
  $$("[data-tab]",content).forEach(button=>button.addEventListener("click",()=>{
    keepParam("tab",button.dataset.tab);handler();
  }));
}
function detailBody(order,tab) {
  const path=`/orders/${order.id}`;
  const filePath=kind=>`${path}/document/${kind}.pdf`;
  const draft=order.draft;
  const editing=order.status==="Confirmed";
  if(tab==="Quotation")return card("Quotation snapshot",quoteBody(order.quote),"Prices captured with the order",
    external("Quotation PDF",filePath("quotation"))+external("Confirmation PDF",filePath("confirmation")));
  if(tab==="Artwork & approvals"){
    const a=order.artwork, current=a.current;
    const currentInfo = current ? `<p><strong>${clean(current.original_name)}</strong> · Version #${current.id}</p>
      <p class="tiny muted">${current.width ? `${current.width} × ${current.height} px` : "PDF original"}${current.dpi ? ` · Estimated ${current.dpi.join(" × ")} DPI at the specified dimensions`:""}</p>
      ${current.preview ? `<img class="art-preview" src="/artwork/${current.id}/preview" alt="Compressed artwork preview">`:""}
      ${a.state==="Awaiting approval" ? `<p class="tiny muted">A linked customer can review this version in Telegram with <code>/artwork ${clean(order.number)}</code>.</p>`:""}
      <div class="actions">${link("Download original",`/artwork/${current.id}`)}${editing && a.state==="Uploaded" ? action("Mark awaiting approval","request-approval"):""}${editing && a.state!=="Approved" ? action("Record customer approval","approve","primary"):""}</div>`:
      `<p class="muted">${a.required?"This order requires artwork before production.":"Artwork is optional for these products."}</p>`;
    const upload=editing?`<form id="upload-art" class="detail-section">
      <label>Upload a new version<input type="file" name="file" accept=".pdf,.jpg,.jpeg,.png" required></label><p class="tiny muted">PDF, JPEG or PNG · maximum 12 MB. Originals are preserved.</p>
      <div><button class="secondary" type="submit">Upload artwork</button></div></form>`:"";
    return `<div class="stack">${card("Current artwork",`<div class="card-body detail-section">${currentInfo}<p class="tiny muted">Basic file and dimension checks</p>${upload}</div>`,"Latest active version",chip(a.state))}
      ${card("Artwork versions",table(["Version","File","Uploaded","State","Actions"],a.versions.map(row=>[`#${row.id}`,`<a href="/artwork/${row.id}">${clean(row.original_name)}</a>`,clean(dateTime(row.created)),chip(row.archived?"Archived":row.id===current?.id?"Current":"Superseded"),editing?btnData(row.archived?"Restore":"Archive","art-change",row.id,"quiet"):"—"]),"Upload artwork to start version history."))}
      ${card("Approval records",table(["Artwork","Recorded","Source","Note","State","Actions"],a.approvals.map(row=>[`#${row.artwork_id}`,clean(dateTime(row.created)),clean(row.source),clean(row.note),chip(row.revoked?"Revoked":current?.id===row.artwork_id && a.state==="Approved"?"Current":"Historical"),editing&&!row.revoked?btnData("Revoke","revoke",row.id,"quiet"):"—"]),"No approval recorded."))}
      ${card("Customer submissions",table(["Artwork","Submitted","State","Actions"],a.submissions.map(row=>[`#${row.artwork_id}`,clean(dateTime(row.created)),chip(row.decision || (row.current?"Pending review":"Superseded"),row.decision?"ok":"warn"),
        editing && !row.decision ? `<div class="actions">${row.current && a.state!=="Approved" ? btnData("Accept","accept-art",row.id):""}${btnData("Decline","decline-art",row.id,"quiet")}</div>`:"—"
      ]),"No approvals submitted through Telegram."),"Owner review is required before a submission releases artwork.")}</div>`;
  }
  if(tab==="Production"){
    const next={"Confirmed":"In Production","In Production":"Ready","Ready":"Delivered"}[order.status];
    return `<div class="stack">${card("Production workflow",`<div class="card-body detail-section">
      <div class="flow">${statuses.slice(0,4).map(value=>`<span class="${value===order.status?"current":""}">${value}</span>`).join("")}</div>
      ${order.reasons.length ? `<div class="alert"><strong>Production blockers</strong>${order.reasons.map(reason=>`<p>${clean(reason)}</p>`).join("")}</div>` : `<p class="alert good">No current production blockers.</p>`}
      <div class="actions">${next?action(next==="In Production"?"Release production":`Mark ${next.toLowerCase()}`,"production-next","primary"):""}
      ${order.production ? external("Production PDF",filePath("production"))+link("Print-friendly card",`${path}/print`):""}</div>
      </div>`,"Release checks specifications, artwork approval and material requirements")}
      ${card("Material allocation",table(["Material","Planned","Reserved","Used","State"],order.stock.materials.map(row=>[
        clean(row.name),clean(`${row.required} ${row.unit}`),clean(`${row.reserved} ${row.unit}`),
        row.used===null?"—":clean(`${row.used} ${row.unit}`),row.used!==null?chip("Recorded","ok"):chip(row.enough?"Available":"Short",row.enough?"ok":"warn")
      ]),"No stock consumption configured for these items."),"Actual quantities are recorded when production is completed or cancelled.",link("Purchase suggestions","/settings?tab=Material+stock#purchase-suggestions"))}</div>`;
  }
  if(tab==="Payments"){
    const reversed=new Set(order.payments.map(row=>row.reverses).filter(Boolean));
    return `<div class="stack">${card("Payment summary",`<div class="card-body">${kv([["Order total",formatMoney(order.quote.total)],["Received",formatMoney(order.paid)],["Outstanding",formatMoney(order.balance)]])}</div>`,"Recorded amounts and current balance",
      Number(order.balance)>0&&!["Cancelled","Archived"].includes(order.status)?action("Record payment","payment","primary","plus"):"")}
      ${card("Payment ledger",table(["Record","Recorded","Method","Amount","Note","Actions"],order.payments.map(row=>[
        `#${row.id}${row.reverses?` · Reverses #${row.reverses}`:""}`,clean(dateTime(row.created)),clean(row.method),clean(formatMoney(row.amount)),clean(row.note||"—"),
        `<div class="actions">${external("PDF",`${filePath("payment")}?payment_id=${row.id}`)}${!row.reverses&&!reversed.has(row.id)?btnData("Reverse","reverse",row.id,"quiet"):""}</div>`
      ]),"No payments recorded."),"Corrections are separate reversing entries")}</div>`;
  }
  if(tab==="History") {
    const isOpen=!["Cancelled","Archived"].includes(order.status);
    const statusActions=[order.status==="Confirmed"?"email":null,order.status==="Confirmed"&&order.chat_id?"telegram":null,"sheets"].filter(Boolean);
    return `<div class="stack">
      ${card("Order activity",table(["Activity","Admin","Time","Details"],order.history.map(row=>[clean(row.action),clean(row.actor),clean(dateTime(row.created)),clean(row.details||"—")]),"No activity recorded for this order."))}
      ${card("Saved order revisions",order.revisions.length ? `<div class="card-body actions">${order.revisions.map(version=>external(`Revision ${version}`,`${filePath("quotation")}?revision=${version}`)).join("")}</div>` : empty("No saved revisions."))}
      ${card("Integration deliveries",`<div class="card-body detail-section"><div class="actions">${statusActions.map(channel=>`<button type="button" class="secondary" data-notify="${channel}" data-notify-kind="confirmation">${channel==="sheets"?"Sync to Sheets":channel==="email"?"Queue confirmation email":"Queue Telegram confirmation"}</button>`).join("")}
      ${isOpen && Number(order.balance)>0?`<button type="button" class="secondary" data-notify="email" data-notify-kind="reminder">Queue payment reminder</button>`:""}</div></div>${table(["Channel","Action","State","Details","Retry"],order.deliveries.map(row=>[clean(row.channel),clean(row.kind),chip(row.state),clean(row.detail||"—"),["Failed","Skipped"].includes(row.state)?btnData("Retry","retry",row.id):"—"]),"No deliveries queued for this order.")}`)}
    </div>`;
  }
  const items=draft.items.map((item,index)=>{
    const line=order.quote.lines[index];
    return card(line.product,`<div class="card-body">${kv([["Quantity",`${item.quantity} ${line.unit}`],...Object.entries(item.specs).filter(([,value])=>value!==null).map(([key,value])=>[specLabels[key],value])])}</div>`);
  });
  return `<div class="two-col"><div class="stack">${items.join("")}</div><div class="stack">${card("Order notes",`<div class="card-body">${kv([["Artwork reference",draft.artwork_reference||"None"],["Notes",draft.notes||"None"],...(order.reason?[["Status reason",order.reason]]:[])])}</div>`)}</div></div>`;
}
let detailOrder;
async function orderDetail(id) {
  detailOrder=await api(`/api/orders/${id}`);
  paintDetail();
}
function paintDetail() {
  const o=detailOrder,base=`/api/orders/${o.id}`,version=o.version;
  const tab=detailTabs.includes(params().get("tab"))?params().get("tab"):detailTabs[0];
  const statusActions=[o.status==="Confirmed"?action("Amend order","amend"):"",link("Repeat order",`/desk?repeat=${encodeURIComponent(o.number)}`),
    o.status==="Ready"?action("Mark delivered","mark-delivered","primary","check"):"",
    ["Confirmed","In Production","Ready"].includes(o.status)?action("Cancel order","cancel-order","danger"):"",
    ["Delivered","Cancelled"].includes(o.status)?action("Archive order","archive-order"):""].join("");
  content.innerHTML=`${head(o.number,`${o.customer} · Delivery ${formatDate(o.due)}`,statusActions)}
    <div class="actions summary-title">${chip(o.status)}<small class="muted">Order version ${version}${o.delivered_at?" · Delivered "+clean(dateTime(o.delivered_at)):""}</small></div>
    ${navTabs(detailTabs,tab)}${detailBody(o,tab)}`;
  bindTabs(paintDetail);
  const reload=()=>orderDetail(o.id);
  const update=async (path,data,message) => {await api(path,"POST",{version,...data});await reload();toast(message);};
  listen("#amend","click",async()=>{const draft=await api(base+"/amend","POST",{version});location.assign(`/desk?draft=${draft.id}`);});
  const materials=o.stock.materials.filter(row=>row.used===null);
  const usageFields=cancelled=>grid(materials.map(row=>numbers(`${row.name} used (${row.unit})`,`material_${row.id}`,cancelled?"0":row.required,".0001",{required:true})));
  const materialUsage=f=>materials.map(row=>({material_id:row.id,quantity:f.get(`material_${row.id}`)}));
  listen("#cancel-order","click",()=>{
    const recordUsage=o.status==="In Production" && materials.length;
    const fields=textarea("Reason for cancellation","reason","",1000)+(recordUsage?`<p>Record any material already used. The rest of the reservation will be released.</p>${usageFields(true)}`:"");
    openModal("Cancel order",fields,"Cancel order",f=>update(base+"/status",{status:"Cancelled",reason:f.get("reason"),
      ...(recordUsage?{materials:materialUsage(f)}:{})},"Order cancelled."));
  });
  listen("#archive-order","click",()=>confirmAction("Archive order",`Archive ${o.number} and keep its issued records available in Orders.`,"Archive",
    ()=>update(base+"/status",{status:"Archived"},"Order archived.")));
  listen("#mark-delivered","click",()=>confirmAction("Mark delivered",
    `Record delivery of ${o.number}. Configured customer channels receive an update.`,"Mark delivered",
    ()=>update(base+"/status",{status:"Delivered"},"Order marked delivered.")));
  listen("#production-next","click",()=>{
    const next={"Confirmed":"In Production","In Production":"Ready","Ready":"Delivered"}[o.status];
    if(next==="Ready" && materials.length){
      openModal("Record material usage",`<p>Review the planned quantities below and enter the actual amount used, including waste.</p>${usageFields(false)}`,
        "Record usage & mark ready",f=>update(base+"/status",{status:next,materials:materialUsage(f)},"Material usage recorded. Order is ready."));
      return;
    }
    confirmAction(next==="In Production"?"Release production":`Mark ${next.toLowerCase()}`,
      `Change ${o.number} from ${o.status} to ${next}.`+(next==="In Production"?" This creates the production card.":""),"Confirm",
      ()=>update(base+"/status",{status:next},`Order moved to ${next}.`));
  });
  listen("#upload-art","submit",async e=>{
    e.preventDefault();const form=new FormData(e.target);form.set("version",version);
    await api(base+"/artwork","POST",form);await reload();toast("Artwork version uploaded.");
  });
  listen("#request-approval","click",()=>update(base+"/artwork/request-approval",{},"Artwork marked awaiting approval."));
  listen("#approve","click",()=>openModal("Record customer approval",`<p class="summary-title">Approval applies to artwork version #${o.artwork.current.id} and the current print specifications.</p>`+
    textarea("Customer approval evidence or note","note",""),"Record approval",
    f=>update(base+"/approvals",{note:f.get("note")},"Customer approval recorded.")));
  $$("[data-art-change]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=o.artwork.versions.find(row=>row.id===idNumber(button.dataset.artChange));
    const label=row.archived?"Restore":"Archive";
    confirmAction(label+" artwork version",`${label} version #${row.id} of ${o.number}.`,label,
      ()=>update(`${base}/artwork/${row.id}/archive`,{restore:Boolean(row.archived)},"Artwork updated."));
  }));
  $$("[data-accept-art], [data-decline-art]",content).forEach(button=>button.addEventListener("click",()=>{
    const accept=button.hasAttribute("data-accept-art");
    const id=idNumber(button.dataset.acceptArt || button.dataset.declineArt);
    const verb=accept?"Accept":"Decline";
    openModal(verb+" customer approval",textarea("Review note","note",""),verb,
      f=>update(`${base}/customer-approvals/${id}`,{accept,note:f.get("note")},`Customer approval ${accept?"accepted":"declined"}.`));
  }));
  $$("[data-revoke]",content).forEach(button=>button.addEventListener("click",()=>openModal("Revoke artwork approval",textarea("Reason for revoking approval","note",""),
    "Revoke",f=>update(`${base}/approvals/${idNumber(button.dataset.revoke)}/revoke`,{note:f.get("note")},"Approval revoked."))));
  listen("#payment","click",()=>openModal("Record payment",`<p class="summary-title">Outstanding balance ${formatMoney(o.balance)}</p>`+grid([
    numbers("Amount (INR)","amount","","0.01",{min:.01,max:o.balance,required:true}),
    select("Method","method","Cash",["Cash","UPI","Bank transfer","Card","Other"]),textarea("Payment note","note","",500)
  ]),"Record payment",f=>update(base+"/payments",{amount:f.get("amount"),method:f.get("method"),note:f.get("note")},"Payment recorded.")));
  $$("[data-reverse]",content).forEach(button=>button.addEventListener("click",()=>openModal("Reverse payment",
    `<p class="summary-title">An offsetting entry will be recorded for payment #${idNumber(button.dataset.reverse)}.</p>`+textarea("Reason for reversing payment","note","",500),"Reverse payment",
    f=>update(`${base}/payments/${idNumber(button.dataset.reverse)}/reverse`,{note:f.get("note")},"Payment reversed."))));
  $$("[data-notify]",content).forEach(button=>button.addEventListener("click",()=>{
    const {notify:channel,notifyKind:kind}=button.dataset;
    confirmAction("Queue delivery",`Request ${channel} ${kind} for ${o.number}. Check the delivery state here.`,"Queue",async()=>{
      await api("/api/notifications","POST",{order_id:o.id,kind,channel});await reload();toast("Delivery request accepted.");
    });
  }));
  $$("[data-retry]",content).forEach(button=>button.addEventListener("click",()=>confirmAction("Retry delivery","Verify the provider did not already receive this message before retrying.","Retry",async()=>{
    await api(`/api/outbox/${idNumber(button.dataset.retry)}/retry`,"POST");await reload();toast("Retry queued.");
  })));
  const flash=sessionStorage.getItem("printpilotFlash");
  if(flash){sessionStorage.removeItem("printpilotFlash");toast(flash);}
}

const catalogLabels={customers:"customer or dealer",products:"product",rates:"rate card",stock:"material"};
const units=["book","booklet","diary","copy","file","sheet","piece"];
function catalogFields(kind,row,data){
  if(kind==="customers")return grid([field("Name","name",row.name,{required:true,maxlength:120}),select("Record type","kind",row.kind||"Customer",["Customer","Dealer"]),
    field("Email","email",row.email,{type:"email",maxlength:160}),field("Phone","phone",row.phone,{type:"tel",maxlength:32}),
    field("Name aliases, separated by commas","aliases",(row.aliases||[]).join(", "),{wide:true,maxlength:1200}),textarea("Notes","notes",row.notes)]);
  if(kind==="stock")return grid([field("Material name","name",row.name,{required:true,maxlength:100}),field("Stock unit","unit",row.unit,{required:true,maxlength:30,placeholder:"e.g. sheet"}),
    numbers("Quantity on hand","quantity",row.quantity,".0001",{required:true}),numbers("Reorder at","reorder_level",row.reorder_level||"0",".0001")]);
  if(kind==="rates")return grid([
    select("Product","product_id",row.product_id,options(data.products.filter(item=>!item.archived||item.id===row.product_id),"Choose product")),
    field("Exact material match (optional)","spec",row.spec,{maxlength:120}),
    numbers("Minimum quantity","min_qty",row.min_qty||1,"1",{min:1,required:true}),numbers("Maximum quantity","max_qty",row.max_qty,"1",{min:1}),
    numbers("Unit rate (INR)","unit_rate",row.unit_rate,".0001",{required:true}),
    numbers("Setup charge (INR)","setup",row.setup||"0",".01"),numbers("Finishing charge (INR)","finishing",row.finishing||"0",".01"),
    numbers("Tax %","tax_percent",row.tax_percent||"0",".01",{max:100})
  ]);
  const required=new Set(row.required || []);
  return grid([
    field("Product name","name",row.name,{required:true,maxlength:100}),select("Sale unit","unit",row.unit||"piece",units),
    select("Stock material","stock_id",row.stock_id,options(data.stock.filter(item=>!item.archived||item.id===row.stock_id),"No stock mapping")),
    numbers("Stock units consumed","stock_per_unit",row.stock_per_unit||"0",".0001"),
    select("Consumption multiplier","stock_mode",row.stock_mode||"per_unit",[["per_unit","Per sale unit"],["per_page","Per page in each sale unit"]]),
    field("Artwork required","artwork_required",row.artwork_required??true,{type:"checkbox"}),
    `<fieldset class="wide"><legend>Required specifications</legend>${grid(Object.entries(specLabels).map(([key,title])=>field(title,`requires_${key}`,required.has(key),{type:"checkbox"})))}</fieldset>`
  ]);
}
function catalogPayload(kind,f){
  const get=(key,defaultValue="")=>f.get(key)||defaultValue;
  if(kind==="customers")return {name:get("name"),kind:get("kind"),email:get("email"),phone:get("phone"),aliases:get("aliases").split(",").map(value=>value.trim()).filter(Boolean),notes:get("notes")};
  if(kind==="stock")return {name:get("name"),unit:get("unit"),quantity:get("quantity","0"),reorder_level:get("reorder_level","0")};
  if(kind==="rates")return {product_id:numValue(get("product_id")),spec:get("spec"),min_qty:numValue(get("min_qty")),max_qty:numValue(get("max_qty")),
    unit_rate:get("unit_rate","0"),setup:get("setup","0"),finishing:get("finishing","0"),tax_percent:get("tax_percent","0")};
  return {name:get("name"),unit:get("unit"),stock_id:numValue(get("stock_id")),stock_per_unit:get("stock_per_unit","0"),
    stock_mode:get("stock_mode"),artwork_required:f.has("artwork_required"),required:Object.keys(specLabels).filter(key=>f.has(`requires_${key}`))};
}
function bindCatalog(kind,data,reload) {
  const base=`/api/catalog/${kind}`, rows=data[kind], label=catalogLabels[kind];
  function edit(row={}){
    openModal(row.id?`Edit ${label}`:`Add ${label}`,catalogFields(kind,row,data),"Save",async f=>{
      const payload=catalogPayload(kind,f);
      await (row.id ? api(`${base}/${row.id}`,"PUT",{version:row.version,data:payload}):api(base,"POST",payload));
      await reload();
      toast("Record saved.");
    });
  }
  listen("#new-record","click",()=>edit());
  $$("[data-edit-record]",content).forEach(btn=>btn.addEventListener("click",()=>edit(rows.find(r=>r.id===idNumber(btn.dataset.editRecord)))));
  $$("[data-archive-record]",content).forEach(btn=>btn.addEventListener("click",()=>{
    const row=rows.find(r=>r.id===idNumber(btn.dataset.archiveRecord));
    const verb=row.archived?"Restore":"Archive";
    confirmAction(`${verb} ${label}`,`${verb} ${row.name||"this rate card"}.`,verb,async()=>{
      await api(`${base}/${row.id}/archive`,"POST",{version:row.version,restore:row.archived});
      await reload();toast(`Record ${row.archived?"restored":"archived"}.`);
    });
  }));
}
const recordActions = row => `<div class="actions">${btnData("Edit","edit-record",row.id)}${btnData(row.archived?"Restore":"Archive","archive-record",row.id,"quiet")}</div>`;
async function customersScreen(){
  const data=await api("/api/catalog");
  const q=params().get("q")||"";
  const rows=data.customers.filter(row=>[row.name,row.kind,row.email,row.phone].some(value=>value.toLowerCase().includes(q.toLowerCase())));
  const whatsappAction=row=>data.whatsapp_customers.includes(row.id)?btnData("Disconnect WhatsApp","whatsapp-unlink",row.id,"quiet"):
    data.whatsapp_ready?btnData("WhatsApp link","whatsapp-link",row.id):"";
  content.innerHTML=`${head("Customers","Manage customer and dealer records and issue private ordering access.",action("Add customer","new-record","primary","plus"))}
    <form id="customer-filter" class="filters"><input type="search" name="q" value="${clean(q)}" aria-label="Search customers" placeholder="Find by name, phone or email"><button type="submit" class="secondary">Search</button>${q?link("Clear","/customers","quiet"):""}</form>
    ${card("Customer register",table(["Name","Type","Email","Phone","State","Actions"],rows.map(row=>[
      `<a href="/orders?q=${encodeURIComponent(row.name)}">${clean(row.name)}</a>`,clean(row.kind),clean(row.email||"—"),clean(row.phone||"—"),
      chip(row.archived?"Archived":"Active"),`<div class="actions">${btnData("Edit","edit-record",row.id)}${row.archived?"":btnData("Customer access","portal-invite",row.id)+btnData("Telegram code","link-customer",row.id)+whatsappAction(row)}${btnData(row.archived?"Restore":"Archive","archive-record",row.id,"quiet")}</div>`
    ]),"No customer records match this view."))}`;
  bindCatalog("customers",data,customersScreen);
  listen("#customer-filter","submit",async e=>{e.preventDefault();keepParam("q",formValue(e.target,"q"));await customersScreen();});
  $$("[data-portal-invite]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=data.customers.find(item=>item.id===idNumber(button.dataset.portalInvite));
    openModal("Customer access",`<p>Create a one-time access code for ${clean(row.name)}. The code expires in 24 hours.</p>`,"Create code",async()=>{
      const result=await api(`/api/customers/${row.id}/portal-invite`,"POST");
      setTimeout(()=>openModal("Share customer access",`<div class="detail-section">
        <p>Send the customer this one-time code and the customer portal address.</p>
        ${field("Access code","issued_code",result.code)}
        ${field("Portal address","portal_url",new URL("/customer",location.origin).href)}
        <p class="muted tiny">Expires ${clean(dateTime(result.expires))}</p></div>`,"Done",async()=>{}),0);
    });
  }));
  $$("[data-link-customer]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=data.customers.find(item=>item.id===idNumber(button.dataset.linkCustomer));
    openModal("Create Telegram link code",`<p>Issue a single-use code for ${clean(row.name)}. Share it with this customer only. It expires in 15 minutes.</p>`,"Create code",async()=>{
      const result=await api(`/api/customers/${row.id}/link`,"POST");
      setTimeout(()=>openModal("Telegram link code",`<p>Ask the customer to send this command to the configured PrintPilot AI bot.</p><p class="alert good spaced"><code>/link ${clean(result.code)}</code></p><p class="tiny muted spaced">Expires ${clean(dateTime(result.expires))}</p>`,"Done",async()=>{}),0);
    });
  }));
  $$("[data-whatsapp-link]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=data.customers.find(item=>item.id===idNumber(button.dataset.whatsappLink));
    openModal("Link WhatsApp",`<p>Create a private link for ${clean(row.name)}. Opening it lets the customer send their one-time code to the business on WhatsApp.</p>`,"Create link",async()=>{
      const result=await api(`/api/customers/${row.id}/whatsapp-link`,"POST");
      setTimeout(()=>openModal("Share WhatsApp link",`<p>Copy this link and share it privately with ${clean(row.name)}. Ask them to send the prefilled message.</p>
        ${field("Customer link","whatsapp_url",result.url)}<p class="tiny muted spaced">Expires ${clean(dateTime(result.expires))}</p>`,"Done",async()=>{}),0);
    });
  }));
  $$("[data-whatsapp-unlink]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=data.customers.find(item=>item.id===idNumber(button.dataset.whatsappUnlink));
    confirmAction("Disconnect WhatsApp",`Remove the WhatsApp link and stop pending confirmations for ${row.name}.`,"Disconnect",async()=>{
      await api(`/api/customers/${row.id}/whatsapp-link`,"DELETE");
      await customersScreen();toast("WhatsApp disconnected.");
    });
  }));
}

const settingsTabs=["Business details","Admin accounts","Products and rates","Material stock","Integrations","Automations","Activity history","Privacy and cookies"];
const providersText={groq:"Groq · language and Whisper speech",telegram:"Telegram",whatsapp:"WhatsApp Cloud API",email:"Email delivery",outlook:"Outlook via Power Automate",sheets:"Google Sheets",cloud_stt:"Google Cloud Speech-to-Text",local_stt:"Local Whisper · offline speech",web_stt:"Google speech recognition"};
function settingsBody(data,catalogData,tab,purchases) {
  if(tab==="Admin accounts")return card("Admin accounts",table(["Username","State","Actions"],data.admins.map(row=>[
    clean(row.username)+(row.id===data.current_admin?' <small class="muted">(you)</small>':""),chip(row.active?"Active":"Disabled",row.active?"ok":"archived"),
    `<div class="actions">${btnData("Edit","admin-edit",row.id)}${btnData("Reset password","admin-reset",row.id)}${btnData("Delete","admin-delete",row.id,"danger")}</div>`
  ]),"No admins found."),"Password changes and disabling revoke active sessions.",action("Add admin","admin-new","primary","plus"));
  if(tab==="Products and rates"){
    const products=catalogData.products;
    const selectKind=params().get("catalog")==="rates"?"rates":"products";
    const productRows=products.map(row=>[clean(row.name),clean(row.unit),clean(row.required.length),chip(row.artwork_required?"Required":"Optional"),
      chip(row.archived?"Archived":"Active"),recordActions(row)]);
    const rateRows=catalogData.rates.map(row=>{
      const name=products.find(product=>product.id===row.product_id)?.name;
      return [clean(name||"Product #"+row.product_id),clean(`${row.min_qty}–${row.max_qty??"any"}`),clean(row.spec||"Any"),clean(formatRate(row.unit_rate)),clean(formatMoney(row.setup)),clean(formatMoney(row.finishing)),clean(row.tax_percent)+"%",chip(row.archived?"Archived":"Active"),recordActions(row)];
    });
    const tabs=`<div class="actions summary-title">${action("Products","catalog-products",selectKind==="products"?"primary":"secondary")}${action("Rate cards","catalog-rates",selectKind==="rates"?"primary":"secondary")}</div>`;
    return tabs+(selectKind==="products"?
      card("Products",table(["Product","Unit","Required fields","Artwork","State","Actions"],productRows,"Add a product to begin the catalog."),"Configure specifications and stock usage.",action("Add product","new-record","primary","plus")):
      card("Rate cards",table(["Product","Quantity range","Material","Unit rate","Setup","Finishing","Tax","State","Actions"],rateRows,"Add a rate card before quoting."),"Issued quotations retain their saved prices.",action("Add rate card","new-record","primary","plus")));
  }
  if(tab==="Material stock")return `<div class="stack">${card("Material stock",table(["Material","Unit","On hand","Reserved","Available","Reorder at","State","Actions"],catalogData.stock.map(row=>[
    clean(row.name),clean(row.unit),clean(row.quantity),clean(row.reserved),clean(row.available),clean(row.reorder_level),
    row.archived?chip("Archived"):Number(row.available)<=Number(row.reorder_level)?chip("Reorder","warn"):chip("Available","ok"),recordActions(row)
  ]),"No materials configured."),"Available stock is on hand minus reservations.",action("Add material","new-record","primary","plus"))}
  <div id="purchase-suggestions">${card("Purchase suggestions",table(["Material","Open demand","Shortage","Suggested purchase","Related orders"],purchases.map(row=>[
    clean(row.name),clean(`${row.demand} ${row.unit}`),clean(`${row.shortage} ${row.unit}`),`<strong>${clean(`${row.suggested} ${row.unit}`)}</strong>`,
    row.orders.length?row.orders.map(orderLink).join(", "):"—"
  ]),"Current stock covers open demand and reorder targets."),"Review purchases based on open orders and the configured reorder level.")}</div></div>`;
  if(tab==="Automations"){
    const a=data.automation;
    return `<div class="stack">${card("Schedules",`<div class="card-body"><form id="automation-form" class="detail-section">${grid([
      field("Daily owner briefing via Telegram","briefing_enabled",a.briefing_enabled,{type:"checkbox"}),
      field("Private Telegram chat ID","owner_chat_id",a.owner_chat_id,{maxlength:16,placeholder:"Send /ownerchat to your bot"}),
      field("Briefing time (IST)","briefing_time",a.briefing_time,{type:"time",required:true}),
      field("Artwork approval reminders","artwork_reminders_enabled",a.artwork_reminders_enabled,{type:"checkbox"}),
      numbers("Remind after hours","artwork_reminder_hours",a.artwork_reminder_hours,"1",{min:1,max:168,required:true}),
      numbers("Flag artwork deadlines within days","artwork_risk_days",a.artwork_risk_days,"1",{max:14,required:true})
    ])}<p class="muted tiny">Start a private chat with your Telegram bot and send /ownerchat to get your ID. Artwork reminders go to a linked Telegram chat or the customer’s email. Keep the web app running for schedules.</p>
    <div><button class="primary" type="submit">Save automations</button></div></form></div>`)}
    ${card("Recent owner briefings",table(["Day (IST)","State","Details"],data.briefings.map(row=>[
      clean(formatDate(row.day)),chip(row.state),clean(row.detail||"—")]),"No owner briefings have been sent."),"One delivery attempt per business day.")}</div>`;
  }
  if(tab==="Integrations"){
    const lines=Object.entries(data.providers).map(([key,value])=>[clean(providersText[key]),chip(value?"Configured":"Unconfigured",value?"ok":"archived")]);
    return `<div class="stack">${card("Provider configuration",table(["Provider","Configuration"],lines,""),"Set credentials in .env and restart PrintPilot AI. Local Whisper needs only the model file.")}
    ${card("Google Sheets dashboard",`<div class="card-body detail-section"><p>The dashboard refreshes from the order register when orders, payments, artwork or stock change.</p>
       ${data.providers.sheets?`<div>${action("Sync existing orders","sync-sheet","primary")}</div>`:'<p class="muted">Connect a spreadsheet in .env to create the register and dashboard.</p>'}</div>`)}
    ${card("Delivery preferences",`<div class="card-body"><form id="integration-form" class="detail-section">${grid([
      field("Telegram order PDFs and updates","telegram",data.integrations.telegram,{type:"checkbox"}),
      field("WhatsApp confirmation PDF","whatsapp",data.integrations.whatsapp,{type:"checkbox"}),
      field("Email order PDFs and updates","email",data.integrations.email,{type:"checkbox"}),
      field("Google Sheets synchronization","sheets",data.integrations.sheets,{type:"checkbox"})
    ])}<p class="muted tiny">WhatsApp sends one PDF after approval. A pending confirmation waits for the linked customer to message your WhatsApp number.</p><div><button type="submit" class="primary">Save preferences</button></div></form>
    <p class="muted tiny spaced">Voice provider order is Groq Whisper, Google Cloud Speech-to-Text, local Whisper, then the optional Google web recognizer. Local Whisper processes recordings on this computer.</p></div>`)}
    ${card("Delivery history",table(["Order","Channel","Action","State","Attempts","Details","Retry"],data.outbox.map(row=>[
      clean(row.number),clean(row.channel),clean(row.kind),chip(row.state),row.attempts,clean(row.detail||"—"),
      ["Failed","Skipped"].includes(row.state)?btnData("Retry","retry",row.id):"—"
    ]),"No deliveries queued yet."),"Delivery success is recorded after provider acceptance.",action("Refresh","refresh-integrations"))}</div>`;
  }
  if(tab==="Activity history")return card("Activity history",table(["Time","Owner","Action","Record","Details"],data.activity.map(row=>[
    clean(dateTime(row.created)),clean(row.actor),clean(row.action),clean(row.entity),clean(row.details||"—")]),"No activity recorded."),"Latest 120 read-only audit events");
  if(tab==="Privacy and cookies")return card("Privacy and cookies",`<div class="card-body detail-section">
    <p>PrintPilot AI uses an essential sign-in cookie and a short-lived sign-in form cookie. Authenticated requests use a security token, and this workspace has no analytics cookies.</p>
    ${kv([["Cookie flags","HttpOnly and SameSite=Strict"],["Secure cookie",data.cookie_secure?"Always enabled by configuration":"Enabled for HTTPS requests"],["Session duration",`${data.business.session_hours} hours`],["Business time zone","Asia/Kolkata"]])}
    <p class="muted">Order data is stored locally. Configured speech and language providers process submitted content, and delivery providers receive the information needed for their integration.</p>
    <form id="privacy-form" class="detail-section">${numbers("New session duration (hours)","session_hours",data.business.session_hours,"1",{min:1,max:24,required:true})}
    <div><button type="submit" class="primary">Save session duration</button></div></form></div>`);
  const b=data.business;
  return card("Business details",`<div class="card-body"><form id="business-form" class="detail-section">${grid([
    field("Business name","name",b.name,{required:true,maxlength:120,wide:true}),
    field("Business email","email",b.email,{type:"email",maxlength:160}),
    field("Business phone","phone",b.phone,{type:"tel",maxlength:40}),
    textarea("Address","address",b.address,250),textarea("Document footer","footer",b.footer,250)
  ])}<div><button type="submit" class="primary">Save business details</button></div></form></div>`,"Used in the workspace and on generated documents.");
}

function requiredPassword(){return field("Password (at least 12 characters)","password","",{type:"password",required:true,maxlength:128});}
async function settingsScreen(){
  const tab=settingsTabs.includes(params().get("tab"))?params().get("tab"):settingsTabs[0];
  const [data,catalogData,purchases]=await Promise.all([api("/api/settings"),api("/api/catalog"),tab==="Material stock"?api("/api/purchase-suggestions"):[]]);
  content.innerHTML=`${head("Settings","Manage the business, catalog, administrators and providers.")}${navTabs(settingsTabs,tab)}${settingsBody(data,catalogData,tab,purchases)}`;
  if(location.hash)document.getElementById(location.hash.slice(1))?.scrollIntoView();
  bindTabs(()=>settingsScreen().catch(error=>toast(error.message,true)));
  listen("#catalog-products","click",async()=>{keepParam("catalog","products");await settingsScreen();});
  listen("#catalog-rates","click",async()=>{keepParam("catalog","rates");await settingsScreen();});
  if(tab==="Products and rates")bindCatalog(params().get("catalog")==="rates"?"rates":"products",catalogData,settingsScreen);
  if(tab==="Material stock")bindCatalog("stock",catalogData,settingsScreen);
  const success=(message)=>{toast(message);return settingsScreen();};
  function adminRow(button,key){return data.admins.find(row=>row.id===idNumber(button.dataset[key]));}
  listen("#admin-new","click",()=>openModal("Add administrator",grid([
    field("Username","username","",{required:true,maxlength:40}),requiredPassword()
  ]),"Add admin",async f=>{
    await api("/api/admins","POST",{username:f.get("username"),password:f.get("password")});await success("Administrator added.");
  }));
  $$("[data-admin-edit]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=adminRow(button,"adminEdit");
    openModal("Edit administrator",grid([
      field("Username","username",row.username,{required:true,maxlength:40}),field("Active account","active",Boolean(row.active),{type:"checkbox"})
    ]),"Save",async f=>{
      await api(`/api/admins/${row.id}`,"PUT",{version:row.version,username:f.get("username"),active:f.has("active")});
      if(row.id===data.current_admin){location.reload();return;}
      await success("Account updated.");
    });
  }));
  $$("[data-admin-reset]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=adminRow(button,"adminReset");
    openModal("Reset admin password",`<p class="summary-title">Reset the password for ${clean(row.username)} and sign them out of current sessions.</p>`+requiredPassword(),
      "Reset password",async f=>{
        await api(`/api/admins/${row.id}/password`,"POST",{version:row.version,password:f.get("password")});
        if(row.id===data.current_admin){location.assign("/login");return;}
        await success("Password reset.");
      });
  }));
  $$("[data-admin-delete]",content).forEach(button=>button.addEventListener("click",()=>{
    const row=adminRow(button,"adminDelete");
    confirmAction("Delete admin account",`Permanently delete the account for ${row.username} and end all of its sessions.`,"Delete account",async()=>{
      await api(`/api/admins/${row.id}`,"DELETE",{version:row.version});
      if(row.id===data.current_admin){location.assign("/login");return;}
      await success("Administrator deleted.");
    });
  }));
  listen("#business-form","submit",async e=>{
    e.preventDefault();
    const fields=Object.fromEntries(new FormData(e.target));
    await api("/api/settings/business","PUT",{version:data.business.version,data:{...fields,session_hours:data.business.session_hours}});
    $(".workshop strong").textContent=fields.name;
    await success("Business details saved.");
  });
  listen("#privacy-form","submit",async e=>{
    e.preventDefault();
    const {key,version,...business}=data.business;
    await api("/api/settings/business","PUT",{version,data:{...business,session_hours:Number(formValue(e.target,"session_hours"))}});
    await success("Session duration saved.");
  });
  listen("#integration-form","submit",async e=>{
    e.preventDefault();const fd=new FormData(e.target);
    await api("/api/settings/integrations","PUT",{version:data.integrations.version,data:{telegram:fd.has("telegram"),whatsapp:fd.has("whatsapp"),email:fd.has("email"),sheets:fd.has("sheets")}});
    await success("Delivery preferences saved.");
  });
  listen("#automation-form","submit",async e=>{
    e.preventDefault();const values=new FormData(e.target);
    await api("/api/settings/automation","PUT",{version:data.automation.version,data:{
      briefing_enabled:values.has("briefing_enabled"),owner_chat_id:values.get("owner_chat_id").trim(),briefing_time:values.get("briefing_time"),
      artwork_reminders_enabled:values.has("artwork_reminders_enabled"),artwork_reminder_hours:Number(values.get("artwork_reminder_hours")),
      artwork_risk_days:Number(values.get("artwork_risk_days"))
    }});
    await success("Automation settings saved.");
  });
  listen("#refresh-integrations","click",settingsScreen);
  listen("#sync-sheet","click",async ()=>{
    const result=await api("/api/sheets/sync","POST");
    await success(result.orders ? `Queued ${result.orders} orders for synchronization.` : "No issued orders to synchronize.");
  });
  $$("[data-retry]",content).forEach(button=>button.addEventListener("click",()=>confirmAction("Retry delivery","Check whether the provider received the previous attempt before retrying.","Retry",async()=>{
    await api(`/api/outbox/${idNumber(button.dataset.retry)}/retry`,"POST");await success("Retry queued.");
  })));
}

async function route(){
  const path=location.pathname;
  const page=path==="/"?"Overview":path==="/desk"?"Order Desk":path.startsWith("/orders")?"Orders":path==="/customers"?"Customers":"Settings";
  const active=path.startsWith("/orders/")?"/orders":path;
  $$(".sidebar nav a").forEach(node=>{
    if(node.dataset.nav===active){node.classList.add("active");node.setAttribute("aria-current","page");}
  });
  $("#crumb").textContent=page;
  document.title=`${page} · PrintPilot AI`;
  if(path==="/")return overview();
  if(path==="/desk")return orderDesk();
  if(path==="/orders")return ordersScreen();
  if(path.startsWith("/orders/"))return orderDetail(idNumber(path.split("/").pop()));
  if(path==="/customers")return customersScreen();
  return settingsScreen();
}
route().catch(error=>{
  content.innerHTML=`<p class="alert error" role="alert">${clean(error.message)}</p><div class="spaced">${link("Return to overview","/")}</div>`;
});
