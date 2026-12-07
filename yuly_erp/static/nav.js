const toggle=document.querySelector('.nav-toggle');
toggle.addEventListener('click',()=>toggle.setAttribute('aria-expanded',toggle.getAttribute('aria-expanded')==='false'?'true':'false'));
