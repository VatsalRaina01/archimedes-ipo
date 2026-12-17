const form=document.querySelector('form[enctype]');
if(form) form.addEventListener('submit',async e=>{
 e.preventDefault();
 const button=form.querySelector('button'),file=form.file.files[0],token=form.token.value;
 button.disabled=true;
 try{
 const size=1048576, parts=Math.ceil(file.size/size), job=crypto.randomUUID().replaceAll('-','');
 if(parts<1||parts>32)throw Error('Choose a file between 1 byte and 32 MB.');
 async function send(path,data){data.set('token',token);const r=await fetch(location.pathname+path,{method:'POST',body:data});if(r.redirected)throw Error('Session expired. Sign in and retry.');if(!r.ok)throw Error('Upload failed ('+r.status+').');}
 for(let i=0;i<parts;i++){button.textContent='Uploading '+(i+1)+' / '+parts;const d=new FormData();d.set('part',file.slice(i*size,(i+1)*size));await send('/chunk/'+job+'/'+i,d);}
 const d=new FormData(form);d.delete('file');d.set('name',file.name);d.set('parts',parts);await send('/queue/'+job,d);
 for(let i=0;i<150;i++){await new Promise(r=>setTimeout(r,3000));const r=await fetch('/job/'+job);if(!r.ok||r.redirected)throw Error('Status unavailable. Reload and sign in again.');const msg=await r.text();button.textContent=msg;if(msg.startsWith('Completed')){location.href=location.pathname+'?tab=Documents';return;}if(!msg.startsWith('Queued'))throw Error(msg);}
 throw Error('Processing continues. Reload the case to check progress.');
 }catch(err){button.textContent=err.message;button.disabled=false;}
});
