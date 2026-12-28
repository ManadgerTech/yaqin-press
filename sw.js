const V="yaqin-v2",SHELL=["./","index.html","manifest.webmanifest","icon-192.png"];
self.addEventListener("install",e=>{e.waitUntil(caches.open(V).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting()))});
self.addEventListener("activate",e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==V).map(caches.delete(x)))).then(()=>self.clients.claim()))});
self.addEventListener("fetch",e=>{const r=e.request;if(r.method!=="GET")return;const u=new URL(r.url);if(u.origin!==location.origin)return;
 const nav=r.mode==="navigate";                    // always take the shell from the network when online, never from a stale cache
 e.respondWith(fetch(r,nav?{cache:"reload"}:{}).then(res=>{if(res.ok){const c=res.clone();caches.open(V).then(x=>x.put(u.pathname.endsWith("/")?"./":r,c))}return res}).catch(()=>caches.match(r,{ignoreSearch:true}).then(m=>m||caches.match("./"))))});
