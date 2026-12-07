'use strict';
const $ = s => document.querySelector(s);
let token = '', draftId = '', source = 'Pasted receipt';
function node(tag, text, cls) { const e=document.createElement(tag); if(text!==undefined)e.textContent=text; if(cls)e.className=cls; return e; }
function notice(message, error=false) { const n=$('#notice');n.textContent=message;n.className=error?'error':'';n.hidden=false; }
async function api(path, data) {
  const response=await fetch(path, data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Tracker-Token':token},body:JSON.stringify(data)});
  const result=await response.json();if(!response.ok)throw new Error(result.error||'Request failed');return result;
}
async function action(button, run) {button.disabled=true;try{await run();}catch(error){notice(error.message,true);}finally{button.disabled=false;}}
function field(label, type, value, cls) { const wrap=node('label',label);const input=node('input');input.type=type;input.value=value??'';if(cls)input.className=cls;wrap.append(input);return [wrap,input]; }
function addReviewRow(item={name:'',description:'Manually added',quantity:1,price_cents:0,line_number:0,candidates:[]}) {
  const row=node('div',undefined,'review-row');row.dataset.line=item.line_number;row.dataset.raw=item.description;
  const keep=node('input');keep.type='checkbox';keep.checked=true;keep.className='keep';keep.setAttribute('aria-label','Include '+(item.name||'new item'));row.append(keep);
  for(const [label,type,value,cls] of [['Item name','text',item.name,'name'],['Qty','number',item.quantity,'qty'],['Line price','number',(item.price_cents/100).toFixed(2),'price'],['Use-by date','date','','date']]) {
    const [wrap,input]=field(label,type,value,cls);if(cls==='qty'){input.min=1;input.max=999;input.step=1;}if(cls==='price'){input.min=0;input.step=.01;}if(cls==='name')input.maxLength=200;row.append(wrap);
  }
  const choices=(item.candidates||[]).slice(0,3).map(c=>`${c.name} (${c.score.toFixed(2)})`).join(' · ');
  row.append(node('p',`Receipt: ${item.description}${choices?' · Similarity suggestions: '+choices:''}`,'original'));
  $('#review-items').append(row);
}
async function loadItems() {
  const q=$('#search').value.trim();const {items}=await api('/api/items?'+new URLSearchParams({q,all:$('#all').checked?'1':'0'}));
  $('#count').textContent=items.length;$('#inventory').replaceChildren();$('#all').disabled=!!q;
  $('#search-note').textContent=q?'Search shows up to 5 active items, ranked by text similarity. Clear search to see the full list.':'Items with a date come first. Dates are entered by you.';
  if(!items.length){const e=node('div',undefined,'empty');e.append(node('strong',q?'No matching groceries':'A fresh start.'),node('span',q?'Try another word or clear your search.':'Add a receipt to build your inventory.'));$('#inventory').append(e);return;}
  for(const item of items){
    const card=node('article',undefined,'item');const head=node('div',undefined,'item-head');head.append(node('strong',item.name),node('span',item.status,'tag'));card.append(head);
    card.append(node('p',`${item.quantity} unit${item.quantity===1?'':'s'} · Line price ${(item.line_price_cents/100).toFixed(2)} · ${item.use_by?'Use by '+item.use_by:'No date entered'}`));
    const actions=node('div',undefined,'item-actions');
    for(const [label,status] of item.status==='active'?[['Mark used','used'],['Discard','discarded']]:[['Restore to active','active']]){const b=node('button',label);b.type='button';b.onclick=()=>action(b,async()=>{await api('/api/update',{id:item.id,status});await loadItems();notice(item.name+' updated.');});actions.append(b);}card.append(actions);
    const details=node('details');details.append(node('summary','Edit name or date'));const form=node('form',undefined,'edit-grid');
    const [nameWrap,name]=field('Name','text',item.name);name.required=true;name.maxLength=200;
    const [dateWrap,date]=field('Use-by date','date',item.use_by);const save=node('button','Save changes');save.type='submit';
    form.append(nameWrap,dateWrap,save);form.onsubmit=e=>{e.preventDefault();action(save,async()=>{await api('/api/update',{id:item.id,name:name.value,use_by:date.value||null,clear_date:!date.value});await loadItems();notice('Changes saved.');});};details.append(form,node('p',`Receipt description: ${item.raw_description} · Source: ${item.source}`));card.append(details);$('#inventory').append(card);
  }
}
$('#sample').onclick=()=>action($('#sample'),async()=>{$('#receipt').value=(await api('/api/sample')).text;source='Synthetic demo receipt';$('#review').hidden=true;notice('Synthetic sample loaded. Select “Review items” to continue.');});
$('#image').onchange=()=>action($('#preview'),async()=>{
  const file=$('#image').files[0];if(!file)return;if(file.size>10*1024*1024)throw new Error('Choose an image smaller than 10 MB');
  $('#ocr-status').textContent='Reading image locally… First use may take a minute.';
  try{const image=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});
    const result=await api('/api/ocr',{image});$('#receipt').value=result.text;source=file.name;$('#review').hidden=true;$('#ocr-status').textContent='Recognized with '+result.engine;notice(result.text?'Image recognized. Check the text, then review items.':'No text was found. Try a clearer image or paste text.',!result.text);
  }catch(error){$('#ocr-status').textContent='Image recognition failed. You can still paste receipt text.';throw error;}
});
$('#receipt').addEventListener('input',()=>{$('#review').hidden=true;draftId='';});
$('#preview').onclick=()=>action($('#preview'),async()=>{const result=await api('/api/preview',{text:$('#receipt').value,source});draftId=result.draft_id;$('#review-items').replaceChildren();result.items.forEach(addReviewRow);$('#review').hidden=false;if(!result.items.length){addReviewRow();notice('No priced item lines found. Add items manually or correct the receipt text.',true);}else notice('Review '+result.items.length+' suggested items before saving.');$('#review').scrollIntoView({behavior:'smooth',block:'start'});});
$('#add-row').onclick=()=>addReviewRow();$('#cancel').onclick=()=>{$('#review').hidden=true;draftId='';};
$('#save').onclick=()=>action($('#save'),async()=>{const items=[...document.querySelectorAll('.review-row')].filter(r=>r.querySelector('.keep').checked).map(r=>{
  const price=r.querySelector('.price').value,qty=r.querySelector('.qty').value;
  if(!/^\d+(\.\d{1,2})?$/.test(price)||!/^\d+$/.test(qty))throw new Error('Use a whole-number quantity and a nonnegative price with at most two decimals.');
  return {name:r.querySelector('.name').value,quantity:Number(qty),price_cents:Math.round(Number(price)*100),line_number:Number(r.dataset.line),raw_description:r.dataset.raw,use_by:r.querySelector('.date').value||null};});
  const result=await api('/api/import',{draft_id:draftId,items});$('#review').hidden=true;draftId='';$('#search').value='';$('#all').checked=false;await loadItems();notice(`Saved ${result.saved} items to your inventory.`);$('#inventory').scrollIntoView({behavior:'smooth',block:'center'});
});
$('#search-form').onsubmit=e=>{e.preventDefault();loadItems().catch(e=>notice(e.message,true));};$('#all').onchange=()=>loadItems().catch(e=>notice(e.message,true));
(async()=>{try{const session=await api('/api/session');token=session.token;$('#ocr-status').textContent=session.ocr?'Image recognition ready · '+session.ocr:'Image OCR is unavailable. Paste receipt text to continue.';await loadItems();}catch(error){notice(error.message,true);}})();
