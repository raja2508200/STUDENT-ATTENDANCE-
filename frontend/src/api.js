let csrf='';
export async function api(path, options={}) {
  const response=await fetch('/api'+path,{credentials:'include',...options,headers:{...(options.body instanceof FormData?{}:{'Content-Type':'application/json'}),'X-CSRF-Token':csrf,...options.headers},body:options.body instanceof FormData?options.body:options.body?JSON.stringify(options.body):undefined});
  const data=await response.json().catch(()=>({error:{message:'Server returned an invalid response.'}}));
  if(!response.ok) throw new Error(data.error?.message||'Request failed.');
  if(data.data?.csrfToken) csrf=data.data.csrfToken;
  return data.data;
}
export function query(values){return new URLSearchParams(Object.entries(values).filter(([,v])=>v!==''&&v!=null)).toString()}
export const today=()=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
export const percent=v=>v==null?'N/A':`${v.toFixed(1)}%`;
