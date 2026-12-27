// Shared by both workbenches. The session API owns pairing and storage.
import {browserSession, forgetBrowser, LocalError, rememberBrowser} from "./api.js";
import {html, icon, mount, note, pairRow} from "./common.js";
import {notice, open} from "./dialogs.js";

/** @param {boolean} remembered */
function label(remembered) {
  return html`${icon(remembered?"check":"clock",19)}${remembered?"已记住浏览器":"记住此浏览器"}`;
}

export function browserButton() {
  const {remembered}=browserSession();
  return html`<button type="button" class="nav-item" data-action="browser-session"
    data-return-mode="${remembered?"remembered":"tab"}" aria-haspopup="dialog" aria-controls="dialog"
    title="管理此浏览器的工作台访问">${label(remembered)}</button>`;
}

function updateButton() {
  // Keep the form, focus and any unresolved operation on the current page intact.
  const button=document.querySelector('.nav-foot [data-action="browser-session"]');
  if (!(button instanceof HTMLButtonElement)) return;
  const {remembered}=browserSession();
  button.dataset.returnMode=remembered?"remembered":"tab";
  mount(button,label(remembered));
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

const storageHint="此浏览器无法保存站点数据。你仍可在当前页使用短会话。关闭或刷新后，可能需要从原启动入口重新配对。";
const rememberHint="请收藏当前不含配对凭据的工作台网址。关闭标签页或浏览器后，用同一浏览器配置文件打开这个网址即可返回。";
const forgetHint="取消记住后，仅当前页保留本段短会话，剩余时间不变。其他已打开的页面会失效。关闭当前页后，需从原启动入口重新配对。";

export async function manageBrowser() {
  const {remembered,available,seconds}=browserSession();
  const duration=html`<dl class="facts">
    ${pairRow("本段短会话","最长 8 小时 · "+remaining(seconds))}
    ${(remembered || available) && pairRow("记住期限","直到取消记住、重新配对或本机服务停止")}
  </dl>`;
  if (!remembered && !available) {
    await open("当前仅限短会话",html`${note(storageHint,"warn")}
      <p>如需记住此浏览器，请在个人电脑上允许本机工作台保存站点数据。</p>${duration}`);
    return;
  }
  const confirmed=await open(remembered?"已记住浏览器":"记住此浏览器",html`
    ${note("仅限受信任的个人电脑。能使用此浏览器配置文件的人都能以你的身份查看记录和批准操作。请勿在共享设备上启用。","warn")}
    <p>${rememberHint} 请勿收藏或分享一次性配对页。</p>
    ${duration}
    ${remembered?note(forgetHint):html`<p>默认仅当前标签页有效。记住期间可自动更新短会话。清除站点数据或重启服务后，需重新配对。</p>`}
    <p class="micro">操作仍需独立批准。返回工作台不会延长操作授权，也不会重发请求。</p>`,
    remembered?"取消记住":"记住此浏览器");
  if (!confirmed) return;
  try {
    if (remembered) await forgetBrowser();
    else await rememberBrowser();
    notice(remembered?"已取消记住，其他页面已失效。当前页保留本段短会话。":
      "已记住浏览器。请收藏当前工作台网址，便于下次返回。");
  } catch (error) {
    if (!(error instanceof LocalError) ||
        !["BROWSER_STORAGE","BROWSER_CHANGED","CONNECTION_LOST"].includes(error.code)) throw error;
    const message=error.code==="BROWSER_STORAGE"?storageHint:
      error.code==="BROWSER_CHANGED"?"浏览器设置已变化，请先核对当前模式。":
      "与本机服务的连接中断，无法确认这次设置是否生效。请先核对原服务的状态。";
    await open("请核对浏览器设置",html`${note(message,"bad")}
      <p>如要让所有旧页面失效，请从原启动入口重新配对。未确认的操作请先核对记录，勿重复提交。</p>`);
  } finally {
    updateButton();
  }
}

export function returnHelp() {
  return html`<p>如果已记住浏览器且原服务仍在运行，请用原浏览器配置文件打开收藏的工作台网址。
    无法返回时再重新配对。重新配对会撤销原来的记住设置，并使其他旧页面失效。</p>`;
}
