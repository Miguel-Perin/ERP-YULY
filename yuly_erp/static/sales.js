const cart=document.querySelector('#cart');
const prototype=cart.firstElementChild.cloneNode(true);
const options=Array.from(prototype.querySelector('select').options);
const normalize=text=>text.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
function refresh(){
 const rows=Array.from(cart.children);
 const selected=rows.map(row=>row.querySelector('select').value);
 for(const [index,row] of rows.entries()){
  const select=row.querySelector('select');
  const query=normalize(row.querySelector('.search-piece').value);
  const available=options.filter(option=>
   !selected.some((id,j)=>j!==index && id===option.value) &&
   (normalize(option.textContent).includes(query) || (Number(option.dataset.price)/100).toFixed(2).includes(query)));
  const previous=select.value;
  select.replaceChildren(...available.map(option=>option.cloneNode(true)));
  select.value=available.some(option=>option.value===previous)?previous:(available[0]?.value || '');
  selected[index]=select.value;
  if(previous!==select.value)fillPrice(row);
  row.querySelector('.remove-item').hidden=rows.length===1;
 }
 document.querySelector('#add-item').disabled=rows.length>=options.length;
 update();
}
function fillPrice(row){
 const price=row.querySelector('select').selectedOptions[0]?.dataset.price;
 row.querySelector('[name=gross]').value=price===undefined?'':(Number(price)/100).toFixed(2);
}
document.querySelector('#add-item').onclick=()=>{
 const row=prototype.cloneNode(true);
 row.querySelector('select').replaceChildren();
 cart.append(row);
 refresh();
 row.querySelector('.search-piece').focus();
};
cart.addEventListener('click',event=>{
 if(event.target.matches('.remove-item')){event.target.closest('.sale-item').remove();refresh();}
});
cart.addEventListener('input',event=>{if(event.target.matches('.search-piece'))refresh();});
cart.addEventListener('change',event=>{
 if(event.target.matches('select')){fillPrice(event.target.closest('.sale-item'));refresh();}
});
const dates=document.querySelector('#dates');
document.querySelector('#add-date').onclick=()=>{
 const row=dates.firstElementChild.cloneNode(true);
 row.querySelectorAll('input').forEach(input=>input.value='');
 dates.append(row);
 row.querySelector('input').focus();
};
function update(){
 const value=input=>Math.round(100*(Number(input.value.replace(',','.'))||0));
 const total=Array.from(cart.children).reduce((sum,row)=>sum+value(row.querySelector('[name=gross]'))-value(row.querySelector('[name=discount]')),0);
 const scheduled=Array.from(dates.querySelectorAll('[name=scheduled_amount]')).reduce((sum,input)=>sum+value(input),0);
 const money=n=>(n/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'});
 document.querySelector('#schedule-total').textContent='Total da venda: '+money(total)+' · Previsto: '+money(scheduled)+' · '+(total>=scheduled?'Saldo sem vencimento: ':'Excesso sobre a venda: ')+money(Math.abs(total-scheduled));
}
dates.closest('form').addEventListener('input',update);
update();

fillPrice(cart.firstElementChild);
refresh();
