const supplier = document.querySelector('#supplier');
const price = document.querySelector('#price');
const rate = document.querySelector('#rate');
const money = cents => (cents / 100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'});
function estimate() {
  const nivania=supplier.selectedOptions[0].textContent==='Nivania';
  const mode=document.querySelector('#mode');
  mode.disabled=!nivania;
  document.querySelector('#mode-label').hidden=!nivania;
  const onPurchase=nivania && mode.value==='compra_percentual';
  const purchaseRate=document.querySelector('#nivania-rate');
  document.querySelector('#nivania-label').hidden=!onPurchase;
  document.querySelector('#sale-rate-label').hidden=onPurchase;
  purchaseRate.disabled=!onPurchase;
  purchaseRate.required=onPurchase;
  rate.disabled=onPurchase;
  const base=onPurchase ? document.querySelector('[name=purchase]') : price;
  const extra=onPurchase ? 0 : Number(supplier.selectedOptions[0].dataset.extra);
  const percent=onPurchase ? purchaseRate : rate;
  const amount=Math.round(Math.round(base.valueAsNumber*100)*Math.round(percent.valueAsNumber*100)/10000);
  document.querySelector('#estimate').textContent = Number.isFinite(amount)
    ? (nivania ? 'Repasse da Nivania: ' : 'Comissão estimada: ') + money(amount) + (extra ? ' + ' + money(extra) + ' por peça = ' + money(amount + extra) : '')
    : 'Informe o preço e o percentual.';
}
document.querySelector('#mode').onchange=estimate;
supplier.onchange = estimate;
document.querySelector("#nivania-rate").oninput = document.querySelector("[name=purchase]").oninput = price.oninput = rate.oninput = estimate;
estimate();
