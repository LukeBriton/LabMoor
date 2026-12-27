// Shared by both workbenches. The session API owns pairing and storage.
import {browserSession, checkReturnStorage, forgetBrowser, LocalError, rememberBrowser} from "./api.js";
import {button, html, icon, mount, note, pairRow} from "./common.js";
import {notice, open} from "./dialogs.js";

let uncertain=false;
function mode() {
  const {remembered,missingKey}=browserSession();
  return uncertain?"unknown":missingKey?"missing":remembered?"remembered":"tab";
}

/** @param {boolean} inline */
function label(inline) {
  const {remembered,available,missingKey}=browserSession();
  const text=uncertain?"核对回访设置":missingKey?(inline?"取消记住":"回访资料不可用"):
    remembered?(inline?"取消记住":"已记住浏览器"):
    available?"记住此浏览器":"回访受限";
  return html`${!inline && icon(remembered && !uncertain?"check":"clock",19)}${text}`;
}

export function browserButton(inline=false) {
  return html`<button type="button" class="${inline?"btn small":"nav-item"}"
    id="${inline?"browser-manage":"browser-menu"}" data-action="browser-session"
    data-return-mode="${mode()}" aria-haspopup="dialog" aria-controls="dialog"
    title="管理此浏览器的工作台访问">${label(inline)}</button>`;
}

function summary() {
  const {remembered,available,missingKey}=browserSession();
  const heading=uncertain?"回访设置待核对":missingKey?"回访资料不可用":remembered?"已记住浏览器":"仅当前标签";
  const hint=uncertain?"请先核对原服务和浏览器状态，勿重复操作。":
    missingKey?"本机缺少匹配资料。短会话有效时可取消旧设置。":
    remembered?"同一配置可返回。取消记住、重配或停机后失效。":
    available?"记住后可关页再回来。共享设备请保持默认。":
    "无法保存站点数据。关页或刷新后可能需要重新配对。";
  return html`<div class="inline"><strong>${icon(remembered && !uncertain?"check":"clock",16)}
    ${heading}</strong><span>短会话${duration()}${remembered && !uncertain?" · 可续期":""}</span></div>
    <p>${hint}</p>`;
}

function copyButton() {
  return mode()==="remembered" && button("browser-copy","复制回访网址","copy","small");
}

export function browserPanel() {
  return html`<section class="panel browser-panel spread" aria-label="浏览器回访">
    <div class="browser-summary">${summary()}</div>
    <div class="actions"><span class="browser-copy">${copyButton()}</span>${browserButton(true)}</div>
  </section>`;
}

function updateControls() {
  // Keep the form, focus and any unresolved operation on the current page intact.
  for (const control of document.querySelectorAll('button[data-action="browser-session"]')) {
    control.setAttribute("data-return-mode",mode());
    mount(control,label(control.id==="browser-manage"));
  }
  for (const node of document.querySelectorAll(".browser-summary")) mount(node,summary());
  for (const node of document.querySelectorAll(".browser-copy")) mount(node,html`${copyButton()}`);
}

export async function copyReturnURL() {
  await checkReturnStorage();
  if (mode()==="missing") {
    document.getElementById("browser-manage")?.focus({preventScroll:true});
    notice("本机缺少匹配的回访资料，未复制网址。");
    return;
  }
  if (mode()!=="remembered") return;
  // Never copy a route, query, pairing fragment or the private launcher.
  const url=location.origin+"/";
  try {
    await navigator.clipboard.writeText(url);
    notice("已复制回访网址。请在本机用已记住的浏览器打开。");
  } catch {
    await open("手动复制回访网址",html`<p>浏览器未允许自动复制。请选中下方网址并复制，
      在本机用已记住的浏览器打开。原服务必须仍在运行。</p>
      <pre class="code-block" tabindex="0">${url}</pre>`);
  }
}

/** @param {number} seconds */
function remaining(seconds) {
  if (seconds<=0) return "本段已到期";
  if (seconds<60) return "剩余不足 1 分钟";
  const minutes=Math.ceil(seconds/60);
  const hours=Math.floor(minutes/60);
  const rest=minutes%60;
  return "约剩"+(hours?" "+hours+" 小时":"")+(rest?" "+rest+" 分钟":"");
}

