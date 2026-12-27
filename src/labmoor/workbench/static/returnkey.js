// No raw key, session bearer or pairing code is written to durable browser storage.
/** @typedef {{binding:string,key:CryptoKey}} ReturnKey */
const DATABASE="labmoor-browser-1";
const STORE="workbench";
const SLOT="current";

export function supported() {
  try { return Boolean(window.isSecureContext && window.indexedDB && crypto.subtle); }
  catch { return false; }
}

/** @param {boolean} create @returns {Promise<IDBDatabase>} */
function open(create) {
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open(DATABASE,1);
    const fail=()=>reject(new Error("BROWSER_STORAGE"));
    let blocked=false;
    const timeout=window.setTimeout(()=>{blocked=true; fail();},4000);
    request.onblocked=()=>{blocked=true; window.clearTimeout(timeout); fail();};
    request.onerror=()=>{window.clearTimeout(timeout); fail();};
    request.onupgradeneeded=()=>{
      if (create && !blocked) request.result.createObjectStore(STORE);
      else request.transaction?.abort();
    };
    request.onsuccess=()=>{
      window.clearTimeout(timeout);
      const db=request.result;
      db.onversionchange=()=>db.close();
      if (blocked) db.close();
      else resolve(db);
    };
  });
}

/**
 * Read, install, or remove one matching binding in a single transaction. A delayed
 * deletion must never forget a different pairing made in a second tab.
 * @param {ReturnKey|string} [change]
 * @returns {Promise<ReturnKey|undefined>}
 */
async function transact(change) {
  const db=await open(typeof change==="object");
  try {
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction(STORE,change?"readwrite":"readonly");
      const store=tx.objectStore(STORE);
      const request=store.get(SLOT);
      request.onsuccess=()=>{
        if (typeof change==="string") {
          if (request.result?.binding===change) store.delete(SLOT);
        } else if (change) {
          try { store.put(change,SLOT); }
          catch { tx.abort(); }
        }
      };
      tx.oncomplete=()=>resolve(request.result);
      tx.onabort=()=>reject(new Error("BROWSER_STORAGE"));
    });
  } finally { db.close(); }
}

export async function readKey() {
  const record=await transact();
  if (!record) return;
  if (!/^[0-9a-f]{32}$/.test(record.binding) || !(record.key instanceof CryptoKey) ||
      record.key.extractable || record.key.algorithm.name!=="HMAC" ||
      record.key.usages.length!==1 || record.key.usages[0]!=="sign") throw new Error("BROWSER_STORAGE");
  return record;
}

/** @param {string} binding */
export async function removeKey(binding) { await transact(binding); }

/** @param {string} binding @param {string} material */
export async function installKey(binding,material) {
  if (!/^[0-9a-f]{32}$/.test(binding) || !/^[0-9a-f]{64}$/.test(material)) throw new Error("BROWSER_STORAGE");
  const raw=Uint8Array.from(material.match(/../g) || [], octet=>parseInt(octet,16));
  try {
    const key=await crypto.subtle.importKey("raw",raw,{name:"HMAC",hash:"SHA-256"},false,["sign"]);
    await transact({binding,key});
    if ((await readKey())?.binding!==binding) throw new Error("BROWSER_STORAGE");
  } finally { raw.fill(0); }
}

/** @param {ReturnKey} record @param {string} nonce */
export async function answer(record,nonce) {
  if (!/^[0-9a-f]{64}$/.test(nonce)) throw new Error("BROWSER_STORAGE");
  const text="labmoor-browser-return-1\n"+record.binding+"\n"+nonce;
  const raw=await crypto.subtle.sign("HMAC",record.key,new TextEncoder().encode(text));
  return Array.from(new Uint8Array(raw), byte=>byte.toString(16).padStart(2,"0")).join("");
}
