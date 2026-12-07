const context=document.querySelector('.print-context');
if(context){
 const form=document.querySelector('form.card[method=get]');
 context.textContent=Array.from(form.querySelectorAll('label')).map(label=>{
  const input=label.querySelector('select,input');
  const value=input.tagName==='SELECT'?input.selectedOptions[0].textContent:(input.defaultValue||'Livre');
  return label.firstChild.textContent.trim()+': '+value;
 }).join(' · ');
}
document.querySelector('.print-report').addEventListener('click',()=>window.print());