// Update only the local estimate. No request or credential renewal runs on this clock.
let timer=0;
function updateTime() {
  clearTimeout(timer);
  if (document.hidden) return;
  const labels=document.querySelectorAll("main [data-browser-time],dialog[open] [data-browser-time]");
  if (!labels.length) return;
  const {seconds}=browserSession();
  for (const node of labels) node.textContent=remaining(seconds);
  if (seconds>0) timer=window.setTimeout(updateTime,(seconds%60+1)*1000);
}
document.addEventListener("labmoor-return-storage",updateControls);
document.addEventListener("visibilitychange",()=>{
  updateTime();
  if (!document.hidden) void checkReturnStorage();
});

function duration() {
  clearTimeout(timer);
  timer=window.setTimeout(updateTime,0);
  return html`<span data-browser-time>${remaining(browserSession().seconds)}</span>`;
}

const storageHint="此浏览器无法保存站点数据。你仍可在当前页使用短会话。关闭或刷新后，可能需要从原启动入口重新配对。";
const rememberHint="记住后可在总览复制回访网址。原服务运行期间，关闭标签页或浏览器后，用同一浏览器配置打开这个网址即可返回。";
const forgetHint="取消记住后，仅当前页保留本段短会话，剩余时间不变。其他已打开的页面会失效。关闭当前页后，需从原启动入口重新配对。";

export async function manageBrowser() {
  if (uncertain) {
    await open("核对回访设置",html`${note("上次设置的结果无法确认。请先核对本机服务，保存正在编辑的内容后重新加载页面。","warn")}
      <p>未确认的操作请先核对记录，勿重复提交。如需撤销全部旧页，请从原入口重新配对。</p>`);
    return;
  }
  await checkReturnStorage();
  const {remembered,available,missingKey}=browserSession();
  const revoke=remembered || missingKey;
  const details=html`<dl class="facts">
    ${pairRow("本段短会话",html`最长 8 小时 · ${duration()}`)}
    ${(revoke || available) && pairRow("记住期限","直到取消记住、重新配对或本机服务停止")}
  </dl>`;
  if (!revoke && !available) {
    await open("当前仅限短会话",html`${note(storageHint,"warn")}
      <p>如需记住此浏览器，请在个人电脑上允许本机工作台保存站点数据。</p>${details}`);
    return;
  }
  const confirmed=await open(missingKey?"回访资料不可用":remembered?"已记住浏览器":"记住此浏览器",html`
    ${note("仅限受信任的个人电脑。能使用此浏览器配置文件的人都能以你的身份查看记录和批准操作。请勿在共享设备上启用。","warn")}
    ${missingKey?html`<p>服务曾签发回访授权，但此浏览器缺少匹配资料，无法用原网址返回。
      可在短会话有效时取消旧设置，再自行选择是否记住。</p>`:
      html`<p>${rememberHint} 请勿收藏或分享一次性配对页。</p>`}
    ${details}
    ${revoke?note(forgetHint):html`<p>默认仅当前标签页有效。记住期间可自动更新短会话。清除站点数据或重启服务后，需重新配对。</p>`}
    <p class="micro">操作仍需独立批准。返回工作台不会延长操作授权，也不会重发请求。</p>`,
    revoke?"取消记住":"记住此浏览器");
  if (!confirmed) return;
  try {
    if (revoke) await forgetBrowser();
    else await rememberBrowser();
    notice(revoke?"已取消记住，其他页面已失效。当前页保留本段短会话。":
      "已记住浏览器。可在总览复制回访网址。");
  } catch (error) {
    if (!(error instanceof LocalError) ||
        !["BROWSER_STORAGE","BROWSER_CHANGED","CONNECTION_LOST"].includes(error.code)) throw error;
    uncertain=error.code!=="BROWSER_STORAGE";
    const message=error.code==="BROWSER_STORAGE"?storageHint:
      error.code==="BROWSER_CHANGED"?"浏览器设置已变化，请先核对当前模式。":
      "与本机服务的连接中断，无法确认这次设置是否生效。请先核对原服务的状态。";
    await open("请核对浏览器设置",html`${note(message,"bad")}
      <p>如要让所有旧页面失效，请从原启动入口重新配对。未确认的操作请先核对记录，勿重复提交。</p>`);
  } finally {
    updateControls();
  }
}

export function returnHelp() {
  return html`<p>如果已记住浏览器且原服务仍在运行，请用原浏览器配置打开回访网址。
    重新配对会撤销记住设置、旧页面和待确认的工作台审批。</p>`;
}
